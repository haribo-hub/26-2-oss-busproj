"""Package the frozen A12 v2 outputs into B's narrow CSV schema."""

import argparse
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

import pandas as pd

DEFAULT_INPUT = Path("data/processed/6002/history_recovery_v2_2026_local")
DEFAULT_OUTPUT = Path("data/processed/6002/a12_b_handoff_local")
KEY = ["event_id", "prediction_station_seq"]
FEATURE_CONTEXT = [
    "event_id", "snapshot_id", "service_date", "split", "route_id", "direction",
    "prediction_station_seq", "stops_left", "prediction_time", "snapshot_kind",
    "arrival_at_asof", "departure_at_asof", "time_bucket", "weekday",
    "previous_valid_seats", "previous_valid_tag_at", "previous_valid_station_seq",
    "observed_seat_delta", "v2_seat_source", "v2_last_direct_tag_at",
    "v2_last_direct_station_seq", "v2_recovery_known_at", "v2_observation_age_seconds", "v2_stop_gap",
]
MISSING_COLUMNS = KEY + [
    "split", "primary_cause", "no_reported_departure", "both_report_clocks_missing",
    "arrival_without_departure", "departure_without_arrival", "stop_occurrence_unverified",
    "v1_anchor_exists_but_trip_identity_missing", "midroute_dispatch_marked", "raw_arrival_at",
    "raw_departure_at", "raw_departure_marker", "fixed_cutoff", "previous_actual_departure_at",
    "next_recorded_arrival_audit_only", "first_later_linked_tag_audit_only_at",
    "partial_existing_snapshot_id",
]
PARTIAL_COLUMNS = [
    "event_id", "split", "partial_existing_snapshot_id", "partial_last_known_position",
    "partial_last_valid_seats", "partial_evidence_at", "partial_last_direct_tag_at",
    "partial_last_direct_station_seq",
]
MASK_COLUMNS = [
    *KEY, "episode", "service_date", "split", "anchor_station_seq", "anchor_tag_at",
    "seconds_since_anchor", "stops_since_anchor", "masked_length", "seat_truth",
    "seat_restored", "seat_positive_estimate",
]


def comparison_inputs(fixed):
    """Two seat columns with identical support, and distinct label choices."""
    out = fixed[FEATURE_CONTEXT].copy()
    out["seats_ffill"] = fixed["v2_input_current_seats"].astype("Int64")
    out["seats_after_stop"] = fixed["v2_estimated_after_stop_seats"].fillna(out["seats_ffill"]).astype("Int64")
    out["after_stop_estimate_available"] = fixed["v2_estimated_after_stop_seats"].notna()
    out["label_observed"] = fixed["tag_full_label"].astype("Int64")
    out["label_train_observed_or_inferred"] = fixed["v2_training_label"].astype("Int64")
    out["label_train_inferred"] = out["label_train_observed_or_inferred"].where(out["label_observed"].isna())
    out["label_eval_observed"] = fixed["observed_eval_label"].astype("Int64")
    out["label_source_train"] = pd.Series(pd.NA, index=out.index, dtype="string")
    out.loc[out["label_train_observed_or_inferred"].notna(), "label_source_train"] = "observed_tag"
    out.loc[out["label_train_inferred"].notna(), "label_source_train"] = "inferred_last_zero"
    out["eligible_train_observed"] = fixed["v2_train_observed"]
    out["eligible_train_observed_or_inferred"] = fixed["v2_train_observed_inferred"]

    if out[KEY].isna().any().any() or out.duplicated(KEY).any():
        raise ValueError("고정 후보의 운행·정류장 키가 비었거나 중복됐습니다.")
    train = out["split"].eq("train")
    direct = out["label_observed"]
    mixed = out["label_train_observed_or_inferred"]
    inferred = out["label_train_inferred"]
    evaluation = out["label_eval_observed"]
    seats = out["seats_ffill"]
    estimate = out["seats_after_stop"]
    if not seats.notna().eq(estimate.notna()).all() or not estimate.loc[seats.eq(0).fillna(False)].eq(0).all():
        raise ValueError("두 좌석 방식의 가용 행 또는 보존할 0석이 다릅니다.")
    if (mixed.loc[~train].notna().any() or evaluation.loc[train].notna().any()
            or not inferred.dropna().eq(1).all()
            or not mixed.loc[train & direct.notna()].eq(direct.loc[train & direct.notna()]).fillna(False).all()
            or not evaluation.dropna().eq(direct.loc[evaluation.notna()]).fillna(False).all()):
        raise ValueError("직접·추정 라벨의 출처 또는 날짜 분할이 일치하지 않습니다.")
    if not (out["eligible_train_observed"].eq(train & seats.notna() & direct.notna()).all()
            and out["eligible_train_observed_or_inferred"].eq(train & seats.notna() & mixed.notna()).all()):
        raise ValueError("B 학습 조건과 A12 고정 가용 행이 일치하지 않습니다.")
    return out


def export_tables(source, destination):
    inputs = comparison_inputs(pd.read_csv(source / "fixed_inputs.csv", low_memory=False))
    missing = pd.read_csv(source / "missing_seat_audit.csv", low_memory=False,
                          usecols=[*MISSING_COLUMNS, "v2_added"])
    missing = missing.loc[missing["split"].eq("test") & ~missing["v2_added"], MISSING_COLUMNS]
    expected = inputs.loc[inputs["split"].eq("test") & inputs["seats_ffill"].isna(), KEY]
    if missing.duplicated(KEY).any() or set(missing[KEY].itertuples(index=False, name=None)) != set(
        expected.itertuples(index=False, name=None)
    ):
        raise ValueError("평가 미확보 감사표와 최종 CSV의 미확보 키가 다릅니다.")
    partial = pd.read_csv(source / "partial_inputs.csv", usecols=PARTIAL_COLUMNS)[PARTIAL_COLUMNS]
    references = missing["partial_existing_snapshot_id"].dropna()
    if not partial["partial_existing_snapshot_id"].is_unique or not references.isin(
        partial["partial_existing_snapshot_id"]
    ).all():
        raise ValueError("부분 입력 키가 중복되거나 감사표의 참조가 누락됐습니다.")
    masks = pd.read_csv(source / "masked_stops_rechecked.csv", usecols=MASK_COLUMNS)[MASK_COLUMNS]
    missed = masks.loc[
        masks["split"].eq("test") & masks["seat_truth"].eq(0)
        & masks["seat_restored"].gt(0) & masks["seat_positive_estimate"].gt(0)
    ]
    for name, table in {
        "b_inputs.csv": inputs,
        "evaluation_missing_seats.csv": missing,
        "partial_inputs.csv": partial,
        "seat_mask_comparison.csv": masks,
        "observed_zero_misses.csv": missed,
    }.items():
        table.to_csv(destination / name, index=False)
    shutil.copyfile(source / "summary.json", destination / "validation_summary.json")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("--output은 새 디렉터리여야 합니다.")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=args.output.parent) as tmp:
        staging = Path(tmp) / "handoff"
        staging.mkdir()
        export_tables(args.input, staging)
        staging.rename(args.output)
    print(args.output)


if __name__ == "__main__":
    main()
