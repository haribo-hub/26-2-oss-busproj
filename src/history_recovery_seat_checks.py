"""Recheck archived seat masks and keep transit observations separate from stop estimates."""

from collections import Counter, defaultdict
from datetime import timedelta
import json
from statistics import median
from zipfile import ZipFile

import pandas as pd

from .history_recovery import KEY
from .live_bus_features import api_number, parse_time, read_response, record_time
from .prepare_bus_history import KST, ROUTE_ID, TARGET_SEQUENCE

MAX_LEARNED_GAP = 3
MIN_PROFILE_PAIRS = 20
POLL_GAP = timedelta(seconds=95)


def recheck_seat_masks(fixed, episodes):
    """Verify the original keys and implement the anchored carry independently of ffill."""
    source_columns = KEY + ["legacy_current_seats", "legacy_feature_observed_at", "legacy_prediction_time",
                            "legacy_stops_left", "service_date"]
    source = fixed[source_columns]
    rows = episodes.merge(source, on=KEY, validate="one_to_one")
    if len(rows) != len(episodes) or not rows["seat_truth"].eq(rows["legacy_current_seats"]).all():
        raise ValueError("좌석 가림 대상과 STEP 4의 운행·정류장·원본 좌석이 일치하지 않습니다.")
    anchors = rows.loc[rows["mask_role"].eq("anchor"), [
        "episode", "event_id", "split", "seat_truth", "legacy_feature_observed_at", "legacy_stops_left",
        "prediction_station_seq",
    ]].rename(columns={"seat_truth": "checked_anchor_seats", "legacy_feature_observed_at": "anchor_tag_at",
                       "legacy_stops_left": "anchor_stops_left", "prediction_station_seq": "anchor_station_seq"})
    masked = rows.loc[rows["mask_role"].eq("masked")].merge(
        anchors, on=["episode", "event_id", "split"], validate="many_to_one",
    )
    for field in ("anchor_tag_at", "legacy_feature_observed_at", "legacy_prediction_time"):
        masked[field] = pd.to_datetime(masked[field], utc=True)
    elapsed = (masked["legacy_prediction_time"] - masked["anchor_tag_at"]).dt.total_seconds()
    stop_gap = masked["anchor_stops_left"] - masked["legacy_stops_left"]
    if not (
        masked["seat_input"].isna().all()
        and masked["anchor_tag_at"].lt(masked["legacy_feature_observed_at"]).all()
        and masked["legacy_feature_observed_at"].le(masked["legacy_prediction_time"]).all()
        and masked["anchor_station_seq"].lt(masked["prediction_station_seq"]).all()
        and elapsed.eq(masked["seconds_since_anchor"]).all()
        and stop_gap.eq(masked["stops_since_anchor"]).all()
        and masked["seat_restored"].eq(masked["checked_anchor_seats"]).all()
    ):
        raise ValueError("가림 실험의 시각·정류장 순서 또는 전방 채움 결과를 재현하지 못했습니다.")
    masked["signed_truth_change"] = masked["seat_truth"] - masked["checked_anchor_seats"]
    return masked


def observed_pairs(fixed):
    """Compare distinct, time-ordered, directly tagged positions within one trip."""
    direct = fixed.loc[fixed["legacy_current_seats"].notna()].sort_values(KEY)
    group = direct.groupby("event_id", sort=False)
    pairs = []
    for shift in range(1, MAX_LEARNED_GAP + 1):
        source = group[["legacy_current_seats", "legacy_feature_observed_at", "legacy_stops_left"]].shift(shift)
        pair = direct[KEY + ["service_date", "split", "legacy_current_seats", "legacy_feature_observed_at"]].copy()
        pair["stops_since_anchor"] = source["legacy_stops_left"] - direct["legacy_stops_left"]
        pair["checked_anchor_seats"] = source["legacy_current_seats"]
        pair["anchor_tag_at"] = source["legacy_feature_observed_at"]
        pair["seat_truth"] = pair["legacy_current_seats"]
        before = pd.to_datetime(pair["anchor_tag_at"], utc=True)
        after = pd.to_datetime(pair["legacy_feature_observed_at"], utc=True)
        pairs.append(pair.loc[pair["stops_since_anchor"].between(1, MAX_LEARNED_GAP) & before.lt(after)])
    return pd.concat(pairs, ignore_index=True)


