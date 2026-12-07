"""STEP 5 갱신 한 건을 C에 넘길 세 방법의 판정·보류로 바꾸는 규칙을 확인한다."""
import copy
import json
import math
import unittest

import numpy as np

from src.predict import guidance
from src.train_seat_model import FEATURES


class StubModel:
    """입력 행을 기록하고 정해진 양성 점수를 돌려주는 시험용 분류기."""

    classes_ = [0, 1]

    def __init__(self, score):
        self.score = score
        self.seen = None

    def predict_proba(self, data):
        self.seen = data
        return np.array([[1 - self.score, self.score]] * len(data))


def make_artifact(score=0.6):
    return {
        "models": {"a": StubModel(score), "d": None},
        "thresholds": {"a": 0.5, "d": None, "historical_rate": 0.1},
        "support": {"a": {(10, "08:00", 3): 5}, "d": {}},
        "rates": {"08:00": {"count": 10, "rate": 0.2}, "07:30": {"count": 2, "rate": 0.5}},
        "min_history": 5,
    }


# 2026-12-03은 목요일(weekday=3)이다.
UPDATE = {
    "prediction_time": "2026-12-03T08:05:00+09:00",
    "selected_vehicle": {
        "vehicle_id": "41", "trip_id": "233000136-41-2026-12-03T07:40:00+09:00",
        "station_seq": 10, "station_id": "1", "state_cd": 1, "remaining_seats": 2,
        "received_at": "2026-12-03T08:04:30+09:00", "eta_seconds": 240,
    },
    "features": {
        "prediction_station_seq": 10, "current_seats": 2, "previous_seats": 4, "seat_delta": -2,
        "stops_left": 3, "time_bucket": "08:00", "weekday": 3,
        "seat_observation_age_seconds": 60.0, "feature_observed_at": "2026-12-03T08:04:00+09:00",
        "previous_station_seq": 9, "previous_observed_at": "2026-12-03T08:02:00+09:00",
    },
    "hold_reason": None,
}


def run(update=None, artifact=None, condition="a"):
    return guidance(artifact or make_artifact(), update or UPDATE, condition=condition,
                    source_kind="synthetic", stream_id="test", update_id=1)


def changed(**parts):
    update = copy.deepcopy(UPDATE)
    for key, value in parts.items():
        if isinstance(value, dict) and isinstance(update.get(key), dict):
            update[key].update(value)
        else:
            update[key] = value
    return update


