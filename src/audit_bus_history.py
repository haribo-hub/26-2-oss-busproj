"""2026년 1~10월 6002·M4137 연구 표를 원본 ZIP에서 다시 계산한다."""

import argparse
from collections import Counter, defaultdict
import csv
from datetime import date
import io
import json
from pathlib import Path
import re
from statistics import median, quantiles
from zipfile import ZipFile

ROUTE_NAMES = {"233000136": "6002", "234001622": "m4137"}
ORIGIN_STATIONS = {"6002": 233003122, "m4137": 233001754}
TARGET_STATION_ID = 233002421
MONTH_FILES = {f"2026{month:02d}.csv" for month in range(1, 11)}
MORNING_START = 7 * 3600
MORNING_END = 9 * 3600
TAG_LINE = re.compile(rb"(?m)^(\d{8})\|(233000136|234001622)\|([^\r\n]*)")
REPORT_FILE = re.compile(r"(?:^|/)(233000136|234001622)_\d+_(2026\d{4})_STOP\.csv$")
CLOCK = re.compile(r"^([0-4]?\d):?([0-5]\d):?([0-5]\d)$")
TAG_HEADER = "운행일|노선ID|정류소ID|정류소순번|차량ID|카드태그시간|잔여 좌석 수"


def clock_seconds(value):
    match = CLOCK.fullmatch(value.strip())
    if match is None:
        return None
    hour, minute, second = map(int, match.groups())
    return 3600 * hour + 60 * minute + second


def in_morning(seconds):
    return seconds is not None and MORNING_START <= seconds < MORNING_END


def seat_band(seats):
    if seats is None:
        return "unknown"
    if seats == 0:
        return "zero"
    return "1_to_5" if seats <= 5 else "6_or_more"


def seats_outcome(seats):
    if seats is None:
        return "unlinked"
    return "zero" if seats == 0 else "positive"