def fit_seat_loss(pairs):
    """Fit a signed stop-gap median using strictly earlier calendar dates for train rows."""
    train = pairs.loc[pairs["split"].eq("train") & pairs["checked_anchor_seats"].gt(0)].copy()
    train["loss"] = train["checked_anchor_seats"] - train["seat_truth"]
    samples = defaultdict(list)
    profiles = {}
    for date, rows in train.groupby("service_date", sort=True):
        profiles[date] = {k: median(v) for k, v in samples.items() if len(v) >= MIN_PROFILE_PAIRS}
        for row in rows.itertuples():
            samples[row.prediction_station_seq, int(row.stops_since_anchor)].append(row.loss)
    frozen = {k: median(v) for k, v in samples.items() if len(v) >= MIN_PROFILE_PAIRS}
    return profiles, frozen


def apply_seat_loss(frame, profiles, frozen):
    estimate = []
    for row in frame.itertuples():
        anchor = row.checked_anchor_seats
        if pd.isna(anchor):
            estimate.append(None)
            continue
        profile = profiles.get(row.service_date, {}) if row.split == "train" else frozen
        loss = profile.get((row.prediction_station_seq, row.stops_since_anchor))
        # An optional positive estimate never asserts a new zero. A real carried
        # zero stays zero. Absent learned support leaves the carry baseline.
        estimate.append(max(1, round(anchor - loss)) if anchor > 0 and loss is not None else int(anchor))
    return pd.Series(estimate, index=frame.index, dtype="Int64")


def seat_scores(truth, prediction):
    scored = truth.notna() & prediction.notna()
    truth, prediction = truth.loc[scored], prediction.loc[scored]
    if truth.empty:
        return {"scored": 0, "exact_matches": 0, "exact_rate": None, "mae": None,
                "median_absolute_error": None, "full_agreement_rate": None,
                "full_recovered_as_positive": 0, "positive_recovered_as_full": 0}
    error = (truth - prediction).abs()
    return {
        "scored": len(truth), "exact_matches": int(error.eq(0).sum()), "exact_rate": float(error.eq(0).mean()),
        "mae": float(error.mean()), "median_absolute_error": float(error.median()),
        "full_agreement_rate": float(truth.eq(0).eq(prediction.eq(0)).mean()),
        "full_recovered_as_positive": int((truth.eq(0) & prediction.gt(0)).sum()),
        "positive_recovered_as_full": int((truth.gt(0) & prediction.eq(0)).sum()),
    }


def grouped_scores(masked, method):
    """Report empty zero cohorts explicitly and do not pool different strata."""
    summary = {}
    for split, rows in masked.groupby("split"):
        compare = lambda subset: seat_scores(subset["seat_truth"], subset[method])
        patterns = {
            f"{sign}/{length}": compare(rows.loc[rows["anchor_class"].eq(sign) & rows["masked_length"].eq(length)])
            for sign in ("positive", "zero") for length in (1, 2)
        }
        elapsed = {str(band): compare(group) for band, group in
                   rows.groupby("elapsed_band", observed=False, dropna=False)}
        gaps = {str(gap): compare(group) for gap, group in rows.groupby("stops_since_anchor")}
        summary[split] = {"all": compare(rows), "patterns": patterns, "elapsed_seconds": elapsed, "stops": gaps}
    return summary


