"""Create the versioned A12 follow-up without modifying the original A12 outputs."""

import argparse
from collections import Counter, defaultdict
import csv
from datetime import datetime
from functools import lru_cache
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import pandas as pd

from .audit_bus_history import DayEvidence, REPORT_FILE, clock_seconds, read_tags, station_map
from .history_recovery import (
    ApproachEvidence, KEY, OPEN_SECONDS, STUDY_END, TRAVEL_SECONDS_PER_STOP, report_stops, visible,
)
from .history_recovery_seat_checks import apply_seat_loss, audit_movement, validate_stop_seats
from .prepare_bus_history import KST, ROUTE_ID, TARGET_SEQUENCE, TARGET_STATION_ID, at_kst, split_for_day

BASE = Path("data/processed/6002")
ORIGINAL = BASE / "history_recovery_2026_local"
OUTPUT = BASE / "history_recovery_v2_2026_local"
WINDOW_CHOICES = (0, 5, 10, 20, 30)
# Run before and after both busy periods. Select days by calendar only.
CUTOFFS = (7 * 3600 + 600, 7 * 3600 + 2400, 8 * 3600 + 900, 8 * 3600 + 3000)


class ClosedTagRecovery:
    """Use a recorded departure and unique known-at-cutoff ownership."""

    def __init__(self, approach):
        self.approach = approach
        self.matches = lru_cache(maxsize=384)(self.matches)
        self.candidates = lru_cache(maxsize=4096)(self.candidates)
        self.possible_owners = lru_cache(maxsize=4096)(self.possible_owners)

    def possible_owners(self, second, seq, tol):
        """Static superset; near upstream positions also allow unobserved competitors."""
        candidates = []
        for col in range(len(self.approach.stops)):
            if not self.approach.position_consistent(col, seq, second, second):
                continue
            arrival, departure = self.approach.clocks(col, seq)
            previous = max(((s, t) for s, times in self.approach.stops[col].items()
                            if s < seq and s in self.approach.distances
                            for t in times if t is not None and t <= second), default=None)
            near = False
            if previous is not None:
                stop, timestamp = previous
                distance = self.approach.distances[stop] - self.approach.distances[seq]
                near = second - timestamp <= distance * TRAVEL_SECONDS_PER_STOP
            local = (
                (arrival is not None and arrival - tol <= second
                 and (departure is None or second <= departure + tol))
                or (departure is not None and 0 <= departure - second <= tol)
            )
            if local or near:
                candidates.append((col, arrival, departure, near))
        return candidates

    def candidates(self, second, seq, cutoff, tol):
        candidates = []
        for col, arrival, departure, near in self.possible_owners(second, seq, tol):
            a, d = visible(arrival, cutoff), visible(departure, cutoff)
            if a is not None and d is not None:
                if a > d or not a - tol <= second <= d + tol:
                    continue
                kind = "closed_exact" if a <= second <= d else "closed_clock_offset"
            elif d is not None:
                if not 0 <= d - second <= tol:
                    continue
                kind = "departure_only"
            elif (a is not None and a - tol <= second <= a + OPEN_SECONDS) or (a is None and near):
                kind = "incomplete_competitor"
            else:
                continue
            if self.approach.position_consistent(col, seq, second, cutoff):
                candidates.append((col, kind))
        return candidates

    def matches(self, cutoff, through, tol):
        """Return only uniquely owned observations and exclude uncertain same-second values."""
        # Exact v1 witnesses independently identify a competing column and may
        # rule it out. A column with no known vehicle remains a competitor.
        exact = self.approach._exact_links(cutoff, through)
        rows = defaultdict(list)
        for t, seq, vehicle, seats in self.approach.tags:
            if t > cutoff:
                break
            if seq > through:
                continue
            options = self.candidates(t, seq, cutoff, tol)
            if not options:
                continue
            viable = []
            for col, kind in options:
                witnesses = {v for ts, stop, v, _ in exact.get(col, ()) if ts < t and stop < seq}
                if witnesses and witnesses != {vehicle}:
                    continue
                viable.append((col, kind))
            if len(viable) == 1 and viable[0][1] != "incomplete_competitor":
                col, kind = viable[0]
                rows[col].append((t, seq, vehicle, seats, kind))
        return rows

    def seat_at(self, col, seq, cutoff, tol, known_vehicle=None):
        matched = self.matches(cutoff, seq, tol).get(col, ())
        witnessed = {vehicle for _, _, vehicle, _, _ in matched}
        if not witnessed or len(witnessed) > 1 or (known_vehicle is not None and witnessed != {known_vehicle}):
            return None
        ordered = sorted(matched, key=lambda item: (item[1], item[0]))
        times = [time for time, _, _, _, _ in ordered]
        if times != sorted(times):
            return None
        # Two different numeric values at the same second are an unresolved sensor conflict.
        readings = defaultdict(set)
        for time, stop, _, seats, _ in ordered:
            if seats is not None:
                readings[stop, time].add(seats)
        usable = [(t, s, v, seats, kind) for t, s, v, seats, kind in ordered
                  if seats is not None and len(readings[s, t]) == 1]
        if not usable:
            return None
        return usable[-1]


