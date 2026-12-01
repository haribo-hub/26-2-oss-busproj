"""6002번 강남행 직전 정류장의 잔여 좌석으로 목표 정류장 만석을 예측한다."""
import argparse
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path


ROUTE_ID = "233000136"
TARGET_STATION_ID = "233002421"
# 노선 전체 순번 12→13은 회차점(39번) 이전의 강남행 구간이다.
TARGET_SEQUENCE = 13
TURNAROUND_SEQUENCE = 39
KOREA_TIME = timezone(timedelta(hours=9))


def valid_seat_count(seats):
    return type(seats) is int and seats >= 0


def predict_full(current_seats):
    """현재 좌석이 0이면 만석, 양수이면 비만석, 알 수 없으면 보류한다."""
    if not valid_seat_count(current_seats):
        return None
    return current_seats == 0


def observation_time(observation):
    value = observation.get("observed_at")
    if not isinstance(value, str):
        return None
    # Python 3.9에서도 UTC의 Z 표기를 읽을 수 있게 한다.
    if value.endswith("Z"):
        value = value[:-1] + "+00:00"
    try:
        timestamp = datetime.fromisoformat(value)
        if timestamp.tzinfo is None:
            return None
        return timestamp.astimezone(KOREA_TIME)
    except (ValueError, OverflowError):
        return None


def outbound_trip(observation):
    """운행을 식별할 수 있는 강남행 관측인지 확인한다."""
    for field in ("trip_id", "vehicle_id"):
        value = observation.get(field)
        if not isinstance(value, str) or not value.strip():
            return None
    sequence = observation.get("station_sequence")
    received_at = observation_time(observation)
    if (observation.get("route_id") != ROUTE_ID or received_at is None
            or type(sequence) is not int or not 1 <= sequence < TURNAROUND_SEQUENCE):
        return None
    return observation["trip_id"], observation["vehicle_id"], received_at.date()


def first_departure(event):
    """식별한 운행 ID와 첫 12번 출발 관측을 돌려준다. 좌석 누락도 첫 수신으로 친다."""
    observations = event.get("before")
    if isinstance(observations, dict):
        observations = [observations]
    if observations is None or observations == []:
        arrival = event.get("arrival")
        if not isinstance(arrival, dict):
            raise ValueError("출발 미관측 운행을 식별할 관측 자료가 필요합니다.")
        trip = outbound_trip(arrival)
        return (trip[0] if trip else None), None
    if not isinstance(observations, list) or not all(isinstance(item, dict) for item in observations):
        raise ValueError("before에는 관측 객체 또는 같은 운행의 관측 배열이 필요합니다.")

    trips = {outbound_trip(observation) for observation in observations}
    if len(trips) != 1:
        raise ValueError("before에 같은 운행·차량·운행일의 강남행 관측만 넣어 주세요.")
    trip = trips.pop()
    if trip is None:
        return None, None
    departures = [
        observation for observation in observations
        if observation["station_sequence"] == TARGET_SEQUENCE - 1
        and str(observation.get("stateCd")) == "2"
    ]
    if not departures:
        return trip[0], None
    first = min(departures, key=observation_time)
    first_at = observation_time(first)
    seats_at_first = {
        json.dumps(observation.get("remaining_seats")) for observation in departures
        if observation_time(observation) == first_at
    }
    if len(seats_at_first) > 1:
        raise ValueError("첫 12번 출발 수신 시각의 좌석 값이 불일치합니다.")
    return trip[0], first


