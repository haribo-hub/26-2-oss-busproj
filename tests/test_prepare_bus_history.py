from datetime import date
import unittest

import pandas as pd

from src.audit_bus_history import DayEvidence
from src.prepare_bus_history import build_event, build_features, recover_target_tags, snapshot_records


SERVICE_DAY = date(2026, 3, 20)
REPORT = "03/20/233000136_41086004_20260320_STOP.csv"
STATIONS = {str(200000000 + sequence): sequence for sequence in range(7, 15)}
DISTANCES = {sequence: 13 - sequence for sequence in range(7, 13)}


def make_example(readings, missing=(), compare_plates=False):
    """같은 차량의 두 회차를 30분 간격으로 만든다."""
    second_plate = "different_plate" if compare_plates else "same_plate"
    report = [["", "", "", "", "same_plate", second_plate]]
    for station_id, sequence in STATIONS.items():
        minute = sequence - 6
        start = "" if (sequence, "도착") in missing else f"07:{minute:02}:00"
        end = "" if (sequence, "출발") in missing else f"07:{minute:02}:20"
        report.append(["", station_id, "도착", "", start, f"07:{minute + 30:02}:00"])
        report.append(["", station_id, "출발", "", end, f"07:{minute + 30:02}:20"])
    tags = {
        (str(200000000 + sequence), sequence, "same_vehicle",
         7 * 3600 + (sequence - 6 + offset) * 60 + second, seats)
        for sequence, offset, second, seats in readings
    }
    return DayEvidence(tags, report, STATIONS, 13)


def event_for(evidence, column=0, day=SERVICE_DAY):
    recovered = recover_target_tags(evidence, [evidence.vehicle(col) for col in range(2)])
    return build_event(day, REPORT, evidence, column, DISTANCES, recovered.get(column))


def snapshot(evidence, sequence):
    row, tags = snapshot_records(SERVICE_DAY, event_for(evidence), evidence, 0, sequence, DISTANCES)
    return build_features([row], tags).iloc[0]


