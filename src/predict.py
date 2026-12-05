"""6002번 STEP 5 갱신을 세 방법의 예솔초 만석 안내로 변환한다."""
import argparse
from datetime import datetime
import json
import sys
from zoneinfo import ZoneInfo

import joblib
import pandas as pd

from src.seat_baseline import predict_full, valid_seat_count
from src.train_seat_model import CONDITIONS, FEATURES

STOPS = (1, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13)
KST = ZoneInfo("Asia/Seoul")
MAX_AGE = 120
METHODS = ("current_seat", "historical_rate", "logistic_regression")
FEATURE_HOLDS = {
    "outside_training_support", "training_support_unconfigured", "unknown_current_seats",
    "unattributed_moving_seats", "stale_seats",
}
# A의 STEP 5 내부 사유를 서비스 기준서의 C 표시 사유로 바꾼다. 목록에 없는 값은 그대로 둔다.
PUBLIC_REASONS = {
    "location_unavailable": "api_unavailable",
    "position_conflict": "trip_unconfirmed",
    "trip_uncertain": "trip_unconfirmed",
    "stale_position": "stale_observation",
    "stale_seats": "stale_observation",
    "unattributed_moving_seats": "unknown_current_seats",
}


def public_reason(reason):
    return PUBLIC_REASONS.get(reason, reason)


def timestamp(value):
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else None


def abstain(reason):
    return {"prediction_status": "abstained", "predicted_full": None,
            "abstain_reason": reason, "score": None}


def classify(predicted, score=None):
    return {"prediction_status": "ready", "predicted_full": bool(predicted),
            "abstain_reason": None, "score": score}


def display_vehicle(vehicle, anchor):
    seq = vehicle.get("station_seq")
    state = vehicle.get("state_cd")
    if state in (1, 2) and seq in STOPS[:-1]:
        kind, anchor = ("at_stop" if state == 1 else "between_stops"), seq
    elif state == 0 and anchor in STOPS[:-1] and seq in range(anchor, 13):
        kind = "between_stops"
    else:
        kind, anchor = "unknown", None
    next_seq = STOPS[STOPS.index(anchor) + 1] if anchor is not None else None
    seats = vehicle.get("remaining_seats")
    return {"trip_id": vehicle["trip_id"], "vehicle_id": vehicle["vehicle_id"],
            "position_kind": kind, "station_seq": anchor, "next_station_seq": next_seq,
            "received_at": vehicle.get("received_at"),
            "remaining_seats": seats if valid_seat_count(seats) else None,
            "eta_seconds": vehicle.get("eta_seconds")}


def regression_result(artifact, condition, features, at, vehicle, hold, bucket, past_rate):
    model = artifact["models"].get(condition)
    threshold = artifact["thresholds"].get(condition)
    if model is None or threshold is None:
        return abstain("model_not_trained")
    if hold and hold != "training_support_unconfigured":
        return abstain(public_reason(hold))
    seats = features.get("current_seats")
    if not valid_seat_count(seats) or seats != vehicle["remaining_seats"]:
        return abstain("unknown_current_seats")
    seq = features.get("prediction_station_seq")
    if (seq not in STOPS[:-1] or seq != vehicle["station_seq"]
            or features.get("stops_left") != sum(s > seq for s in STOPS)
            or features.get("weekday") != at.weekday() or features.get("time_bucket") != bucket):
        return abstain("position_unknown")
    if not artifact["support"][condition].get((seq, bucket, at.weekday())):
        return abstain("outside_training_support")
    observed = timestamp(features.get("feature_observed_at"))
    if observed is None:
        return abstain("unknown_current_seats")
    age = (at - observed).total_seconds()
    if not 0 <= age <= MAX_AGE or observed > timestamp(vehicle["received_at"]):
        return abstain("stale_observation")
    previous = features.get("previous_seats")
    previous_time = timestamp(features.get("previous_observed_at"))
    previous_seq = features.get("previous_station_seq")
    if not (valid_seat_count(previous) and previous_time and previous_time <= observed
            and previous_seq in STOPS and previous_seq < seq):
        previous = None
    row = {"current_seats": seats, "previous_seats": previous,
           "seat_delta": seats - previous if previous is not None else None,
           "stops_left": features["stops_left"], "time_bucket_minutes": at.hour * 60 + at.minute // 30 * 30,
           "weekday": at.weekday(), "seat_observation_age_seconds": age, "past_full_rate": past_rate}
    data = pd.DataFrame([row], columns=FEATURES, dtype=float)
    positive = list(model.classes_).index(1)
    score = float(model.predict_proba(data)[0, positive])
    return classify(score >= threshold, score)


