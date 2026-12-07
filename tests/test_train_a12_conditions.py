"""A12 v2 학습 자료로 네 조건을 학습할 때 입력·정답·평가 범위를 지키는지 작은 가상 자료로 확인한다."""
import unittest

import numpy as np
import pandas as pd

from src.train_a12_conditions import CONDITIONS, load_rows, model_inputs, past_rates, run
from src.train_seat_model import FEATURES


def make_rows():
    """학습 1~6일, 검증 7~8일, 평가 9~10일. 운행마다 10·11번 두 예측 지점."""
    rows = []
    for day in range(1, 11):
        split = "train" if day <= 6 else "validation" if day <= 8 else "test"
        date = f"2026-01-{day:02d}"
        for trip in range(6):
            full = trip == 0
            # 추정 정답: 학습 구간의 마지막 운행은 직접 관측이 없고 0석 추정 만석이다.
            inferred = split == "train" and trip == 5
            event = f"{date}-{trip}"
            for seq, stops_left, gap in ((10, 3, 0), (11, 2, 1)):
                seats = (0 if inferred else 2 + trip * 3 if not full else 1)
                direct = gap == 0
                rows.append({
                    "event_id": event, "service_date": date, "split": split,
                    "prediction_station_seq": seq, "stops_left": stops_left,
                    "time_bucket": "07:00", "weekday": day % 5,
                    "v2_seat_source": "direct_card_tag" if direct else "forward_filled_after_stop",
                    "seats_ffill": seats, "seats_after_stop": seats,
                    "previous_valid_seats": seats + 4 if direct else seats,
                    "observed_seat_delta": -4 if direct else np.nan,
                    "v2_observation_age_seconds": 30 if direct else 200, "v2_stop_gap": gap,
                    "label_observed": (np.nan if inferred else int(full)) if split == "train" else np.nan,
                    "label_train_observed_or_inferred": (1 if inferred else int(full)) if split == "train" else np.nan,
                    "label_eval_observed": int(full) if split != "train" else np.nan,
                    "eligible_train_observed": split == "train" and not inferred,
                    "eligible_train_observed_or_inferred": split == "train",
                })
    # 예측 시각이 없는 후보(좌석·시간대 없음)도 섞여 있다.
    rows.append(dict(rows[-1], event_id="2026-01-10-x", prediction_station_seq=10, time_bucket=np.nan,
                     weekday=np.nan, seats_ffill=np.nan, seats_after_stop=np.nan,
                     v2_seat_source="unknown", label_eval_observed=np.nan))
    frame = pd.DataFrame(rows)
    frame["eligible_train_observed"] = frame["eligible_train_observed"].map(str)
    frame["eligible_train_observed_or_inferred"] = frame["eligible_train_observed_or_inferred"].map(str)
    return frame


def loaded(frame):
    """CSV와 같은 형식으로 읽힌 자료를 load_rows 검사에 통과시킨다."""
    from io import StringIO

    buffer = StringIO()
    frame.to_csv(buffer, index=False)
    buffer.seek(0)
    return load_rows(buffer)


class InputTests(unittest.TestCase):
    def test_old_inputs_use_only_direct_tags_and_new_inputs_add_stop_gap(self):
        rows = loaded(make_rows())
        rate, _ = past_rates(rows)
        old = model_inputs(rows, "old", rate)
        new = model_inputs(rows, "ffill", rate)
        filled = rows["v2_seat_source"].eq("forward_filled_after_stop")
        self.assertEqual(list(old.columns), FEATURES)
        self.assertEqual(list(new.columns), [*FEATURES, "stop_gap"])
        self.assertTrue(old.loc[filled, "current_seats"].isna().all())
        self.assertTrue(new.loc[filled, "current_seats"].notna().all())
        self.assertTrue(new.loc[filled, "seat_delta"].isna().all())
        self.assertTrue(new.loc[filled, "stop_gap"].eq(1).all())

    def test_past_rate_uses_only_earlier_days(self):
        rows = loaded(make_rows())
        rate, _ = past_rates(rows, min_history=5)
        first = rows["service_date"].eq("2026-01-01").to_numpy()
        self.assertTrue(np.isnan(rate[first]).all())
        # 1~6일 학습 운행 중 직접 관측은 하루 5운행, 그중 만석 1운행이다.
        later = rows["service_date"].eq("2026-01-09").to_numpy()
        self.assertTrue(np.allclose(rate[later], 6 / 30))

    def test_evaluation_label_in_training_split_is_rejected(self):
        frame = make_rows()
        frame.loc[0, "label_eval_observed"] = 0
        with self.assertRaises(ValueError):
            loaded(frame)


class RunTests(unittest.TestCase):
    def test_conditions_train_and_evaluate_on_observed_labels(self):
        artifact, report = run(loaded(make_rows()))
        self.assertEqual(set(artifact["models"]), set(CONDITIONS))
        self.assertIn(artifact["selected_condition"], ("c1_old_observed", "c2_new_observed",
                                                       "c3_old_observed_inferred", "c4_new_observed_inferred"))
        summaries = artifact["training_summary"]
        # 직접 관측 정답만 쓰면 0석 학습 행이 없어 0석 입력은 학습 범위 밖이다.
        self.assertEqual(artifact["min_trained_seats"]["c2_new_observed"], 1)
        self.assertEqual(summaries["c2_new_observed"]["zero_seat_train_rows"], 0)
        # 추정 만석(0석)을 넣으면 0석 행이 학습에 들어간다.
        self.assertEqual(artifact["min_trained_seats"]["c4_new_observed_inferred"], 0)
        self.assertEqual(summaries["c4_new_observed_inferred"]["zero_seat_train_rows"], 12)
        self.assertEqual(summaries["c1_old_observed"]["train_rows"], 30)
        self.assertEqual(summaries["c2_new_observed"]["train_rows"], 60)
        self.assertEqual(artifact["condition_features"]["c1_old_observed"], FEATURES)
        self.assertIn("historical_rate", artifact["thresholds"])
        test = report["conditions"]["c2_new_observed"]["test"]
        # 평가 후보는 직접 관측 정답이 있는 행만이다(예측 시각 없는 후보 제외).
        self.assertEqual(test["candidate_rows"], 24)
        self.assertEqual(test["full_rows"], 4)
        self.assertEqual(report["conditions"]["c1_old_observed"]["test"]["ready_rows"], 12)


if __name__ == "__main__":
    unittest.main()
