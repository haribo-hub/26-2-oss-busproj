"""실시간 예측과 첫 API 도착의 시간·회차 연결을 확인한다."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
import unittest

from src.replay_seat_model import first_arrivals, summarize


KST = timezone(timedelta(hours=9))
AT = datetime(2026, 12, 3, 8, tzinfo=KST)


def predictions(value):
    return dict.fromkeys(("current_seat", "historical_rate", "logistic_regression"), value)


class ReplayTests(unittest.TestCase):
    def test_only_prior_predictions_for_the_same_run_are_scored(self):
        first = (41, AT)
        repeated = (41, AT + timedelta(hours=1))
        next_day = AT + timedelta(days=1)
        points = {
            first: [(AT, predictions(False)), (AT + timedelta(minutes=1), predictions(True)),
                    (AT + timedelta(minutes=3), predictions(False))],
            repeated: [(repeated[1], predictions(True))],
            (50, AT): [(AT, predictions(True))],
        }
        arrivals = {first: (AT + timedelta(minutes=3), 0), (50, AT): (next_day, 1)}
        result = summarize(points, arrivals)
        self.assertEqual(result["selected_trips"], 3)
        self.assertEqual(result["direct_full_selected_trips"], 1)
        self.assertEqual(result["all_three_ready_labeled_points"], 2)
        self.assertEqual(result["methods_on_labeled_points"]["current_seat"], {
            "ready_points": 2, "abstained_points": 0, "full_misses": 1, "false_alarms": 0,
            "nonfull_trips_with_an_alert": 0, "first_alert_lead_seconds_on_full_runs": [120],
        })

    def test_unobserved_full_events_do_not_create_recall(self):
        key = (9, AT)
        points = {key: [(AT, predictions(None))]}
        result = summarize(points, {key: (AT + timedelta(minutes=1), 3)})
        self.assertEqual(result["direct_full_selected_trips"], 0)
        self.assertEqual(result["direct_nonfull_selected_trips"], 1)
        self.assertEqual(result["all_three_ready_labeled_points"], 0)
        self.assertEqual(result["methods_on_labeled_points"]["current_seat"]["abstained_points"], 1)

    def test_first_arrival_keeps_missing_seats_and_rejects_non_target_and_stale_rows(self):
        target = {"routeId": 11, "stationId": 22, "stationSeq": 13, "stateCd": 1, "vehId": 3}
        live = SimpleNamespace(ROUTE_ID=11, TARGET_ID=22, TARGET_SEQ=13,
                               api_number=lambda v: v, record_time=lambda row: row["at"],
                               read_response=lambda row, name: (None, [row["bus"]]))
        pos = SimpleNamespace(sequence=13, state=1, seats=None)
        trip = SimpleNamespace(started_at=AT, last_seen=AT, position=pos)
        tracker = SimpleNamespace(location_status=None, location_received=AT, trips={3: trip})
        ledger = {}
        for different in (dict(stationId=2), dict(routeId=1), dict(stationSeq=12), dict(stateCd=2)):
            first_arrivals({"operation": "locations", "at": AT, "bus": dict(target, **different)},
                           tracker, live, ledger)
        self.assertFalse(ledger)
        first_arrivals({"operation": "locations", "at": AT, "bus": target}, tracker, live, ledger)
        later = AT + timedelta(minutes=1)
        tracker.location_received = later
        trip.last_seen = later
        pos.seats = 0
        first_arrivals({"operation": "locations", "at": later, "bus": target}, tracker, live, ledger)
        self.assertEqual(ledger, {(3, AT): (AT, None)})
        first_arrivals({"operation": "locations", "at": later + timedelta(days=1), "bus": target},
                       tracker, live, ledger)
        self.assertEqual(len(ledger), 1)


if __name__ == "__main__":
    unittest.main()
