"""저장된 모델로 6002번 과거 카드 태그의 검증·평가 구간을 비교한다."""

import argparse
import json
from pathlib import Path

import joblib
import pandas as pd

from .train_seat_model import CONDITIONS, FEATURES, SUPPORT_KEYS, load_frames, prepare_data


METHODS = ("current_seat", "historical_rate", "a", "d", "e")


def fraction(numerator, denominator):
    return numerator / denominator if denominator else None


def method_metrics(rows, method):
    """안내율은 모든 후보, 분류 지표는 관측 정답과 판정이 있는 행에서 계산한다."""
    labels = rows["observed_label"]
    decisions = rows[method]
    guided = decisions.notna()
    known = labels.notna()
    scored = known & guided
    correct = labels.eq(decisions).fillna(False)
    positive = labels.eq(1).fillna(False)
    negative = labels.eq(0).fillna(False)
    alert = decisions.eq(1).fillna(False)
    clear = decisions.eq(0).fillna(False)
    tp, fp = int((alert & positive).sum()), int((alert & negative).sum())
    fn, tn = int((clear & positive).sum()), int((clear & negative).sum())
    n_guided, n_scored = int(guided.sum()), int(scored.sum())
    return {
        "guided_rows": n_guided,
        "runs_with_guidance": int(rows.loc[guided, "event_id"].nunique()),
        "held_rows": len(rows) - n_guided,
        "guidance_coverage": fraction(n_guided, len(rows)),
        "abstention_rate": fraction(len(rows) - n_guided, len(rows)),
        "scored_rows": n_scored,
        "scored_runs": int(rows.loc[scored, "event_id"].nunique()),
        "scored_full_runs": int(rows.loc[scored & positive, "event_id"].nunique()),
        "full_abstentions": int((positive & ~guided).sum()),
        "runs_with_full_abstention": int(rows.loc[positive & ~guided, "event_id"].nunique()),
        "nonfull_abstentions": int((negative & ~guided).sum()),
        "true_positives": tp,
        "true_negatives": tn,
        "full_misses": fn,
        "false_alarms": fp,
        "precision": fraction(tp, tp + fp),
        "recall": fraction(tp, tp + fn),
        "f1": fraction(2 * tp, 2 * tp + fp + fn) if tp + fn else None,
        "accuracy": fraction(int((scored & correct).sum()), n_scored),
    }


def sample_counts(rows):
    labels = rows["observed_label"]
    full = labels.eq(1).fillna(False)
    return {
        "candidate_rows": len(rows),
        "candidate_runs": int(rows["event_id"].nunique()),
        "observed_rows": int(labels.notna().sum()),
        "observed_runs": int(rows.loc[labels.notna(), "event_id"].nunique()),
        "unknown_label_rows": int(labels.isna().sum()),
        "unknown_label_runs": int(rows.loc[labels.isna(), "event_id"].nunique()),
        "observed_full_rows": int(full.sum()),
        "observed_full_runs": int(rows.loc[full, "event_id"].nunique()),
    }


def summarize(rows):
    # 같은 운행·정류장 시점에서 다섯 방법 모두 판정했고 실제 태그가 있는 교집합이다.
    common = rows.loc[rows["observed_label"].notna() & rows[list(METHODS)].notna().all(axis=1)]
    return {
        **sample_counts(rows),
        "methods": {method: method_metrics(rows, method) for method in METHODS},
        "paired": {
            **sample_counts(common),
            "methods": {method: method_metrics(common, method) for method in METHODS},
        },
    }


def evaluation_report(scored):
    """한 운행·정차 지점당 한 행을 받아 검증과 최종 평가를 개별 집계한다."""
    if scored[["event_id", "prediction_station_seq"]].isna().any().any():
        raise ValueError("평가 행의 운행 식별자 또는 정류장 순번이 비었습니다.")
    if scored.duplicated(["event_id", "prediction_station_seq"]).any():
        raise ValueError("같은 운행·정류장 시점이 두 번 들어왔습니다.")
    if scored.groupby("event_id")["split"].nunique().gt(1).any():
        raise ValueError("한 운행이 여러 날짜 분할에 들어갔습니다.")
    splits = {}
    for split in ("validation", "test"):
        rows = scored.loc[scored["split"].eq(split)]
        splits[split] = {
            "overall": summarize(rows),
            "by_station": {
                str(int(station)): summarize(group)
                for station, group in rows.groupby("prediction_station_seq", sort=True)
            },
        }
    return {
        "label_source": "observed_target_card_tag",
        "unit": "event_id + prediction_station_seq",
        "paired_rule": "observed_label_and_all_five_methods_available",
        "splits": splits,
    }


def evaluate(joined, artifact):
    """학습 산출물의 시간대 비율·지원 범위·판정 기준을 고정해 적용한다."""
    if artifact["features"] != FEATURES:
        raise ValueError("학습 산출물과 평가기의 특징 이름·순서가 다릅니다.")
    rows = joined.loc[joined["split"].isin(("validation", "test"))].copy()
    rows["observed_label"] = rows["tag_full_label"].where(
        rows["eval_observed"] & rows["label_source"].eq("observed_tag")
    )
    current_known = rows["current_seats"].notna()
    rows["current_seat"] = rows["current_seats"].eq(0).astype("Int64").where(current_known)
    rates = {key: item["rate"] for key, item in artifact["rates"].items()
             if item["count"] >= artifact["min_history"]}
    rows["past_full_rate"] = rows["time_bucket"].map(rates).astype(float)
    thresholds = artifact["thresholds"]
    rows["historical_rate"] = pd.Series(pd.NA, index=rows.index, dtype="Int64")
    history_ready = rows["past_full_rate"].notna()
    if thresholds["historical_rate"] is not None:
        rows.loc[history_ready, "historical_rate"] = (
            rows.loc[history_ready, "past_full_rate"].ge(thresholds["historical_rate"]).astype(int)
        )
    keys = pd.MultiIndex.from_frame(rows[SUPPORT_KEYS])
    for condition in CONDITIONS:
        rows[condition] = pd.Series(pd.NA, index=rows.index, dtype="Int64")
        model = artifact["models"][condition]
        threshold = thresholds[condition]
        support = artifact["support"][condition]
        supported = [key for key, count in support.items() if count > 0]
        ready = current_known & keys.isin(supported)
        if model is not None and threshold is not None and ready.any():
            full_probability = model.predict_proba(rows.loc[ready, FEATURES])[:, 1]
            rows.loc[ready, condition] = (full_probability >= threshold).astype(int)
    report = evaluation_report(rows)
    report["thresholds"] = thresholds
    report["min_history"] = artifact["min_history"]
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--features", required=True, type=Path)
    parser.add_argument("--events", required=True, type=Path)
    parser.add_argument("--artifact", "--model", required=True, type=Path,
                        help="학습 CLI에서 저장한 joblib 파일")
    parser.add_argument("--output", type=Path, help="결과 JSON 경로. 생략하면 표준 출력에 쓴다.")
    args = parser.parse_args()
    artifact = joblib.load(args.artifact)
    frames = load_frames(args.features, args.events)
    joined, _ = prepare_data(*frames, min_history=artifact["min_history"])
    report = evaluate(joined, artifact)
    encoded = json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(encoded + "\n", encoding="utf-8")
    else:
        print(encoded)


if __name__ == "__main__":
    main()
