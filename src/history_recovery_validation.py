"""Fixed-cohort comparisons and masked checks for historical recovery."""

from collections import defaultdict
from statistics import median

import pandas as pd

from .audit_bus_history import MORNING_END, in_morning
from .prepare_bus_history import KST, TARGET_SEQUENCE, at_kst, split_for_day

KEY = ["event_id", "prediction_station_seq"]
TRAINING_CONDITIONS = {
    "existing_observed": ("legacy_seat_ready", False),
    "improved_observed": ("improved_seat_ready", False),
    "existing_observed_inferred": ("legacy_seat_ready", True),
    "improved_observed_inferred": ("improved_seat_ready", True),
}
TIME_METHODS = ("arrival_plus_dwell_median", "next_arrival_minus_travel_median", "interpolated_neighbors")
ABLATIONS = {
    "existing": "legacy_seat_ready",
    "seats_only": "seats_only_ready",
    "time_only": "time_only_ready",
    "trip_only": "trip_only_ready",
    "all": "improved_seat_ready",
}


def masked_trip_checks(day, view, legacy):
    """Mask the first exact stop support and check against two later independent stops."""
    from .history_recovery import ApproachEvidence

    scenarios = []
    raw = [row.copy() for row in view.raw]
    exact = view._exact_links(MORNING_END - 1, max(view.distances))
    for col, witness_tags in exact.items():
        truth = legacy.vehicle(col)
        if truth is None or {tag[2] for tag in witness_tags} != {truth}:
            continue
        stops = sorted({seq for _, seq, _, _ in witness_tags})
        if len(stops) < 2:
            continue
        first, second = stops[:2]
        cutoff = view.clocks(col, second)[1]
        arrivals = legacy.slots[TARGET_SEQUENCE][1]
        if cutoff is None or not in_morning(arrivals[col]) or cutoff >= arrivals[col]:
            continue
        later = {seq for seq, timestamp in legacy.timed_support[col][truth]
                 if second < seq and cutoff < timestamp}
        if len(later) >= 2:
            scenarios.append((col, first, second, cutoff, truth))

    rows = []
    station_ids = {str(seq): seq for seq in view.distances}
    tags = {(str(seq), seq, vehicle, t, seats) for t, seq, vehicle, seats in view.tags}
    for col, first, second, cutoff, truth in scenarios:
        # One masked run per replay. Other runs remain available as competitors.
        masked_raw = list(raw)
        masked_raw[col] = raw[col].copy()
        masked_raw[col][first] = ("", raw[col][first][1])
        masked = ApproachEvidence(masked_raw, tags, view.distances, station_ids)
        strict, _, _, _ = masked._view(col, second, cutoff, False)
        improved, method, _, _ = masked._view(col, second, cutoff)
        rows.append({
            "scenario": "first_exact_window_missing",
            "service_date": day, "split": split_for_day(day), "masked_station_seq": first,
            "prediction_station_seq": second, "prediction_time": at_kst(day, cutoff),
            "strict_linked": strict is not None, "strict_match": strict == truth,
            "expanded_linked": improved is not None, "expanded_match": improved == truth,
            "expanded_method": method,
        })
        current = sorted((time, seats) for time, seq, vehicle, seats in exact[col]
                         if seq == second and vehicle == truth and seats is not None)
        if not current or len(current) != len({t for t, _ in current}):
            continue
        # Each run tests one incomplete-current pattern. Earlier exact support
        # stays visible, while this stop's direct tag is held back as the reference.
        arrival, departure = raw[col][second]
        case = "current_arrival_missing" if col % 2 else "current_departure_missing"
        reference_time, reference_seats = current[-1]
        if case == "current_arrival_missing":
            masked_raw[col] = {**raw[col], second: ("", departure)}
        else:
            masked_raw[col] = {**raw[col], second: (arrival, "")}
            cutoff = reference_time
        masked = ApproachEvidence(masked_raw, tags, view.distances, station_ids)
        vehicle, method, points, modes = masked._view(col, second, cutoff)
        recovered = points.get(second, [])
        latest = recovered[-1] if recovered else None
        rows.append({
            "scenario": case, "service_date": day, "split": split_for_day(day),
            "masked_station_seq": second, "prediction_station_seq": second, "prediction_time": at_kst(day, cutoff),
            "expanded_linked": vehicle is not None, "expanded_match": vehicle == truth, "expanded_method": method,
            "bounded_tag_source": modes.get((second, latest[0])) if latest else None,
            "bounded_tag_recovered": latest is not None,
            "bounded_tag_match": vehicle == truth and latest == (reference_time, reference_seats),
        })
    return rows