def verified_arrival_seats(event, before):
    """A/B가 확인한 같은 운행의 13번 도착 좌석 또는 제외 사유를 돌려준다."""
    arrival = event.get("arrival")
    if arrival is None:
        return None, "arrival_not_observed"
    if not isinstance(arrival, dict):
        raise ValueError("arrival에는 관측 객체 또는 null이 필요합니다.")
    if event.get("arrival_verified") is not True:
        return None, "arrival_not_verified"
    if any(arrival.get(field) != before[field] for field in ("trip_id", "vehicle_id", "route_id")):
        return None, "different_trip"
    sequence = arrival.get("station_sequence")
    if (arrival.get("station_id") != TARGET_STATION_ID
            or type(sequence) is not int or sequence != TARGET_SEQUENCE):
        return None, "wrong_target"
    if str(arrival.get("stateCd")) != "1":
        return None, "wrong_arrival_state"
    before_at = observation_time(before)
    arrived_at = observation_time(arrival)
    if before_at is None or arrived_at is None or arrived_at <= before_at:
        return None, "invalid_arrival_time"
    if arrived_at.date() != before_at.date():
        return None, "different_service_date"
    seats = arrival.get("remaining_seats")
    if not valid_seat_count(seats):
        return None, "unknown_arrival_seats"
    return seats, None


def evaluate(events):
    """운행별 첫 12번 출발 때 예측하고, 같은 운행의 13번 도착 좌석으로 평가한다."""
    if not isinstance(events, list):
        raise ValueError("검토 자료는 운행별 행을 담은 JSON 배열이어야 합니다.")
    seen = {}
    reasons = {}
    excluded = 0
    duplicates = 0
    missing_departures = 0
    guided = 0
    labels = 0
    scored = 0
    misses = 0
    false_alarms = 0
    full_abstentions = 0
    seat_matches = 0
    for row_number, event in enumerate(events, 1):
        if not isinstance(event, dict):
            raise ValueError(f"{row_number}행에 운행 객체가 필요합니다.")
        trip_id, before = first_departure(event)
        if trip_id is None:
            excluded += 1
            continue

        # JSON으로 비교해야 false와 0, true와 1이 같은 자료로 취급되지 않는다.
        signature = json.dumps(event, sort_keys=True, ensure_ascii=False)
        if trip_id in seen:
            if seen[trip_id] != signature:
                raise ValueError(f"{row_number}행의 운행 기록이 중복·불일치합니다. "
                                 "해당 운행의 첫 12번 출발 관측과 도착 근거를 대조하세요.")
            duplicates += 1
            continue
        seen[trip_id] = signature
        if before is None:
            excluded += 1
            missing_departures += 1
            continue

        current_seats = before.get("remaining_seats")
        prediction = predict_full(current_seats)
        if prediction is not None:
            guided += 1
        arrival_seats, reason = verified_arrival_seats(event, before)
        if reason:
            reasons[reason] = reasons.get(reason, 0) + 1
            continue
        labels += 1
        actual_full = arrival_seats == 0
        if prediction is None:
            if actual_full:
                full_abstentions += 1
            continue
        scored += 1
        if current_seats == arrival_seats:
            seat_matches += 1
        if actual_full and not prediction:
            misses += 1
        if prediction and not actual_full:
            false_alarms += 1

    eligible = len(seen) - missing_departures
    return {
        "input_rows": len(events),
        "excluded_before_rows": excluded,
        "duplicate_rows": duplicates,
        "missing_departure_runs": missing_departures,
        "eligible_runs": eligible,
        "guided_runs": guided,
        "abstained_runs": eligible - guided,
        "guidance_coverage": guided / eligible if eligible else None,
        "abstention_rate": (eligible - guided) / eligible if eligible else None,
        "verified_labels": labels,
        "unlabeled_reasons": reasons,
        "scored_runs": scored,
        "full_misses": misses,
        "full_abstentions": full_abstentions,
        "false_alarms": false_alarms,
        "seat_matches": seat_matches,
        "seat_mismatches": scored - seat_matches,
        "accuracy": (scored - misses - false_alarms) / scored if scored else None,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("events", type=Path, help="B 내부 검토용 JSON 배열")
    args = parser.parse_args()
    try:
        events = json.loads(args.events.read_text(encoding="utf-8"))
        report = evaluate(events)
    except (OSError, ValueError) as error:
        parser.exit(1, f"평가 자료 확인 실패: {error}\n")
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
