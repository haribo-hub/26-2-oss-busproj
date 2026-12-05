"""6002번 예솔초 다음 차량의 실시간 입력을 수신 순서대로 만든다."""

import argparse
from collections import Counter
import csv
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import json
import math
from pathlib import Path
import sys
import time


ROUTE_ID = 233000136
ORIGIN_ID = 233003122
TARGET_ID = 233002421
TARGET_SEQ = 13
KST = timezone(timedelta(hours=9))
MAX_TRIP_GAP = timedelta(minutes=5)
DEFAULT_MAX_AGE = 120
FEATURE_FIELDS = (
    "current_seats", "previous_seats", "seat_delta", "stops_left", "time_bucket",
    "weekday", "seat_observation_age_seconds",
)


def api_number(value):
    if type(value) is int and value >= 0:
        return value
    if isinstance(value, str) and value.isdecimal():
        return int(value)
    return None


def parse_time(value, *, default_zone=None):
    stamp = datetime.fromisoformat(value)
    if stamp.tzinfo is None:
        if default_zone is None:
            raise ValueError("수집 시각에 시간대가 필요합니다.")
        stamp = stamp.replace(tzinfo=default_zone)
    return stamp.astimezone(KST)


def record_time(record):
    value = record.get("received_at") or record.get("error", {}).get("failed_at")
    return parse_time(value or record["requested_at"])


def read_response(record, name):
    response = record["payload"]["response"]
    header = response["msgHeader"]
    code = api_number(header["resultCode"])
    if code == 4 and record.get("error", {}).get("reason") in (None, "api_result_error"):
        return header, []
    if "error" in record or code != 0:
        raise ValueError("GBIS 조회 실패")
    items = response["msgBody"][name]
    if isinstance(items, dict):
        items = [items]
    if not isinstance(items, list) or any(not isinstance(item, dict) for item in items):
        raise ValueError("예상하지 못한 GBIS 목록 형식")
    return header, items


def load_training_support(features_path, events_path, condition="a"):
    """STEP 4에서 학습에 선택한 유효 행의 (순번, 30분 구간, 요일)별 건수."""
    if condition not in ("a", "b", "c", "d"):
        raise ValueError("학습 조건은 a, b, c, d 중 하나여야 합니다.")
    with events_path.open(encoding="utf-8-sig", newline="") as stream:
        training_events = {
            row["event_id"] for row in csv.DictReader(stream)
            if row["split"] == "train" and row[f"train_{condition}"] == "True"
        }
    with features_path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        required = {"event_id", "split", "prediction_station_seq", *FEATURE_FIELDS}
        if not required.issubset(reader.fieldnames or ()):
            raise ValueError("STEP 4 특징 CSV가 필요합니다.")
        return Counter(
            (int(row["prediction_station_seq"]), row["time_bucket"], int(row["weekday"]))
            for row in reader
            if row["split"] == "train" and row["event_id"] in training_events
            and api_number(row["current_seats"]) is not None
        )


@dataclass(frozen=True)
class Position:
    sequence: int
    state: int
    seats: int | None
    plate: str | None

    @property
    def reached_target(self):
        return self.sequence > TARGET_SEQ or (self.sequence == TARGET_SEQ and self.state in (1, 2))


@dataclass
class Trip:
    started_at: datetime
    last_seen: datetime
    position: Position
    stop_seats: dict = field(default_factory=dict)
    closed: bool = False
    uncertain: bool = False

    @property
    def progress(self):
        return self.position.sequence, self.position.state == 2

    def observe(self, position, at, service_stops):
        self.position = position
        self.last_seen = at
        if position.reached_target:
            self.closed = True
            return
        if position.sequence in service_stops and position.state in (1, 2):
            value = (position.seats, position.state)
            last = self.stop_seats.get(position.sequence)
            if position.seats is not None and (last is None or last[1:] != value):
                self.stop_seats[position.sequence] = (at, *value)


@dataclass(frozen=True)
class ArrivalHint:
    vehicle_id: int | None
    plate: str | None
    stops_away: int
    seconds: int


