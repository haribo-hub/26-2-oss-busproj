from datetime import date
import unittest

import pandas as pd

from src.audit_bus_history import clock_seconds
from src.history_recovery import ApproachEvidence, assemble_snapshots, report_stops
from src.history_recovery_validation import departure_estimates, fit_time_profiles
from src.prepare_bus_history import at_kst


DAY = date(2026, 8, 3)
DISTANCES = {3: 4, 4: 3, 5: 2, 6: 1}
STATIONS = {str(seq): seq for seq in (*DISTANCES, 13)}


def stamp(time):
    return at_kst(DAY, clock_seconds(time))


def tag(stop, time, seats, vehicle="car-a"):
    return (str(stop), stop, vehicle, clock_seconds(time), seats)


def example():
    report = {
        3: ("070000", "070010"), 4: ("070100", "070110"),
        5: ("070200", ""), 6: ("070300", "070310"), 13: ("070400", "070410"),
    }
    tags = {tag(3, "070005", 10), tag(4, "070105", 0), tag(5, "070205", 3), tag(6, "070305", 5)}
    return report, tags


def frame_for(view, candidates):
    snapshots, observations, metadata = [], [], []
    for col, seq, time, kind in candidates:
        view.add_snapshot("sample", DAY, col, seq, clock_seconds(time), kind,
                          snapshots, observations, metadata)
    return assemble_snapshots(snapshots, observations, metadata, DISTANCES)