def read_inputs(path):
    fixed = pd.read_csv(path / "fixed_inputs.csv", low_memory=False)
    fixed = fixed.astype({"event_id": "string", "prediction_station_seq": "int64"})
    events = pd.read_csv(path / "event_labels.csv", low_memory=False)
    causal = pd.read_csv(path / "causal_snapshots.csv", low_memory=False)
    audit = pd.read_csv(path / "restoration_audit.csv", low_memory=False)
    episodes = pd.read_csv(path / "masked_seats.csv", low_memory=False)
    if not fixed[KEY].equals(audit[KEY].astype(fixed[KEY].dtypes)):
        # The two files have different original orders in some archives.
        audit = fixed[KEY].merge(audit, on=KEY, validate="one_to_one")
    return fixed, events, causal, audit, episodes


def raw_days(archives, stations_day):
    target, stations = station_map(stations_day, "6002")
    _, actual = station_map(stations_day, "6002", actual_stops_only=True)
    if target != TARGET_SEQUENCE or stations.get(TARGET_STATION_ID) != target:
        raise ValueError("6002번 강남행 정류장 기준이 일치하지 않습니다.")
    stops = sorted(seq for seq in actual.values() if seq <= target)
    distances = {seq: len(stops) - i - 1 for i, seq in enumerate(stops[:-1])}
    tags, _ = read_tags(archives / "노선별 자료_2026.zip", ROUTE_ID)
    with ZipFile(archives / "운행기록표_2026.zip") as archive:
        for member in sorted(archive.namelist()):
            match = REPORT_FILE.search(member)
            if match is None or match[1] != ROUTE_ID:
                continue
            day = datetime.strptime(match[2], "%Y%m%d").date()
            if day.month > 10 or day.weekday() >= 5:
                continue
            report = list(csv.reader(io.StringIO(archive.read(member).decode("cp949"))))
            raw = report_stops(report, stations, TARGET_SEQUENCE)
            daily = tags[ROUTE_ID, match[2]]
            yield Path(member).stem, day, raw, daily, distances, stations, DayEvidence(daily, report, stations, target)


def as_seconds(stamp):
    if pd.isna(stamp):
        return None
    return clock_seconds(pd.Timestamp(stamp).strftime("%H%M%S"))


def column_of(event_id):
    return int(event_id.rsplit(":", 1)[1]) - 5


def distinct_records(points):
    return sorted((t, seq, seats) for seq, rows in points.items() for t, seats in rows)


def fixed_by_member(fixed):
    return {member: data for member, data in fixed.groupby(fixed["event_id"].str.rsplit(":", n=1).str[0])}


def calibration_day(run, day, recovered, legacy):
    rows = []
    for row in run.itertuples():
        col, seq, cutoff = column_of(row.event_id), row.prediction_station_seq, as_seconds(row.prediction_time)
        if cutoff is None:
            continue
        reference = legacy.vehicle(col)
        # Assess untouched outcomes against two later stops of that same report
        # column. A known full-day vehicle without that later evidence is audit only.
        later = {stop for stop, stamp in legacy.timed_support[col].get(reference, ())
                 if stamp > cutoff and stop >= seq}
        for window in WINDOW_CHOICES:
            seat = recovered.seat_at(col, seq, cutoff, window)
            if seat is None:
                continue
            timestamp, _, vehicle, _, method = seat
            # Independently identify the nearest earlier/later record range for
            # the matched vehicle. At least two later stops are needed for calibration.
            rows.append({
                "event_id": row.event_id, "prediction_station_seq": seq, "split": split_for_day(day),
                "window_seconds": window, "method": method, "tag_at": at_kst(day, timestamp),
                "independent_reference": len(later) >= 2,
                "vehicle_matches_reference": vehicle == reference if len(later) >= 2 else None,
            })
    return rows


