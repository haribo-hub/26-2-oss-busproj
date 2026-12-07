"""A12 v2 학습 자료(PR #46)로 입력 방식 × 학습 라벨 조건을 학습하고 관측 정답으로 비교한다.

- 입력 방식: 기존(예측 정류장의 직접 카드 태그 좌석만), 개선(같은 운행의 최근 유효 좌석 `seats_ffill`),
  보조 비교(경유 후 추정 `seats_after_stop`). 세 방식 모두 같은 후보 행을 쓴다.
- 학습 라벨: 직접 관측(`label_observed`), 직접 관측 + 추정(`label_train_observed_or_inferred`, 추정 만석도 1).
- 검증(7~8월)에서 판정 기준을 고르고, 평가(9~10월)는 직접 관측 정답(`label_eval_observed`)만 쓴다.

모델 구조와 판정 기준 선택 규칙은 B2(`train_seat_model.py`)와 같다.
"""
import argparse
import json
from pathlib import Path
from tempfile import NamedTemporaryFile

import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from src.train_seat_model import FEATURES, SUPPORT_KEYS, _validation_rule, _weighted_f1

DIRECT_SOURCES = ("direct_card_tag", "recovered_current_tag")
NEW_FEATURES = [*FEATURES, "stop_gap"]
INPUTS = {"old": FEATURES, "ffill": NEW_FEATURES, "after_stop": NEW_FEATURES}
LABELS = {
    "observed": ("label_observed", "eligible_train_observed"),
    "observed_inferred": ("label_train_observed_or_inferred", "eligible_train_observed_or_inferred"),
}
# 리더 지시의 네 조건(1~4)과 보조 비교 두 조건
CONDITIONS = {
    "c1_old_observed": ("old", "observed"),
    "c2_new_observed": ("ffill", "observed"),
    "c3_old_observed_inferred": ("old", "observed_inferred"),
    "c4_new_observed_inferred": ("ffill", "observed_inferred"),
    "s1_after_stop_observed": ("after_stop", "observed"),
    "s2_after_stop_observed_inferred": ("after_stop", "observed_inferred"),
}
MAIN_CONDITIONS = tuple(name for name in CONDITIONS if name.startswith("c"))
REQUIRED = [
    "event_id", "service_date", "split", "prediction_station_seq", "stops_left", "time_bucket",
    "weekday", "v2_seat_source", "seats_ffill", "seats_after_stop", "previous_valid_seats",
    "observed_seat_delta", "v2_observation_age_seconds", "v2_stop_gap", "label_observed",
    "label_train_observed_or_inferred", "label_eval_observed", "eligible_train_observed",
    "eligible_train_observed_or_inferred",
]


def load_rows(path):
    rows = pd.read_csv(path, low_memory=False, dtype={"event_id": str})
    missing = sorted(set(REQUIRED) - set(rows.columns))
    if missing:
        raise ValueError(f"A12 학습 자료 열 누락: {', '.join(missing)}")
    if rows.duplicated(["event_id", "prediction_station_seq"]).any():
        raise ValueError("같은 운행·정류장 후보가 중복됐습니다.")
    for flag in ("eligible_train_observed", "eligible_train_observed_or_inferred"):
        rows[flag] = rows[flag].astype(str).eq("True")
    train = rows["split"].eq("train")
    if (rows["label_eval_observed"].notna() & train).any():
        raise ValueError("평가 정답이 학습 구간에 있습니다.")
    if ((rows["eligible_train_observed"] | rows["eligible_train_observed_or_inferred"]) & ~train).any():
        raise ValueError("학습 대상이 검증·평가 구간에 있습니다.")
    for label in ("label_observed", "label_train_observed_or_inferred", "label_eval_observed"):
        if rows.groupby("event_id")[label].nunique().gt(1).any():
            raise ValueError(f"한 운행의 정답이 여러 개입니다: {label}")
    return rows


