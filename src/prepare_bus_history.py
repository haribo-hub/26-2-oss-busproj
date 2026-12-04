"""6002번 과거 카드 태그를 B의 학습·검토용 표로 가공한다."""

import argparse
import csv
from datetime import date, datetime, time, timedelta, timezone
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import pandas as pd

from .audit_bus_history import DayEvidence, REPORT_FILE, in_morning, read_tags, station_map
from .history_seat_trends import (
    add_trend_labels, index_raw_tags, inspect_approach, masked_checks, station_drop_profile,
)


ROUTE_ID = "233000136"
TARGET_STATION_ID = "233002421"
TARGET_SEQUENCE = 13
KST = timezone(timedelta(hours=9))
DEFAULT_OUTPUT = Path("data/processed/6002/step4_trends_2026_local")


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


def snapshot_records(day, event, evidence, column, sequence, distances):
    slot = evidence.slots.get(sequence)
    cutoff = slot[2][column] if slot is not None else None
    _, arrivals, _ = evidence.slots[TARGET_SEQUENCE]
    arrival = arrivals[column]
    if cutoff is not None and arrival is not None and cutoff >= arrival:
        cutoff = None
    vehicle = evidence.vehicle_at(column, sequence, cutoff) if cutoff is not None else None
    points = evidence.seats(column, vehicle, through=sequence, cutoff=cutoff)
    keys = {"event_id": event["event_id"], "prediction_station_seq": sequence}
    row = {
        **keys,
        "prediction_time": at_kst(day, cutoff),
        "snapshot_kind": "last_tag_by_recorded_departure",
        "stops_left": distances[sequence],
        "split": event["split"],
        "input_missing_reason": (
            "departure_time_unavailable" if cutoff is None else
            "trip_unlinked_at_prediction" if vehicle is None else
            "current_tag_unlinked" if not points.get(sequence) else None
        ),
    }
    observations = [
        {**keys, "station_seq": stop, "tag_at": at_kst(day, tag), "seats": seats}
        for stop, records in points.items() if stop in distances
        for tag, seats in records
    ]
    return row, observations


def build_features(snapshot_rows, tag_rows):
    """현재 지점과 더 앞 정류장의 마지막 관측을 각각 시점 기준으로 연결한다."""
    snapshots = pd.DataFrame(snapshot_rows)
    keys = ["event_id", "prediction_station_seq"]
    snapshots["prediction_time"] = pd.to_datetime(snapshots["prediction_time"], utc=True).dt.tz_convert(KST)
    anchors = snapshots.dropna(subset=["prediction_time"])[keys + ["prediction_time"]]
    anchors = anchors.sort_values("prediction_time", kind="stable")
    observations = pd.DataFrame(tag_rows, columns=keys + ["station_seq", "tag_at", "seats"])
    observations["prediction_station_seq"] = observations["prediction_station_seq"].astype(int)
    observations["tag_at"] = pd.to_datetime(observations["tag_at"], utc=True).dt.tz_convert(KST)
    observations = observations.sort_values(["tag_at", "station_seq"])
    is_current = observations["station_seq"].eq(observations["prediction_station_seq"])
    is_previous = observations["station_seq"].lt(observations["prediction_station_seq"])
    current = observations.loc[is_current, keys + ["tag_at", "seats"]]
    current = current.rename(columns={"tag_at": "feature_observed_at", "seats": "current_seats"})
    previous = observations.loc[is_previous, keys + ["station_seq", "tag_at", "seats"]]
    previous = previous.rename(columns={
        "station_seq": "previous_station_seq",
        "tag_at": "previous_observed_at",
        "seats": "previous_seats",
    })
    matched = pd.merge_asof(
        anchors, current, by=keys, left_on="prediction_time", right_on="feature_observed_at",
    )
    matched = pd.merge_asof(
        matched, previous, by=keys, left_on="prediction_time", right_on="previous_observed_at",
    )
    matched = matched.astype({"current_seats": "Int64", "previous_seats": "Int64"})
    matched["seat_delta"] = matched["current_seats"] - matched["previous_seats"]
    features = snapshots.merge(
        matched.drop(columns="prediction_time"), on=keys, how="left", validate="one_to_one",
    )
    prediction_time = features["prediction_time"]
    features["time_bucket"] = prediction_time.dt.floor("30min").dt.strftime("%H:%M")
    features["weekday"] = prediction_time.dt.dayofweek.astype("Int64")
    features["previous_station_seq"] = features["previous_station_seq"].astype("Int64")
    last_observed_at = features["feature_observed_at"].fillna(features["previous_observed_at"])
    features["seat_observation_age_seconds"] = (
        (prediction_time - last_observed_at).dt.total_seconds().astype("Int64")
    )
    return features


