"""같은 운행의 카드 태그 흐름으로 사후 E 학습 후보를 검토한다."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date

import pandas as pd


REFERENCE_END = date(2026, 4, 1)
CHECK_CAPS = (5, 6, 10, 13, 45, None)
MIN_RECENT_DROP = 5
MIN_REFERENCE_PAIRS = 20
NO_TAG = "no_tag_in_window"


@dataclass(frozen=True)
class StopTrace:
    seats: int | None
    tag_second: int | None
    dwell_seconds: int | None
    status: str


def index_raw_tags(tags):
    indexed = defaultdict(list)
    for station_id, sequence, vehicle, timestamp, seats in tags:
        indexed[station_id, sequence, vehicle].append((timestamp, seats))
    return indexed


def missing_tag_status(raw, start, end, nearby_start, nearby_end):
    if start is None or end is None or start > end:
        return "timing_unavailable"
    exact = [seats for timestamp, seats in raw if start <= timestamp <= end]
    if any(seats is not None for seats in exact):
        return "valid_tag_unlinked"
    if exact:
        return "invalid_tag"
    if nearby_start is not None and nearby_end is not None and any(
        nearby_start < timestamp < nearby_end for timestamp, _ in raw
    ):
        return "nearby_tag_unlinked"
    return NO_TAG


def inspect_approach(evidence, column, vehicle, stops, target, before, event, bounds, raw_tags):
    """선택한 태그와 같은 차량의 시간창 원자료 상태를 정차 지점별로 남긴다."""
    observed = {sequence: (stamp, seats) for stamp, sequence, seats in before}
    trace = {}
    for index, sequence in enumerate(stops):
        sid, arrivals, departures = evidence.slots.get(sequence, (None, (), ()))
        start, end = (arrivals[column], departures[column]) if sid is not None else (None, None)
        dwell = end - start if start is not None and end is not None and end >= start else None
        if sequence in observed:
            stamp, seats = observed[sequence]
            trace[sequence] = StopTrace(seats, stamp, dwell, "observed")
            continue
        if sequence == target and event["tag_seats"] is not None:
            trace[sequence] = StopTrace(event["tag_seats"], None, dwell, "observed")
            continue
        if vehicle is None:
            trace[sequence] = StopTrace(None, None, dwell, "trip_unlinked")
            continue
        nearby_start = nearby_end = None
        if index and stops[index - 1] in evidence.slots:
            nearby_start = evidence.slots[stops[index - 1]][2][column]
        next_stop = stops[index + 1] if index + 1 < len(stops) else target + 1
        if next_stop in evidence.slots:
            nearby_end = evidence.slots[next_stop][1][column]
        if sequence == target:
            start, end = bounds
        status = missing_tag_status(raw_tags.get((sid, sequence, vehicle), ()), start, end,
                                    nearby_start, nearby_end)
        trace[sequence] = StopTrace(None, None, dwell, status)
    return trace


def station_drop_profile(events, traces, stops):
    """1~3월 관측 정답 운행의 인접 정차 지점 순감소를 학습한다."""
    rows = []
    for event in events.itertuples():
        if event.split != "train" or event.service_date >= REFERENCE_END or not event.core_arrival_window:
            continue
        if pd.isna(event.tag_full_label):
            continue
        trace = traces[event.event_id]
        for earlier, later in zip(stops, stops[1:]):
            left, right = trace[earlier].seats, trace[later].seats
            if left is not None and right is not None:
                rows.append((later, left - right))
    frame = pd.DataFrame(rows, columns=["station_seq", "drop"])
    profile = frame.groupby("station_seq")["drop"].agg(
        size="size", median="median", p90=lambda series: series.quantile(0.9),
        max_drop="max", drops_at_least_20=lambda series: int(series.ge(20).sum()),
    )
    profile = profile.loc[profile["size"].ge(MIN_REFERENCE_PAIRS)].copy()
    profile["median"] = profile["median"].clip(lower=0)
    return profile


def project_depletion(trace, stops, medians):
    target = stops[-1]
    observed = [(i, trace[stop].seats) for i, stop in enumerate(stops[:-1])
                if trace[stop].seats is not None]
    last_index, seats = observed[-1] if observed else (-1, None)
    remaining = stops[last_index + 1:] if observed else ()
    recent = None
    if len(observed) >= 3:
        first, middle, last = observed[-3:]
        recent = min((first[1] - middle[1]) / (middle[0] - first[0]),
                     (middle[1] - last[1]) / (last[0] - middle[0]))
    depletion = None
    if seats is not None and seats > 0 and recent is not None and recent > 0:
        cumulative = 0.0
        for stop in remaining:
            typical = medians.get(stop)
            if typical is None:
                break
            cumulative += (typical + recent) / 2
            if cumulative >= seats:
                depletion = stop
                break
    missing_run = 0
    for stop in remaining:
        if trace[stop].status != NO_TAG:
            break
        missing_run += 1
    return {
        "last_seats": seats,
        "remaining": len(remaining),
        "missing_run": missing_run,
        "recent": recent,
        "depletion": depletion,
        "target": target,
    }


def trend_status(evidence, next_seats, cap=None):
    seats, recent = evidence["last_seats"], evidence["recent"]
    if pd.notna(next_seats) and next_seats > 0:
        return "downstream_positive"
    if seats is None or seats <= 0:
        return "no_positive_start"
    if cap is not None and seats > cap:
        return "last_seats_above_cap"
    if recent is None or recent < MIN_RECENT_DROP:
        return "insufficient_recent_drop"
    if evidence["remaining"] < 2 or evidence["missing_run"] != evidence["remaining"]:
        return "missing_tail_not_confirmed"
    if evidence["depletion"] is None or evidence["depletion"] >= evidence["target"]:
        return "no_depletion_before_target"
    return "trend_full"


def add_trend_labels(events, traces, stops, profile):
    """기존 A~D 열을 유지하고 관측/추정 E 열을 별도로 붙인다."""
    medians = profile["median"].to_dict()
    rows = []
    for event in events.itertuples():
        trace = traces.get(event.event_id)
        if trace is None:
            rows.append({"trend_e_status": "outside_core"})
            continue
        evidence = project_depletion(trace, stops, medians)
        if pd.notna(event.tag_full_label):
            status = "observed_tag"
        elif event.candidate_d:
            status = "baseline_d"
        elif event.missing_reason != "target_tag_unlinked":
            status = event.missing_reason
        else:
            status = trend_status(evidence, event.same_trip_stop_14_seats)
        rows.append({
            "trend_e_status": status,
            "trend_e_target_tag_status": trace[stops[-1]].status,
            "trend_e_remaining_stops": evidence["remaining"],
            "trend_e_no_tag_run": evidence["missing_run"],
            "trend_e_recent_drop_min": evidence["recent"],
            "trend_e_projected_zero_seq": evidence["depletion"],
        })
    extra = pd.DataFrame(rows)
    for name in ("trend_e_remaining_stops", "trend_e_no_tag_run", "trend_e_projected_zero_seq"):
        extra[name] = extra[name].astype("Int64")
    extra["candidate_e_trend"] = extra["trend_e_status"].eq("trend_full")
    extra["candidate_e"] = events["candidate_d"] | extra["candidate_e_trend"]
    extra["inferred_full_e"] = pd.Series(1, index=extra.index, dtype="Int64").where(extra["candidate_e"])
    extra["train_e"] = events["train_a"] | (events["split"].eq("train") & extra["candidate_e"])
    return pd.concat([events, extra], axis=1)


def masked_checks(events, traces, stops, profile):
    """마지막 관측 정류장 이후를 가린 독립 운행 수를 집계한다."""
    medians = profile["median"].to_dict()
    counters = {}
    for cohort in ("train_apr_jun", "validation", "test"):
        counters[cohort] = {
            "observed_full": 0, "observed_nonfull": 0,
            "caps": {
                str(cap) if cap is not None else "projection_only": {"full": 0, "nonfull": 0}
                for cap in (CHECK_CAPS if cohort == "train_apr_jun" else (None,))
            },
            "nonfull_examples": [],
        }
    for event in events.itertuples():
        if not event.core_arrival_window or pd.isna(event.tag_full_label) or event.service_date < REFERENCE_END:
            continue
        cohort = "train_apr_jun" if event.split == "train" else event.split
        result = counters[cohort]
        label = "full" if event.tag_full_label == 1 else "nonfull"
        result[f"observed_{label}"] += 1
        original = traces[event.event_id]
        matched_caps = set()
        for last_stop in stops:
            if not 7 <= last_stop <= 11 or original[last_stop].seats is None:
                continue
            masked = {
                stop: (value if stop <= last_stop else StopTrace(None, None, value.dwell_seconds, NO_TAG))
                for stop, value in original.items()
            }
            evidence = project_depletion(masked, stops, medians)
            for cap in (CHECK_CAPS if cohort == "train_apr_jun" else (None,)):
                if trend_status(evidence, event.same_trip_stop_14_seats, cap) == "trend_full":
                    matched_caps.add(str(cap) if cap is not None else "projection_only")
                    if cap is None and label == "nonfull" and len(result["nonfull_examples"]) < 3:
                        example = {"date": event.service_date.isoformat(), "last_station": last_stop,
                                   "last_seats": evidence["last_seats"], "observed_target_seats": int(event.tag_seats)}
                        if example not in result["nonfull_examples"]:
                            result["nonfull_examples"].append(example)
        for cap in matched_caps:
            result["caps"][cap][label] += 1
    return counters
