"""STEP 4의 관측·추정 학습 조건을 비교하고 재생에 쓸 분류기를 저장한다."""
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


CONDITIONS = ("a", "d", "e")
FEATURES = [
    "current_seats", "previous_seats", "seat_delta", "stops_left", "time_bucket_minutes",
    "weekday", "seat_observation_age_seconds", "past_full_rate",
]
SUPPORT_KEYS = ["prediction_station_seq", "time_bucket", "weekday"]
THRESHOLD_GRID = (0.01, 0.025, 0.05, 0.1, 0.2, 0.35, 0.5, 0.65, 0.8, 0.9)
FLAGS = ["train_a", "train_d", "train_e", "eval_observed"]
EVENT_FIELDS = [
    "event_id", "trip_id", "service_date", "split", "label_source", "tag_full_label",
    "inferred_full", "inferred_full_e", *FLAGS,
]
FEATURE_FIELDS = [
    "event_id", "split", "prediction_station_seq", "prediction_time", "feature_observed_at",
    "previous_observed_at", "time_bucket", "current_seats", "previous_seats", "seat_delta",
    "stops_left", "weekday", "seat_observation_age_seconds",
]


def load_frames(features_path, events_path):
    return (pd.read_csv(features_path, dtype={"event_id": str}),
            pd.read_csv(events_path, dtype={"event_id": str, "trip_id": str}))


def _require_columns(frame, names):
    missing = sorted(set(names) - set(frame.columns))
    if missing:
        raise ValueError(f"필수 STEP 4 열 누락: {', '.join(missing)}")


def _validated_events(events):
    _require_columns(events, EVENT_FIELDS)
    for field, expected in (("route_id", "233000136"), ("direction", "gangnam"),
                            ("target_station_id", "233002421"), ("target_station_seq", "13")):
        if field in events and not events[field].astype(str).eq(expected).all():
            raise ValueError(f"6002번 강남행 예솔초 데이터 범위 밖: {field}")
    if "target_tag_at" in events:
        known_date = pd.to_datetime(events["target_tag_at"], utc=True).dt.tz_convert(
            "Asia/Seoul").dt.strftime("%Y-%m-%d")
        if (events["tag_full_label"].notna() & known_date.ne(events["service_date"])).any():
            raise ValueError("관측 태그 정답이 같은 운행일에 확인되지 않았습니다.")
    events = events[EVENT_FIELDS].copy()
    for key in ("event_id", "trip_id"):
        if events[key].isna().any() or events[key].duplicated().any():
            raise ValueError(f"운행 식별자 누락 또는 중복: {key}")
    date = pd.to_datetime(events["service_date"], format="%Y-%m-%d", errors="raise")
    expected_split = np.select([date.dt.month.le(6), date.dt.month.le(8),
                                date.dt.month.le(10)], ["train", "validation", "test"], "")
    if not ((date.dt.year == 2026) & date.dt.weekday.lt(5) & events["split"].eq(expected_split)
            & events["split"].isin(("train", "validation", "test"))).all():
        raise ValueError("운행 날짜와 학습·검증·평가 분할이 일치하지 않습니다.")
    events["service_date"] = date.dt.strftime("%Y-%m-%d")
    for field in FLAGS:
        values = events[field].astype(str)
        if not values.isin(("True", "False")).all():
            raise ValueError(f"참/거짓 플래그를 확인하세요: {field}")
        events[field] = values.eq("True")
    for field in ("tag_full_label", "inferred_full", "inferred_full_e"):
        values = pd.to_numeric(events[field], errors="raise")
        if not values.dropna().isin((0, 1)).all():
            raise ValueError(f"만석 라벨은 0, 1 또는 결측입니다: {field}")
        events[field] = values
    observed = events["label_source"].eq("observed_tag") & events["tag_full_label"].notna()
    if not events["tag_full_label"].notna().eq(observed).all():
        raise ValueError("관측 라벨은 observed_tag 출처여야 합니다.")
    if (events["eval_observed"] & (~observed | events["split"].eq("train"))).any():
        raise ValueError("평가 대상은 검증·평가 구간의 관측 태그여야 합니다.")
    if (events[FLAGS[:3]].any(axis=1) & events["split"].ne("train")).any():
        raise ValueError("학습 플래그가 검증·평가 날짜에 있습니다.")
    if (events["train_a"] & ~observed).any():
        raise ValueError("A 학습에 관측 태그 정답이 필요합니다.")
    return events