class GuidanceTests(unittest.TestCase):
    def test_ready_update_returns_three_methods_and_model_row(self):
        artifact = make_artifact()
        result = run(artifact=artifact)
        self.assertEqual(result["selected"]["position_kind"], "at_stop")
        self.assertEqual(result["selected"]["next_station_seq"], 11)
        self.assertIsNone(result["selection_reason"])
        self.assertEqual(result["results"]["current_seat"], {
            "prediction_status": "ready", "predicted_full": False, "abstain_reason": None, "score": None})
        self.assertEqual(result["selected"]["effective_seats"], 2)
        self.assertEqual(result["selected"]["seat_source"], "api_stop")
        self.assertEqual(result["results"]["historical_rate"]["score"], 0.2)
        self.assertTrue(result["results"]["historical_rate"]["predicted_full"])
        self.assertEqual(result["results"]["logistic_regression"]["score"], 0.6)
        row = artifact["models"]["a"].seen.iloc[0]
        self.assertEqual(row["seat_delta"], -2)
        self.assertEqual(row["time_bucket_minutes"], 480)
        self.assertEqual(row["seat_observation_age_seconds"], 60)
        self.assertEqual(row["past_full_rate"], 0.2)
        json.dumps(result, allow_nan=False)

    def test_zero_seats_are_current_full_but_not_scored_by_the_model(self):
        update = changed(selected_vehicle={"remaining_seats": 0},
                         features={"current_seats": 0, "seat_delta": -4})
        artifact = make_artifact()
        results = run(update, artifact)["results"]
        self.assertTrue(results["current_seat"]["predicted_full"])
        self.assertEqual(results["logistic_regression"]["abstain_reason"], "outside_training_support")
        self.assertIsNone(artifact["models"]["a"].seen)

    def test_retrained_condition_uses_its_features_and_minimum_seats(self):
        # B6 모델 파일: 조건별 입력 열(stop_gap 추가)과 학습 최소 좌석(0석)을 함께 저장한다.
        artifact = make_artifact()
        artifact["models"]["c4"] = StubModel(0.7)
        artifact["thresholds"]["c4"] = 0.5
        artifact["support"]["c4"] = artifact["support"]["a"]
        artifact["condition_features"] = {"c4": [*FEATURES, "stop_gap"]}
        artifact["min_trained_seats"] = {"c4": 0}
        update = changed(selected_vehicle={"remaining_seats": None, "effective_seats": 0,
                                           "seat_source": "carried_zero"},
                         features={"current_seats": 0, "previous_seats": 0, "seat_delta": 0,
                                   "previous_station_seq": 9, "seat_source": "carried_zero",
                                   "stop_gap": 1})
        result = run(update, artifact, condition="c4")["results"]["logistic_regression"]
        self.assertTrue(result["predicted_full"])
        row = artifact["models"]["c4"].seen.iloc[0]
        self.assertEqual(list(row.index), [*FEATURES, "stop_gap"])
        self.assertEqual(row["stop_gap"], 1)
        # 앞 정류장에서 이어받은 좌석은 학습 자료처럼 변화량을 비운다.
        self.assertTrue(math.isnan(row["seat_delta"]))
        self.assertEqual(row["previous_seats"], 0)
        # 같은 정류장 좌석은 변화량을 그대로 쓴다.
        run(changed(features={"stop_gap": 0}), artifact, condition="c4")
        self.assertEqual(artifact["models"]["c4"].seen.iloc[0]["seat_delta"], -2)
        # 지난 정류장 수를 모르면 개선 입력 모델은 판정하지 않는다.
        missing = run(UPDATE, artifact, condition="c4")["results"]["logistic_regression"]
        self.assertEqual(missing["abstain_reason"], "unknown_current_seats")

    def test_carried_seats_are_used_with_their_source(self):
        update = changed(selected_vehicle={"remaining_seats": None, "effective_seats": 3,
                                           "seat_source": "carried_same_stop"},
                         features={"current_seats": 3, "seat_delta": -1,
                                   "seat_source": "carried_same_stop"})
        result = run(update)
        self.assertIsNone(result["selected"]["remaining_seats"])
        self.assertEqual(result["selected"]["effective_seats"], 3)
        self.assertEqual(result["selected"]["seat_source"], "carried_same_stop")
        self.assertFalse(result["results"]["current_seat"]["predicted_full"])
        self.assertEqual(result["results"]["logistic_regression"]["score"], 0.6)

    def test_repeated_seats_use_confirmation_time_for_expiry(self):
        update = changed(features={"feature_observed_at": "2026-12-03T08:01:00+09:00",
                                   "seat_confirmed_at": "2026-12-03T08:04:30+09:00",
                                   "previous_observed_at": "2026-12-03T07:59:00+09:00"})
        artifact = make_artifact()
        result = run(update, artifact)["results"]["logistic_regression"]
        self.assertEqual(result["prediction_status"], "ready")
        self.assertEqual(artifact["models"]["a"].seen.iloc[0]["seat_observation_age_seconds"], 240)
        stale = changed(features={"feature_observed_at": "2026-12-03T08:01:00+09:00",
                                  "seat_confirmed_at": "2026-12-03T08:02:30+09:00",
                                  "previous_observed_at": "2026-12-03T07:59:00+09:00"})
        self.assertEqual(run(stale)["results"]["logistic_regression"]["abstain_reason"],
                         "stale_observation")
        carried = changed(selected_vehicle={"remaining_seats": None, "effective_seats": 2,
                                            "seat_source": "carried_previous_stop"},
                          features={"feature_observed_at": "2026-12-03T07:58:00+09:00",
                                    "seat_confirmed_at": "2026-12-03T07:59:00+09:00",
                                    "previous_observed_at": "2026-12-03T07:57:00+09:00",
                                    "seat_source": "carried_previous_stop"})
        self.assertEqual(run(carried)["results"]["logistic_regression"]["prediction_status"], "ready")

    def test_score_below_threshold_is_not_full(self):
        result = run(artifact=make_artifact(score=0.3))
        self.assertFalse(result["results"]["logistic_regression"]["predicted_full"])

    def test_missing_seats_are_not_treated_as_zero(self):
        update = changed(selected_vehicle={"remaining_seats": None},
                         features={"current_seats": None, "seat_delta": None},
                         hold_reason="unknown_current_seats")
        results = run(update)["results"]
        self.assertEqual(results["current_seat"]["abstain_reason"], "unknown_current_seats")
        self.assertIsNone(results["current_seat"]["predicted_full"])
        self.assertEqual(results["logistic_regression"]["abstain_reason"], "unknown_current_seats")

    def test_moving_seats_keep_current_rule_but_hold_model(self):
        update = changed(selected_vehicle={"state_cd": 0, "station_seq": 11, "remaining_seats": 2},
                         features={"current_seats": None, "seat_delta": None},
                         hold_reason="unattributed_moving_seats")
        result = run(update)
        self.assertEqual(result["selected"]["position_kind"], "between_stops")
        self.assertEqual(result["selected"]["station_seq"], 10)
        self.assertFalse(result["results"]["current_seat"]["predicted_full"])
        self.assertEqual(result["results"]["logistic_regression"]["abstain_reason"],
                         "unknown_current_seats")

    def test_unsupported_bucket_and_short_history_abstain(self):
        update = changed(prediction_time="2026-12-03T07:40:00+09:00",
                         selected_vehicle={"received_at": "2026-12-03T07:39:30+09:00"},
                         features={"time_bucket": "07:30",
                                   "feature_observed_at": "2026-12-03T07:39:00+09:00",
                                   "previous_observed_at": "2026-12-03T07:37:00+09:00"},
                         hold_reason="outside_training_support")
        results = run(update)["results"]
        self.assertEqual(results["historical_rate"]["abstain_reason"], "insufficient_history")
        self.assertEqual(results["logistic_regression"]["abstain_reason"], "outside_training_support")
        self.assertEqual(results["current_seat"]["prediction_status"], "ready")

    def test_old_position_is_not_shown_as_current(self):
        update = changed(selected_vehicle={"received_at": "2026-12-03T08:02:00+09:00"})
        result = run(update)
        self.assertIsNone(result["selected"])
        for method in result["results"].values():
            self.assertEqual(method["abstain_reason"], "stale_observation")

    def test_internal_hold_reasons_use_service_codes(self):
        result = run(changed(selected_vehicle=None, features=None, hold_reason="location_unavailable"))
        self.assertEqual(result["selection_reason"], "api_unavailable")
        self.assertEqual({m["abstain_reason"] for m in result["results"].values()}, {"api_unavailable"})
        stale = run(changed(hold_reason="stale_seats"))["results"]
        self.assertEqual(stale["current_seat"]["abstain_reason"], "stale_observation")
        self.assertEqual(stale["logistic_regression"]["abstain_reason"], "stale_observation")
        uncertain = run(changed(hold_reason="trip_uncertain"))
        self.assertEqual(uncertain["selection_reason"], "trip_unconfirmed")

    def test_previous_seats_after_current_observation_are_dropped(self):
        artifact = make_artifact()
        update = changed(features={"previous_observed_at": "2026-12-03T08:04:10+09:00"})
        run(update, artifact)
        row = artifact["models"]["a"].seen.iloc[0]
        self.assertTrue(math.isnan(row["previous_seats"]))
        self.assertTrue(math.isnan(row["seat_delta"]))

    def test_untrained_condition_abstains(self):
        result = run(condition="d")
        self.assertEqual(result["results"]["logistic_regression"]["abstain_reason"], "model_not_trained")

    def test_naive_prediction_time_is_rejected(self):
        with self.assertRaises(ValueError):
            run(changed(prediction_time="2026-12-03T08:05:00"))


if __name__ == "__main__":
    unittest.main()
