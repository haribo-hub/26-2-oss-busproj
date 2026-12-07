"""Build point-in-time historical inputs separately from post-trip evidence."""

import argparse
from collections import defaultdict
import csv
from datetime import date
from functools import lru_cache
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import pandas as pd

from .audit_bus_history import DayEvidence, MORNING_END, REPORT_FILE, clock_seconds, read_tags, station_map
from .prepare_bus_history import (
    KST, ROUTE_ID, TARGET_SEQUENCE, TARGET_STATION_ID, at_kst, build_features, split_for_day,
)

DEFAULT_BASE = Path("data/processed/6002")
DEFAULT_OUTPUT = DEFAULT_BASE / "history_recovery_2026_local"
KEY = ["event_id", "prediction_station_seq"]
# Recorded timestamps have one-second resolution. Limits only apply to incomplete windows.
OPEN_SECONDS = 120
TRAVEL_SECONDS_PER_STOP = 180
STUDY_END = MORNING_END
CLOCK_FIELDS = ("도착", "출발")


def report_stops(report, stations, last_sequence):
    """Read standalone arrival/departure rows too, preserving non-time markers for audit."""
    width = len(report[0])
    fields = {}
    last_sequence_seen = 0
    for row in report:
        if len(row) < 4 or row[2].strip() not in CLOCK_FIELDS:
            continue
        sequence = stations.get(row[1].strip())
        if sequence is None or sequence > last_sequence:
            continue
        if sequence < last_sequence_seen:
            break  # The first pass through the target is the Gangnam direction.
        last_sequence_seen = sequence
        key = sequence, row[2].strip()
        if key in fields:
            raise ValueError(f"중복 정류장 시각 행: {key}")
        if len(row) != width:
            raise ValueError(f"운행기록표 시각 행의 열 수가 다릅니다: {key}")
        fields[key] = [cell.strip() for cell in row[4:]]
    return [
        {seq: tuple(fields.get((seq, field), [""] * (width - 4))[column] for field in CLOCK_FIELDS)
         for seq in sorted({seq for seq, _ in fields})}
        for column in range(width - 4)
    ]


def visible(timestamp, cutoff):
    return timestamp if timestamp is not None and timestamp <= cutoff else None