def validate_stop_seats(fixed, episodes):
    masked = recheck_seat_masks(fixed, episodes)
    pairs = observed_pairs(fixed)
    profiles, frozen = fit_seat_loss(pairs)
    masked["seat_positive_estimate"] = apply_seat_loss(masked, profiles, frozen)
    methods = {field: grouped_scores(masked, field) for field in ("seat_restored", "seat_positive_estimate")}
    choose = (
        methods["seat_positive_estimate"]["validation"]["all"]["mae"] < methods["seat_restored"]["validation"]["all"]["mae"]
    )
    adjacent = pairs.loc[pairs["stops_since_anchor"].eq(1)]
    summary = {
        "methods": methods,
        "selected_on_validation": "seat_positive_estimate" if choose else "seat_restored",
        "signed_change": {
            split: dict(Counter("decreased" if x < 0 else "unchanged" if x == 0 else "increased"
                                for x in rows["signed_truth_change"]))
            for split, rows in masked.groupby("split")
        },
        "all_observed_adjacent": {
            split: seat_scores(rows["seat_truth"], rows["checked_anchor_seats"])
            for split, rows in adjacent.groupby("split")
        },
        "all_observed_zero_anchor_by_gap": {
            split: {str(gap): int((rows["checked_anchor_seats"].eq(0)
                                    & rows["stops_since_anchor"].eq(gap)).sum())
                    for gap in range(1, MAX_LEARNED_GAP + 1)}
            for split, rows in pairs.groupby("split")
        },
        "frozen_profile_pairs_used": len(frozen),
    }
    return masked, summary, profiles, frozen if choose else {}


def audit_movement(archives, station_ids):
    """Compare the first two valid new server ticks in uninterrupted same-departure episodes."""
    checks = []
    for path in archives:
        with ZipFile(path) as archive:
            files = [name for name in archive.namelist() if "/6002/locations_" in name and name.endswith(".json")]
            frames = [json.loads(archive.read(name)) for name in files]
        states, vehicle_ids = {}, {}
        previous_query = None
        previous_positions = None
        for record in sorted(frames, key=record_time):
            at = record_time(record)
            if not 7 <= at.hour < 10:
                continue
            try:
                header, items = read_response(record, "busLocationList")
                query = parse_time(header["queryTime"], default_zone=KST)
            except (KeyError, TypeError, ValueError):
                states.clear()
                continue
            positions, conflicts = {}, set()
            for item in items:
                vehicle = api_number(item.get("vehId"))
                seq = api_number(item.get("stationSeq"))
                station = api_number(item.get("stationId"))
                state = api_number(item.get("stateCd"))
                seats = api_number(item.get("remainSeatCnt"))
                if str(item.get("routeId")) != ROUTE_ID or not vehicle or station_ids.get(str(station)) != seq:
                    continue
                position = (seq, state, seats)
                if vehicle in positions and positions[vehicle] != position:
                    conflicts.add(vehicle)
                positions[vehicle] = position
            if previous_query is not None and query <= previous_query:
                if query < previous_query or positions != previous_positions or conflicts:
                    states.clear()
                continue
            previous_query, previous_positions = query, positions
            next_states = {}
            for vehicle, (seq, state, seats) in positions.items():
                if vehicle in conflicts or state != 2 or seq is None or seq >= TARGET_SEQUENCE or seats is None:
                    continue
                vehicle_ids.setdefault(vehicle, f"vehicle_{len(vehicle_ids) + 1:03}")
                prior = states.get(vehicle)
                if prior is None or prior[0] != seq or not timedelta(0) < at - prior[1] <= POLL_GAP:
                    next_states[vehicle] = (seq, at, seats, False)
                    continue
                _, anchor_at, anchor, tested = prior
                if not tested:
                    checks.append({"date": at.date(), "vehicle_token": vehicle_ids[vehicle],
                                   "departure_seq": seq, "earlier_received_at": anchor_at, "later_received_at": at,
                                   "elapsed_seconds": (at - anchor_at).total_seconds(),
                                   "seat_estimate": anchor, "seat_truth": seats})
                next_states[vehicle] = (seq, at, seats, True)
            states = next_states
    table = pd.DataFrame(checks, columns=[
        "date", "vehicle_token", "departure_seq", "earlier_received_at", "later_received_at",
        "elapsed_seconds", "seat_estimate", "seat_truth",
    ])
    return table, {"all": seat_scores(table["seat_truth"], table["seat_estimate"]), **{
        key: seat_scores(table.loc[mask, "seat_truth"], table.loc[mask, "seat_estimate"])
        for key, mask in (("after_zero", table["seat_estimate"].eq(0)), ("after_positive", table["seat_estimate"].gt(0)))
    }}
