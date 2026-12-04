"""6002번 과거 카드 태그를 B의 학습·검토용 표로 가공한다."""

from datetime import datetime, time, timedelta, timezone
from pathlib import Path

from .audit_bus_history import in_morning


ROUTE_ID = "233000136"
TARGET_STATION_ID = "233002421"
TARGET_SEQUENCE = 13
KST = timezone(timedelta(hours=9))


def at_kst(day, seconds):
    if seconds is None:
        return None
    return datetime.combine(day, time(), tzinfo=KST) + timedelta(seconds=seconds)


def split_for_day(day):
    if day.month <= 6:
        return "train"
    if day.month <= 8:
        return "validation"
    return "test"


def target_bounds(evidence, column):
    """알려진 도착·출발은 포함하고, 이웃 정류장 경계는 제외한다."""
    _, arrivals, departures = evidence.slots[TARGET_SEQUENCE]
    start, end = arrivals[column], departures[column]
    if start is None:
        prior_departure = evidence.slots[TARGET_SEQUENCE - 1][2][column]
        start = prior_departure + 1 if prior_departure is not None else None
    if end is None:
        next_arrival = evidence.slots[TARGET_SEQUENCE + 1][1][column]
        end = next_arrival - 1 if next_arrival is not None else None
    return start, end


def recover_target_tags(evidence, vehicles):
    """목표 시각이 비었을 때 근거가 충분한 원본 태그만 되찾는다."""
    station_id, arrivals, departures = evidence.slots[TARGET_SEQUENCE]
    bounds = [target_bounds(evidence, col) for col in range(len(vehicles))]
    recovered = {}
    for column, vehicle in enumerate(vehicles):
        lo, hi = bounds[column]
        if (vehicle is None or lo is None or hi is None or lo > hi
                or (arrivals[column] is not None and departures[column] is not None)):
            continue
        candidates = []
        for timestamp, seats in evidence.readings[station_id, TARGET_SEQUENCE, vehicle]:
            if not lo <= timestamp <= hi:
                continue
            if evidence.vehicle_at(column, TARGET_SEQUENCE - 1, timestamp - 1) != vehicle:
                continue
            # 같은 차량 또는 차량번호의 다른 회차가 이 태그를 쓸 수 있으면 보류한다.
            possible_elsewhere = any(
                other != column
                and (vehicles[other] == vehicle
                     or (evidence.plates[column] and evidence.plates[other] == evidence.plates[column]))
                and (other_lo is None or other_lo <= timestamp)
                and (other_hi is None or timestamp <= other_hi)
                for other, (other_lo, other_hi) in enumerate(bounds)
            )
            if not possible_elsewhere:
                candidates.append((timestamp, seats))
        if candidates and len(candidates) == len({timestamp for timestamp, _ in candidates}):
            recovered[column] = min(candidates)
    return recovered


def pre_target_records(points, boundary, distances):
    if boundary is None:
        return []
    return sorted(
        (timestamp, sequence, seats)
        for sequence, records in points.items() if sequence in distances
        for timestamp, seats in records if timestamp < boundary
    )


def preceding_zero_evidence(records):
    """양수로 끊기는 0석 연속 관측과 실제 반례를 찾는다."""
    trailing_zeros = []
    latest_zero = None
    reversal = None
    for timestamp, sequence, seats in records:
        if seats == 0:
            latest_zero = (timestamp, sequence)
            trailing_zeros.append(latest_zero)
        else:
            if trailing_zeros and reversal is None:
                reversal = (trailing_zeros[-1][0], trailing_zeros[-1][1], timestamp, sequence, seats)
            trailing_zeros.clear()
    return latest_zero, trailing_zeros, reversal


def has_seat_conflict(evidence, column, vehicle, sequences, since):
    for sequence in sequences:
        if sequence not in evidence.slots:
            continue
        station_id, arrivals, departures = evidence.slots[sequence]
        start, end = arrivals[column], departures[column]
        if start is None or end is None:
            continue
        times = [
            timestamp for timestamp, _ in evidence.readings[station_id, sequence, vehicle]
            if start <= timestamp <= end and (since is None or timestamp >= since)
        ]
        if len(times) != len(set(times)):
            return True
    return False


def distance_band(distance):
    if distance is None:
        return None
    if distance == 1:
        return "previous_stop"
    if distance <= 4:
        return "2_to_4_stops"
    return "5_or_more_stops"


