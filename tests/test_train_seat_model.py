"""가상 STEP 4 운행에서 자료 결합, 누수 차단과 조건별 학습을 검증한다."""
import unittest

import pandas as pd

from src.train_seat_model import FEATURES, fit_models, prepare_data


def frames():
    # 검증·평가 날짜를 같은 월요일로 맞춰 실제 학습 지원 셀에서 채점한다.
    trips = [
        ("early", "2026-01-05", 1, "a"),
        ("same-day", "2026-01-05", 0, "a"),
        ("later", "2026-01-12", 0, "a"),
        ("infer-d", "2026-01-19", None, "d"),
        ("infer-e", "2026-01-26", None, "e"),
        ("valid-full", "2026-07-06", 1, "a"),
        ("valid-safe", "2026-07-13", 0, "a"),
        ("holdout", "2026-09-07", 1, "a"),
    ]
    events, features = [], []
    for name, day, label, condition in trips:
        month = int(day[5:7])
        split = "train" if month <= 6 else "validation" if month <= 8 else "test"
        train = split == "train"
        events.append({
            "event_id": name, "trip_id": name, "service_date": day, "split": split,
            "label_source": "observed_tag" if label is not None else "unknown",
            "tag_full_label": label, "inferred_full": 1 if condition == "d" else None,
            "inferred_full_e": 1 if condition != "a" else None,
            "train_a": train and condition == "a", "train_d": train and condition != "e",
            "train_e": train, "eval_observed": not train,
        })
        current = 3 if label == 0 else 0
        for seq in (11, 12):
            moment = f"{day}T07:{seq:02}:00+09:00"
            features.append({
                "event_id": name, "split": split, "prediction_station_seq": seq,
                "prediction_time": moment, "feature_observed_at": moment,
                "previous_observed_at": f"{day}T07:09:00+09:00",
                "time_bucket": "07:00", "current_seats": current, "previous_seats": 5,
                "seat_delta": current - 5, "stops_left": 13 - seq, "weekday": 0,
                "seat_observation_age_seconds": 0,
            })
    return pd.DataFrame(features), pd.DataFrame(events)