def build_tables(archives, stations_day):
    target, stations = station_map(stations_day, "6002")
    _, actual_stations = station_map(stations_day, "6002", actual_stops_only=True)
    if target != TARGET_SEQUENCE or stations.get(TARGET_STATION_ID) != TARGET_SEQUENCE:
        raise ValueError("6002번 예솔초의 정류장 ID와 순번이 일치하지 않습니다.")
    actual_sequences = set(actual_stations.values())
    distances = {
        seq: sum(seq < other <= target for other in actual_sequences)
        for seq in sorted(actual_sequences) if seq < target
    }
    stops = (*distances, target)
    tags, _ = read_tags(archives / "노선별 자료_2026.zip", route_id=ROUTE_ID)
    event_rows, snapshot_rows, tag_rows = [], [], []
    traces = {}
    with ZipFile(archives / "운행기록표_2026.zip") as archive:
        for member in sorted(archive.namelist()):
            match = REPORT_FILE.search(member)
            if match is None or match[1] != ROUTE_ID:
                continue
            day_key = match[2]
            day = date.fromisoformat(f"{day_key[:4]}-{day_key[4:6]}-{day_key[6:]}")
            if day.month > 10 or day.weekday() >= 5:
                continue
            report = list(csv.reader(io.StringIO(archive.read(member).decode("cp949"))))
            daily_tags = tags[ROUTE_ID, day_key]
            evidence = DayEvidence(daily_tags, report, stations, target)
            raw_tags = index_raw_tags(daily_tags)
            _, arrivals, _ = evidence.slots[target]
            vehicles = [evidence.vehicle(col) for col in range(len(arrivals))]
            recovered = recover_target_tags(evidence, vehicles)
            for column, arrival in enumerate(arrivals):
                core = in_morning(arrival)
                if not core:
                    lo, hi = target_bounds(evidence, column)
                    if arrival is not None or column not in recovered or not (in_morning(lo) and in_morning(hi)):
                        continue
                event = build_event(day, member, evidence, column, distances, recovered.get(column))
                event_rows.append(event)
                if core:
                    vehicle = vehicles[column]
                    points = evidence.seats(column, vehicle, through=target)
                    before = pre_target_records(points, arrival, distances)
                    traces[event["event_id"]] = inspect_approach(
                        evidence, column, vehicle, stops, target, before, event,
                        target_bounds(evidence, column), raw_tags,
                    )
                    for sequence in distances:
                        row, records = snapshot_records(day, event, evidence, column, sequence, distances)
                        snapshot_rows.append(row)
                        tag_rows.extend(records)

    if not snapshot_rows:
        raise ValueError("가공 범위에 해당하는 6002번 운행이 없습니다.")
    events = pd.DataFrame(event_rows)
    events = events.astype(dict.fromkeys((
        "target_dwell_seconds", "tag_seats", "tag_full_label", "inferred_full", "last_zero_station_seq",
        "last_zero_stops_before", "last_zero_elapsed_seconds", "last_pre_target_station_seq",
        "last_pre_target_seats", "reversal_zero_station_seq", "reversal_positive_station_seq",
        "reversal_positive_seats", "same_trip_stop_14_seats",
    ), "Int64"))
    if not events["event_id"].is_unique:
        raise ValueError("운행기록표에 중복된 회차가 있습니다.")
    profile = station_drop_profile(events, traces, stops)
    events = add_trend_labels(events, traces, stops, profile)
    validation = {
        "station_drop_profile": profile.reset_index().to_dict("records"),
        "masked_checks": masked_checks(events, traces, stops, profile),
    }
    return events, build_features(snapshot_rows, tag_rows), audit_unobserved_stops(events, traces), validation


def audit_unobserved_stops(events, traces):
    """미관측 목표 운행의 중간 관측과 태그 부재 근거를 별도 표에 저장한다."""
    rows = []
    unobserved = events.loc[events["core_arrival_window"] & events["tag_full_label"].isna()]
    for event in unobserved.itertuples():
        previous = None
        for sequence, item in traces[event.event_id].items():
            delta = item.seats - previous if item.seats is not None and previous is not None else None
            rows.append({
                "event_id": event.event_id, "station_seq": sequence, "tag_status": item.status,
                "observed_seats": item.seats, "change_from_previous_observation": delta,
                "tag_at": at_kst(event.service_date, item.tag_second), "dwell_seconds": item.dwell_seconds,
            })
            if item.seats is not None:
                previous = item.seats
    columns = ["event_id", "station_seq", "tag_status", "observed_seats",
               "change_from_previous_observation", "tag_at", "dwell_seconds"]
    return pd.DataFrame(rows, columns=columns).astype(dict.fromkeys(
        ("observed_seats", "change_from_previous_observation", "dwell_seconds"), "Int64",
    ))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archives", type=Path, required=True)
    parser.add_argument("--stations-day", type=Path, default=Path("data/2026-12-03"))
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("--output은 새 디렉터리여야 합니다.")
    events, features, audit, validation = build_tables(args.archives, args.stations_day)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=args.output.parent) as temp_dir:
        staging = Path(temp_dir) / "output"
        staging.mkdir()
        events.to_csv(staging / "arrival_events.csv", index=False)
        features.to_csv(staging / "prediction_features.csv", index=False)
        audit.to_csv(staging / "unobserved_stop_audit.csv", index=False)
        (staging / "trend_validation.json").write_text(json.dumps(validation, ensure_ascii=False, indent=2) + "\n")
        staging.rename(args.output)
    core = events[events["core_arrival_window"]]
    print(core.groupby(["split", "label_source"]).size().to_string())
    print(f"기본 운행 {len(core)}회, 추가 검토 운행 {len(events) - len(core)}회, 입력 {len(features)}행")
    print(f"보조 연결 {events['tag_match_method'].eq('bounded_window').sum()}회")
    print(f"추정 후보 B/C/D: {core[['candidate_b', 'candidate_c', 'candidate_d']].sum().tolist()}")
    print(f"E 전체 추정 {core['candidate_e'].sum()}회, 추세로 추가 {core['candidate_e_trend'].sum()}회")
    print(f"저장 위치 {args.output}")


if __name__ == "__main__":
    main()