def past_rates(rows, min_history=5):
    """시간대별로 전날까지의 직접 관측 학습 운행 만석 비율. B2 prepare_data와 같은 규칙이다."""
    observed = rows.loc[rows["eligible_train_observed"] & rows["time_bucket"].notna()]
    observed = observed.drop_duplicates(["event_id", "time_bucket"])
    daily = observed.groupby(["time_bucket", "service_date"])["label_observed"].agg(full="sum", count="size")
    days = rows.loc[rows["time_bucket"].notna(), ["time_bucket", "service_date"]].drop_duplicates()
    days = days.sort_values(["time_bucket", "service_date"])
    by_day = days.join(daily, on=["time_bucket", "service_date"]).fillna({"count": 0, "full": 0})
    totals = by_day.groupby("time_bucket")[["full", "count"]].cumsum() - by_day[["full", "count"]]
    by_day["past_full_rate"] = totals["full"].div(totals["count"].where(totals["count"] >= min_history))
    rate = rows[["time_bucket", "service_date"]].merge(
        by_day[["time_bucket", "service_date", "past_full_rate"]], how="left",
        on=["time_bucket", "service_date"], validate="many_to_one")["past_full_rate"]
    totals_by_bucket = daily.groupby(level="time_bucket").sum()
    summary = {bucket: {"count": int(row["count"]), "rate": float(row["full"] / row["count"])}
               for bucket, row in totals_by_bucket.iterrows()}
    return rate.to_numpy(), summary


def model_inputs(rows, kind, rate):
    """입력 방식별 모델 입력. 앞 정류장에서 이어받은 좌석의 변화량은 학습 자료처럼 비워 둔다."""
    direct = rows["v2_seat_source"].isin(DIRECT_SOURCES)
    seats = rows["seats_after_stop" if kind == "after_stop" else "seats_ffill"]
    keep = direct if kind == "old" else seats.notna()
    hour_minute = rows["time_bucket"].str.split(":", expand=True).astype(float)
    frame = pd.DataFrame({
        "current_seats": seats.where(keep),
        "previous_seats": rows["previous_valid_seats"].where(keep),
        "seat_delta": rows["observed_seat_delta"].where(keep),
        "stops_left": rows["stops_left"],
        "time_bucket_minutes": hour_minute[0] * 60 + hour_minute[1],
        "weekday": rows["weekday"],
        "seat_observation_age_seconds": rows["v2_observation_age_seconds"].where(keep),
        "past_full_rate": rate,
        "stop_gap": rows["v2_stop_gap"].where(keep),
    }, index=rows.index).astype(float)
    return frame[INPUTS[kind]]


def support_keys(rows):
    """(정류장 순번, 30분 구간, 요일). 예측 시각이 없는 후보는 요일 −1로 두어 어느 지원 범위에도 들지 않는다."""
    keys = rows[SUPPORT_KEYS].copy()
    keys["prediction_station_seq"] = keys["prediction_station_seq"].astype(int)
    keys["weekday"] = keys["weekday"].fillna(-1).astype(int)
    keys["time_bucket"] = keys["time_bucket"].fillna("")
    return pd.MultiIndex.from_frame(keys)


def ready_mask(rows, inputs, support, min_seats):
    keys = support_keys(rows)
    return (inputs["current_seats"].notna() & inputs["current_seats"].ge(min_seats)
            & pd.Series(keys.isin(list(support)), index=rows.index))


def fit_condition(rows, kind, label_kind, rate):
    label, eligible = LABELS[label_kind]
    inputs = model_inputs(rows, kind, rate)
    training = rows["split"].eq("train") & rows[eligible] & inputs["current_seats"].notna()
    labels = rows.loc[training, label]
    if labels.isna().any() or labels.nunique() != 2:
        raise ValueError(f"{kind}·{label_kind} 학습 정답을 확인하세요.")
    model = make_pipeline(SimpleImputer(strategy="median", add_indicator=True, keep_empty_features=True),
                          StandardScaler(), LogisticRegression(max_iter=1000, random_state=0))
    model.fit(inputs.loc[training], labels.astype(int))
    keys = support_keys(rows.loc[training])
    support = pd.Series(1, index=keys).groupby(level=[0, 1, 2]).size().to_dict()
    min_seats = int(inputs.loc[training, "current_seats"].min())
    summary = {"input": kind, "label": label_kind, "train_rows": int(training.sum()),
               "train_trips": int(rows.loc[training, "event_id"].nunique()),
               "positive_rows": int(labels.eq(1).sum()), "min_trained_seats": min_seats,
               "zero_seat_train_rows": int(inputs.loc[training, "current_seats"].eq(0).sum())}
    return model, support, min_seats, summary


