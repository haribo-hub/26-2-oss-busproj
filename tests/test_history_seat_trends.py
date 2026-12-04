from datetime import date
import unittest

import pandas as pd

from src.history_seat_trends import (
    NO_TAG, StopTrace, add_trend_labels, missing_tag_status,
    project_depletion, station_drop_profile, trend_status,
)


STOPS = (8, 9, 10, 11, 12, 13)
MEDIANS = {11: 5.0, 12: 5.0, 13: 4.0}


def trace_with(seats):
    return {
        seq: StopTrace(seats.get(seq), None, 20, "observed" if seq in seats else NO_TAG)
        for seq in STOPS
    }


class SeatTrendTests(unittest.TestCase):
    def test_depletion_is_projected_before_target_and_can_start_above_five(self):
        estimate = project_depletion(trace_with({8: 24, 9: 13, 10: 7}), STOPS, MEDIANS)
        self.assertEqual(estimate["last_seats"], 7)
        self.assertEqual(estimate["recent"], 6)
        self.assertEqual(estimate["depletion"], 12)
        self.assertEqual(trend_status(estimate, None), "trend_full")

    def test_twenty_seats_can_be_projected_to_run_out_before_target(self):
        estimate = project_depletion(trace_with({8: 60, 9: 40, 10: 20}), STOPS, MEDIANS)
        self.assertEqual(estimate["depletion"], 12)
        self.assertEqual(trend_status(estimate, None), "trend_full")

    def test_slow_or_reversed_trend_does_not_project_full(self):
        estimate = project_depletion(trace_with({8: 16, 9: 18, 10: 2}), STOPS, MEDIANS)
        self.assertEqual(trend_status(estimate, None), "insufficient_recent_drop")
        estimate = project_depletion(trace_with({8: 30, 9: 20, 10: 13}), STOPS, MEDIANS)
        self.assertEqual(trend_status(estimate, None, cap=10), "last_seats_above_cap")

    def test_depletion_at_target_or_downstream_positive_keeps_case_pending(self):
        estimate = project_depletion(trace_with({9: 18, 10: 12, 11: 6}), STOPS, MEDIANS)
        self.assertEqual(estimate["depletion"], 13)
        self.assertEqual(trend_status(estimate, None), "no_depletion_before_target")
        estimate = project_depletion(trace_with({8: 24, 9: 13, 10: 4}), STOPS, MEDIANS)
        self.assertEqual(trend_status(estimate, 1), "downstream_positive")

    def test_raw_candidates_and_unknown_times_break_the_missing_tail(self):
        trace = trace_with({8: 24, 9: 13, 10: 4})
        for status in ("valid_tag_unlinked", "nearby_tag_unlinked", "invalid_tag", "timing_unavailable"):
            with self.subTest(status=status):
                trace[12] = StopTrace(None, None, None, status)
                estimate = project_depletion(trace, STOPS, MEDIANS)
                self.assertEqual(trend_status(estimate, None), "missing_tail_not_confirmed")
        self.assertEqual(missing_tag_status([(50, 4)], 50, 60, 40, 70), "valid_tag_unlinked")
        self.assertEqual(missing_tag_status([(49, 0)], 50, 60, 40, 70), "nearby_tag_unlinked")
        self.assertEqual(missing_tag_status([(60, None)], 50, 60, 40, 70), "invalid_tag")
        self.assertEqual(missing_tag_status([(71, 0)], 50, 60, 40, 70), NO_TAG)

    def test_reference_profile_uses_only_early_train_observed_runs(self):
        traces = {str(i): trace_with({10: 25, 11: 20}) for i in range(20)}
        seed = dict(service_date=date(2026, 2, 1), split="train",
                    core_arrival_window=True, tag_full_label=0)
        rows = [{"event_id": ident, **seed} for ident in traces]
        for i, changes in enumerate([
            {"service_date": date(2026, 4, 1)},
            {"service_date": date(2026, 7, 1), "split": "validation"},
            {"service_date": date(2026, 9, 1), "split": "test"},
            {"tag_full_label": None},
        ]):
            event_id = f"excluded-{i}"
            traces[event_id] = trace_with({10: 50, 11: 0})
            rows.append({"event_id": event_id, **seed, **changes})
        profile = station_drop_profile(pd.DataFrame(rows), traces, STOPS)
        self.assertEqual(profile.loc[11, "size"], 20)
        self.assertEqual(profile.loc[11, "median"], 5)
        self.assertEqual(profile.loc[11, "drops_at_least_20"], 0)

    def test_e_is_additive_and_training_only(self):
        seed = dict(missing_reason="target_tag_unlinked", tag_full_label=None,
                    train_a=False, candidate_d=False, same_trip_stop_14_seats=None)
        rows = [
            {"event_id": "trend-train", "split": "train", **seed},
            {"event_id": "trend-test", "split": "test", **seed},
            {"event_id": "observed", "split": "train", **seed, "tag_full_label": 0, "train_a": True},
            {"event_id": "baseline", "split": "train", **seed, "candidate_d": True},
        ]
        data = pd.DataFrame(rows)
        traces = {row["event_id"]: trace_with({8: 24, 9: 13, 10: 4}) for row in rows}
        profile = pd.DataFrame({"median": MEDIANS})
        result = add_trend_labels(data, traces, STOPS, profile)
        pd.testing.assert_frame_equal(result[data.columns], data)
        self.assertEqual(result["candidate_e_trend"].tolist(), [True, True, False, False])
        self.assertEqual(result["train_e"].tolist(), [True, False, True, True])
        self.assertTrue(pd.isna(result.loc[2, "inferred_full_e"]))