def select_window(calibration):
    if calibration.empty:
        return None, {}
    totals = {}
    for (split, window), rows in calibration.groupby(["split", "window_seconds"]):
        known = rows.loc[rows["independent_reference"]]
        totals.setdefault(split, {})[str(window)] = {
            "rows": len(rows), "runs": rows["event_id"].nunique(),
            "reference_rows": len(known), "wrong_rows": int(known["vehicle_matches_reference"].eq(False).sum()),
            "reference_runs": known["event_id"].nunique(),
        }
    candidates = []
    for window in WINDOW_CHOICES:
        val = totals.get("validation", {}).get(str(window), {})
        train = totals.get("train", {}).get(str(window), {})
        if val.get("reference_runs", 0) > 0 and train.get("reference_runs", 0) > 0 and not (
            val.get("wrong_rows", 0) or train.get("wrong_rows", 0)
        ):
            candidates.append((val["reference_runs"], val["reference_rows"], -window))
    return -max(candidates)[2] if candidates else None, totals


def conflict_after(recovered, col, cutoff, seq, window, vehicle, since):
    readings = defaultdict(set)
    for stamp, stop, who, seats, _ in recovered.matches(cutoff, seq, window or 0).get(col, ()):
        if stamp >= since and who == vehicle and seats is not None:
            readings[stop, stamp].add(seats)
    return any(len(values) > 1 for values in readings.values())


def nearby_zero_tags(view, col, cutoff, reference):
    """Post-trip zero audit, including one-sided or missing stop clocks."""
    counts = Counter()
    for t, seq, vehicle, seats in view.tags:
        if t > cutoff:
            break
        if seats != 0 or (reference is not None and vehicle != reference):
            continue
        a, d = view.clocks(col, seq)
        if a is not None and d is not None:
            if a - 30 <= t <= d + 30:
                counts["complete"] += 1
            continue
        previous = max((stamp for stop, times in view.stops[col].items() if stop < seq
                        for stamp in times if stamp is not None), default=None)
        following = min((stamp for stop, times in view.stops[col].items() if stop > seq
                         for stamp in times if stamp is not None), default=None)
        lower = a - 30 if a is not None else previous
        upper = d + 30 if d is not None else following
        if lower is not None and upper is not None and lower <= t <= upper and upper - lower <= 600:
            counts["incomplete"] += 1
    return counts


def pretarget_label(day, event, view, recovered, legacy, window):
    col = column_of(event.event_id)
    arrival, departure = view.clocks(col, TARGET_SEQUENCE)
    if arrival is None or not event.core_arrival_window:
        return None
    max_seq = max(view.distances)
    cutoff = arrival - 1
    vehicle, _, prefix, _ = view._view(col, max_seq, cutoff)
    reference = legacy.vehicle(col)
    v1_last = max(distinct_records(prefix), default=None)
    extra = recovered.seat_at(col, max_seq, cutoff, window, vehicle) if window is not None else None
    latest = v1_last
    if extra is not None and (reference is None or extra[2] == reference):
        extra_seat = (extra[0], extra[1], extra[3])
        if latest is None or extra_seat[:2] > latest[:2]:
            latest, vehicle = extra_seat, extra[2]

    possible_target = False
    candidates = legacy.readings[TARGET_STATION_ID, TARGET_SEQUENCE, vehicle or reference]
    next_start = legacy.slots[TARGET_SEQUENCE + 1][1][col]
    upper = next_start - 1 if next_start is not None else departure or arrival + OPEN_SECONDS
    if departure is not None:
        upper = min(upper, departure + OPEN_SECONDS)
    if candidates:
        possible_target = any(arrival - OPEN_SECONDS <= t <= upper for t, _ in candidates)

    nearby_zeros = nearby_zero_tags(view, col, cutoff, reference)
    status = "direct_target"
    if pd.isna(event.tag_full_label):
        if latest is None:
            status = "identity_or_seat_missing"
        elif latest[2] > 0:
            status = "latest_positive"
        elif event.missing_reason == "conflicting_seats" or conflict_after(
            recovered, col, cutoff, max_seq, window, vehicle, latest[0],
        ):
            status = "conflicting_recent_seats"
        elif possible_target:
            status = "potential_target_tag_needs_review"
        elif reference is not None and reference != vehicle:
            status = "competing_vehicle"
        else:
            status = "latest_zero_no_target_tag"
    kept = pd.notna(event.expanded_inferred_full)
    previous_v1_time = as_seconds(event.target_last_prefix_tag_at)
    later_positive = bool(
        kept and latest and latest[2] > 0 and (vehicle == reference or reference is None)
        and previous_v1_time is not None and latest[0] > previous_v1_time
    )
    # Keep the existing D cohort, but invalidate a now-provably older zero if
    # a newer accepted positive exists. The optional seat estimate never labels.
    infer = pd.isna(event.tag_full_label) and (
        (kept and not later_positive) or (status == "latest_zero_no_target_tag" and not kept)
    )
    return {
        "event_id": event.event_id, "split": event.split, "v1_inferred": kept, "v2_inferred": bool(infer),
        "status": status, "raw_zero_in_nearby_report_window": nearby_zeros["complete"],
        "raw_zero_near_incomplete_clock_audit_only": nearby_zeros["incomplete"],
        "posthoc_vehicle_available": reference is not None,
        "possible_target_raw_tag": possible_target, "latest_verified_tag_at": at_kst(day, latest[0]) if latest else None,
        "latest_verified_station_seq": latest[1] if latest else None, "latest_verified_seats": latest[2] if latest else None,
        "later_positive_overrides": later_positive, "target_raw_arrival_at": at_kst(day, arrival),
    }