def score(model, inputs, mask):
    scores = pd.Series(np.nan, index=inputs.index)
    if mask.any():
        scores[mask] = model.predict_proba(inputs.loc[mask])[:, 1]
    return scores


def confusion(labels, called, ready, events):
    """행 기준 판정 수와 운행 기준 경보. 보류한 만석 행은 놓침과 따로 센다."""
    labels, called, ready = labels.astype(int), called.astype(bool), ready.astype(bool)
    full = labels.eq(1)
    tp = int((full & ready & called).sum())
    fn = int((full & ready & ~called).sum())
    fp = int((~full & ready & called).sum())
    alerted = events[ready & called].unique()
    full_trips = events[full].unique()
    weights = 1 / events[ready].map(events[ready].value_counts())
    return {
        "candidate_rows": int(len(labels)), "ready_rows": int(ready.sum()),
        "coverage": round(float(ready.mean()), 4) if len(labels) else None,
        "full_rows": int(full.sum()), "hits": tp, "misses_ready": fn,
        "misses_abstained": int((full & ~ready).sum()), "false_alarms": fp,
        "precision": round(tp / (tp + fp), 4) if tp + fp else None,
        "recall_ready": round(tp / (tp + fn), 4) if tp + fn else None,
        "recall_all_full_rows": round(tp / int(full.sum()), 4) if full.any() else None,
        "trip_weighted_f1_ready": (round(_weighted_f1(full[ready].to_numpy(), called[ready].to_numpy(),
                                                     weights.to_numpy()), 4)
                                   if ready.any() and (full[ready] | called[ready]).any() else None),
        "full_trips": int(len(full_trips)),
        "full_trips_alerted": int(np.isin(full_trips, alerted).sum()),
        "nonfull_trips_alerted": int(len(set(alerted) - set(full_trips))),
    }