class ApproachEvidence:
    """A date, direction, and fixed report column identify one run within the offline archive."""

    def __init__(self, raw_stops, tags, distances, station_ids):
        self.raw = raw_stops
        self.stops = [{seq: tuple(map(clock_seconds, clocks)) for seq, clocks in row.items()}
                      for row in raw_stops]
        self.distances = distances
        self.tags = sorted(
            ((second, seq, vehicle, seats) for sid, seq, vehicle, second, seats in tags
             if station_ids.get(sid) == seq and seq in distances and second < STUDY_END),
            key=lambda tag: (tag[0], tag[1], tag[2], -1 if tag[3] is None else tag[3]),
        )
        self.vehicle_tokens = {}
        for _, _, vehicle, _ in self.tags:
            self.vehicle_tokens.setdefault(vehicle, f"vehicle_{len(self.vehicle_tokens) + 1:03}")
        # An exact/open possibility depends only on arrival and on whether departure
        # has occurred by the cutoff. Preindexing avoids repeatedly scanning the day's runs.
        self.windows = {
            (second, seq): self.window_options(second, seq) for second, seq, _, _ in self.tags
        }
        self._exact_links = lru_cache(maxsize=256)(self.exact_links)
        self._view = lru_cache(maxsize=512)(self.view)

    def clocks(self, column, sequence):
        return self.stops[column].get(sequence, (None, None))

    def window_options(self, second, sequence):
        options = []
        for column in range(len(self.stops)):
            arrival, departure = self.clocks(column, sequence)
            if arrival is not None and arrival <= second and (departure is None or second <= departure):
                options.append((column, arrival, departure))
        return options

    def position_consistent(self, column, sequence, second, cutoff):
        for other, times in self.stops[column].items():
            if other not in self.distances:
                continue
            past = [t for t in times if visible(t, cutoff) is not None]
            if (other < sequence and any(t > second for t in past)
                    or other > sequence and any(t < second for t in past)):
                return False
        return True

    def exact_links(self, cutoff, through):
        exact = defaultdict(list)
        for tag in self.tags:
            second, seq, _, _ = tag
            if second > cutoff:
                break
            if seq > through:
                continue
            candidates = [
                (col, visible(departure, cutoff)) for col, arrival, departure in self.windows[second, seq]
                if (visible(departure, cutoff) is not None or second - arrival <= OPEN_SECONDS)
                and self.position_consistent(col, seq, second, cutoff)
            ]
            if len(candidates) == 1 and candidates[0][1] is not None:
                exact[candidates[0][0]].append(tag)
        return exact

    def bounded_columns(self, tag, cutoff, exact, *, allow_open=True):
        """Link an incomplete window only using a prior unique exact witness for this vehicle."""
        second, seq, vehicle, _ = tag
        candidates = []
        for col in range(len(self.stops)):
            if not self.position_consistent(col, seq, second, cutoff):
                continue
            arrival, departure = (visible(t, cutoff) for t in self.clocks(col, seq))
            if arrival is not None and departure is not None:
                if arrival <= second <= departure:
                    candidates.append((col, False))  # Exact window still competes.
                continue
            if departure is not None and not second <= departure <= second + OPEN_SECONDS:
                continue
            if arrival is not None:
                if allow_open and 0 <= second - arrival <= OPEN_SECONDS:
                    candidates.append((col, True))
                continue
            # With no arrival, a close upstream position must have been seen before the tag.
            prior = [(s, t) for s, times in self.stops[col].items() if s < seq and s in self.distances
                     for t in times if t is not None and t <= second]
            if not prior:
                continue
            prior_seq, prior_time = max(prior)
            stops = self.distances[prior_seq] - self.distances[seq]
            if second - prior_time <= TRAVEL_SECONDS_PER_STOP * stops:
                candidates.append((col, False))

        possible = []
        for col, open_window in candidates:
            witnesses = {v for t, stop, v, _ in exact[col] if stop < seq and t < second}
            if witnesses and witnesses != {vehicle}:
                continue
            # Unknown competing columns still block attachment. An open arrival is a
            # position witness, but cannot by itself identify a vehicle.
            possible.append((col, witnesses == {vehicle}, open_window))
        if len(possible) == 1 and possible[0][1]:
            col, _, open_window = possible[0]
            arrival, departure = (visible(t, cutoff) for t in self.clocks(col, seq))
            if arrival is None or departure is None:
                return col, "open_arrival" if open_window else "prior_position"
        return None, None

    def view(self, column, sequence, cutoff, expanded=True):
        """Resolve vehicle and seats using only events at or before the supplied cutoff."""
        exact = self._exact_links(cutoff, sequence)
        witnesses = defaultdict(set)
        for _, seq, vehicle, _ in exact.get(column, ()):
            witnesses[vehicle].add(seq)
        count = max(map(len, witnesses.values()), default=0)
        if len(witnesses) != 1 or (count < 2 and not expanded):
            reason = "competing_vehicles" if len(witnesses) > 1 else "one_exact_stop" if count else "no_exact_stop"
            return None, reason, {}, {}
        vehicle = next(iter(witnesses))
        method = "two_exact_stops" if count >= 2 else "unique_exact_stop"
        rows = defaultdict(set)
        modes = {}
        for second, seq, _, seats in exact[column]:
            if seats is not None:
                rows[seq].add((second, seats))
                modes[seq, second] = "exact_window"
        if expanded:
            exact_pairs = set(modes)
            for tag in self.tags:
                second, seq, tag_vehicle, seats = tag
                if second > cutoff:
                    break
                if seq > sequence or tag_vehicle != vehicle or seats is None or (seq, second) in exact_pairs:
                    continue
                matched, kind = self.bounded_columns(tag, cutoff, exact)
                if matched == column:
                    rows[seq].add((second, seats))
                    modes[seq, second] = kind
        # Conflicting same-second records supply no seat value. Reversals across
        # stop order invalidate the seat series at this cutoff.
        points = {}
        last = -1
        for seq, readings in sorted(rows.items()):
            ordered = sorted(readings)
            if ordered[0][0] < last:
                return vehicle, method, {}, {}
            last = ordered[-1][0]
            if len({t for t, _ in ordered}) == len(ordered):
                points[seq] = ordered
        return vehicle, method, points, modes

    def triggers(self):
        """Independently emit evidenced approach events, even when target records are absent."""
        found = {}
        for col, stops in enumerate(self.stops):
            for seq in self.distances:
                arrival, departure = stops.get(seq, (None, None))
                for kind, timestamp in (("arrival_record", arrival), ("departure_record", departure)):
                    if timestamp is None or timestamp >= STUDY_END:
                        continue
                    if self.position_consistent(col, seq, timestamp, timestamp):
                        found[col, seq, timestamp] = kind
        for tag in self.tags:
            second, seq, vehicle, seats = tag
            if seats is None:
                continue
            exact = self._exact_links(second, seq)
            col, _ = self.bounded_columns(tag, second, exact)
            if col is None or (col, seq, second) in found:
                continue
            linked, _, points, _ = self._view(col, seq, second)
            if linked == vehicle and (second, seats) in points.get(seq, ()):
                found[col, seq, second] = "card_tag"
        return found

    def add_snapshot(self, member, day, col, seq, timestamp, kind, snapshots, observations, metadata):
        event_id = f"{Path(member).stem}:{col + 5}"
        snapshot_id = f"{event_id}:{seq}:{timestamp}"
        for expanded in (False, True):
            view_id = f"{snapshot_id}:{int(expanded)}"
            vehicle, method, points, modes = self._view(col, seq, timestamp, expanded)
            keys = {"event_id": view_id, "prediction_station_seq": seq}
            snapshots.append({
                **keys, "prediction_time": at_kst(day, timestamp), "stops_left": self.distances[seq],
            })
            support_tags = [
                (time, stop) for time, stop, v, _ in self._exact_links(timestamp, seq).get(col, ())
                if v == vehicle
            ]
            last_seq = max(points, default=None)
            confirmed_stops = (
                sum(last_seq < stop <= seq and (
                    stop in points or any(visible(t, timestamp) is not None for t in self.clocks(col, stop))
                ) for stop in self.distances) if last_seq is not None else None
            )
            metadata.append({
                "event_id": view_id, "report_event_id": event_id, "snapshot_id": snapshot_id,
                "service_date": day, "split": split_for_day(day), "route_id": ROUTE_ID, "direction": "gangnam",
                "prediction_station_seq": seq, "snapshot_kind": kind, "expanded": expanded,
                "vehicle_token": self.vehicle_tokens.get(vehicle), "trip_link_method": method,
                "trip_link_support_stop_count": len({stop for _, stop in support_tags}),
                "trip_link_latest_support_tag_at": at_kst(day, max((t for t, _ in support_tags), default=None)),
                "trip_link_available_at": at_kst(day, timestamp) if vehicle is not None else None,
                "information_available_at": at_kst(day, timestamp),
                "source_event_at": at_kst(day, timestamp),
                "input_point_in_time": True,
                "confirmed_stops_since_last_direct": confirmed_stops,
                "arrival_at_asof": at_kst(day, visible(self.clocks(col, seq)[0], timestamp)),
                "departure_at_asof": at_kst(day, timestamp) if kind == "departure_record" else None,
                "current_tag_match_method": modes.get((seq, points[seq][-1][0])) if seq in points else None,
            })
            for stop, records in points.items():
                observations.extend(
                    {**keys, "station_seq": stop, "tag_at": at_kst(day, tag), "seats": seats}
                    for tag, seats in records
                )