def parse_kst(frame, columns):
    for field in columns:
        frame[field] = pd.to_datetime(frame[field], utc=True).dt.tz_convert(KST)


def fit_time_profiles(audit):
    """Compute per-stop medians from earlier train days and freeze them after June."""
    working = audit.loc[audit["split"].eq("train")].copy()
    working["dwell"] = (working["raw_departure_at"] - working["raw_arrival_at"]).dt.total_seconds()
    working["travel"] = (working["next_arrival_at"] - working["raw_departure_at"]).dt.total_seconds()
    working = working.loc[working["raw_departure_at"].notna()]
    working["day"] = working["raw_departure_at"].dt.date
    samples = defaultdict(list)
    profiles = {}
    for day, rows in working.groupby("day", sort=True):
        profiles[day] = {key: median(values) for key, values in samples.items() if len(values) >= 20}
        for row in rows.itertuples():
            for metric, value, upper in (("dwell", row.dwell, 600), ("travel", row.travel, 900)):
                if 0 <= value <= upper:
                    samples[row.prediction_station_seq, metric].append(value)
    frozen = {key: median(values) for key, values in samples.items() if len(values) >= 20}
    return profiles, frozen


def departure_estimates(frame, profiles, frozen):
    result = frame.copy()
    for metric in ("dwell", "travel"):
        values = [
            (profiles.get(day, {}) if split == "train" else frozen).get((seq, metric))
            for day, split, seq in zip(result["service_date"], result["split"], result["prediction_station_seq"])
        ]
        result[metric] = pd.to_timedelta(values, unit="s")
    start = result["raw_arrival_at"]
    previous = result["prior_departure_at"]
    following = result["next_arrival_at"]
    tag = result["posthoc_bounded_tag_at"]
    # A future departure estimate uses a past arrival. The post-trip estimates can
    # use a following arrival and are never passed to the candidate generator.
    result[TIME_METHODS[0]] = start + result["dwell"]
    result[TIME_METHODS[1]] = following - result["travel"]
    result[TIME_METHODS[2]] = previous + (following - previous) / 2
    result["causal_estimate"] = result[TIME_METHODS[0]].where(previous.isna() | start.ge(previous))
    low = pd.concat([start, previous, tag], axis=1).max(axis=1)
    witnessed_stop = start.notna() | tag.notna()
    for method in TIME_METHODS:
        estimate = result[method]
        result[method] = estimate.where(witnessed_stop & estimate.ge(low)
                                        & (following.isna() | estimate.le(following)))
    return result.drop(columns=["dwell", "travel"])


def time_error(values):
    return {
        "restored": int(values.count()),
        "median_absolute_seconds": float(values.median()) if values.count() else None,
        "p90_absolute_seconds": float(values.quantile(0.90)) if values.count() else None,
        "within_30_seconds": float(values.dropna().le(30).mean()) if values.count() else None,
    }