def run(rows, archived=None, min_history=5):
    rate, rates = past_rates(rows, min_history)
    labelled = rows["label_eval_observed"].notna()
    splits = {name: labelled & rows["split"].eq(name) for name in ("validation", "test")}
    # predict.py·replay_seat_model.py가 B2 모델 파일과 같은 키로 읽는다. 조건별 입력 열과 최소 좌석을 덧붙였다.
    artifact = {"schema_version": 2, "input_source": "A12 v2 b_inputs.csv (PR #46)", "features": FEATURES,
                "models": {}, "thresholds": {}, "support": {}, "condition_features": {},
                "min_trained_seats": {}, "condition_inputs": {}, "training_summary": {},
                "rates": rates, "min_history": min_history, "sklearn_version": sklearn.__version__,
                "pandas_version": pd.__version__}
    decisions, report = {}, {"conditions": {}, "baselines": {}}
    for name, (kind, label_kind) in CONDITIONS.items():
        model, support, min_seats, summary = fit_condition(rows, kind, label_kind, rate)
        inputs = model_inputs(rows, kind, rate)
        ready = ready_mask(rows, inputs, support, min_seats)
        scores = score(model, inputs, ready)
        valid = splits["validation"] & ready
        threshold, f1 = _validation_rule(scores[valid], rows.loc[valid, "label_eval_observed"],
                                         rows.loc[valid, "event_id"])
        summary.update({"threshold": threshold, "validation_f1": f1})
        artifact["models"][name] = model
        artifact["thresholds"][name] = threshold
        artifact["support"][name] = support
        artifact["condition_features"][name] = list(INPUTS[kind])
        artifact["min_trained_seats"][name] = min_seats
        artifact["condition_inputs"][name] = {"input": kind, "label": label_kind}
        artifact["training_summary"][name] = summary
        decisions[name] = (ready, scores.ge(threshold) & ready)
        report["conditions"][name] = {"training": summary}

    old_inputs = model_inputs(rows, "old", rate)
    direct_ready = old_inputs["current_seats"].notna()
    ffill_ready = rows["seats_ffill"].notna()
    decisions["current_seat_direct"] = (direct_ready, old_inputs["current_seats"].eq(0) & direct_ready)
    decisions["current_seat_ffill"] = (ffill_ready, rows["seats_ffill"].eq(0) & ffill_ready)
    rate_series = pd.Series(rate, index=rows.index)
    rate_ready = rate_series.notna()
    valid = splits["validation"] & rate_ready
    rate_threshold, _ = _validation_rule(rate_series[valid], rows.loc[valid, "label_eval_observed"],
                                         rows.loc[valid, "event_id"])
    decisions["historical_rate"] = (rate_ready, rate_series.ge(rate_threshold) & rate_ready)
    report["baselines"]["historical_rate_threshold"] = rate_threshold
    artifact["thresholds"]["historical_rate"] = rate_threshold
    # 리더 지시의 1~4 조건 중 검증 구간 운행 가중 F1이 가장 높은 조건(B2와 같은 선택 규칙). 동점이면 앞 조건.
    artifact["selected_condition"] = max(
        MAIN_CONDITIONS, key=lambda name: (report["conditions"][name]["training"]["validation_f1"] or -1,
                                           -MAIN_CONDITIONS.index(name)))
    report["selected_condition"] = artifact["selected_condition"]
    if archived is not None:
        # B2 보관 모델(STEP 4 학습)을 같은 후보 행의 기존 입력으로 평가한다. 0석은 학습 범위 밖이라 보류한다.
        condition = archived["selected_condition"]
        ready = ready_mask(rows, old_inputs, archived["support"][condition], 1)
        scores = score(archived["models"][condition], old_inputs[FEATURES], ready)
        decisions["archived_b2_model_a"] = (ready, scores.ge(archived["thresholds"][condition]) & ready)

    for split, mask in splits.items():
        common = mask.copy()
        for name in MAIN_CONDITIONS + (("archived_b2_model_a",) if archived is not None else ()):
            common &= decisions[name][0]
        report.setdefault("common_rows", {})[split] = {
            "rows": int(common.sum()), "trips": int(rows.loc[common, "event_id"].nunique())}
        for name, (ready, called) in decisions.items():
            target = report["conditions"].setdefault(name, {}) if name in CONDITIONS else \
                report["baselines"].setdefault(name, {})
            labels, events = rows.loc[mask, "label_eval_observed"], rows.loc[mask, "event_id"]
            target[split] = confusion(labels, called[mask], ready[mask], events)
            target[f"{split}_common"] = confusion(rows.loc[common, "label_eval_observed"], called[common],
                                                  ready[common], rows.loc[common, "event_id"])
    return artifact, report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", type=Path, required=True, help="A12 b_inputs.csv")
    parser.add_argument("--archived", type=Path, help="비교할 B2 보관 모델(joblib)")
    parser.add_argument("--artifact", type=Path, required=True, help="저장할 조건별 모델 joblib")
    parser.add_argument("--report", type=Path, required=True, help="저장할 비교 결과 JSON")
    args = parser.parse_args(argv)
    if args.artifact.resolve() in {args.inputs.resolve(), *([args.archived.resolve()] if args.archived else [])}:
        parser.error("모델 출력 경로가 입력 파일과 같습니다.")
    archived = joblib.load(args.archived) if args.archived else None
    artifact, report = run(load_rows(args.inputs), archived)
    for path in (args.artifact, args.report):
        path.parent.mkdir(parents=True, exist_ok=True)
    staged = []
    try:
        with NamedTemporaryFile(dir=args.artifact.parent, delete=False) as file:
            staged.append(Path(file.name))
        joblib.dump(artifact, staged[0], compress=3)
        with NamedTemporaryFile("w", dir=args.report.parent, encoding="utf-8", delete=False) as file:
            staged.append(Path(file.name))
            json.dump(report, file, ensure_ascii=False, indent=2)
        staged[0].replace(args.artifact)
        staged[1].replace(args.report)
    finally:
        for path in staged:
            path.unlink(missing_ok=True)
    print(json.dumps(report["common_rows"], ensure_ascii=False))


if __name__ == "__main__":
    main()