class HistoryRecoveryTests(unittest.TestCase):
    def test_standalone_origin_and_nonclock_marker(self):
        records = [
            ["운행일", "20260803", "", "", "vehicle"],
            ["", "1", "출발", "", "070001"],
            ["", "3", "도착", "", "노선진입"],
            ["", "3", "출발", "", ""],
            ["", "13", "도착", "", "070500"],
            ["", "3", "도착", "", "082000"],
        ]
        self.assertEqual(report_stops(records, {"1": 1, "3": 3, "13": 13}, 13),
                         [{1: ("", "070001"), 3: ("노선진입", ""), 13: ("070500", "")}])

    def test_zero_carries_and_later_positive_overrides_without_fake_delta(self):
        report, tags = example()
        view = ApproachEvidence([report], tags, DISTANCES, STATIONS)
        result = frame_for(view, [
            (0, 4, "070110", "departure_record"),
            (0, 5, "070200", "arrival_record"),
            (0, 5, "070205", "card_tag"),
        ]).set_index("prediction_time")
        origin = result.loc[stamp("070110")]
        self.assertEqual((origin["direct_current_seats"], origin["observed_seat_delta"]), (0, -10))
        carried = result.loc[stamp("070200")]
        self.assertEqual((carried["improved_current_seats"], carried["previous_valid_seats"]), (0, 0))
        self.assertEqual((carried["last_direct_station_seq"], carried["stops_since_last_direct"]), (4, 1))
        self.assertTrue(pd.isna(carried["observed_seat_delta"]))
        self.assertEqual(carried["seat_source"], "forward_filled_after_stop")
        resumed = result.loc[stamp("070205")]
        self.assertEqual((resumed["direct_current_seats"], resumed["improved_current_seats"]), (3, 3))
        self.assertEqual((resumed["current_tag_match_method"], resumed["observed_seat_delta"]), ("open_arrival", 3))

    def test_zero_carries_over_multiple_confirmed_stops(self):
        report, tags = example()
        view = ApproachEvidence(
            [report], {item for item in tags if item[1] in (3, 4)}, DISTANCES, STATIONS,
        )
        result = frame_for(view, [(0, 5, "070200", "arrival_record"), (0, 6, "070310", "departure_record")])
        self.assertEqual(result["improved_current_seats"].tolist(), [0, 0])
        self.assertEqual(result["confirmed_stops_since_last_direct"].tolist(), [1, 2])
        self.assertEqual(result["consecutive_unobserved_stops"].tolist(), [1, 2])
        self.assertTrue(result["observed_seat_delta"].isna().all())

    def test_future_removed_leaves_candidate_triggers_and_input_equal(self):
        report, tags = example()
        full = ApproachEvidence([report], tags | {tag(6, "070306", 21, "future-other-car")}, DISTANCES, STATIONS)
        cutoff = clock_seconds("070200")
        prefix_report = {
            seq: tuple(t if t and clock_seconds(t) <= cutoff else "" for t in clocks)
            for seq, clocks in report.items()
        }
        prefix = ApproachEvidence([prefix_report], {t for t in tags if t[3] <= cutoff}, DISTANCES, STATIONS)
        earlier = {key: kind for key, kind in full.triggers().items() if key[2] <= cutoff}
        self.assertEqual(earlier, prefix.triggers())
        format_clock = lambda value: f"{value // 3600:02}{value % 3600 // 60:02}{value % 60:02}"
        candidates = [(col, seq, format_clock(t), kind) for (col, seq, t), kind in sorted(earlier.items())]
        pd.testing.assert_frame_equal(frame_for(full, candidates), frame_for(prefix, candidates))

    def test_no_invented_stop_without_its_own_timestamp_or_linked_tag(self):
        report, tags = example()
        report[5] = ("", "")
        view = ApproachEvidence([report], {t for t in tags if t[1] != 5}, DISTANCES, STATIONS)
        self.assertFalse(any(seq == 5 for _, seq, _ in view.triggers()))
        self.assertIsNone(view._view(0, 3, clock_seconds("070010"), False)[0])
        self.assertEqual(view._view(0, 3, clock_seconds("070010"))[1], "unique_exact_stop")

    def test_tag_alone_requires_a_unique_plausible_run(self):
        report, tags = example()
        report[5] = ("", "")
        one = ApproachEvidence([report], tags, DISTANCES, STATIONS)
        key = (0, 5, clock_seconds("070205"))
        self.assertEqual(one.triggers()[key], "card_tag")
        competing = {4: ("070055", "070059"), 5: ("", ""), 6: ("071000", "071010")}
        two = ApproachEvidence([report, competing], tags, DISTANCES, STATIONS)
        self.assertNotIn(key, two.triggers())
        self.assertIsNone(two._view(1, 5, key[2])[0])

    def test_conflicting_tag_values_are_never_resolved_by_sort_order(self):
        report, tags = example()
        tags.add(tag(5, "070205", 8))
        view = ApproachEvidence([report], tags, DISTANCES, STATIONS)
        self.assertNotIn((0, 5, clock_seconds("070205")), view.triggers())
        _, _, points, _ = view._view(0, 5, clock_seconds("070205"))
        self.assertNotIn(5, points)
        self.assertEqual(points[4][-1][1], 0)

    def test_train_time_profiles_exclude_current_day_and_validation(self):
        rows = []
        for day, dwell, split in [(date(2026, 2, 2), 20, "train"), (date(2026, 2, 3), 80, "train"),
                                 (DAY, 500, "validation")]:
            for _ in range(20):
                rows.append({
                    "service_date": day, "split": split, "prediction_station_seq": 4,
                    "raw_arrival_at": at_kst(day, 25200), "raw_departure_at": at_kst(day, 25200 + dwell),
                    "prior_departure_at": at_kst(day, 25100), "next_arrival_at": at_kst(day, 25400),
                    "posthoc_bounded_tag_at": at_kst(day, 25203),
                })
        frame = pd.DataFrame(rows)
        profiles, frozen = fit_time_profiles(frame)
        self.assertEqual(profiles[date(2026, 2, 3)][4, "dwell"], 20)
        self.assertEqual(frozen[4, "dwell"], 50)
        predicted = departure_estimates(frame, profiles, frozen)
        self.assertTrue(pd.isna(predicted.iloc[0]["causal_estimate"]))
        self.assertEqual(predicted.iloc[-1]["causal_estimate"], stamp("070050"))
        moved_future = frame.copy()
        moved_future.loc[40:, "next_arrival_at"] = stamp("070025")
        changed = departure_estimates(moved_future, profiles, frozen)
        self.assertTrue(pd.isna(changed.iloc[-1]["arrival_plus_dwell_median"]))
        self.assertEqual(changed.iloc[-1]["causal_estimate"], stamp("070050"))

    def test_no_seat_crosses_a_run_boundary_for_the_same_vehicle(self):
        earlier, earlier_tags = example()
        later = {3: ("074000", "074010"), 4: ("074100", "074110"), 5: ("074200", "074210")}
        view = ApproachEvidence([earlier, later], earlier_tags, DISTANCES, STATIONS)
        vehicle, _, points, _ = view._view(1, 4, clock_seconds("074110"))
        self.assertIsNone(vehicle)
        self.assertEqual(points, {})
        observed_later = ApproachEvidence([earlier, later], earlier_tags | {tag(4, "074103", 42)}, DISTANCES, STATIONS)
        result = frame_for(observed_later, [(1, 4, "074110", "departure_record")]).iloc[0]
        self.assertEqual(result["direct_current_seats"], 42)
        self.assertTrue(pd.isna(result["previous_valid_seats"]))


if __name__ == "__main__":
    unittest.main()