def departure_audit(audit, causal):
    profiles, frozen = fit_time_profiles(audit)
    frame = departure_estimates(audit, profiles, frozen)
    has_truth = frame["raw_departure_at"].notna() & frame["raw_arrival_at"].notna()
    masked_input = audit.loc[has_truth].copy()
    masked_input["posthoc_bounded_tag_at"] = masked_input["posthoc_tag_for_departure_mask_at"]
    masked_estimates = departure_estimates(masked_input, profiles, frozen)
    masks = masked_estimates[KEY + ["split", "raw_departure_at", *TIME_METHODS, "causal_estimate"]].copy()
    masks = masks.rename(columns={"raw_departure_at": "held_out_departure_at"})
    for method in (*TIME_METHODS, "causal_estimate"):
        masks[f"{method}_absolute_seconds"] = (masks[method] - masks["held_out_departure_at"]).abs().dt.total_seconds()
    # Choose the order on July-August only. Coverage breaks equal-MAE ties.
    scores = {}
    for split, group in masks.groupby("split", sort=False):
        scores[split] = {
            method: time_error(group[f"{method}_absolute_seconds"]) for method in (*TIME_METHODS, "causal_estimate")
        }
        common = group.loc[group[list(TIME_METHODS)].notna().all(axis=1)]
        scores[split]["time_methods_common"] = {
            method: time_error(common[f"{method}_absolute_seconds"]) for method in TIME_METHODS
        }
        scores[split]["eligible_masked_rows"] = len(group)
    validation = scores.get("validation", {})
    ranked = sorted(TIME_METHODS, key=lambda method: (
        validation.get(method, {}).get("median_absolute_seconds") is None,
        validation.get(method, {}).get("median_absolute_seconds") or 0,
        -validation.get(method, {}).get("restored", 0),
    ))
    frame["restored_departure_at"] = frame["raw_departure_at"].where(
        frame["legacy_input_missing_reason"].eq("departure_time_unavailable")
        & frame["raw_departure_at"].lt(frame["target_raw_arrival_at"])
        & ~frame["raw_departure_out_of_order"] & ~frame["raw_arrival_after_departure"],
    )
    frame["departure_recovery_method"] = pd.Series(pd.NA, index=frame.index, dtype="string")
    frame.loc[frame["restored_departure_at"].notna(), "departure_recovery_method"] = "recorded_departure_recovered"
    frame["departure_recovery_evidence_at"] = frame["restored_departure_at"]
    missing = frame["raw_departure_at"].isna()
    for method in ranked:
        use = (missing & frame["restored_departure_at"].isna() & frame[method].notna()
               & frame[method].lt(frame["target_raw_arrival_at"]))
        frame.loc[use, "restored_departure_at"] = frame.loc[use, method]
        frame.loc[use, "departure_recovery_method"] = method
        frame.loc[use, "departure_recovery_evidence_at"] = frame.loc[use, [
            "raw_arrival_at", "prior_departure_at", "next_arrival_at", "posthoc_bounded_tag_at",
        ]].max(axis=1)
    frame["departure_recovery_point_in_time"] = frame["departure_recovery_method"].eq(
        "recorded_departure_recovered",
    ).fillna(False)
    frame["departure_recovery_later_evidence_used"] = (
        frame["restored_departure_at"].notna() & ~frame["departure_recovery_point_in_time"]
    )
    # Add only the arrival-side estimate to the point-in-time export. The estimate
    # itself is never used to select a tag or create a candidate.
    profile_values = [
        (profiles.get(day, {}) if split == "train" else frozen).get((seq, "dwell"))
        for day, split, seq in zip(causal["service_date"], causal["split"], causal["prediction_station_seq"])
    ]
    causal["estimated_departure_at_asof"] = (
        causal["arrival_at_asof"] + pd.to_timedelta(profile_values, unit="s")
    ).where(causal["departure_at_asof"].isna())
    causal["departure_estimate_available_at"] = causal["arrival_at_asof"].where(
        causal["estimated_departure_at_asof"].notna(),
    )
    table = [{"station_seq": seq, "metric": metric, "median_seconds": seconds}
             for (seq, metric), seconds in sorted(frozen.items())]
    return frame, masks, {"train_profile": table, "validation_order": ranked, "masked": scores}