def guidance(artifact, update, *, condition, source_kind, stream_id, update_id):
    """매 갱신은 선택 결과와 관측 시각만 사용한다. 직전 판정을 이월하지 않는다."""
    if condition not in CONDITIONS or source_kind not in ("live", "observed_replay", "synthetic"):
        raise ValueError("학습 조건 또는 자료 출처가 올바르지 않습니다.")
    at = timestamp(update.get("prediction_time"))
    if at is None:
        raise ValueError("시간대가 있는 prediction_time이 필요합니다.")
    at = at.astimezone(KST)
    raw = update.get("selected_vehicle")
    features = update.get("features") or {}
    hold = update.get("hold_reason")
    selected = None
    reason = None
    if not raw:
        reason = public_reason(hold) or "no_approaching_vehicle"
    elif not raw.get("trip_id") or not raw.get("vehicle_id") or hold == "trip_uncertain":
        reason = "trip_unconfirmed"
    elif hold and hold not in FEATURE_HOLDS:
        reason = public_reason(hold)
    else:
        received = timestamp(raw.get("received_at"))
        if received is None or not 0 <= (at - received).total_seconds() <= MAX_AGE:
            reason = "stale_observation"
        else:
            selected = display_vehicle(raw, features.get("prediction_station_seq"))

    results = {name: abstain(reason) for name in METHODS}
    if selected:
        seats = predict_full(selected["remaining_seats"])
        results["current_seat"] = (abstain("stale_observation") if hold == "stale_seats"
                                   else abstain("unknown_current_seats") if seats is None
                                   else classify(seats))
        bucket = f"{at.hour:02d}:{at.minute // 30 * 30:02d}"
        rate_info = artifact["rates"].get(bucket, {})
        rate = rate_info.get("rate") if rate_info.get("count", 0) >= artifact["min_history"] else None
        threshold = artifact["thresholds"].get("historical_rate")
        results["historical_rate"] = (abstain("insufficient_history") if rate is None
                                      else abstain("model_not_trained") if threshold is None
                                      else classify(rate >= threshold, rate))
        results["logistic_regression"] = regression_result(
            artifact, condition, features, at, selected, hold, bucket, rate)
    return {"stream_id": stream_id, "update_id": update_id, "source_kind": source_kind,
            "route_id": "233000136", "direction": "gangnam", "target_station_id": "233002421",
            "target_station_seq": 13, "as_of": update["prediction_time"],
            "last_received_at": update.get("last_received_at", raw.get("received_at") if raw else None),
            "selected": selected, "selection_reason": reason, "results": results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact", required=True, help="자신이 학습한 joblib 파일")
    parser.add_argument("--condition", choices=CONDITIONS)
    parser.add_argument("--source-kind", choices=("live", "observed_replay", "synthetic"), required=True)
    parser.add_argument("--stream-id", required=True)
    args = parser.parse_args()
    artifact = joblib.load(args.artifact)
    condition = args.condition or artifact["selected_condition"]
    for index, line in enumerate(sys.stdin, 1):
        if line.strip():
            result = guidance(artifact, json.loads(line), condition=condition, source_kind=args.source_kind,
                              stream_id=args.stream_id, update_id=index)
            print(json.dumps(result, ensure_ascii=False, allow_nan=False), flush=True)


if __name__ == "__main__":
    main()