def recovered_row(day, row, view, column, seat, cutoff):
    t, stop, vehicle, seats, method = seat
    return {
        "snapshot_id": row.snapshot_id, "event_id": row.event_id, "prediction_station_seq": row.prediction_station_seq,
        "split": row.split, "v2_recovered_seats": seats, "v2_vehicle_token": view.vehicle_tokens[vehicle],
        "v2_last_direct_station_seq": stop, "v2_last_direct_tag_at": at_kst(day, t),
        "v2_recovery_known_at": at_kst(day, cutoff), "v2_recovery_method": method,
        "v2_observation_age_seconds": cutoff - t,
        "v2_stop_gap": view.distances[stop] - view.distances[row.prediction_station_seq],
    }


def inspect_missing(day, row, view, legacy, snapshot_index, window, recovered):
    col, seq = column_of(row.event_id), row.prediction_station_seq
    cutoff = as_seconds(row.prediction_time)
    a, d = view.clocks(col, seq)
    reference = legacy.vehicle(col)
    records = distinct_records(legacy.seats(col, reference, through=max(view.distances)))
    past = [point for point in records if cutoff is not None and point[0] <= cutoff and point[1] <= seq]
    later = [point for point in records if cutoff is not None and point[0] > cutoff]
    early = max(past, default=None)
    knowable_vehicle = view._view(col, seq, cutoff)[0] if cutoff is not None else None
    newest = recovered.seat_at(col, seq, cutoff, window, knowable_vehicle) if cutoff is not None and window is not None else None
    if cutoff is None:
        reason = "before_first_report_position" if row.before_first_report_position else "stop_unverified_no_clock"
    elif newest is not None:
        reason = "recoverable_with_closed_report"
    elif row.fixed_input_status == "competing_vehicles" or reference is None:
        reason = "trip_link_unresolved_or_conflicting"
    elif past:
        reason = "past_tag_ownership_not_causal"
    elif later:
        reason = "before_first_linkable_tag_at_cutoff"
    else:
        reason = "no_verified_earlier_seat"
    # Only point back to a real upstream prediction from the same report
    # column. A missing stop is never manufactured using the downstream time.
    partial = snapshot_index.get(row.event_id)
    if partial is not None:
        partial = partial.loc[partial["prediction_station_seq"].lt(seq)]
        if cutoff is not None:
            partial = partial.loc[partial["seconds"].le(cutoff)]
        if not partial.empty:
            partial = partial.iloc[-1]
        else:
            partial = None
    return {
        "event_id": row.event_id, "prediction_station_seq": seq, "split": row.split,
        "legacy_cause": row.fixed_input_status, "primary_cause": reason,
        "no_reported_departure": d is None, "both_report_clocks_missing": a is None and d is None,
        "arrival_without_departure": a is not None and d is None, "departure_without_arrival": a is None and d is not None,
        "stop_occurrence_unverified": cutoff is None, "v1_trip_identity_missing": pd.isna(row.vehicle_token),
        "v1_anchor_exists_but_trip_identity_missing": cutoff is not None and pd.isna(row.vehicle_token),
        "midroute_dispatch_marked": row.midroute_dispatch_marked, "raw_arrival_at": at_kst(day, a),
        "raw_departure_at": at_kst(day, d), "raw_departure_marker": row.raw_departure_marker,
        "fixed_cutoff": row.prediction_time,
        "previous_actual_departure_at": row.prior_departure_at,
        "next_recorded_arrival_audit_only": row.next_arrival_at,
        "past_tag_posthoc_only_at": at_kst(day, early[0]) if early else None,
        "past_tag_posthoc_only_seats": early[2] if early else None,
        "first_later_linked_tag_audit_only_at": at_kst(day, later[0][0]) if later else None,
        "same_stop_possible_tags_audit_only": row.posthoc_bounded_tag_count,
        "past_tag_exists_but_excluded": bool(past),
        "recovered_vehicle_matches_posthoc_audit_only": (newest[2] == reference if newest and reference else None),
        "partial_existing_snapshot_id": partial.snapshot_id if partial is not None else None,
        "partial_last_known_position": partial.prediction_station_seq if partial is not None else None,
        "partial_last_valid_seats": partial.improved_current_seats if partial is not None else None,
        "partial_evidence_at": partial.prediction_time if partial is not None else None,
        "partial_vehicle_token": partial.vehicle_token if partial is not None else None,
        "partial_last_direct_tag_at": partial.last_direct_tag_at if partial is not None else None,
        "partial_last_direct_station_seq": partial.last_direct_station_seq if partial is not None else None,
    }