def select_fixed(baseline, audit, causal):
    """Compare at the original departure when present, else at the first witnessed event."""
    keys = baseline.merge(audit[KEY + ["raw_departure_at", "target_raw_arrival_at"]],
                          on=KEY, validate="one_to_one")
    options = causal.merge(keys[KEY + ["legacy_prediction_time", "raw_departure_at", "target_raw_arrival_at"]],
                           on=KEY, validate="many_to_one")
    # This is retrospective matching of the predeclared evaluation cohort. The
    # standalone causal stream above this step contains the same events without target data.
    options = options.loc[options["prediction_time"].lt(options["target_raw_arrival_at"])].copy()
    options["at_legacy_time"] = options["prediction_time"].eq(options["legacy_prediction_time"])
    options["at_recovered_record"] = options["legacy_prediction_time"].isna() & options["prediction_time"].eq(
        options["raw_departure_at"],
    ) & options["snapshot_kind"].eq("departure_record")
    options = options.loc[options["at_legacy_time"] | options["legacy_prediction_time"].isna()]
    selected = options.sort_values(["at_recovered_record", "prediction_time"], ascending=[False, True]).drop_duplicates(KEY)
    return baseline.merge(
        selected.drop(columns=["legacy_prediction_time", "raw_departure_at", "target_raw_arrival_at", "split"]),
        on=KEY, how="left", validate="one_to_one",
    )


def link_metrics(frame):
    summary = {}
    if frame.empty:
        return summary
    primary = frame.loc[frame["scenario"].eq("first_exact_window_missing")]
    for split, group in primary.groupby("split"):
        counts = {"masked_runs": len(group)}
        for method in ("strict", "expanded"):
            linked = int(group[f"{method}_linked"].sum())
            match = int(group[f"{method}_match"].sum())
            counts[method] = {"linked": linked, "match": match, "mismatch": linked - match,
                              "match_rate": match / linked if linked else None}
        summary[split] = counts
    bounded = frame.loc[frame["scenario"].ne("first_exact_window_missing")]
    summary["bounded_current_tag"] = {}
    for (split, scenario), group in bounded.groupby(["split", "scenario"]):
        recovered = int(group["bounded_tag_recovered"].sum())
        match = int(group["bounded_tag_match"].sum())
        summary["bounded_current_tag"].setdefault(split, {})[scenario] = {
            "masked_runs": len(group), "recovered_tags": recovered, "matching_tags": match,
            "wrong_tags": recovered - match, "match_rate": match / recovered if recovered else None,
        }
    return summary


