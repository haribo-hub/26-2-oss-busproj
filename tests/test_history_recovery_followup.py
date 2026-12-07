import unittest

import pandas as pd

from src.audit_bus_history import clock_seconds
from src.history_recovery import ApproachEvidence
from src.history_recovery_followup import ClosedTagRecovery, prefix_records, select_window
from src.history_recovery_seat_checks import apply_seat_loss, fit_seat_loss, seat_scores


STOPS = {"3": 3, "4": 4, "5": 5, "6": 6}
DISTANCES = {3: 4, 4: 3, 5: 2, 6: 1}


def clock(time):
    return clock_seconds(time)


def tag(stop, time, vehicle, seats):
    return str(stop), stop, vehicle, clock(time), seats


class ClosedTagRecoveryTests(unittest.TestCase):
    def test_small_early_offset_needs_recorded_departure_known_at_cutoff(self):
        raw = [{3: ("070000", "070010"), 4: ("070120", "070140")}]
        tags = {tag(4, "070115", "car", 32)}
        recover = ClosedTagRecovery(ApproachEvidence(raw, tags, DISTANCES, STOPS))
        self.assertIsNone(recover.seat_at(0, 4, clock("070120"), 5))
        self.assertIsNone(recover.seat_at(0, 4, clock("070140"), 0))
        self.assertEqual(recover.seat_at(0, 4, clock("070140"), 5),
                         (clock("070115"), 4, "car", 32, "closed_clock_offset"))

    def test_two_possible_trips_block_but_past_vehicle_can_disambiguate(self):
        trip_a = {3: ("070000", "070010"), 4: ("070120", "070140")}
        trip_b = {3: ("070035", "070050"), 4: ("070110", "")}
        tags = {tag(4, "070115", "car-a", 32)}
        recovery = ClosedTagRecovery(ApproachEvidence([trip_a, trip_b], tags, DISTANCES, STOPS))
        self.assertIsNone(recovery.seat_at(0, 4, clock("070140"), 5))
        tags.add(tag(3, "070045", "car-b", 50))
        resolved = ClosedTagRecovery(ApproachEvidence([trip_a, trip_b], tags, DISTANCES, STOPS))
        self.assertEqual(resolved.seat_at(0, 4, clock("070140"), 5)[2], "car-a")

    def test_prefix_removes_late_positive_and_future_report_ownership(self):
        raw = [{3: ("070000", "070010"), 4: ("070120", "070140"), 5: ("070230", "070250"),
                6: ("070320", "070340")}]
        tags = {tag(3, "070005", "car", 8), tag(4, "070115", "car", 0), tag(6, "070325", "car", 4)}
        cutoff = clock("070250")
        left = ClosedTagRecovery(ApproachEvidence(raw, tags, DISTANCES, STOPS))
        prefix_raw, prefix_tags = prefix_records(raw, tags, cutoff)
        right = ClosedTagRecovery(ApproachEvidence(prefix_raw, prefix_tags, DISTANCES, STOPS))
        self.assertEqual(left.seat_at(0, 5, cutoff, 5), right.seat_at(0, 5, cutoff, 5))
        self.assertEqual(left.seat_at(0, 5, cutoff, 5)[3], 0)
        self.assertEqual(left.seat_at(0, 6, clock("070340"), 5)[3], 4)

    def test_conflicting_same_second_values_never_pick_one_arbitrarily(self):
        raw = [{4: ("070120", "070140")}]
        tags = {tag(4, "070115", "car", 0), tag(4, "070115", "car", 2)}
        recovery = ClosedTagRecovery(ApproachEvidence(raw, tags, DISTANCES, STOPS))
        self.assertIsNone(recovery.seat_at(0, 4, clock("070140"), 5))

    def test_validation_selection_excludes_errors_and_does_not_use_test_split(self):
        rows = []
        for split in ("train", "validation"):
            for window, names in [(0, ("run-a",)), (10, ("run-a", "run-b")), (30, ("run-x",))]:
                rows.extend({"event_id": eid, "split": split, "window_seconds": window,
                             "independent_reference": True, "vehicle_matches_reference": eid != "run-x"}
                            for eid in names)
        frame = pd.DataFrame(rows)
        self.assertEqual(select_window(frame)[0], 10)
        frame = pd.concat([frame, pd.DataFrame([{
            "event_id": "test", "split": "test", "window_seconds": 30, "independent_reference": True,
            "vehicle_matches_reference": True,
        }])])
        self.assertEqual(select_window(frame)[0], 10)


class SeatEstimateTests(unittest.TestCase):
    def test_loss_fit_uses_prior_train_days_and_retains_real_zero(self):
        pairs = []
        for date, split, actual in (("2026-01-05", "train", 7), ("2026-01-06", "train", 3),
                                    ("2026-07-03", "validation", 1), ("2026-09-01", "test", 0)):
            pairs.extend({"service_date": date, "split": split, "checked_anchor_seats": 10, "seat_truth": actual,
                          "prediction_station_seq": 5, "stops_since_anchor": 1} for _ in range(20))
        profiles, frozen = fit_seat_loss(pd.DataFrame(pairs))
        inputs = pd.DataFrame([
            {"service_date": date, "split": split, "checked_anchor_seats": seats,
             "prediction_station_seq": 5, "stops_since_anchor": 1}
            for date, split, seats in [("2026-01-05", "train", 10), ("2026-01-06", "train", 10),
                                       ("2026-07-03", "validation", 10), ("2026-09-01", "test", 0),
                                       ("2026-09-01", "test", 2)]
        ])
        self.assertEqual(apply_seat_loss(inputs, profiles, frozen).tolist(), [10, 7, 5, 0, 1])

    def test_error_counts_distinguish_full_confusion_and_empty_groups(self):
        metrics = seat_scores(pd.Series([0, 3, 4]), pd.Series([3, 0, 4]))
        self.assertEqual(metrics["exact_matches"], 1)
        self.assertEqual(metrics["median_absolute_error"], 3)
        self.assertEqual(metrics["full_recovered_as_positive"], 1)
        self.assertEqual(metrics["positive_recovered_as_full"], 1)
        self.assertIsNone(seat_scores(pd.Series(dtype="float64"), pd.Series(dtype="float64"))["mae"])


if __name__ == "__main__":
    unittest.main()