def raw_mask_check(run, day, legacy):
    """Recheck the held raw seat and vehicle through the original STEP 4 linker."""
    found = []
    for row in run.itertuples():
        col, seq = column_of(row.event_id), row.prediction_station_seq
        cutoff = as_seconds(row.legacy_prediction_time)
        stamp = as_seconds(row.legacy_feature_observed_at)
        vehicle = legacy.vehicle_at(col, seq, cutoff)
        reference = legacy.seats(col, vehicle, through=seq, cutoff=cutoff)
        raw_match = (stamp, row.legacy_current_seats) in reference.get(seq, ())
        if not raw_match:
            raise ValueError(f"{row.event_id}/{seq}: 가림 정답을 태그 원본에서 확인하지 못했습니다.")
        found.append({"split": split_for_day(day), "event_id": row.event_id,
                      "prediction_station_seq": seq, "mask_role": row.mask_role, "raw_match": raw_match})
    return found


def prefix_records(raw, tags, cutoff):
    clocks = [
        {seq: tuple(value if (clock_seconds(value) or 999999) <= cutoff else "" for value in values)
         for seq, values in trip.items()}
        for trip in raw
    ]
    return clocks, {tag for tag in tags if tag[3] <= cutoff}


def check_prefix(day, view, raw, tags, stations, window):
    """Remove all source records after each cutoff, on each selected calendar day."""
    full_triggers = view.triggers()
    full_recovery = ClosedTagRecovery(view)
    rows = []
    for cutoff in CUTOFFS:
        clocks, tag_prefix = prefix_records(raw, tags, cutoff)
        prefix = ApproachEvidence(clocks, tag_prefix, view.distances, stations)
        earlier = {key: value for key, value in full_triggers.items() if key[2] <= cutoff}
        if earlier != prefix.triggers():
            raise AssertionError(f"{day}: 미래 기록 제거 후 후보가 바뀌었습니다.")
        prefix_recovery = ClosedTagRecovery(prefix)
        comparison = Counter()
        for col, seq, time in earlier:
            left = view._view(col, seq, time)
            right = prefix._view(col, seq, time)
            if left != right:
                raise AssertionError(f"{day}: 미래 기록 제거 후 기존 시점 입력이 바뀌었습니다.")
            if tuple(visible(v, time) for v in view.clocks(col, seq)) != tuple(
                visible(v, time) for v in prefix.clocks(col, seq)
            ):
                raise AssertionError(f"{day}: 출발 추정에 쓰는 원본 시점 경계가 바뀌었습니다.")
            known = left[0]
            a = full_recovery.seat_at(col, seq, time, window or 0, known)
            b = prefix_recovery.seat_at(col, seq, time, window or 0, known)
            if a != b:
                raise AssertionError(f"{day}: 미래 기록 제거 후 보완 좌석이 바뀌었습니다.")
            latest = max(distinct_records(left[2]), default=None)
            comparison["candidate"] += 1
            comparison["prior_carry"] += latest is not None and latest[1] < seq
            if latest is not None and latest[1] < seq:
                gap = view.distances[latest[1]] - view.distances[seq]
                comparison["continuous_carry"] += gap >= 2
                comparison["zero_carry"] += latest[2] == 0
            comparison["bounded_match"] += a is not None and a[-1] != "closed_exact"
            comparison["recoverable_without_v1_seat"] += a is not None and not left[2]
            comparison["tag_trigger"] += earlier[col, seq, time] == "card_tag"
            comparison["arrival_without_departure_asof"] += (
                visible(view.clocks(col, seq)[0], time) is not None
                and visible(view.clocks(col, seq)[1], time) is None
            )
        rows.append({"date": day, "split": split_for_day(day), "cutoff_at": at_kst(day, cutoff), **comparison})
    return rows


