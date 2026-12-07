"""최종 모델(B6 조건 2) 파일로 추적기 → 판정 경로의 좌석 유지·만료·0석 규칙을 확인한다.

가상 GBIS 응답을 쓰며, 실제 정답과 대조하는 성능 시험이 아니다.
"""
from datetime import timedelta
import unittest

import joblib

from src.live_bus_features import LiveBusTracker
from src.predict import guidance
from src.run_live import MODEL_PATH
from test_live_bus_features import START, bus, locations, record, station_id


def stations():
    return record("stations", [
        {"stationSeq": seq, "stationId": station_id(seq), "turnSeq": 39,
         "stationName": "기점진입전(미정차)" if seq == 2 else f"정류장 {seq}"}
        for seq in range(1, 46)
    ])


class FinalModelFlowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.artifact = joblib.load(MODEL_PATH)
        cls.condition = cls.artifact["selected_condition"]

    def setUp(self):
        self.tracker = LiveBusTracker(stations(), training_support=self.artifact["support"][self.condition])

    def judge(self, update):
        return guidance(self.artifact, update, condition=self.condition, source_kind="synthetic",
                        stream_id="test", update_id=1)

    def test_final_model_is_condition_2_with_zero_seat_hold(self):
        self.assertEqual(self.condition, "c2_new_observed")
        self.assertEqual(self.artifact["min_trained_seats"][self.condition], 1)
        self.assertIn("stop_gap", self.artifact["condition_features"][self.condition])

    def test_positive_seats_are_carried_until_new_seats_and_do_not_expire_on_their_own(self):
        # 2026-12-03(목) 07:30대 9~11번은 조건 2의 학습 지원 범위다.
        self.tracker.update(locations(60, bus(1, 9, 20, state=1)))
        first = self.judge(self.tracker.update(locations(120, bus(1, 10, 14, state=1))))
        self.assertEqual(first["selected"]["seat_source"], "api_stop")
        self.assertEqual(first["results"]["logistic_regression"]["prediction_status"], "ready")

        # 좌석이 연속으로 비어도(같은 정류장 → 다음 정류장) 같은 운행이면 최근 양수 좌석을 쓴다.
        same = self.tracker.update(locations(180, bus(1, 10, -1, state=2)))
        self.assertEqual(same["features"]["seat_source"], "carried_same_stop")
        self.assertEqual(self.judge(same)["results"]["logistic_regression"]["prediction_status"], "ready")
        moved = self.tracker.update(locations(240, bus(1, 11, -1, state=1)))
        self.assertEqual(moved["features"]["seat_source"], "carried_previous_stop")
        self.assertEqual(moved["features"]["stop_gap"], 1)
        result = self.judge(moved)
        self.assertEqual(result["selected"]["effective_seats"], 14)
        self.assertIsNone(result["selected"]["remaining_seats"])
        self.assertEqual(result["results"]["logistic_regression"]["prediction_status"], "ready")

        # 좌석을 처음 받은 지 120초가 훨씬 지나도 위치 응답이 이어지면 계속 판정한다.
        later = self.judge(self.tracker.update(locations(420, bus(1, 11, -1, state=2))))
        self.assertEqual(later["selected"]["seat_source"], "carried_previous_stop")
        self.assertEqual(later["results"]["logistic_regression"]["prediction_status"], "ready")

        # 새 유효 좌석이 들어오면 그 값으로 바꾼다.
        fresh = self.judge(self.tracker.update(locations(480, bus(1, 11, 9, state=2))))
        self.assertEqual((fresh["selected"]["effective_seats"], fresh["selected"]["seat_source"]), (9, "api_stop"))

        # 위치 응답이 120초 넘게 끊기면 위치 만료로 모든 방법이 보류한다.
        stale = self.judge(self.tracker.current(START + timedelta(seconds=601)))
        self.assertIsNone(stale["selected"])
        self.assertEqual(stale["selection_reason"], "stale_observation")
        self.assertTrue(all(r["prediction_status"] == "abstained" for r in stale["results"].values()))

    def test_zero_seats_are_kept_as_current_full_and_regression_abstains(self):
        zero = self.judge(self.tracker.update(locations(60, bus(2, 10, 0, state=1))))
        self.assertTrue(zero["results"]["current_seat"]["predicted_full"])
        self.assertEqual(zero["results"]["logistic_regression"]["abstain_reason"], "outside_training_support")

        # 이전에 확인한 0석은 다음 정류장으로 넘어가도 새 유효 좌석이 들어올 때까지 유지한다.
        for seconds, seq in ((120, 10), (180, 11), (360, 11)):
            kept = self.judge(self.tracker.update(locations(seconds, bus(2, seq, -1, state=1))))
            self.assertEqual(kept["selected"]["effective_seats"], 0)
            self.assertEqual(kept["selected"]["seat_source"], "carried_zero")
            self.assertTrue(kept["results"]["current_seat"]["predicted_full"])
            self.assertEqual(kept["results"]["logistic_regression"]["abstain_reason"],
                             "outside_training_support")

        fresh = self.judge(self.tracker.update(locations(420, bus(2, 11, 3, state=2))))
        self.assertEqual(fresh["selected"]["effective_seats"], 3)
        self.assertFalse(fresh["results"]["current_seat"]["predicted_full"])
        self.assertEqual(fresh["results"]["logistic_regression"]["prediction_status"], "ready")


if __name__ == "__main__":
    unittest.main()