def seat_mask_checks(fixed):
    """Hide disjoint observed blocks of one or two stops; include 0-seat anchors."""
    cases = []
    source = fixed.sort_values(KEY)
    for event_id, rows in source.groupby("event_id", sort=False):
        rows = list(rows.itertuples())
        starts = sorted(range(len(rows) - 1), key=lambda i: (
            pd.isna(rows[i].legacy_current_seats) or rows[i].legacy_current_seats != 0, i,
        ))
        occupied = set()
        for start in starts:
            anchor = rows[start]
            if start in occupied or pd.isna(anchor.legacy_current_seats):
                continue
            length = 1 + (start + int(event_id.split(":")[-1])) % 2
            end = start + length
            if end >= len(rows) or occupied.intersection(range(start, end + 1)):
                continue
            hidden = rows[start + 1:end + 1]
            if any(pd.isna(row.legacy_current_seats) for row in hidden):
                continue
            observed = rows[end + 1] if end + 1 < len(rows) else None
            if observed is not None and (end + 1 in occupied or pd.isna(observed.legacy_current_seats)):
                observed = None
            episode = f"{event_id}:{anchor.prediction_station_seq}"
            occupied.update(range(start, end + 1 + (observed is not None)))
            for row in [anchor, *hidden] + ([observed] if observed is not None else []):
                withheld = row in hidden
                cases.append({
                    "event_id": event_id, "episode": episode, "split": anchor.split,
                    "prediction_station_seq": row.prediction_station_seq, "masked_length": length,
                    "mask_role": "masked" if withheld else "anchor" if row is anchor else "resume",
                    "seat_truth": row.legacy_current_seats, "anchor_seats": anchor.legacy_current_seats,
                    "seat_input": None if withheld else row.legacy_current_seats,
                    "seconds_since_anchor": (row.legacy_prediction_time - anchor.legacy_feature_observed_at).total_seconds(),
                    "stops_since_anchor": anchor.legacy_stops_left - row.legacy_stops_left,
                })
    frame = pd.DataFrame(cases)
    if frame.empty:
        return frame, {}
    frame["seat_restored"] = frame.groupby("episode", sort=False)["seat_input"].ffill().astype("Int64")
    frame["anchor_class"] = frame["anchor_seats"].map(lambda seats: "zero" if seats == 0 else "positive")
    frame["elapsed_band"] = pd.cut(frame["seconds_since_anchor"], [-1, 60, 180, 300, float("inf")],
                                   labels=["0–60", "61–180", "181–300", "301+"])
    frame["absolute_error"] = frame["seat_restored"].sub(frame["seat_truth"]).abs()
    frame["full_agrees"] = frame["seat_truth"].eq(0).eq(frame["seat_restored"].eq(0))
    masked = frame.loc[frame["mask_role"].eq("masked")]
    resume_positive = frame.loc[frame["mask_role"].eq("resume") & frame["anchor_seats"].eq(0)
                                & frame["seat_truth"].gt(0)]
    patterns = {}
    for keys in (["split"], ["split", "anchor_class", "masked_length"],
                 ["split", "anchor_class", "elapsed_band"], ["split", "anchor_class", "stops_since_anchor"]):
        patterns["/".join(keys)] = []
        for values, rows in masked.groupby(keys, observed=True):
            patterns["/".join(keys)].append({
                **{key: int(value) if key in ("masked_length", "stops_since_anchor") else str(value)
                   for key, value in zip(keys, values)}, "rows": len(rows), "runs": rows["event_id"].nunique(),
                "exact_match_rate": float(rows["absolute_error"].eq(0).mean()),
                "seat_mae": float(rows["absolute_error"].mean()),
                "full_agreement_rate": float(rows["full_agrees"].mean()),
                "true_zero_rows": int(rows["seat_truth"].eq(0).sum()),
            })
    patterns["zero_to_new_positive"] = {
        split: {"rows": len(group), "correct_replacement": int(group["absolute_error"].eq(0).sum())}
        for split, group in resume_positive.groupby("split")
    }
    return frame, patterns