def run_archive(args, fixed, events, causal, audit, episodes):
    raw_event_fields = ["event_id", "missing_reason"]
    old_events = pd.read_csv(args.baseline / "step4_trends_2026/arrival_events.csv", usecols=raw_event_fields)
    events = events.merge(old_events, on="event_id", validate="one_to_one")
    flags = ["before_first_report_position", "midroute_dispatch_marked", "raw_departure_marker",
             "prior_departure_at", "next_arrival_at", "posthoc_bounded_tag_count"]
    missing = fixed.loc[~fixed["improved_seat_ready"]].merge(audit[KEY + flags], on=KEY, validate="one_to_one")
    by_day = fixed_by_member(missing)
    calibrate = []
    for member, day, raw, tags, distances, stations, legacy in raw_days(args.archives, args.stations_day):
        if split_for_day(day) == "test" or member not in by_day:
            continue
        view = ApproachEvidence(raw, tags, distances, stations)
        calibrate.extend(calibration_day(by_day[member], day, ClosedTagRecovery(view), legacy))
    calibration = pd.DataFrame(calibrate)
    window, calibration_summary = select_window(calibration)
    print(f"학습·검증에서 선택한 시각 창: {window}", flush=True)

    historic = fixed_by_member(causal.loc[causal["improved_current_seats"].isna()])
    labeled = fixed_by_member(events)
    masks_by_day = fixed_by_member(episodes.merge(fixed[KEY + [
        "legacy_prediction_time", "legacy_feature_observed_at", "legacy_current_seats",
    ]], on=KEY, validate="one_to_one"))
    known = causal.loc[causal["improved_current_seats"].notna()].copy()
    known["seconds"] = known["prediction_time"].map(as_seconds)
    known_by_run = {eid: data for eid, data in known.sort_values("seconds").groupby("event_id", sort=False)}
    changes, missing_rows, labels, prefix, mask_checks = [], [], [], [], []
    for member, day, raw, tags, distances, stations, legacy in raw_days(args.archives, args.stations_day):
        view = ApproachEvidence(raw, tags, distances, stations)
        recovered = ClosedTagRecovery(view)
        if window is not None and member in historic:
            for row in historic[member].itertuples():
                col, seq, cutoff = column_of(row.event_id), row.prediction_station_seq, as_seconds(row.prediction_time)
                prior = view._view(col, seq, cutoff)[0]
                seat = recovered.seat_at(col, seq, cutoff, window, prior)
                if seat is not None:
                    changes.append(recovered_row(day, row, view, col, seat, cutoff))
        if member in by_day:
            missing_rows.extend(inspect_missing(day, row, view, legacy, known_by_run, window, recovered)
                                for row in by_day[member].itertuples())
        if member in labeled:
            labels.extend(label for row in labeled[member].itertuples()
                          if (label := pretarget_label(day, row, view, recovered, legacy, window)) is not None)
        if member in masks_by_day:
            mask_checks.extend(raw_mask_check(masks_by_day[member], day, legacy))
        if day.day in (3, 8, 17):
            prefix.extend(check_prefix(day, view, raw, tags, stations, window))
    if len(missing_rows) != len(missing) or len(mask_checks) != len(episodes):
        raise ValueError("기존 미확보 후보·가림 표본과 원본 일자·운행 키가 일치하지 않습니다.")
    changes = pd.DataFrame(changes, columns=[
        "snapshot_id", *KEY, "split", "v2_recovered_seats", "v2_vehicle_token", "v2_last_direct_station_seq",
        "v2_last_direct_tag_at", "v2_recovery_known_at", "v2_recovery_method", "v2_observation_age_seconds",
        "v2_stop_gap",
    ])
    return (changes, pd.DataFrame(missing_rows), pd.DataFrame(labels), pd.DataFrame(prefix), pd.DataFrame(mask_checks),
            calibration, {"selected_window_seconds": window, "candidates_train_validation": calibration_summary})