def assemble_snapshots(snapshots, observations, metadata, distances):
    """Backward as-of joins yield the direct current and distinct earlier observation."""
    features = build_features(snapshots, observations).merge(
        pd.DataFrame(metadata), on=KEY, validate="one_to_one",
    )
    features = features.rename(columns={
        "current_seats": "direct_current_seats", "seat_delta": "observed_seat_delta",
        "previous_seats": "previous_valid_seats", "feature_observed_at": "direct_current_tag_at",
        "previous_observed_at": "previous_valid_tag_at", "previous_station_seq": "previous_valid_station_seq",
    })
    strict = features.loc[~features["expanded"], [
        "snapshot_id", "direct_current_seats", "vehicle_token", "trip_link_method",
    ]].rename(columns={
        "direct_current_seats": "strict_current_seats",
        "vehicle_token": "strict_vehicle_token", "trip_link_method": "strict_trip_link_method",
    })
    features = features.loc[features["expanded"]].drop(columns=["expanded", "event_id"]).rename(
        columns={"report_event_id": "event_id"},
    ).merge(strict, on="snapshot_id", validate="one_to_one")
    direct = features["direct_current_seats"].notna()
    carried = ~direct & features["previous_valid_seats"].notna()
    features["improved_current_seats"] = features["direct_current_seats"].fillna(features["previous_valid_seats"])
    features["seat_source"] = "unknown"
    features.loc[carried, "seat_source"] = "forward_filled_after_stop"
    features.loc[direct, "seat_source"] = "direct_card_tag"
    features["last_direct_seats"] = features["improved_current_seats"]
    features["last_direct_tag_at"] = features["direct_current_tag_at"].fillna(features["previous_valid_tag_at"])
    features["last_direct_tag_available_at"] = features["information_available_at"].where(
        features["last_direct_tag_at"].notna(),
    )
    features["confirmed_stops_since_last_direct"] = features["confirmed_stops_since_last_direct"].astype("Int64")
    features["last_direct_station_seq"] = features["prediction_station_seq"].astype("Int64").where(
        direct, features["previous_valid_station_seq"],
    )
    features["stops_since_last_direct"] = (
        features["last_direct_station_seq"].map(distances).astype("Int64") - features["stops_left"]
    )
    features["consecutive_unobserved_stops"] = features["stops_since_last_direct"]
    return features