def build_event(day, member, evidence, column, distances, recovered_tag=None):
    _, arrivals, departures = evidence.slots[TARGET_SEQUENCE]
    arrival, departure = arrivals[column], departures[column]
    vehicle = evidence.vehicle(column)
    points = evidence.seats(column, vehicle, through=TARGET_SEQUENCE)
    lo, hi = target_bounds(evidence, column)
    prior_boundary = arrival if arrival is not None else lo
    before = pre_target_records(points, prior_boundary, distances)
    last_time, last_sequence, last_seats = before[-1] if before else (None, None, None)
    last_zero, zero_run, reversal = preceding_zero_evidence(before)
    zero_time, zero_seq = last_zero if last_zero is not None else (None, None)
    zero_distance = distances.get(zero_seq)
    zero_elapsed = arrival - zero_time if arrival is not None and zero_time is not None else None
    between = {seq for seq in distances if zero_seq is not None and seq > zero_seq}
    observed_between = {seq for _, seq, _ in before} & between
    tag = next(iter(points.get(TARGET_SEQUENCE, ())), None)
    match_method = "exact_window" if tag is not None else None
    if tag is None and recovered_tag is not None:
        tag = recovered_tag
        match_method = "bounded_window"
    tag_time, tag_seats = tag if tag is not None else (None, None)
    next_boundary = departure if departure is not None else arrival
    next_points = evidence.seats(column, vehicle).get(TARGET_SEQUENCE + 1, ())
    next_time, next_seats = next(
        ((timestamp, seats) for timestamp, seats in next_points
         if next_boundary is not None and timestamp >= next_boundary),
        (None, None),
    )
    core = in_morning(arrival)
    split = split_for_day(day)
    reason = None
    if tag_seats is None:
        if vehicle is None:
            reason = "trip_unlinked"
        elif has_seat_conflict(evidence, column, vehicle, (*distances, TARGET_SEQUENCE), zero_time):
            reason = "conflicting_seats"
        else:
            reason = "target_tag_unlinked"
    candidate_d = core and reason == "target_tag_unlinked" and last_seats == 0
    candidate_c = candidate_d and last_sequence == TARGET_SEQUENCE - 1
    candidate_b = candidate_c and next_seats == 0
    source = "observed_tag" if tag is not None else ("inferred" if candidate_d else "unknown")
    train_observed = core and split == "train" and tag is not None
    train_inferred = split == "train"
    raw_column = column + 5
    event_id = f"{Path(member).stem}:{raw_column}"
    reversal_start_at, reversal_start_seq, reversal_end_at, reversal_end_seq, reversal_seats = (
        reversal if reversal is not None else (None,) * 5
    )
    event = {
        "event_id": event_id,
        "trip_id": event_id,
        "service_date": day,
        "split": split,
        "route_id": ROUTE_ID,
        "direction": "gangnam",
        "target_station_id": TARGET_STATION_ID,
        "target_station_seq": TARGET_SEQUENCE,
        "core_arrival_window": core,
        "target_arrival_at": at_kst(day, arrival),
        "target_departure_at": at_kst(day, departure),
        "target_window_start_at": at_kst(day, lo),
        "target_window_end_at": at_kst(day, hi),
        "target_dwell_seconds": (
            departure - arrival if arrival is not None and departure is not None and departure >= arrival else None
        ),
        "label_source": source,
        "target_tag_at": at_kst(day, tag_time),
        "tag_match_method": match_method,
        "tag_seats": tag_seats,
        "tag_full_label": int(tag_seats == 0) if tag_seats is not None else None,
        "inferred_full": 1 if candidate_d else None,
        "candidate_b": candidate_b,
        "candidate_c": candidate_c,
        "candidate_d": candidate_d,
        "train_a": train_observed,
        "train_b": train_observed or (train_inferred and candidate_b),
        "train_c": train_observed or (train_inferred and candidate_c),
        "train_d": train_observed or (train_inferred and candidate_d),
        "eval_observed": core and split != "train" and tag_seats is not None,
        "last_zero_station_seq": zero_seq,
        "last_zero_tag_at": at_kst(day, zero_time),
        "last_zero_stops_before": zero_distance,
        "last_zero_distance_band": distance_band(zero_distance),
        "last_zero_elapsed_seconds": zero_elapsed,
        "consecutive_zero_tag_count": len(zero_run),
        "consecutive_zero_stop_count": len({seq for _, seq in zero_run}),
        "intermediate_stop_count": len(between),
        "intermediate_observed_stop_count": len(observed_between),
        "intermediate_observed_station_seqs": "|".join(map(str, sorted(observed_between))),
        "last_pre_target_station_seq": last_sequence,
        "last_pre_target_tag_at": at_kst(day, last_time),
        "last_pre_target_seats": last_seats,
        "zero_to_positive_before_target": reversal is not None,
        "reversal_zero_at": at_kst(day, reversal_start_at),
        "reversal_zero_station_seq": reversal_start_seq,
        "reversal_positive_at": at_kst(day, reversal_end_at),
        "reversal_positive_station_seq": reversal_end_seq,
        "reversal_positive_seats": reversal_seats,
        "same_trip_stop_14_tag_at": at_kst(day, next_time),
        "same_trip_stop_14_seats": next_seats,
        "missing_reason": reason,
        "raw_ref": f"{member}:column={raw_column}",
    }
    return event
