import unittest

import pandas as pd

from src.export_a12_handoff import FEATURE_CONTEXT, comparison_inputs


def fixed_example():
    rows = pd.DataFrame(dict.fromkeys(FEATURE_CONTEXT, [None] * 5))
    rows["event_id"] = ["a", "b", "c", "d", "e"]
    rows["prediction_station_seq"] = 11
    rows["split"] = ["train", "train", "train", "test", "test"]
    rows["v2_input_current_seats"] = [10, 0, None, 9, None]
    rows["v2_estimated_after_stop_seats"] = [7, None, None, None, None]
    rows["tag_full_label"] = [0, None, 0, 1, None]
    rows["v2_training_label"] = [0, 1, 0, None, None]
    rows["observed_eval_label"] = [None, None, None, 1, None]
    rows["v2_train_observed"] = [True, False, False, False, False]
    rows["v2_train_observed_inferred"] = [True, True, False, False, False]
    return rows


class A12HandoffTests(unittest.TestCase):
    def test_pair_uses_identical_candidates_and_keeps_labels_separate(self):
        result = comparison_inputs(fixed_example())
        self.assertEqual(result["seats_ffill"].dropna().tolist(), [10, 0, 9])
        self.assertEqual(result["seats_after_stop"].dropna().tolist(), [7, 0, 9])
        self.assertEqual(result["label_train_inferred"].dropna().tolist(), [1])
        self.assertEqual(result.loc[1, "label_source_train"], "inferred_last_zero")
        self.assertTrue(pd.isna(result.loc[3, "label_train_observed_or_inferred"]))
        self.assertEqual(result.loc[3, "label_eval_observed"], 1)

    def test_trial_label_in_evaluation_split_is_rejected(self):
        fixed = fixed_example()
        fixed.loc[4, "v2_training_label"] = 1
        with self.assertRaisesRegex(ValueError, "라벨"):
            comparison_inputs(fixed)


if __name__ == "__main__":
    unittest.main()