def build_outputs(baseline, events, causal, audit, prefix_labels, link_checks):
    baseline = baseline.rename(columns={col: f"legacy_{col}" for col in baseline if col not in KEY + ["split"]})
    parse_kst(baseline, ["legacy_prediction_time", "legacy_feature_observed_at", "legacy_previous_observed_at"])
    parse_kst(audit, ["raw_arrival_at", "raw_departure_at", "prior_departure_at", "next_arrival_at",
                      "posthoc_bounded_tag_at", "posthoc_tag_for_departure_mask_at"])
    labels = events[["event_id", "split", "tag_full_label", "inferred_full", "inferred_full_e", "label_source",
                     "candidate_c", "candidate_d", "eval_observed", "service_date", "last_pre_target_seats",
                     "core_arrival_window"]].merge(prefix_labels, on=["event_id", "split"], validate="one_to_one")
    labels["expanded_inferred_full"] = labels["inferred_full"].astype("Int64").where(
        ~labels["old_d_contradicted_by_later_positive"],
    )
    additional = (labels["core_arrival_window"] & labels["tag_full_label"].isna()
                  & labels["expanded_inferred_full"].isna() & labels["new_zero_evidence"])
    labels.loc[additional, "expanded_inferred_full"] = 1
    # Direct labels always win, and all validation/test labels remain direct-only.
    labels["training_label"] = labels["tag_full_label"].fillna(labels["expanded_inferred_full"]).astype("Int64").where(
        labels["split"].eq("train"),
    )
    labels["training_label_source"] = labels["label_source"].where(labels["tag_full_label"].notna(), "unknown")
    labels.loc[labels["inferred_full"].notna() & labels["expanded_inferred_full"].notna(),
               "training_label_source"] = "inferred_d"
    labels.loc[additional, "training_label_source"] = "inferred_prefix_zero"
    labels.loc[~labels["split"].eq("train"), "training_label_source"] = pd.NA
    labels["observed_eval_label"] = labels["tag_full_label"].astype("Int64").where(labels["eval_observed"])
    audit = audit.merge(baseline[KEY + ["legacy_input_missing_reason"]], on=KEY, validate="one_to_one")
    audit = audit.merge(labels[["event_id", "service_date", "target_raw_arrival_at"]], on="event_id", validate="many_to_one")
    audit["service_date"] = pd.to_datetime(audit["service_date"]).dt.date
    audit, clock_masks, clock_summary = departure_audit(audit, causal)
    fixed = select_fixed(baseline, audit, causal)
    fixed = fixed.merge(audit[KEY + ["clock_status", "posthoc_vehicle_token"]], on=KEY, validate="one_to_one")
    fixed = fixed.drop(columns="service_date").merge(
        labels.drop(columns="target_raw_arrival_at"), on=["event_id", "split"], validate="many_to_one",
    )
    fixed["stops_left"] = fixed["legacy_stops_left"]
    fixed["legacy_seat_ready"] = fixed["legacy_current_seats"].notna()
    fixed["seats_only_ready"] = fixed["legacy_seat_ready"] | fixed["legacy_previous_seats"].notna()
    missing_departure = fixed["legacy_input_missing_reason"].eq("departure_time_unavailable")
    fixed["time_only_ready"] = fixed["legacy_seat_ready"] | (missing_departure & fixed["strict_current_seats"].notna())
    fixed["trip_only_ready"] = fixed["legacy_seat_ready"] | (
        ~missing_departure & fixed["direct_current_seats"].notna()
    )
    fixed["improved_seat_ready"] = fixed["improved_current_seats"].notna()
    fixed["fixed_input_status"] = "seat_input_ready"
    fixed.loc[~fixed["improved_seat_ready"], "fixed_input_status"] = "linked_no_valid_seat"
    no_vehicle = fixed["snapshot_id"].notna() & fixed["vehicle_token"].isna()
    fixed.loc[no_vehicle, "fixed_input_status"] = fixed.loc[no_vehicle, "trip_link_method"]
    fixed.loc[fixed["snapshot_id"].isna(), "fixed_input_status"] = "no_evidenced_pre_target_candidate"
    train = fixed["split"].eq("train")
    fixed["has_evidenced_candidate"] = fixed["snapshot_id"].notna()
    fixed["train_labeled_partial_input"] = (
        train & fixed["training_label"].notna() & fixed["has_evidenced_candidate"] & ~fixed["improved_seat_ready"]
    )
    for condition, (field, inferred) in TRAINING_CONDITIONS.items():
        label = fixed["training_label"] if inferred else fixed["tag_full_label"]
        fixed[f"train_{condition}"] = train & fixed[field] & label.notna()
    masks, seat_checks = seat_mask_checks(fixed)
    snapshot_keys = causal[KEY].merge(baseline[KEY], on=KEY, how="left", indicator=True)
    cohort = causal.assign(
        existing_step4_key=snapshot_keys["_merge"].eq("both").to_numpy(),
        selected_for_fixed_comparison=causal["snapshot_id"].isin(set(fixed["snapshot_id"].dropna())),
    )
    segments = movement_segments(causal, labels)
    summary = counts(fixed, labels, audit, cohort, segments)
    summary["departure_masks"] = clock_summary
    summary["trip_masks"] = link_metrics(link_checks)
    summary["seat_masks"] = seat_checks
    summary["legacy_d_mask_target_observed"] = {
        split: {
            "labeled_runs": len(group),
            "eligible_pre_target_zero_runs": int(group["last_pre_target_seats"].eq(0).sum()),
        } for split, group in labels.loc[labels["core_arrival_window"] & labels["tag_full_label"].notna()].groupby("split")
    }
    return {
        "causal_snapshots": causal, "fixed_inputs": fixed, "event_labels": labels,
        "restoration_audit": audit, "movement_segments": segments,
        "masked_seats": masks, "masked_departures": clock_masks, "masked_trip_links": link_checks,
    }, summary