class TrainingTests(unittest.TestCase):
    def test_history_counts_distinct_trips_from_strictly_earlier_train_dates(self):
        features, events = frames()
        data, rates = prepare_data(features.sample(frac=1, random_state=4), events, min_history=2)
        by_trip = data.drop_duplicates("event_id").set_index("event_id")
        for trip in ("early", "same-day"):
            self.assertEqual(by_trip.at[trip, "past_sample_count"], 0)
            self.assertTrue(pd.isna(by_trip.at[trip, "past_full_rate"]))
        self.assertEqual(by_trip.at["later", "past_sample_count"], 2)
        self.assertEqual(by_trip.at["later", "past_full_rate"], 0.5)
        for trip in ("valid-full", "valid-safe", "holdout"):
            self.assertEqual(by_trip.at[trip, "past_sample_count"], 3)
            self.assertAlmostEqual(by_trip.at[trip, "past_full_rate"], 1 / 3)
        self.assertEqual(rates, {"07:00": {"count": 3, "rate": 1 / 3}})
        sparse, _ = prepare_data(features, events, min_history=4)
        self.assertTrue(sparse["past_full_rate"].isna().all())

    def test_experiment_labels_support_and_prediction_feature_whitelist(self):
        features, events = frames()
        features["target_seats"] = 1000
        data, rates = prepare_data(features, events, min_history=2)
        model = fit_models(data, rates, min_history=2)
        for condition, n_trips in (("a", 3), ("d", 4), ("e", 5)):
            summary = model["training_summary"][condition]
            self.assertEqual((summary["train_trips"], summary["train_rows"]), (n_trips, n_trips * 2))
            self.assertEqual(summary["positive_rows"], (n_trips - 2) * 2)
            self.assertEqual(model["support"][condition][(12, "07:00", 0)], n_trips)
            self.assertEqual(model["models"][condition].feature_names_in_.tolist(), FEATURES)
        self.assertNotIn("target_seats", model["features"])
        self.assertIn(model["selected_condition"], ("a", "d"))

    def test_final_labels_and_feature_values_do_not_influence_training_or_selection(self):
        features, events = frames()
        data, rates = prepare_data(features, events, min_history=1)
        original = fit_models(data, rates, min_history=1)
        events.loc[events["split"].eq("test"), "tag_full_label"] = 0
        test = features["split"].eq("test")
        features.loc[test, "current_seats"] = 99
        features.loc[test, "seat_delta"] = 94
        changed_data, changed_rates = prepare_data(features, events, min_history=1)
        changed = fit_models(changed_data, changed_rates, min_history=1)
        for key in ("thresholds", "training_summary", "selected_condition", "rates", "support"):
            self.assertEqual(original[key], changed[key])
        for condition in ("a", "d", "e"):
            self.assertEqual(original["models"][condition][-1].coef_.tolist(),
                             changed["models"][condition][-1].coef_.tolist())

    def test_missing_current_seat_blocks_logistic_but_historical_threshold_uses_its_label(self):
        features, events = frames()
        rows = features["event_id"].eq("valid-full")
        features.loc[rows, ["current_seats", "seat_delta", "feature_observed_at"]] = None
        data, rates = prepare_data(features, events, min_history=1)
        model = fit_models(data, rates, min_history=1)
        self.assertIsNone(model["thresholds"]["a"])
        self.assertIsNotNone(model["thresholds"]["historical_rate"])

    def test_inferred_label_never_replaces_observed_or_enables_validation(self):
        features, events = frames()
        events.loc[events["event_id"].eq("same-day"), ["inferred_full", "inferred_full_e"]] = 1
        data, rates = prepare_data(features, events, min_history=1)
        model = fit_models(data, rates, min_history=1)
        self.assertEqual(model["training_summary"]["d"]["positive_rows"], 4)
        events.loc[events["event_id"].eq("valid-full"), ["tag_full_label", "label_source"]] = [
            None, "inferred"]
        with self.assertRaises(ValueError):
            prepare_data(features, events)

    def test_invalid_keys_splits_or_future_observations_are_rejected(self):
        for issue in ("duplicate_event", "duplicate_trip", "duplicate_feature", "orphan",
                      "wrong_split", "wrong_bucket", "wrong_day", "future", "wrong_route"):
            with self.subTest(issue=issue):
                f, e = frames()
                if issue == "duplicate_event":
                    e = pd.concat([e, e.iloc[:1]])
                elif issue == "duplicate_trip":
                    e.loc[1, "trip_id"] = e.loc[0, "trip_id"]
                elif issue == "duplicate_feature":
                    f = pd.concat([f, f.iloc[:1]])
                elif issue == "orphan":
                    f.loc[0, "event_id"] = "unknown-trip"
                elif issue == "wrong_split":
                    e.loc[0, "split"] = "test"
                elif issue == "wrong_bucket":
                    f.loc[0, "time_bucket"] = "08:00"
                elif issue == "wrong_day":
                    e.loc[0, "service_date"] = "2026-01-06"
                elif issue == "future":
                    f.loc[0, "feature_observed_at"] = "2026-01-05T08:00:00+09:00"
                elif issue == "wrong_route":
                    e["route_id"] = "other"
                with self.assertRaises(ValueError):
                    prepare_data(f, e)

    def test_single_class_training_or_validation_produces_no_warning_threshold(self):
        f, e = frames()
        e.loc[e["train_a"], "tag_full_label"] = 0
        data, rates = prepare_data(f, e, min_history=1)
        model = fit_models(data, rates, min_history=1)
        self.assertIsNone(model["models"]["a"])
        self.assertIsNone(model["thresholds"]["a"])
        e.loc[e["split"].eq("validation"), "tag_full_label"] = 0
        data, rates = prepare_data(f, e, min_history=1)
        model = fit_models(data, rates, min_history=1)
        self.assertTrue(all(value is None for value in model["thresholds"].values()))


if __name__ == "__main__":
    unittest.main()
