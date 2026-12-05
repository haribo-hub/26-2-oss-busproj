"""가상 운행으로 기준선·정답 분리와 평가 분모를 검사한다."""
from copy import deepcopy
import unittest

from src.seat_baseline import evaluate, predict_full


def example_run(trip_id="day1-out-1", current=2, at_arrival=0):
    before = {
        "trip_id": trip_id,
        "vehicle_id": "test-bus",
        "route_id": "233000136",
        "station_sequence": 12,
        "stateCd": "2",
        "observed_at": "2026-11-23T08:00:00+09:00",
        "remaining_seats": current,
    }
    arrival = dict(before, station_sequence=13, station_id="233002421", stateCd="1",
                   observed_at="2026-11-23T08:03:00+09:00", remaining_seats=at_arrival)
    return {"before": before, "arrival": arrival, "arrival_verified": True}


class BaselineTests(unittest.TestCase):
    def test_zero_positive_and_unknown_inputs(self):
        self.assertIs(predict_full(0), True)
        self.assertIs(predict_full(1), False)
        for invalid in (None, -1, True, False, 0.0, "0", ""):
            with self.subTest(invalid=invalid):
                self.assertIsNone(predict_full(invalid))

    def test_comparable_runs_and_error_counts(self):
        events = [
            example_run("miss", 2, 0),
            example_run("alarm", 0, 1),
            example_run("hit", 0, 0),
            example_run("safe", 1, 5),
            example_run("abstain", None, 0),
            example_run("no-arrival", 3, None),
        ]
        result = evaluate(events)
        self.assertEqual(result["eligible_runs"], 6)
        self.assertEqual(result["verified_labels"], 5)
        self.assertEqual(result["scored_runs"], 4)
        self.assertEqual(result["full_misses"], 1)
        self.assertEqual(result["false_alarms"], 1)
        self.assertEqual(result["full_abstentions"], 1)
        self.assertEqual(result["seat_matches"], 1)
        self.assertEqual(result["seat_mismatches"], 3)
        self.assertEqual(result["accuracy"], 0.5)
        self.assertEqual(result["guided_runs"], 5)
        self.assertEqual(result["abstained_runs"], 1)
        self.assertEqual(result["guidance_coverage"], 5 / 6)
        self.assertEqual(result["abstention_rate"], 1 / 6)

    def test_first_departure_uses_reception_time_even_with_unknown_seats(self):
        row = example_run(current=None)
        first = row["before"]
        later = dict(first, observed_at="2026-11-22T23:01:00Z", remaining_seats=0)
        earlier_stop = dict(first, station_sequence=11,
                            observed_at="2026-11-23T07:58:00+09:00", remaining_seats=0)
        dwelling = dict(first, stateCd="1",
                        observed_at="2026-11-23T07:59:00+09:00", remaining_seats=0)
        row["before"] = [later, dwelling, earlier_stop, first]
        result = evaluate([row])
        self.assertEqual(result["eligible_runs"], 1)
        self.assertEqual(result["verified_labels"], 1)
        self.assertEqual(result["abstained_runs"], 1)
        self.assertEqual(result["full_abstentions"], 1)
        self.assertEqual(result["scored_runs"], 0)
        self.assertEqual(result["seat_matches"] + result["seat_mismatches"], 0)

    def test_positive_seat_counts_are_compared_exactly(self):
        result = evaluate([example_run("same", 4, 4), example_run("different", 4, 3)])
        self.assertEqual(result["accuracy"], 1)
        self.assertEqual(result["seat_matches"], 1)
        self.assertEqual(result["seat_mismatches"], 1)

    def test_conflicting_first_departures_require_review(self):
        row = example_run(current=0)
        first = row["before"]
        row["before"] = [first, dict(first, remaining_seats=False)]
        with self.assertRaisesRegex(ValueError, "불일치"):
            evaluate([row])

    def test_mixed_trips_cannot_supply_the_first_departure(self):
        for change in ({"vehicle_id": "another-bus"}, {"trip_id": "another-trip"},
                       {"observed_at": "2026-11-22T08:00:00+09:00"}):
            with self.subTest(change=change):
                row = example_run()
                before = row["before"]
                row["before"] = [dict(before, **change), before]
                with self.assertRaisesRegex(ValueError, "같은 운행"):
                    evaluate([row])

    def test_full_abstentions_need_a_verified_full_arrival(self):
        unverified = example_run("unverified", None, 0)
        unverified["arrival_verified"] = False
        result = evaluate([unverified, example_run("not-full", None, 2)])
        self.assertEqual(result["abstained_runs"], 2)
        self.assertEqual(result["full_abstentions"], 0)

    def test_state_accepts_api_integer_and_string_codes(self):
        for departure, arrival in ((2, 1), ("2", "1")):
            with self.subTest(departure=departure, arrival=arrival):
                row = example_run()
                row["before"]["stateCd"] = departure
                row["arrival"]["stateCd"] = arrival
                self.assertEqual(evaluate([row])["scored_runs"], 1)

    def test_missing_or_nonarrival_state_cannot_label_a_target_observation(self):
        for state in (None, "2", 2, True, False):
            with self.subTest(state=state):
                row = example_run(current=0)
                if state is None:
                    del row["arrival"]["stateCd"]
                else:
                    row["arrival"]["stateCd"] = state
                result = evaluate([row])
                self.assertEqual(result["guided_runs"], 1)
                self.assertEqual(result["verified_labels"], 0)
                self.assertEqual(result["unlabeled_reasons"], {"wrong_arrival_state": 1})
                self.assertEqual(result["scored_runs"], 0)
                self.assertEqual(result["seat_matches"] + result["seat_mismatches"], 0)

    def test_identified_run_without_departure_counted_once_and_outside_coverage(self):
        missing = example_run("missing")
        at_stop = dict(missing["before"], stateCd=1)
        previous = dict(missing["before"], station_sequence=11)
        missing["before"] = [previous, at_stop]
        result = evaluate([missing, deepcopy(missing), example_run("departed")])
        self.assertEqual(result["missing_departure_runs"], 1)
        self.assertEqual(result["excluded_before_rows"], 1)
        self.assertEqual(result["duplicate_rows"], 1)
        self.assertEqual(result["eligible_runs"], 1)
        self.assertEqual(result["guided_runs"], 1)
        self.assertEqual(result["verified_labels"], 1)
        self.assertEqual(result["guidance_coverage"], 1)

    def test_identifiable_target_arrival_counts_missing_when_before_is_empty(self):
        for before in (None, []):
            with self.subTest(before=before):
                row = example_run()
                row["before"] = before
                result = evaluate([row])
                self.assertEqual(result["missing_departure_runs"], 1)
                self.assertEqual(result["excluded_before_rows"], 1)
                self.assertEqual(result["eligible_runs"], 0)
                self.assertEqual(result["verified_labels"], 0)

    def test_single_observation_requires_departure_sequence_and_state(self):
        for sequence, state in ((11, 2), (13, 2), (12, "1"), (12, None), (12, True)):
            with self.subTest(sequence=sequence, state=state):
                row = example_run()
                row["before"].update(station_sequence=sequence, stateCd=state)
                result = evaluate([row])
                self.assertEqual(result["missing_departure_runs"], 1)
                self.assertEqual(result["eligible_runs"], 0)
                self.assertIsNone(result["guidance_coverage"])

    def test_unobserved_and_unverified_arrivals_are_not_ground_truth(self):
        rows = [example_run("no-arrival"), example_run("unverified")]
        rows[0]["arrival"] = None
        rows[1]["arrival_verified"] = 1
        result = evaluate(rows)
        self.assertEqual(result["guided_runs"], 2)
        self.assertEqual(result["unlabeled_reasons"],
                         {"arrival_not_observed": 1, "arrival_not_verified": 1})
        self.assertEqual(result["scored_runs"], 0)
        self.assertIsNone(result["accuracy"])

    def test_arrival_must_be_same_run_at_actual_target_and_later(self):
        for field, value, reason in (
            ("route_id", "other", "different_trip"),
            ("vehicle_id", "other", "different_trip"),
            ("trip_id", "repeat-trip", "different_trip"),
            ("station_id", "other", "wrong_target"),
            ("station_sequence", 14, "wrong_target"),
            ("station_sequence", 13.0, "wrong_target"),
            ("observed_at", "2026-11-22T23:00:00Z", "invalid_arrival_time"),
            ("observed_at", "2026-11-22T22:59:59Z", "invalid_arrival_time"),
            ("observed_at", "2026-11-23T08:01", "invalid_arrival_time"),
            ("remaining_seats", -1, "unknown_arrival_seats"),
            ("remaining_seats", False, "unknown_arrival_seats"),
        ):
            with self.subTest(field=field, value=value):
                row = example_run()
                row["arrival"][field] = value
                result = evaluate([row])
                self.assertEqual(result["verified_labels"], 0)
                self.assertEqual(result["unlabeled_reasons"], {reason: 1})
                self.assertEqual(result["guided_runs"], 1)

    def test_arrival_must_share_korean_morning_service_date(self):
        # 현지 오전 8시의 UTC 표기는 전날 23시다.
        for arrival_time, accepted in (
            ("2026-11-23T08:03:00+09:00", True),
            ("2026-11-22T23:03:00Z", True),
            ("2026-11-23T23:03:00Z", False),
        ):
            with self.subTest(arrival_time=arrival_time):
                row = example_run()
                row["arrival"]["observed_at"] = arrival_time
                result = evaluate([row])
                self.assertEqual(result["verified_labels"], int(accepted))
                self.assertEqual(result["unlabeled_reasons"],
                                 {} if accepted else {"different_service_date": 1})

    def test_scope_and_missing_run_evidence_are_excluded(self):
        for field, value in (
            ("route_id", "other"),
            ("station_sequence", 40),
            ("trip_id", "   "), ("vehicle_id", None), ("observed_at", "08:00"),
        ):
            with self.subTest(field=field, value=value):
                row = example_run()
                row["before"][field] = value
                result = evaluate([row])
                self.assertEqual(result["excluded_before_rows"], 1)
                self.assertEqual(result["missing_departure_runs"], 0)
                self.assertEqual(result["eligible_runs"], 0)

    def test_duplicates_do_not_weight_runs_and_conflicts_require_review(self):
        row = example_run(current=0)
        self.assertEqual(evaluate([row, deepcopy(row)])["scored_runs"], 1)
        self.assertEqual(evaluate([row, deepcopy(row)])["duplicate_rows"], 1)
        conflicting = deepcopy(row)
        conflicting["before"]["remaining_seats"] = False
        with self.assertRaisesRegex(ValueError, "중복"):
            evaluate([row, conflicting])

    def test_missing_denominators_and_invalid_format(self):
        result = evaluate([])
        for field in ("accuracy", "guidance_coverage", "abstention_rate"):
            self.assertIsNone(result[field])
        for invalid in ({}, [None], [{"before": None}]):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                evaluate(invalid)


if __name__ == "__main__":
    unittest.main()