def movement_segments(causal, labels):
    columns = KEY + ["snapshot_id", "vehicle_token", "prediction_time", "information_available_at",
                     "improved_current_seats", "last_direct_tag_at", "last_direct_station_seq",
                     "stops_since_last_direct", "seat_source"]
    departures = causal.loc[causal["snapshot_kind"].eq("departure_record"), columns].copy()
    # End is audit metadata. The movement snapshot exists at the departure even
    # if the next arrival is missing later. Stops without known endpoints are censored.
    next_arrivals = causal.loc[causal["snapshot_kind"].isin(("arrival_record", "departure_record"))
                               & causal["arrival_at_asof"].notna(),
                               ["event_id", "prediction_station_seq", "arrival_at_asof"]].drop_duplicates()
    next_arrivals["prediction_station_seq"] = next_arrivals["prediction_station_seq"].replace({3: 1}).where(
        next_arrivals["prediction_station_seq"].eq(3), next_arrivals["prediction_station_seq"] - 1)
    next_arrivals = next_arrivals.rename(columns={"arrival_at_asof": "end_observed_at"})
    target = labels[["event_id", "target_raw_arrival_at"]].rename(
        columns={"target_raw_arrival_at": "end_observed_at"},
    ).assign(prediction_station_seq=TARGET_SEQUENCE - 1)
    next_arrivals = pd.concat([next_arrivals, target], ignore_index=True)
    departures = departures.merge(next_arrivals, on=KEY, how="left", validate="many_to_one")
    departures["end_observed_at"] = departures["end_observed_at"].where(
        departures["end_observed_at"].ge(departures["prediction_time"]),
    )
    departures["end_available_at"] = departures["end_observed_at"]
    departures["right_censored"] = departures["end_observed_at"].isna()
    departures["movement_seat_held"] = departures["improved_current_seats"].notna()
    departures["movement_seat_state"] = "unknown"
    departures.loc[departures["movement_seat_held"], "movement_seat_state"] = "held_between_stops"
    departures["count_as_independent_observation"] = False
    return departures


def rows_runs(frame, mask):
    return {"rows": int(mask.sum()), "runs": frame.loc[mask, "event_id"].nunique()}


def value_counts(series):
    return {str(key): int(value) for key, value in series.fillna("unknown").value_counts().items()}