class LiveBusTracker:
    """한 인스턴스에 시간순 위치·도착정보 수집 레코드를 전달한다."""

    def __init__(self, stations_record, *, training_support=None, max_age_seconds=DEFAULT_MAX_AGE):
        if not math.isfinite(max_age_seconds) or max_age_seconds <= 0:
            raise ValueError("유효 시간은 0보다 큰 초 단위 값이어야 합니다.")
        _, stations = read_response(stations_record, "busRouteStationList")
        self.station_ids = {}
        self.service_stops = set()
        turns = set()
        for stop in stations:
            seq, sid = api_number(stop["stationSeq"]), api_number(stop["stationId"])
            if not seq or not sid or seq in self.station_ids or not stop["stationName"]:
                raise ValueError("경유 정류소 순번·ID·이름을 확인하세요.")
            self.station_ids[seq] = sid
            if seq <= TARGET_SEQ:
                turn = api_number(stop["turnSeq"])
                if turn is None or turn <= TARGET_SEQ:
                    raise ValueError("예솔초의 강남행 방향을 확인할 수 없습니다.")
                turns.add(turn)
                if not any(marker in stop["stationName"] for marker in ("(경유)", "(미정차)")):
                    self.service_stops.add(seq)
        if (self.station_ids.get(1) != ORIGIN_ID or self.station_ids.get(TARGET_SEQ) != TARGET_ID
                or not set(range(1, TARGET_SEQ + 1)) <= self.station_ids.keys()
                or not {1, TARGET_SEQ} <= self.service_stops or len(turns) != 1):
            raise ValueError("6002번 강남행 경유 정류소 응답이 필요합니다.")
        self.turn_sequence = turns.pop()
        self.training_support = training_support
        self.max_age = timedelta(seconds=max_age_seconds)
        self.trips = {}
        self.candidates = {}
        self.missing_leaders = {}
        self.as_of = None
        self.location_received = None
        self.location_status = "location_unavailable"
        self.location_snapshot = None
        self.arrival_server_time = None
        self.arrivals = []

    def update(self, record):
        """레코드 한 건을 처리하고 해당 수신 시각의 JSON 직렬화 가능한 결과를 반환한다."""
        operation = record.get("operation")
        if operation not in ("locations", "arrivals"):
            raise ValueError("위치 또는 정류장별 도착정보 레코드가 필요합니다.")
        at = record_time(record)
        if self.as_of is not None and at < self.as_of:
            raise ValueError("레코드를 실제 수신·실패 시각 순서로 전달하세요.")
        self.as_of = at
        if operation == "locations":
            self._update_locations(record, at)
        else:
            self._update_arrivals(record, at)
        return self.current(at)

    @staticmethod
    def _read_payload(record, list_name):
        if record.get("received_at") is None:
            raise ValueError("수신 시각이 없습니다.")
        header, items = read_response(record, list_name)
        try:
            query_time = parse_time(header["queryTime"], default_zone=KST)
        except (KeyError, TypeError, ValueError):
            query_time = None
        # 서버와 수집 PC의 시계는 어긋날 수 있으므로 서버 시각은 각 응답의 순서 검사에 쓴다.
        return query_time, items

    def _update_locations(self, record, at):
        query = record.get("query", {})
        if "routeId" in query and api_number(query["routeId"]) != ROUTE_ID:
            raise ValueError("6002번 위치 조회 기록을 전달하세요.")
        try:
            query_time, items = self._read_payload(record, "busLocationList")
        except (KeyError, TypeError, ValueError):
            if self.location_status != "position_conflict":
                self.location_status = "location_unavailable"
            return
        if self.location_snapshot is not None:
            latest_query, latest_received, latest_positions = self.location_snapshot
            if query_time is None and self.location_status == "position_conflict":
                return
            if query_time is not None and query_time < latest_query:
                return

        positions = {}
        conflicts = set()
        for bus in items:
            vehicle = api_number(bus.get("vehId"))
            seq = api_number(bus.get("stationSeq"))
            state = api_number(bus.get("stateCd"))
            station_id = api_number(bus.get("stationId"))
            if (api_number(bus.get("routeId")) != ROUTE_ID or not vehicle
                    or seq not in self.station_ids or self.station_ids[seq] != station_id
                    or state not in (0, 1, 2)):
                continue
            position = Position(seq, state, api_number(bus.get("remainSeatCnt")), bus.get("plateNo"))
            if vehicle in positions and positions[vehicle] != position:
                conflicts.add(vehicle)
            positions[vehicle] = position

        if query_time is not None:
            if self.location_snapshot is not None and query_time == latest_query:
                if conflicts or positions != latest_positions:
                    self.location_status = "position_conflict"
                    # 먼저 받은 응답의 충돌 좌석이 다음 정류장의 이전 좌석으로 쓰이지 않게 한다.
                    for vehicle, position in latest_positions.items():
                        if vehicle not in conflicts and positions.get(vehicle) == position:
                            continue
                        trip = self.trips.get(vehicle)
                        seat = trip.stop_seats.get(position.sequence) if trip else None
                        if seat is not None and seat[0] == latest_received:
                            del trip.stop_seats[position.sequence]
                return
            self.location_snapshot = (query_time, at, positions)

        self.location_received = at
        self.location_status = "position_conflict" if conflicts else None
        if self.candidates:
            best = max(trip.progress for trip in self.candidates.values())
            for vehicle, trip in self.candidates.items():
                if trip.progress == best and vehicle not in positions:
                    self.missing_leaders[vehicle] = trip.last_seen
        self.missing_leaders = {
            vehicle: seen for vehicle, seen in self.missing_leaders.items()
            if vehicle not in positions and seen.date() == at.date() and at - seen <= self.max_age
        }
        self.candidates = {}
        self.trips = {
            vehicle: trip for vehicle, trip in self.trips.items()
            if trip.last_seen.date() == at.date()
        }
        for vehicle, position in positions.items():
            if vehicle in conflicts:
                self.trips.pop(vehicle, None)
                continue
            trip = self._track(vehicle, position, at)
            if trip is not None and not trip.closed:
                self.candidates[vehicle] = trip

    def _track(self, vehicle, position, at):
        trip = self.trips.get(vehicle)
        uncertain = False
        if trip is not None:
            gap = at - trip.last_seen > MAX_TRIP_GAP
            backwards = position.sequence < trip.position.sequence
            new_origin = position.sequence == 1 and backwards
            after_return = gap and trip.position.sequence >= self.turn_sequence
            if trip.closed and not position.reached_target and not (new_origin or after_return):
                return None
            last_stop_seats = trip.stop_seats.get(position.sequence)
            if (not gap and not backwards and position.sequence == trip.position.sequence
                    and position.state == 1 and (
                        trip.position.state == 2 or last_stop_seats and last_stop_seats[2] == 2
                    )):
                # 이미 출발한 정류장으로 되돌아온 상태에서는 앞 관측을 재사용하지 않는다.
                uncertain = True
            if gap or backwards or uncertain:
                uncertain = uncertain or (not new_origin and position.sequence < TARGET_SEQ)
                trip = None
        if trip is None:
            trip = Trip(at, at, position, uncertain=uncertain)
            self.trips[vehicle] = trip
        else:
            trip.uncertain = False
        trip.observe(position, at, self.service_stops)
        return trip

    def _update_arrivals(self, record, at):
        try:
            query_time, items = self._read_payload(record, "busArrivalList")
        except (KeyError, TypeError, ValueError):
            self.arrivals = []
            return
        if query_time is not None:
            if self.arrival_server_time is not None and query_time <= self.arrival_server_time:
                return
            self.arrival_server_time = query_time
        self.arrivals = []
        for item in items:
            if (api_number(item.get("routeId")) != ROUTE_ID
                    or api_number(item.get("stationId")) != TARGET_ID
                    or api_number(item.get("staOrder")) != TARGET_SEQ
                    or item.get("flag") not in ("RUN", "PASS")):
                continue
            for slot in (1, 2):
                vehicle = api_number(item.get(f"vehId{slot}")) or None
                plate = item.get(f"plateNo{slot}")
                away = api_number(item.get(f"locationNo{slot}"))
                seconds = api_number(item.get(f"predictTimeSec{slot}"))
                if seconds is None:
                    minutes = api_number(item.get(f"predictTime{slot}"))
                    seconds = minutes * 60 if minutes is not None else None
                if (vehicle or plate) and away is not None and seconds is not None:
                    self.arrivals.append((at, ArrivalHint(vehicle, plate, away, seconds)))

    def _eta(self, vehicle, trip, at):
        matches = []
        for received, hint in self.arrivals:
            age = at - received
            if received < trip.started_at or age > self.max_age:
                continue
            if hint.vehicle_id is not None:
                same_vehicle = hint.vehicle_id == vehicle
            else:
                plate = trip.position.plate
                same_vehicle = bool(plate and plate == hint.plate) and sum(
                    candidate.position.plate == plate for candidate in self.candidates.values()
                ) == 1
            # 스냅샷 두 건의 수신 시점이 다를 수 있다. 맞지 않는 위치 힌트는 버린다.
            if same_vehicle and abs(TARGET_SEQ - trip.position.sequence - hint.stops_away) <= 1:
                eta = hint.seconds - age.total_seconds()
                if eta >= 0:
                    matches.append(math.ceil(eta))
        return matches[0] if len(set(matches)) == 1 else None

    def current(self, at):
        """새 응답이 없어도 현재 시각으로 유효 시간과 보류를 다시 계산할 수 있다."""
        if at.tzinfo is None:
            raise ValueError("판단 시각에 시간대가 필요합니다.")
        at = at.astimezone(KST)
        if self.as_of is not None and at < self.as_of:
            raise ValueError("이전 판단 시점은 시간순 재생으로 조회하세요.")
        result = {"prediction_time": at.isoformat(), "selected_vehicle": None,
                  "features": None, "training_rows": None, "hold_reason": self.location_status}
        stale_position = self.location_received is not None and at - self.location_received > self.max_age
        if self.location_status == "position_conflict":
            return result
        if not self.candidates:
            result["hold_reason"] = self.location_status or (
                "stale_position" if stale_position else "no_approaching_vehicle"
            )
            return result
        if any(at - seen <= self.max_age for seen in self.missing_leaders.values()):
            result["hold_reason"] = self.location_status or "ambiguous_next_vehicle"
            return result

        # 순번이 같으면 확인된 출발 상태를 우선한다. 남은 동률은 ETA로 비교한다.
        best = max(trip.progress for trip in self.candidates.values())
        if best[0] == TARGET_SEQ:
            # 13번 교차로 통과만으로는 도착이나 통과를 확정할 수 없다.
            result["hold_reason"] = self.location_status or (
                "stale_position" if stale_position else "ambiguous_next_vehicle"
            )
            return result
        leaders = [v for v, trip in self.candidates.items() if trip.progress == best]
        etas = {v: self._eta(v, self.candidates[v], at) for v in leaders}
        if len(leaders) > 1 and all(value is not None for value in etas.values()):
            shortest = min(etas.values())
            leaders = [v for v in leaders if etas[v] == shortest]
        if len(leaders) != 1:
            result["hold_reason"] = self.location_status or (
                "stale_position" if stale_position else "ambiguous_next_vehicle"
            )
            return result
        vehicle = leaders[0]
        trip = self.candidates[vehicle]
        position = trip.position
        features, reason = self._features(trip, at)
        result["selected_vehicle"] = {
            "vehicle_id": str(vehicle),
            "trip_id": f"{ROUTE_ID}-{vehicle}-{trip.started_at.isoformat()}",
            "station_seq": position.sequence,
            "station_id": str(self.station_ids[position.sequence]),
            "state_cd": position.state,
            "remaining_seats": position.seats,
            "received_at": trip.last_seen.isoformat(),
            "eta_seconds": None if stale_position or self.location_status else etas[vehicle],
        }
        result["features"] = features
        if self.training_support is not None:
            key = (features["prediction_station_seq"], features["time_bucket"], features["weekday"])
            result["training_rows"] = self.training_support.get(key, 0)
        result["hold_reason"] = (
            self.location_status or ("stale_position" if stale_position else None) or reason
        )
        return result

    def _features(self, trip, at):
        position = trip.position
        seq = max(stop for stop in self.service_stops if stop <= position.sequence)
        stop_observation = trip.stop_seats.get(seq)
        current = None
        # 통과 응답은 새 정차 관측을 만들지 않는다. 같은 앵커의 유효 좌석과
        # 일치할 때만 기존 시각을 유지한 채 모델 특징으로 사용한다.
        if stop_observation is not None and stop_observation[1] == position.seats:
            current = stop_observation
        previous_seq = max((stop for stop in trip.stop_seats if stop < seq), default=None)
        previous = trip.stop_seats.get(previous_seq)
        latest = current or previous
        age = (at - latest[0]).total_seconds() if latest else None
        bucket = f"{at.hour:02d}:{at.minute // 30 * 30:02d}"
        features = {
            "prediction_station_seq": seq,
            "current_seats": current[1] if current else None,
            "previous_seats": previous[1] if previous else None,
            "seat_delta": current[1] - previous[1] if current and previous else None,
            "stops_left": sum(stop > seq for stop in self.service_stops),
            "time_bucket": bucket,
            "weekday": at.weekday(),
            "seat_observation_age_seconds": age,
            "feature_observed_at": current[0].isoformat() if current else None,
            "previous_station_seq": previous_seq,
            "previous_observed_at": previous[0].isoformat() if previous else None,
        }
        if trip.uncertain:
            reason = "trip_uncertain"
        elif position.seats is None:
            reason = "unknown_current_seats"
        elif current is None:
            reason = "unattributed_moving_seats"
        elif age > self.max_age.total_seconds():
            reason = "stale_seats"
        elif self.training_support is None:
            reason = "training_support_unconfigured"
        elif not self.training_support.get((seq, bucket, at.weekday())):
            reason = "outside_training_support"
        else:
            reason = None
        return features, reason


