import unittest

import numpy as np
import pandas as pd

from src.evaluate_seat_model import FEATURES, METHODS, evaluate, evaluation_report


class HistoricalReportTests(unittest.TestCase):
    def test_frozen_history_independent_of_current_and_inference_never_scores(self):
        class AlwaysAlert:
            def predict_proba(self, features):
                return np.tile([0.0, 1.0], (len(features), 1))

        rows = pd.DataFrame({
            "event_id": ["missing", "known", "inferred"],
            "prediction_station_seq": [11, 11, 11], "split": ["test"] * 3,
            "tag_full_label": [1, 0, None], "eval_observed": [True, True, False],
            "label_source": ["observed_tag", "observed_tag", "inferred"],
            "current_seats": [None, 2, 0], "time_bucket": ["07:00", "07:30", "07:00"],
            "weekday": [0] * 3, "past_full_rate": [1.0] * 3,
        })
        for feature in FEATURES:
            if feature not in rows:
                rows[feature] = 0
        artifact = {
            "features": FEATURES, "min_history": 5,
            "rates": {"07:00": {"count": 5, "rate": 0.0}, "07:30": {"count": 4, "rate": 1.0}},
            "thresholds": {"historical_rate": 0.5, "a": 0.5, "d": None, "e": 0.5},
            "models": {"a": AlwaysAlert(), "d": None, "e": AlwaysAlert()},
            "support": {"a": {(11, "07:30", 0): 1}, "d": {}, "e": {}},
        }
        group = evaluate(rows, artifact)["splits"]["test"]["overall"]
        self.assertEqual(group["unknown_label_rows"], 1)
        self.assertEqual(group["paired"]["candidate_rows"], 0)
        self.assertEqual(group["methods"]["historical_rate"]["guided_rows"], 2)
        self.assertEqual(group["methods"]["historical_rate"]["full_misses"], 1)
        self.assertEqual(group["methods"]["current_seat"]["full_abstentions"], 1)
        self.assertEqual(group["methods"]["a"]["false_alarms"], 1)
        self.assertIsNone(group["methods"]["e"]["recall"])

    def test_same_trip_rows_coverage_and_common_classification(self):
        rows = pd.DataFrame({
            "event_id": ["full", "full", "nonfull", "unknown"],
            "prediction_station_seq": [10, 11, 11, 11],
            "split": ["test"] * 4,
            "observed_label": [1, 1, 0, None],
            "current_seat": [0, 1, 0, 0],
            "historical_rate": [1, 0, 0, None],
            "a": [0, None, 1, None],
            "d": [0, 1, 1, None],
            "e": [1, 1, 0, None],
        })
        split = evaluation_report(rows)["splits"]["test"]
        all_rows = split["overall"]
        self.assertEqual(all_rows["candidate_runs"], 3)
        self.assertEqual(all_rows["observed_full_rows"], 2)
        self.assertEqual(all_rows["observed_full_runs"], 1)
        self.assertEqual(all_rows["unknown_label_rows"], 1)
        self.assertEqual(all_rows["methods"]["a"]["guidance_coverage"], 0.5)
        self.assertEqual(all_rows["methods"]["a"]["full_abstentions"], 1)
        self.assertEqual(all_rows["methods"]["a"]["full_misses"], 1)
        self.assertEqual(all_rows["methods"]["a"]["false_alarms"], 1)
        self.assertEqual(all_rows["methods"]["current_seat"]["scored_rows"], 3)
        self.assertEqual(all_rows["paired"]["observed_rows"], 2)
        for name in METHODS:
            self.assertEqual(all_rows["paired"]["methods"][name]["scored_rows"], 2)
        self.assertEqual(split["by_station"]["11"]["observed_full_rows"], 1)

    def test_repeated_point_and_trip_across_splits_are_rejected(self):
        rows = pd.DataFrame({"event_id": ["r", "r"], "prediction_station_seq": [4, 4],
                             "split": ["test", "test"]})
        with self.assertRaisesRegex(ValueError, "두 번"):
            evaluation_report(rows)
        rows.loc[1, ["split", "prediction_station_seq"]] = ["validation", 5]
        with self.assertRaisesRegex(ValueError, "여러 날짜"):
            evaluation_report(rows)