def build_fixed(fixed, changes, labels, profiles, frozen):
    extra = changes.drop(columns=KEY + ["split"]).dropna(subset=["snapshot_id"])
    out = fixed.merge(extra, on="snapshot_id", how="left", validate="many_to_one")
    out["v2_newly_recovered"] = out["v2_recovered_seats"].notna()
    for output, original in (
        ("v2_last_direct_station_seq", "last_direct_station_seq"),
        ("v2_last_direct_tag_at", "last_direct_tag_at"),
        ("v2_vehicle_token", "vehicle_token"),
        ("v2_stop_gap", "stops_since_last_direct"),
        ("v2_observation_age_seconds", "seat_observation_age_seconds"),
        ("v2_recovery_known_at", "last_direct_tag_available_at"),
    ):
        out[output] = out[output].fillna(out[original])
    out["v2_input_current_seats"] = out["improved_current_seats"].fillna(out["v2_recovered_seats"]).astype("Int64")
    out["v2_seat_source"] = out["seat_source"].fillna("unknown")
    out.loc[out["v2_newly_recovered"], "v2_seat_source"] = "recovered_earlier_tag"
    out.loc[out["v2_newly_recovered"] & out["v2_stop_gap"].eq(0), "v2_seat_source"] = "recovered_current_tag"
    estimates = out.rename(columns={"v2_input_current_seats": "checked_anchor_seats"})
    estimates = estimates.assign(stops_since_anchor=out["v2_stop_gap"])
    carry = out["snapshot_kind"].eq("departure_record") & out["v2_stop_gap"].gt(0)
    out["v2_estimated_after_stop_seats"] = apply_seat_loss(estimates.loc[carry], profiles, frozen)
    out["v2_estimated_after_stop_seats"] = out["v2_estimated_after_stop_seats"].astype("Int64")
    out = out.merge(labels[["event_id", "v2_inferred"]], on="event_id", how="left", validate="many_to_one")
    train = out["split"].eq("train")
    has_v2_label = out["v2_inferred"].eq(True)
    out["v2_training_label"] = out["tag_full_label"].fillna(has_v2_label.astype("Int64").where(has_v2_label))
    out["v2_training_label"] = out["v2_training_label"].astype("Int64").where(train)
    has_seat = out["v2_input_current_seats"].notna()
    out["v2_train_observed"] = train & has_seat & out["tag_full_label"].notna()
    out["v2_train_observed_inferred"] = train & has_seat & out["v2_training_label"].notna()
    return out