def model_input(result):
    """B의 STEP 4 pandas 예제와 같은 열 순서의 숫자 딕셔너리."""
    if result["hold_reason"] is not None:
        return None
    features = result["features"]
    hour, minute = map(int, features["time_bucket"].split(":"))
    return {
        ("time_bucket_minutes" if field == "time_bucket" else field):
        (float(hour * 60 + minute) if field == "time_bucket" else features[field])
        for field in FEATURE_FIELDS
    }


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def replay_records(paths):
    """파일명은 요청 시각을 담으므로 수신·실패 시각으로 다시 정렬한다."""
    records = [read_json(path) for path in paths]
    return sorted(records, key=lambda row: (record_time(row), row["operation"] == "arrivals"))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stations", required=True, type=Path, help="6002번 경유 정류소 JSON")
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--replay", nargs="+", type=Path, help="재생할 위치·도착정보 JSON 파일")
    inputs.add_argument("--stdin", action="store_true", help="수신 순서대로 JSON Lines 읽기")
    inputs.add_argument("--follow", nargs="+", type=Path, help="수집기가 저장한 JSON 폴더 구독")
    parser.add_argument("--training-features", type=Path)
    parser.add_argument("--training-events", type=Path)
    parser.add_argument("--condition", choices=tuple("abcd"), default="a")
    parser.add_argument("--max-age-seconds", type=float, default=DEFAULT_MAX_AGE)
    args = parser.parse_args(argv)
    if bool(args.training_features) != bool(args.training_events):
        parser.error("--training-features와 --training-events를 함께 지정하세요.")

    def emit(result):
        print(json.dumps({**result, "model_input": model_input(result)}, ensure_ascii=False), flush=True)

    try:
        support = None
        if args.training_features:
            support = load_training_support(args.training_features, args.training_events, args.condition)
        tracker = LiveBusTracker(read_json(args.stations), training_support=support,
                                 max_age_seconds=args.max_age_seconds)
        if args.follow:
            seen = set()
            last_reason = None
            first_scan = True
            for folder in args.follow:
                if not folder.is_dir():
                    raise ValueError("구독할 수집 폴더가 없습니다.")
            while True:
                paths = sorted({
                    path for folder in args.follow for pattern in ("locations_*.json", "arrivals_*.json")
                    for path in folder.glob(pattern)
                } - seen)
                for record in replay_records(paths):
                    if tracker.as_of is None or record_time(record) >= tracker.as_of:
                        tracker.update(record)
                        # 시작 전에 쌓인 파일은 차량별 이력을 복원하는 데 쓴다.
                        if not first_scan:
                            result = tracker.current(max(datetime.now(KST), tracker.as_of))
                            emit(result)
                            last_reason = result["hold_reason"]
                    else:
                        print("현재 관측보다 먼저 수신된 파일은 실시간 입력에서 제외했습니다.",
                              file=sys.stderr)
                seen.update(paths)
                now = datetime.now(KST)
                if tracker.as_of is None or now >= tracker.as_of:
                    result = tracker.current(now)
                    if first_scan or result["hold_reason"] != last_reason:
                        emit(result)
                        last_reason = result["hold_reason"]
                first_scan = False
                time.sleep(1)
        else:
            records = (json.loads(line) for line in sys.stdin if line.strip()) if args.stdin else (
                replay_records(args.replay)
            )
            for record in records:
                emit(tracker.update(record))
    except KeyboardInterrupt:
        return 0
    except (OSError, ValueError, TypeError, KeyError) as exc:
        print(f"실시간 특징 생성 실패 ({type(exc).__name__})", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