def _validated_features(features):
    _require_columns(features, FEATURE_FIELDS)
    features = features[FEATURE_FIELDS].copy()
    if features.duplicated(["event_id", "prediction_station_seq"]).any():
        raise ValueError("같은 운행·정류장의 특징 행이 중복됐습니다.")
    for field in ("prediction_station_seq", "stops_left", "weekday", "current_seats",
                  "previous_seats", "seat_delta", "seat_observation_age_seconds"):
        values = pd.to_numeric(features[field], errors="raise")
        if not np.isfinite(values.dropna()).all():
            raise ValueError(f"유한한 수가 필요합니다: {field}")
        features[field] = values
    for field in ("current_seats", "previous_seats"):
        values = features[field]
        if not values.dropna().mod(1).eq(0).all() or values.dropna().lt(-1).any():
            raise ValueError(f"좌석 수는 정수입니다: {field}")
        features[field] = values.mask(values.eq(-1))
    # 미관측 좌석의 변화량은 이후 태그로 보완하지 않는다.
    delta = features["current_seats"] - features["previous_seats"]
    if (delta.notna() & features["seat_delta"].notna() & delta.ne(features["seat_delta"])).any():
        raise ValueError("좌석 변화량이 같은 운행의 현재·이전 좌석과 다릅니다.")
    features["seat_delta"] = delta
    predicted = pd.to_datetime(features["prediction_time"], utc=True).dt.tz_convert("Asia/Seoul")
    for field, seats in (("feature_observed_at", "current_seats"),
                         ("previous_observed_at", "previous_seats")):
        observed = pd.to_datetime(features[field], utc=True).dt.tz_convert("Asia/Seoul")
        if (features[seats].notna() & observed.isna()).any():
            raise ValueError(f"좌석을 확인한 시각이 없습니다: {field}")
        if (observed.notna() & (predicted.isna() | observed.gt(predicted))).any():
            raise ValueError(f"예측 뒤의 관측을 특징으로 사용할 수 없습니다: {field}")
    bucket = predicted.dt.floor("30min")
    if not bucket.dt.strftime("%H:%M").fillna("").eq(features["time_bucket"].fillna("")).all():
        raise ValueError("예측 시각과 KST 30분 시간대가 다릅니다.")
    if not bucket.dt.weekday.fillna(-1).eq(features["weekday"].fillna(-1)).all():
        raise ValueError("예측 시각과 KST 요일이 다릅니다.")
    features["time_bucket_minutes"] = bucket.dt.hour * 60 + bucket.dt.minute
    return features


def prepare_data(features, events, min_history=5):
    """예측 시간대마다 운행을 한 번 세고, 학습 행에는 전날까지의 누계만 사용한다."""
    if not isinstance(min_history, int) or min_history < 1:
        raise ValueError("최소 과거 표본 수는 양의 정수입니다.")
    events = _validated_events(events)
    features = _validated_features(features)
    joined = features.merge(events, on=["event_id", "split"], how="left",
                            validate="many_to_one", indicator=True)
    if joined["_merge"].ne("both").any():
        raise ValueError("특징에 대응하는 같은 운행·분할의 사건이 없습니다.")
    joined = joined.drop(columns="_merge")
    prediction_dates = pd.to_datetime(joined["prediction_time"], utc=True).dt.tz_convert(
        "Asia/Seoul").dt.strftime("%Y-%m-%d")
    if (prediction_dates.notna() & prediction_dates.ne(joined["service_date"])).any():
        raise ValueError("KST 예측 날짜와 운행일이 다릅니다.")

    observed = joined.loc[joined["train_a"] & joined["time_bucket"].notna()].drop_duplicates(
        ["event_id", "time_bucket"])
    daily = observed.groupby(["time_bucket", "service_date"])["tag_full_label"].agg(
        full="sum", count="size")
    # 학습 라벨이 없던 날짜·버킷도 직전 누계를 참조해야 한다.
    days = joined.loc[joined["time_bucket"].notna(), ["time_bucket", "service_date"]]
    days = days.drop_duplicates().sort_values(["time_bucket", "service_date"])
    by_day = days.join(daily, on=["time_bucket", "service_date"]).fillna({"count": 0, "full": 0})
    totals = by_day.groupby("time_bucket")[["full", "count"]].cumsum() - by_day[["full", "count"]]
    by_day["past_sample_count"] = totals["count"].astype(int)
    by_day["past_full_rate"] = totals["full"].div(totals["count"].where(totals["count"] >= min_history))
    joined = joined.merge(by_day.drop(columns=["full", "count"]), on=["time_bucket", "service_date"],
                          how="left", validate="many_to_one")
    joined["past_sample_count"] = joined["past_sample_count"].fillna(0).astype(int)
    rates = {bucket: {"count": int(row["count"]), "rate": float(row["full"] / row["count"])}
             for bucket, row in daily.groupby(level="time_bucket").sum().iterrows()}
    return joined, rates


def _weighted_f1(positive, predicted, weights):
    twice_tp = 2 * weights[positive & predicted].sum()
    errors = weights[positive != predicted].sum()
    return float(twice_tp / (twice_tp + errors))


def _validation_rule(scores, labels, event_ids):
    """각 운행의 채점 가능 행 가중치 합을 1로 둔 F1. 동점이면 높은 기준을 쓴다."""
    if labels.nunique() < 2:
        return None, None
    weights = 1 / event_ids.map(event_ids.value_counts()).to_numpy()
    positive = labels.to_numpy() == 1
    scores = np.asarray(scores)
    choices = [(_weighted_f1(positive, scores >= threshold, weights), threshold)
               for threshold in THRESHOLD_GRID]
    f1, threshold = max(choices)
    return threshold, f1