def summarize(fixed, missing, labels, prefix, masks):
    splits = {}
    for split, rows in fixed.groupby("split"):
        excluded = missing.loc[missing["split"].eq(split)]
        prior = rows["improved_seat_ready"]
        current = rows["v2_input_current_seats"].notna()
        no = excluded.loc[~excluded["v2_added"]]
        splits[split] = {
            "candidates": len(rows), "v1_have_seat": int(prior.sum()), "v2_have_seat": int(current.sum()),
            "new_rows": int((~prior & current).sum()), "remaining": len(no),
            "affected_runs": rows.loc[~prior & current, "event_id"].nunique(),
            "original_primary_causes": excluded["primary_cause"].value_counts().to_dict(),
            "remaining_primary_causes": no["primary_cause"].value_counts().to_dict(),
            "nonexclusive_evidence": {field: int(excluded[field].sum()) for field in (
                "no_reported_departure", "both_report_clocks_missing", "arrival_without_departure",
                "departure_without_arrival", "stop_occurrence_unverified", "v1_trip_identity_missing",
                "v1_anchor_exists_but_trip_identity_missing",
                "past_tag_exists_but_excluded",
            )},
            "partial_upstream_evidence_only": int(no["partial_existing_snapshot_id"].notna().sum()),
            "new_posthoc_reference_agrees": int(excluded.loc[excluded["v2_added"],
                "recovered_vehicle_matches_posthoc_audit_only"].eq(True).sum()),
            "new_posthoc_reference_disagrees": int(excluded.loc[excluded["v2_added"],
                "recovered_vehicle_matches_posthoc_audit_only"].eq(False).sum()),
            "masked_source_rows_verified": int(masks["split"].eq(split).sum()),
        }
    label_counts = {}
    for split, rows in labels.groupby("split"):
        unknown = rows["status"].ne("direct_target")
        label_counts[split] = {
            "v1_inferred": int(rows["v1_inferred"].sum()),
            "v2_inferred": int(rows["v2_inferred"].sum()),
            "added": int((~rows["v1_inferred"] & rows["v2_inferred"]).sum()),
            "removed": int((rows["v1_inferred"] & ~rows["v2_inferred"]).sum()),
            "raw_zero_near_unlabeled_report": int((unknown & rows["raw_zero_in_nearby_report_window"].gt(0)).sum()),
            "raw_zero_near_incomplete_clock": int((unknown & rows["raw_zero_near_incomplete_clock_audit_only"].gt(0)).sum()),
            "raw_zero_near_incomplete_clock_without_inferred_label": int((
                unknown & ~rows["v2_inferred"] & rows["raw_zero_near_incomplete_clock_audit_only"].gt(0)
            ).sum()),
            "unlabeled_status": rows.loc[unknown, "status"].value_counts().to_dict(),
        }
    training = {}
    for flag in ("v2_train_observed", "v2_train_observed_inferred"):
        eligible = fixed.loc[fixed[flag]]
        training[flag] = {
            "rows": len(eligible), "runs": eligible["event_id"].nunique(),
            "inferred_rows": int(eligible["tag_full_label"].isna().sum()),
            "inferred_runs": eligible.loc[eligible["tag_full_label"].isna(), "event_id"].nunique(),
        }
    prefix_counts = {field: int(prefix[field].sum()) for field in prefix if field not in ("date", "split", "cutoff_at")}
    return {"fixed_candidate_comparison": splits, "event_labels": label_counts, "training": training,
            "prefix_checks": {"dates": prefix["date"].nunique(), "cutoffs": len(prefix), **prefix_counts}}


def partial_inputs(missing):
    """Deduplicate reusable past-position rows without giving them a new stop identity."""
    fields = ["event_id", "split"] + [col for col in missing if col.startswith("partial_")]
    return missing.loc[~missing["v2_added"] & missing["partial_existing_snapshot_id"].notna(), fields].drop_duplicates(
        "partial_existing_snapshot_id",
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archives", required=True, type=Path)
    parser.add_argument("--stations-day", required=True, type=Path)
    parser.add_argument("--a12", type=Path, default=ORIGINAL)
    parser.add_argument("--baseline", type=Path, default=BASE)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    parser.add_argument("--live-validation", type=Path, default=Path("data/live_validation"))
    args = parser.parse_args()
    if args.output.exists():
        parser.error("--output은 새 디렉터리여야 합니다.")
    fixed, events, causal, audit, episodes = read_inputs(args.a12)
    seat_masks, seat_metrics, profiles, frozen = validate_stop_seats(fixed, episodes)
    paths = [args.live_validation / f"2026-12-{day}.zip" for day in ("03", "04")]
    _, stations = station_map(args.stations_day, "6002", actual_stops_only=True)
    movements, movement_metrics = audit_movement(paths, stations)
    changes, missing, labels, prefix, masks, calibration, rule = run_archive(
        args, fixed, events, causal, audit, episodes,
    )
    out = build_fixed(fixed, changes, labels, profiles, frozen)
    missing = missing.merge(out[KEY + ["v2_newly_recovered", "v2_recovery_method", "v2_input_current_seats"]],
                            on=KEY, validate="one_to_one").rename(columns={"v2_newly_recovered": "v2_added"})
    summary = summarize(out, missing, labels, prefix, masks)
    summary.update({"temporal_rule": rule, "stop_seat_masks": seat_metrics, "observed_movement": movement_metrics})
    tables = {"fixed_inputs": out, "missing_seat_audit": missing, "point_in_time_recoveries": changes,
              "label_audit": labels, "partial_inputs": partial_inputs(missing),
              "masked_stops_rechecked": seat_masks, "masked_raw_checks": masks,
              "movement_observed_checks": movements, "future_prefix_checks": prefix,
              "window_calibration_train_validation": calibration}
    args.output.parent.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory(dir=args.output.parent) as temp:
        staging = Path(temp) / "result"
        staging.mkdir(mode=0o700)
        for name, frame in tables.items():
            frame.to_csv(staging / f"{name}.csv", index=False)
        (staging / "summary.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8",
        )
        staging.rename(args.output)
    print(args.output / "summary.json", flush=True)


if __name__ == "__main__":
    main()