def read_tags(path, route_id=None):
    tags = defaultdict(set)
    raw_zeros = defaultdict(Counter)
    line_pattern = TAG_LINE
    if route_id is not None:
        route_bytes = re.escape(route_id.encode("ascii"))
        line_pattern = re.compile(rb"(?m)^(\d{8})\|(" + route_bytes + rb")\|([^\r\n]*)")
    with ZipFile(path) as archive:
        if not MONTH_FILES <= set(archive.namelist()):
            raise ValueError("월별 ZIP에 202601.csv~202610.csv가 필요합니다.")
        for member in sorted(MONTH_FILES):
            with archive.open(member) as stream:
                if stream.readline().decode("utf-8-sig").strip() != TAG_HEADER:
                    raise ValueError(f"{member}에서 예상한 태그 열을 찾을 수 없습니다.")
                carry = b""
                # 여러 노선이 담긴 월별 파일을 통째로 메모리에 읽지 않는다.
                while True:
                    chunk = stream.read(4 * 1024 * 1024)
                    block = carry + chunk
                    boundary = block.rfind(b"\n") + 1 if chunk else len(block)
                    for day, route, fields in line_pattern.findall(block[:boundary]):
                        sid, sequence, vehicle, raw_time, raw_seats = fields.decode().strip().split("|")
                        row_route_id = route.decode()
                        timestamp = clock_seconds(raw_time)
                        if not sid or not sequence.isdecimal() or not vehicle or timestamp is None:
                            continue
                        seats = int(raw_seats) if raw_seats.isascii() and raw_seats.isdecimal() else None
                        tags[row_route_id, day.decode()].add((sid, int(sequence), vehicle, timestamp, seats))
                        if raw_seats == "0":
                            raw_zeros[row_route_id][int(sequence), sid, timestamp // 3600] += 1
                    if not chunk:
                        break
                    carry = block[boundary:]
    return tags, raw_zeros


def station_map(folder, route_name, *, actual_stops_only=False):
    files = sorted((folder / route_name).glob("stations_*.json"))
    if not files:
        raise ValueError(f"{route_name} 경유 정류장 원본 JSON이 필요합니다.")
    record = json.loads(files[0].read_text(encoding="utf-8"))
    response = record["payload"]["response"]
    raw_stops = response["msgBody"]["busRouteStationList"]
    if not isinstance(raw_stops, list) or record.get("error"):
        raise ValueError(f"{route_name} 경유 정류장 응답이 불완전합니다.")
    stops = {}
    origins = []
    targets = []
    for stop in raw_stops:
        sequence = int(stop["stationSeq"])
        station_id = int(stop["stationId"])
        name = stop["stationName"]
        if sequence in stops or not name:
            raise ValueError(f"{route_name} 경유 정류장 순번 또는 이름이 올바르지 않습니다.")
        stops[sequence] = (station_id, name)
        if sequence >= int(stop["turnSeq"]):
            continue
        if station_id == ORIGIN_STATIONS[route_name]:
            origins.append(sequence)
        if station_id == TARGET_STATION_ID:
            targets.append(sequence)
    if len(origins) != 1 or len(targets) != 1 or origins[0] >= targets[0]:
        raise ValueError(f"{route_name} 기점과 예솔초의 강남·서울역 방향을 확인할 수 없습니다.")
    target = targets[0]
    if not set(range(origins[0], target + 2)) <= stops.keys():
        raise ValueError(f"{route_name} 목표와 인접 정류장 순번이 비었습니다.")
    stations = {
        str(station_id): sequence
        for sequence, (station_id, name) in stops.items()
        if sequence <= target + 1
        and (not actual_stops_only or not any(marker in name for marker in ("(경유)", "(미정차)")))
    }
    return target, stations


class DayEvidence:
    """한 운행기록표에서 정차 시간과 차량 ID의 일치 근거를 모은다."""

    def __init__(self, tags, report, stations, target):
        self.slots = {}
        self.intervals = defaultdict(list)
        self.plates = [field.strip() for field in report[0][4:]]
        self.readings = defaultdict(set)
        self.column_support = defaultdict(lambda: defaultdict(set))
        self.timed_support = defaultdict(lambda: defaultdict(list))
        daily_support = defaultdict(set)
        last = 0
        for arrival, departure in zip(report, report[1:]):
            if len(arrival) != len(report[0]) or len(departure) != len(arrival):
                continue
            sid, event = (field.strip() for field in arrival[1:3])
            if event != "도착" or departure[1].strip() != sid or departure[2].strip() != "출발":
                continue
            starts = list(map(clock_seconds, arrival[4:]))
            ends = list(map(clock_seconds, departure[4:]))
            for column, (start, end) in enumerate(zip(starts, ends)):
                if start is not None and end is not None and start <= end:
                    self.intervals[sid].append((column, start, end))
            if sid in stations and last < target + 1:
                sequence = stations[sid]
                if sequence <= last:
                    raise ValueError("운행기록표의 강남·서울역 방향 정류장 순서가 바뀌었습니다.")
                self.slots[sequence] = (sid, starts, ends)
                last = sequence
        if not all(seq in self.slots for seq in (target - 1, target, target + 1)):
            raise ValueError("목표 또는 인접 정류장의 도착·출발 행이 없습니다.")

        for sid, sequence, vehicle, tag, seats in tags:
            columns = [col for col, start, end in self.intervals[sid] if start <= tag <= end]
            if len(columns) == 1:
                col = columns[0]
                self.column_support[col][vehicle].add(sid)
                if stations.get(sid) == sequence:
                    self.timed_support[col][vehicle].append((sequence, tag))
                if self.plates[col]:
                    daily_support[self.plates[col], vehicle].add(sid)
            if seats is not None:
                self.readings[sid, sequence, vehicle].add((tag, seats))
        self.ids_per_plate = defaultdict(set)
        self.plates_per_id = defaultdict(set)
        for (plate, vehicle), stops in daily_support.items():
            if len(stops) >= 2:
                self.ids_per_plate[plate].add(vehicle)
                self.plates_per_id[vehicle].add(plate)

    def vehicle(self, column):
        candidates = {v for v, stops in self.column_support[column].items() if len(stops) >= 2}
        plate = self.plates[column]
        day_ids = self.ids_per_plate[plate]
        if len(day_ids) == 1:
            vehicle = next(iter(day_ids))
            if self.plates_per_id[vehicle] == {plate}:
                candidates.add(vehicle)
        return next(iter(candidates)) if len(candidates) == 1 else None

    def vehicle_at(self, column, sequence, cutoff):
        """예측 시각까지 유일하게 일치한 두 정류장으로 그 회차 차량을 찾는다."""
        candidates = [
            vehicle for vehicle, matches in self.timed_support[column].items()
            if len({stop for stop, tag in matches if stop <= sequence and tag <= cutoff}) >= 2
        ]
        return candidates[0] if len(candidates) == 1 else None

    def competing_trip(self, column, other, vehicle, through, cutoff):
        plate = self.plates[column]
        if plate and self.plates[other] == plate:
            return True
        other_vehicle = self.vehicle(other) if cutoff is None else self.vehicle_at(other, through, cutoff)
        return other_vehicle == vehicle

    def seats(self, column, vehicle, *, through=None, cutoff=None):
        points = {}
        if vehicle is None:
            return points
        last_tag = -1
        for sequence, (sid, arrivals, departures) in self.slots.items():
            if through is not None and sequence > through:
                continue
            start, end = arrivals[column], departures[column]
            if start is None or end is None:
                continue
            records = sorted(
                (tag, seats) for tag, seats in self.readings[sid, sequence, vehicle]
                if start <= tag <= end and (cutoff is None or tag <= cutoff) and not any(
                    other != column and lo <= tag <= hi
                    and self.competing_trip(column, other, vehicle, through or sequence, cutoff)
                    for other, lo, hi in self.intervals[sid]
                )
            )
            if not records or len({tag for tag, _ in records}) != len(records):
                continue
            if records[0][0] < last_tag:
                return {}
            points[sequence] = records
            last_tag = records[-1][0]
        return points


def audit_day(data, day, target, tags, evidence):
    counts = data["counts"]
    counts["report_days"] += 1
    weekday = day.weekday() < 5
    counts["weekday_reports"] += weekday
    sid, arrivals, departures = evidence.slots[target]
    goal_zeros = {(v, t) for s, seq, v, t, n in tags if (s, seq, n) == (sid, target, 0)}
    counts["target_raw_zeros"] += len(goal_zeros)
    if weekday:
        counts["weekday_raw_zeros"] += len(goal_zeros)
        counts["weekday_tag_window_zeros"] += sum(in_morning(t) for _, t in goal_zeros)
    linked_zero_tags = {}
    fallback = defaultdict(set)
    _, previous_arrivals, previous_departures = evidence.slots[target - 1]
    _, next_arrivals, next_departures = evidence.slots[target + 1]
    for column, (arrival, departure) in enumerate(zip(arrivals, departures)):
        vehicle = evidence.vehicle(column)
        points = evidence.seats(column, vehicle)
        target_tags = points.get(target, [])
        for tag, seats in target_tags:
            if seats == 0:
                if (vehicle, tag) in linked_zero_tags:
                    raise ValueError("동일한 목표 0석 태그가 두 회차에 연결되었습니다.")
                linked_zero_tags[vehicle, tag] = arrival
        if not weekday:
            continue
        if arrival is None and in_morning(departure):
            counts["missing_arrival_departure_in_window"] += 1
        before = previous_departures[column]
        if before is None:
            before = previous_arrivals[column]
        after = next_arrivals[column]
        if after is None:
            after = next_departures[column]
        if arrival is None and departure is None and in_morning(before) and in_morning(after) and before <= after:
            counts["missing_both_neighbours_in_window"] += 1
        if not in_morning(arrival):
            continue
        counts["window_trips"] += 1
        counts["arrival_in_window_missing_departure"] += departure is None
        if departure is None and vehicle and next_arrivals[column] is not None:
            prior_points = sum(seq < target for seq in points)
            if prior_points >= 2:
                for tag, seats in evidence.readings[sid, target, vehicle]:
                    if seats == 0 and arrival <= tag < next_arrivals[column]:
                        fallback[vehicle, tag].add(column)

        current = target_tags[0][1] if target_tags else None
        outcome = seats_outcome(current)
        counts[outcome] += 1
        data["duration"][outcome]["trips"] += 1
        if departure is not None and departure >= arrival:
            data["duration"][outcome]["seconds"].append(departure - arrival)
        before_tags = [(t, n) for seq, values in points.items() if seq < target for t, n in values if t < arrival]
        prior_stop = [(t, n) for t, n in points.get(target - 1, []) if t < arrival]
        latest_before = max(before_tags, default=(None, None))[1]
        immediate_before = max(prior_stop, default=(None, None))[1]
        data["immediate_before"][seat_band(immediate_before)][outcome] += 1
        data["last_before"][seat_band(latest_before)][outcome] += 1
        if current is None:
            after_tags = [(t, n) for t, n in points.get(target + 1, []) if departure is not None and t >= departure]
            next_seats = min(after_tags, default=(None, None))[1]
            pair = seats_outcome(latest_before) + "/" + seats_outcome(next_seats)
            data["unlinked_brackets"][pair] += 1
        else:
            counts["first_zero"] += current == 0
            counts["last_zero"] += target_tags[-1][1] == 0
            counts["min_zero"] += min(n for _, n in target_tags) == 0
            counts["multiple_target_tags"] += len(target_tags) > 1
            if immediate_before is not None:
                data["immediate_pairs_by_month"][day.month][outcome] += 1

    if not weekday:
        return
    for tag in goal_zeros:
        if tag in linked_zero_tags:
            counts["linked_weekday_zeros"] += 1
            arrival = linked_zero_tags[tag]
            counts["linked_arrival_window_zeros"] += in_morning(arrival)
            counts["tag_inside_arrival_outside"] += in_morning(tag[1]) and not in_morning(arrival)
            counts["arrival_inside_tag_outside"] += in_morning(arrival) and not in_morning(tag[1])
        else:
            counts["unlinked_weekday_zeros"] += 1
            counts["unlinked_tag_window_zeros"] += in_morning(tag[1])
            counts["fallback_zero_candidates"] += len(fallback[tag]) == 1


def duration_stats(data, keys):
    trips = sum(data[key]["trips"] for key in keys)
    seconds = [s for key in keys for s in data[key]["seconds"]]
    return {
        "trips": trips,
        "valid": len(seconds),
        "median": median(seconds) if seconds else None,
        "middle_half": quantiles(seconds, n=4, method="inclusive")[::2] if len(seconds) > 1 else None,
        "at_most_15_seconds": sum(s <= 15 for s in seconds),
    }


def analyze(archives, stations_day):
    tags, raw_zeros = read_tags(archives / "노선별 자료_2026.zip")
    station_maps = {rid: station_map(stations_day, name) for rid, name in ROUTE_NAMES.items()}
    reports = {}
    for name in ROUTE_NAMES.values():
        reports[name] = {
            "counts": Counter(),
            "duration": defaultdict(lambda: {"trips": 0, "seconds": []}),
            "immediate_before": defaultdict(Counter),
            "last_before": defaultdict(Counter),
            "unlinked_brackets": Counter(),
            "immediate_pairs_by_month": defaultdict(Counter),
        }
    with ZipFile(archives / "운행기록표_2026.zip") as archive:
        for member in sorted(archive.namelist()):
            match = REPORT_FILE.search(member)
            if match is None:
                continue
            route, day = match.groups()
            parsed_day = date.fromisoformat(f"{day[:4]}-{day[4:6]}-{day[6:]}")
            if parsed_day.month > 10:
                continue
            report = list(csv.reader(io.StringIO(archive.read(member).decode("cp949"))))
            target, stations = station_maps[route]
            daily_tags = tags[route, day]
            audit_day(reports[ROUTE_NAMES[route]], parsed_day, target, daily_tags,
                      DayEvidence(daily_tags, report, stations, target))
    for route, name in ROUTE_NAMES.items():
        result = reports[name]
        result["raw_zero_rows"] = sum(raw_zeros[route].values())
        result["raw_zeros_by_station_hour"] = [
            {"sequence": seq, "station_id": sid, "tag_hour": hour, "zero_rows": total}
            for (seq, sid, hour), total in sorted(raw_zeros[route].items())
        ]
        duration = result["duration"]
        result["duration"] = {
            "unlinked": duration_stats(duration, ["unlinked"]),
            "linked": duration_stats(duration, ["zero", "positive"]),
            "zero": duration_stats(duration, ["zero"]),
        }
        by_month = result["immediate_pairs_by_month"]
        result["immediate_pairs_by_split"] = {
            label: dict(sum((by_month[m] for m in months), Counter()))
            for label, months in (("train", range(1, 7)), ("validation", (7, 8)), ("test", (9, 10)))
        }
    return reports


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archives", type=Path, default=Path.home() / "Downloads")
    parser.add_argument("--stations-day", type=Path, default=Path("data/2026-12-03"))
    args = parser.parse_args()
    print(json.dumps(analyze(args.archives, args.stations_day), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