def fit_models(joined, rates, min_history=5):
    """모델·지원 범위는 학습에서, 판정 기준과 운영 조건은 관측 검증에서 정한다."""
    models, support, thresholds, summary, scores_by_condition = {}, {}, {}, {}, {}
    observed_validation = joined.loc[joined["split"].eq("validation") & joined["eval_observed"]]
    validation = observed_validation.dropna(subset=["current_seats"])
    keys = pd.MultiIndex.from_frame(validation[SUPPORT_KEYS])
    for condition in CONDITIONS:
        training = joined.loc[joined["split"].eq("train") & joined[f"train_{condition}"]
                              & joined["current_seats"].notna()]
        labels = training["tag_full_label"]
        if condition != "a":
            inferred = "inferred_full" if condition == "d" else "inferred_full_e"
            labels = labels.fillna(training[inferred])
        if labels.isna().any():
            raise ValueError(f"{condition.upper()} 학습 대상으로 선택한 운행의 정답이 없습니다.")
        support[condition] = training.groupby(SUPPORT_KEYS).size().to_dict()
        counts = labels.value_counts().to_dict()
        summary[condition] = {
            "train_rows": len(training), "train_trips": training["trip_id"].nunique(),
            "positive_rows": int(counts.get(1, 0)), "negative_rows": int(counts.get(0, 0)),
        }
        model = None
        scores = pd.Series(dtype=float)
        if labels.nunique() == 2:
            model = make_pipeline(SimpleImputer(strategy="median", add_indicator=True,
                                                keep_empty_features=True),
                                  StandardScaler(), LogisticRegression(max_iter=1000, random_state=0))
            model.fit(training[FEATURES], labels.astype(int))
            valid = validation.loc[keys.isin(list(support[condition]))]
            if not valid.empty:
                scores = pd.Series(model.predict_proba(valid[FEATURES])[:, 1], index=valid.index)
        models[condition] = model
        scores_by_condition[condition] = scores
        scored = validation.loc[scores.index]
        thresholds[condition], summary[condition]["validation_f1"] = _validation_rule(
            scores, scored["tag_full_label"], scored["event_id"])
        summary[condition]["validation_rows"] = len(scored)
        summary[condition]["validation_trips"] = scored["event_id"].nunique()

    historical = observed_validation.dropna(subset=["past_full_rate"])
    thresholds["historical_rate"], historical_f1 = _validation_rule(
        historical["past_full_rate"], historical["tag_full_label"], historical["event_id"])
    # 세 조건을 비교할 때는 같은 검증 운행·정류장 행과 위에서 선택한 기준을 쓴다.
    available = [c for c in CONDITIONS if thresholds[c] is not None]
    selected = "a"
    if available:
        common = pd.concat([scores_by_condition[c].rename(c) for c in available], axis=1,
                           join="inner")
        scored = validation.loc[common.index]
        candidate_scores = {}
        for c in available:
            called = common[c] >= thresholds[c]
            if scored["tag_full_label"].nunique() == 2:
                weights = 1 / scored["event_id"].map(scored["event_id"].value_counts())
                positive = scored["tag_full_label"].eq(1)
                candidate_scores[c] = _weighted_f1(positive, called, weights)
        # E 추정의 관측 창 검토가 끝날 때까지 운영 후보는 A/D로 제한한다.
        deployable = [c for c in ("a", "d") if c in available]
        if deployable:
            selected = max(deployable, key=candidate_scores.get) if candidate_scores else deployable[0]
        for c in available:
            summary[c]["common_validation_f1"] = candidate_scores.get(c)
            summary[c]["common_validation_rows"] = len(common)
    return {
        "schema_version": 1, "features": list(FEATURES), "models": models, "support": support,
        "thresholds": thresholds, "rates": rates, "min_history": min_history,
        "selected_condition": selected, "training_summary": summary,
        "historical_validation_f1": historical_f1, "sklearn_version": sklearn.__version__,
        "pandas_version": pd.__version__,
    }


def train(features_path, events_path, min_history=5):
    joined, rates = prepare_data(*load_frames(features_path, events_path), min_history=min_history)
    return fit_models(joined, rates, min_history), joined


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--features", required=True, type=Path)
    parser.add_argument("--events", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path, help="저장할 joblib 모델 경로")
    parser.add_argument("--min-history", type=int, default=5)
    args = parser.parse_args()
    artifact, _ = train(args.features, args.events, args.min_history)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=args.output.parent, delete=False) as file:
        staged = Path(file.name)
    try:
        joblib.dump(artifact, staged, compress=3)
        staged.replace(args.output)
    finally:
        staged.unlink(missing_ok=True)
    print(json.dumps({k: artifact[k] for k in ("selected_condition", "thresholds", "training_summary")},
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