class PrepareBusHistoryTests(unittest.TestCase):
    def test_d_keeps_earlier_zero_and_does_not_borrow_other_run(self):
        evidence = make_example([
            (7, 0, 5, 7), (8, 0, 5, 0), (8, 0, 10, 0),
            (12, 30, 5, 42), (14, 30, 5, 40),
        ])
        event, other = event_for(evidence), event_for(evidence, 1)
        self.assertTrue(event["candidate_d"])
        self.assertFalse(event["candidate_c"])
        self.assertFalse(event["candidate_b"])
        self.assertIsNone(event["tag_full_label"])
        self.assertEqual(event["last_zero_distance_band"], "5_or_more_stops")
        self.assertEqual(event["last_zero_elapsed_seconds"], 290)
        self.assertEqual(event["consecutive_zero_tag_count"], 2)
        self.assertEqual(event["consecutive_zero_stop_count"], 1)
        self.assertIsNone(event["same_trip_stop_14_seats"])
        self.assertEqual(other["same_trip_stop_14_seats"], 40)
        self.assertNotEqual(event["trip_id"], other["trip_id"])

    def test_b_and_c_are_stricter_subsets_of_d(self):
        prior = [(10, 0, 5, 7), (12, 0, 5, 0)]
        event = event_for(make_example(prior + [(14, 0, 5, 0)]))
        self.assertTrue(all(event[key] for key in ("candidate_b", "candidate_c", "candidate_d")))
        event = event_for(make_example(prior + [(14, 0, 5, 40)]))
        self.assertFalse(event["candidate_b"])
        self.assertTrue(event["candidate_c"])
        self.assertTrue(event["candidate_d"])

    def test_same_vehicle_cannot_supply_a_tag_to_two_overlapping_columns(self):
        evidence = make_example([
            (8, 0, 5, 7), (10, 0, 5, 4), (13, 0, 5, 0),
            (8, 30, 5, 7), (10, 30, 5, 4),
        ], compare_plates=True)
        station_id, arrivals, departures = evidence.slots[13]
        arrivals[1], departures[1] = arrivals[0], departures[0]
        evidence.intervals[station_id][1] = (1, arrivals[1], departures[1])
        self.assertIsNone(event_for(evidence)["tag_seats"])
        self.assertIsNone(event_for(evidence, 1)["tag_seats"])

    def test_positive_ends_zero_assumption_and_new_zero_can_restart(self):
        prior = [(7, 0, 5, 9), (9, 0, 5, 0), (10, 0, 5, 2)]
        event = event_for(make_example(prior))
        self.assertFalse(event["candidate_d"])
        self.assertTrue(event["zero_to_positive_before_target"])
        self.assertEqual(event["reversal_positive_seats"], 2)
        event = event_for(make_example(prior + [(11, 0, 5, 0)]))
        self.assertTrue(event["candidate_d"])
        self.assertEqual(event["last_zero_distance_band"], "2_to_4_stops")
        self.assertEqual(event["consecutive_zero_tag_count"], 1)

    def test_observed_positive_and_zero_win_over_inference(self):
        for seats in (0, 3):
            with self.subTest(seats=seats):
                event = event_for(make_example([(9, 0, 5, 1), (11, 0, 5, 0), (13, 0, 5, seats)]))
                self.assertEqual(event["label_source"], "observed_tag")
                self.assertEqual(event["tag_full_label"], int(seats == 0))
                self.assertIsNone(event["inferred_full"])

    def test_fallback_recovers_a_real_tag_even_if_timestamps_are_missing(self):
        prior = [(8, 0, 5, 7), (10, 0, 5, 3), (13, 0, 5, 4)]
        for missing in (((13, "출발"),), ((13, "도착"),), ((13, "도착"), (13, "출발"))):
            with self.subTest(missing=missing):
                event = event_for(make_example(prior, missing))
                self.assertEqual(event["tag_match_method"], "bounded_window")
                self.assertEqual(event["tag_seats"], 4)
                self.assertFalse(event["candidate_d"])
                if (13, "도착") in missing:
                    self.assertIsNone(event["target_arrival_at"])
                    self.assertFalse(event["train_a"])

    def test_fallback_does_not_link_contested_tag(self):
        evidence = make_example(
            [(8, 0, 5, 7), (10, 0, 5, 3), (13, 0, 5, 4), (8, 30, 5, 9), (10, 30, 5, 9)],
            ((13, "출발"),),
        )
        _, arrivals, _ = evidence.slots[13]
        _, next_arrivals, _ = evidence.slots[14]
        arrivals[1] = arrivals[0]
        next_arrivals[0] = arrivals[0] + 60
        self.assertIsNone(event_for(evidence)["tag_seats"])

    def test_d_allows_missing_dwell_but_rejects_conflicting_upstream_seats(self):
        prior = [(9, 0, 5, 0), (11, 0, 5, 0)]
        event = event_for(make_example(prior, ((13, "출발"),)))
        self.assertIsNone(event["target_dwell_seconds"])
        self.assertTrue(event["candidate_d"])
        event = event_for(make_example(prior + [(12, 0, 5, 0), (12, 0, 5, 4)]))
        self.assertIsNone(event["inferred_full"])
        self.assertEqual(event["missing_reason"], "conflicting_seats")

    def test_only_training_uses_inference_and_eval_uses_observed_tags(self):
        autumn = date(2026, 9, 1)
        evidence = make_example([(9, 0, 5, 7), (11, 0, 5, 0)])
        event = event_for(evidence, day=autumn)
        self.assertTrue(event["candidate_d"])
        self.assertFalse(event["train_d"])
        self.assertFalse(event["eval_observed"])
        event = event_for(make_example([(9, 0, 5, 7), (11, 0, 5, 0), (13, 0, 5, 0)]), day=autumn)
        self.assertTrue(event["eval_observed"])

    def test_future_tags_cannot_identify_an_earlier_snapshot(self):
        prior = [(10, 0, 5, 3)]
        missing = snapshot(make_example(prior), 10)
        with_future = snapshot(make_example(prior + [(12, 0, 5, 0), (13, 0, 5, 0)]), 10)
        pd.testing.assert_series_equal(missing, with_future)
        self.assertTrue(pd.isna(with_future["current_seats"]))

    def test_delta_uses_last_earlier_stop_without_filling_current(self):
        prior = [(8, 0, 5, 9), (9, 0, 5, 7), (10, 0, 5, 5), (10, 0, 10, 3)]
        snapshot_row = snapshot(make_example(prior), 10)
        self.assertEqual(snapshot_row["current_seats"], 3)
        self.assertEqual(snapshot_row["previous_seats"], 7)
        self.assertEqual(snapshot_row["seat_delta"], -4)
        self.assertEqual(snapshot_row["previous_station_seq"], 9)
        self.assertEqual(snapshot_row["previous_observed_at"].strftime("%H:%M:%S"), "07:03:05")
        self.assertEqual(snapshot_row["weekday"], 4)
        self.assertEqual(snapshot_row["seat_observation_age_seconds"], 10)
        earlier = snapshot(make_example(prior + [(11, 0, 5, 0), (13, 0, 5, 4)]), 10)
        pd.testing.assert_series_equal(snapshot_row, earlier)
        missing = snapshot(make_example(prior), 11)
        self.assertTrue(pd.isna(missing["current_seats"]))
        self.assertTrue(pd.isna(missing["seat_delta"]))
        self.assertEqual(missing["previous_station_seq"], 10)
        self.assertEqual(missing["previous_seats"], 3)
        self.assertEqual(missing["seat_observation_age_seconds"], 70)

    def test_missing_departure_does_not_use_tags_or_create_time_features(self):
        prior = [(8, 0, 5, 9), (9, 0, 5, 7), (10, 0, 5, 5)]
        missing = snapshot(make_example(prior, ((10, "출발"),)), 10)
        self.assertEqual(missing["input_missing_reason"], "departure_time_unavailable")
        for name in ("prediction_time", "current_seats", "previous_station_seq",
                     "previous_observed_at", "weekday", "seat_observation_age_seconds"):
            self.assertTrue(pd.isna(missing[name]), name)