def raw_diagnostics(day, member, report, view, legacy, baseline_keys, old_events):
    """Record raw clock states and independent evidence around each fixed legacy row."""
    rows, labels = [], []
    day_evidence_end = max((hi for windows in legacy.intervals.values() for _, _, hi in windows), default=None)
    remarks_row = next((row for row in report if len(row) > 3 and row[1].strip() == "STATION_ID"), [])
    for col, stops in enumerate(view.stops):
        event_id = f"{Path(member).stem}:{col + 5}"
        if event_id not in old_events.index:
            continue
        old = old_events.loc[event_id]
        legacy_vehicle = legacy.vehicle(col)
        target_arrival, target_departure = view.clocks(col, TARGET_SEQUENCE)
        tag_conflict = False
        if target_arrival is not None and target_departure is not None:
            target_values = legacy.readings[TARGET_STATION_ID, TARGET_SEQUENCE, legacy_vehicle]
            times = [t for t, _ in target_values if target_arrival <= t <= target_departure]
            tag_conflict = len(times) != len(set(times))
        # D is the existing label condition. Additional label evidence is considered
        # later from the prefix before the target, with the original direct label first.
        prefix_vehicle, _, points, _ = (
            view._view(col, max(view.distances), target_arrival - 1)
            if target_arrival is not None and target_arrival < STUDY_END else (None, None, {}, {})
        )
        last = max(((t, seq, seat) for seq, records in points.items() for t, seat in records), default=None)
        possible_target_tag = False
        if prefix_vehicle is not None and target_arrival is not None:
            last_target_second = target_departure if target_departure is not None else target_arrival + OPEN_SECONDS
            possible_target_tag = any(
                target_arrival <= t <= last_target_second
                for t, _ in legacy.readings[TARGET_STATION_ID, TARGET_SEQUENCE, prefix_vehicle]
            )
        prior_label_tag = pd.to_datetime(old["last_pre_target_tag_at"], utc=True)
        contradicts_d = bool(
            last and last[2] > 0 and prefix_vehicle == legacy_vehicle and pd.notna(prior_label_tag)
            and at_kst(day, last[0]) >= prior_label_tag
        )
        labels.append({
            "event_id": event_id, "split": old["split"], "target_raw_arrival_at": at_kst(day, target_arrival),
            "target_last_prefix_tag_at": at_kst(day, last[0]) if last else None,
            "target_last_prefix_tag_seq": last[1] if last else None,
            "target_last_prefix_seats": last[2] if last else None,
            "old_d_contradicted_by_later_positive": contradicts_d,
            "new_zero_evidence": bool(last and last[2] == 0 and not possible_target_tag and not tag_conflict
                                      and old["missing_reason"] != "conflicting_seats"
                                      and (legacy_vehicle is None or legacy_vehicle == prefix_vehicle)),
        })
        first_position = min((seq for seq, times in stops.items() if any(t is not None for t in times)), default=None)
        dispatch_marked = col + 4 < len(remarks_row) and remarks_row[col + 4].strip() == "중간배차"
        for seq in view.distances:
            if (event_id, seq) not in baseline_keys:
                continue
            raw_a, raw_d = view.raw[col].get(seq, ("", ""))
            arrival, departure = view.clocks(col, seq)
            approach = sorted(view.distances)
            idx = approach.index(seq)
            previous = approach[idx - 1] if idx > 0 else None
            upcoming = (approach + [TARGET_SEQUENCE])[idx + 1]
            prev_d = stops.get(previous, (None, None))[1]
            next_a = stops.get(upcoming, (None, None))[0]
            existing_window = seq in legacy.slots
            status = "recorded"
            if departure is None:
                status = "non_clock_departure" if raw_d else "arrival_only" if arrival is not None else "both_blank"
                if raw_a and arrival is None and not raw_d:
                    status = "non_clock_arrival"
            elif not existing_window:
                status = "standalone_departure_omitted"
            elif target_arrival is not None and departure >= target_arrival:
                status = "departure_not_before_target"
            lower = max((t for t in (prev_d, arrival) if t is not None), default=None)
            upper = min((t for t in (next_a, departure) if t is not None), default=None)
            same_stop_tags = [
                t for t, stop, vehicle, _ in view.tags
                if vehicle == legacy_vehicle and stop == seq
                and lower is not None and upper is not None and lower <= t <= upper
                and (next_a is None or t < next_a)
            ]
            reasons = None
            if departure is not None and existing_window:
                timed = legacy.timed_support[col]
                supported = [
                    v for v, records in timed.items() if len({s for s, t in records if s <= seq and t <= departure}) >= 2
                ]
                count = max((len({s for s, t in records if s <= seq and t <= departure})
                             for records in timed.values()), default=0)
                reasons = ("multiple_two_stop_vehicles" if len(supported) > 1 else
                           "one_exact_stop_only" if count == 1 else "no_exact_stop" if count == 0 else "two_exact_stops")
            rows.append({
                "event_id": event_id, "prediction_station_seq": seq, "split": old["split"],
                "raw_arrival_at": at_kst(day, arrival), "raw_departure_at": at_kst(day, departure),
                "raw_arrival_marker": raw_a if arrival is None and raw_a else None,
                "raw_departure_marker": raw_d if departure is None and raw_d else None,
                "clock_status": status,
                "first_report_position_seq": first_position,
                "before_first_report_position": first_position is not None and seq < first_position,
                "midroute_dispatch_marked": dispatch_marked,
                "prior_departure_at": at_kst(day, prev_d),
                "next_arrival_at": at_kst(day, next_a),
                "posthoc_bounded_tag_at": at_kst(day, max(same_stop_tags)) if same_stop_tags else None,
                "posthoc_bounded_tag_count": len(same_stop_tags),
                "posthoc_tag_for_departure_mask_at": at_kst(day, max((
                    t for t, stop, vehicle, _ in view.tags
                    if vehicle == legacy_vehicle and stop == seq
                    and lower is not None and next_a is not None and lower <= t < next_a
                ), default=None)),
                "raw_arrival_after_departure": bool(arrival is not None and departure is not None and arrival > departure),
                "raw_departure_out_of_order": bool(departure is not None and (
                    (prev_d is not None and prev_d > departure) or (next_a is not None and next_a < departure)
                )),
                "legacy_link_detail": reasons,
                "posthoc_vehicle_token": view.vehicle_tokens.get(legacy_vehicle),
                "posthoc_link_review_not_before_at": (
                    at_kst(day, day_evidence_end) if legacy_vehicle in view.vehicle_tokens else None
                ),
            })
    return rows, labels