def counts(fixed, labels, audit, causal, segments):
    summary = {"fixed_cohort": {}, "training": {}, "labels": {}, "new_candidates": {}}
    for split, group in fixed.groupby("split"):
        ready = group["legacy_seat_ready"]
        methods = {}
        for name, field in ABLATIONS.items():
            use = group[field]
            methods[name] = {
                **rows_runs(group, use), "common": rows_runs(group, ready & use),
                "new": rows_runs(group, ~ready & use), "lost": rows_runs(group, ready & ~use),
            }
        cohorts = {}
        for reason, block in group.groupby("legacy_input_missing_reason", dropna=False):
            use = block["improved_seat_ready"]
            cohorts["previously_available" if pd.isna(reason) else reason] = {
                "rows": len(block), "improved_seat_ready": int(use.sum()),
                "status": value_counts(block["fixed_input_status"]),
            }
        subset = audit.loc[audit["split"].eq(split)]
        time_missing = subset.loc[subset["legacy_input_missing_reason"].eq("departure_time_unavailable")]
        trip_missing = group["legacy_input_missing_reason"].eq("trip_unlinked_at_prediction")
        newly_linked = trip_missing & group["vehicle_token"].notna()
        reference = newly_linked & group["posthoc_vehicle_token"].notna()
        forward = group["seat_source"].eq("forward_filled_after_stop")
        summary["fixed_cohort"][split] = {
            "candidate_rows": len(group), "candidate_runs": group["event_id"].nunique(),
            "ablations": methods, "by_legacy_reason": cohorts,
            "time_missing_raw_clock_status": value_counts(time_missing["clock_status"]),
            "time_missing_both_neighbors": int((time_missing["prior_departure_at"].notna()
                                                & time_missing["next_arrival_at"].notna()).sum()),
            "time_missing_with_bounded_tags": int(time_missing["posthoc_bounded_tag_count"].gt(0).sum()),
            "time_missing_without_candidate_by_stop": value_counts(group.loc[
                group["legacy_input_missing_reason"].eq("departure_time_unavailable")
                & ~group["has_evidenced_candidate"], "prediction_station_seq"
            ]),
            "nonclock_departure_markers": value_counts(time_missing["raw_departure_marker"].dropna()),
            "clock_missing_before_first_recorded_position": rows_runs(
                time_missing, time_missing["before_first_report_position"],
            ),
            "clock_missing_with_midroute_dispatch_marker": rows_runs(
                time_missing, time_missing["midroute_dispatch_marked"],
            ),
            "raw_clock_reversals": {
                "arrival_after_departure": int(time_missing["raw_arrival_after_departure"].sum()),
                "departure_out_of_order": int(time_missing["raw_departure_out_of_order"].sum()),
            },
            "departure_restoration": value_counts(subset["departure_recovery_method"]),
            "recovered_time_anchors": rows_runs(group, missing_time_available(group)),
            "trip_missing_legacy_detail": value_counts(subset.loc[
                subset["legacy_input_missing_reason"].eq("trip_unlinked_at_prediction"), "legacy_link_detail"]),
            "additional_trip_links": rows_runs(group, newly_linked),
            "additional_links_with_posthoc_reference": int(reference.sum()),
            "additional_links_matching_reference": int((reference & group["vehicle_token"].eq(
                group["posthoc_vehicle_token"])).sum()),
            "seat_forward_filled": rows_runs(group, forward),
            "seat_forward_filled_zero": rows_runs(group, forward & group["improved_current_seats"].eq(0).fillna(False)),
            "zero_carry_by_passed_stop_opportunities": value_counts(group.loc[
                forward & group["improved_current_seats"].eq(0).fillna(False), "stops_since_last_direct"
            ]),
            "seat_inputs_unavailable": rows_runs(group, ~group["improved_seat_ready"]),
            "labeled_partial_train_inputs": rows_runs(group, group["train_labeled_partial_input"]),
        }
    train = fixed.loc[fixed["split"].eq("train")]
    for condition, (_, inferred) in TRAINING_CONDITIONS.items():
        use = train[f"train_{condition}"]
        direct = use & train["tag_full_label"].notna()
        inferred_rows = use & ~direct
        reference = (train[f"train_existing_observed{'_inferred' if inferred else ''}"])
        summary["training"][condition] = {
            **rows_runs(train, use), "direct": rows_runs(train, direct),
            "direct_full": rows_runs(train, direct & train["tag_full_label"].eq(1)),
            "inferred": rows_runs(train, inferred_rows), "common": rows_runs(train, use & reference),
            "new": rows_runs(train, use & ~reference), "lost": rows_runs(train, reference & ~use),
        }
    for split, group in labels.loc[labels["core_arrival_window"]].groupby("split"):
        summary["labels"][split] = {
            "core_runs": len(group), "observed": int(group["tag_full_label"].notna().sum()),
            "observed_full": int(group["tag_full_label"].eq(1).sum()), "old_d": int(group["candidate_d"].sum()),
            "old_d_previous_stop": int(group["candidate_c"].sum()),
            "old_e": int(group["inferred_full_e"].notna().sum()),
            "improved_d": int(group["expanded_inferred_full"].notna().sum()),
            "unlabeled": int((group["tag_full_label"].isna() & group["expanded_inferred_full"].isna()).sum()),
        }
    for split, group in causal.groupby("split"):
        summary["new_candidates"][split] = {
            "same_step4_key_extra_time": rows_runs(group, group["existing_step4_key"]
                                                   & ~group["selected_for_fixed_comparison"]),
            "outside_step4_key": rows_runs(group, ~group["existing_step4_key"]),
        }
    summary["movement_segments"] = {
        "segments": len(segments), "with_seats": int(segments["movement_seat_held"].sum()),
        "with_end": int(segments["end_observed_at"].notna().sum()),
        "independent_observation_rows_added": 0,
    }
    return summary


def missing_time_available(frame):
    return frame["legacy_prediction_time"].isna() & frame["prediction_time"].notna()