def read_archive_frames(archives, stations_day, baseline, events):
    from .history_recovery_validation import masked_trip_checks

    target, station_ids = station_map(stations_day, "6002")
    _, actual = station_map(stations_day, "6002", actual_stops_only=True)
    if target != TARGET_SEQUENCE or station_ids.get(TARGET_STATION_ID) != target:
        raise ValueError("6002번 예솔초의 ID·순번이 맞지 않습니다.")
    stops = sorted(seq for seq in set(actual.values()) if seq <= target)
    distances = {seq: len(stops) - idx - 1 for idx, seq in enumerate(stops) if seq < target}
    tags, _ = read_tags(archives / "노선별 자료_2026.zip", route_id=ROUTE_ID)
    fixed_keys = set(baseline[KEY].itertuples(index=False, name=None))
    old_events = events.set_index("event_id", verify_integrity=True)
    snapshots, observations, metadata, diagnostic, labels, link_checks = [], [], [], [], [], []
    with ZipFile(archives / "운행기록표_2026.zip") as archive:
        for member in sorted(archive.namelist()):
            match = REPORT_FILE.search(member)
            if match is None or match[1] != ROUTE_ID:
                continue
            day_key = match[2]
            day = date(int(day_key[:4]), int(day_key[4:6]), int(day_key[6:]))
            if day.month > 10 or day.weekday() >= 5:
                continue
            report = list(csv.reader(io.StringIO(archive.read(member).decode("cp949"))))
            daily_tags = tags[ROUTE_ID, day_key]
            legacy = DayEvidence(daily_tags, report, station_ids, target)
            view = ApproachEvidence(report_stops(report, station_ids, target), daily_tags, distances, station_ids)
            for (col, seq, timestamp), kind in sorted(view.triggers().items()):
                view.add_snapshot(member, day, col, seq, timestamp, kind, snapshots, observations, metadata)
            rows, event_rows = raw_diagnostics(day, member, report, view, legacy, fixed_keys, old_events)
            diagnostic.extend(rows)
            labels.extend(event_rows)
            # Full, clean two-terminal evidence is a held-back reference, separate from inputs.
            link_checks.extend(masked_trip_checks(day, view, legacy))
    if len(diagnostic) != len(baseline) or not snapshots or not labels:
        raise ValueError("원본 날짜·파일·운행 열이 기존 STEP 4 키와 일치하지 않습니다.")
    causal = assemble_snapshots(snapshots, observations, metadata, distances)
    return causal, pd.DataFrame(diagnostic), pd.DataFrame(labels), pd.DataFrame(link_checks)


def main():
    from .history_recovery_validation import build_outputs

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archives", type=Path, required=True)
    parser.add_argument("--stations-day", type=Path, required=True)
    parser.add_argument("--baseline", type=Path, default=DEFAULT_BASE)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("--output은 새 디렉터리여야 합니다.")
    baseline = pd.read_csv(args.baseline / "step4_2026/prediction_features.csv")
    events = pd.read_csv(args.baseline / "step4_trends_2026/arrival_events.csv")
    frames = read_archive_frames(args.archives, args.stations_day, baseline, events)
    tables, summary = build_outputs(baseline, events, *frames)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=args.output.parent) as directory:
        staging = Path(directory) / "output"
        staging.mkdir(mode=0o700)
        for name, table in tables.items():
            table.to_csv(staging / f"{name}.csv", index=False)
        (staging / "summary.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8",
        )
        staging.rename(args.output)
    print(f"{len(baseline):,}개 기존 키 대조, {len(frames[0]):,}개 가용 시점 후보")
    print(args.output / "summary.json")


if __name__ == "__main__":
    main()
