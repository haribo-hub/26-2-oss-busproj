"""가상 GBIS 응답과 보관 모델 A로 실행부의 발행 계약을 확인한다."""

from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import call, patch

from src import run_live
from test_live_bus_features import START, bus, locations, record, station_id


def failed(expected_operation, seconds=0):
    return {
        "operation": expected_operation,
        "requested_at": (START + timedelta(seconds=seconds)).isoformat(),
        "received_at": None,
        "payload": None,
        "error": {
            "reason": "timeout",
            "failed_at": (START + timedelta(seconds=seconds)).isoformat(),
        },
    }


class RunLiveTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.public = self.folder / "public"
        self.public.mkdir()
        self.output = self.public / "latest.json"
        self.raw = self.folder / "raw"
        self.stations = record("stations", [
            {"stationSeq": seq, "stationId": station_id(seq), "turnSeq": 39,
             "stationName": "경유(미정차)" if seq == 2 else f"정류장 {seq}"}
            for seq in range(1, 40)
        ], -1)

    def execute(self, responses, seconds):
        frames = []
        original = run_live.save_latest

        def save_and_read(path, result):
            original(path, result)
            frames.append(json.loads(path.read_text(encoding="utf-8")))

        with (
            patch.object(run_live.collect, "RAW_DIR", self.raw),
            patch.object(run_live.probe_api, "load_key", return_value="test-key"),
            patch.object(run_live.probe_api, "fetch_record", side_effect=responses) as fetch,
            patch.object(run_live.joblib, "load", wraps=run_live.joblib.load) as load,
            patch.object(run_live, "LiveBusTracker", wraps=run_live.LiveBusTracker) as tracker,
            patch.object(run_live, "datetime", wraps=datetime) as clock,
            patch.object(run_live.time, "monotonic", return_value=0),
            patch.object(run_live.time, "sleep") as sleep,
            patch.object(run_live, "save_latest", side_effect=save_and_read),
            redirect_stdout(StringIO()),
            redirect_stderr(StringIO()),
        ):
            clock.now.side_effect = [START + timedelta(seconds=s) for s in seconds]
            status = run_live.main(["--output", str(self.output), "--count", str(len(seconds))])
            self.assertEqual(status, 0)
            load.assert_called_once_with(run_live.MODEL_PATH)
            self.assertEqual(sleep.call_args_list, [call(60)] * (len(seconds) - 1))
            self.assertEqual([args.args[0] for args in fetch.call_args_list],
                             [row["operation"] for row in responses])
            return frames, tracker.call_count

    def test_publishes_model_a_switches_and_recovers_using_existing_tracker(self):
        switched = (bus(1, 13, 0, state=1), bus(2, 11, 7))
        frames, tracker_inits = self.execute([
            self.stations,
            locations(0, bus(1, 12, 6), bus(2, 10, 9)),
            locations(60, *switched),
            locations(120, *switched, server_seconds=60),
            locations(181, bus(2, 12, 0), server_seconds=30),
            failed("locations", 240),
            locations(300, bus(3, 11, 0)),
            locations(360, bus(3, 13, 0, state=1)),
            locations(420, code=4),
        ], [0, 60, 120, 181, 240, 300, 360, 420])

        self.assertEqual(tracker_inits, 1)
        self.assertEqual([row["update_id"] for row in frames], list(range(1, 9)))
        self.assertEqual(len({row["stream_id"] for row in frames}), 1)
        self.assertEqual({row["source_kind"] for row in frames}, {"live"})
        self.assertEqual(frames[0]["results"]["logistic_regression"]["prediction_status"], "ready")
        self.assertEqual(frames[0]["selected"]["vehicle_id"], "1")
        self.assertEqual(frames[1]["selected"]["vehicle_id"], "2")
        self.assertEqual(frames[2]["selected"], frames[1]["selected"])
        self.assertGreater(frames[2]["as_of"], frames[1]["as_of"])
        for row, reason in zip(frames[3:5], ("stale_observation", "api_unavailable")):
            self.assertEqual(row["last_received_at"], frames[1]["last_received_at"])
            self.assertIsNone(row["selected"])
            self.assertEqual(row["selection_reason"], reason)
            self.assertTrue(all(method == {
                "prediction_status": "abstained", "predicted_full": None,
                "abstain_reason": reason, "score": None,
            } for method in row["results"].values()))
        self.assertEqual(frames[5]["selected"]["vehicle_id"], "3")
        self.assertEqual(frames[5]["selected"]["remaining_seats"], 0)
        self.assertGreater(frames[5]["last_received_at"], frames[4]["last_received_at"])
        for row in frames[6:]:
            self.assertIsNone(row["selected"])
            self.assertEqual(row["selection_reason"], "no_approaching_vehicle")
            self.assertEqual(row["last_received_at"], row["as_of"])
        self.assertEqual(len(list(self.raw.glob("*.json"))), 9)
        self.assertEqual(list(self.public.iterdir()), [self.output])

    def test_station_failure_then_retries_and_new_execution_has_new_stream(self):
        frames, tracker_attempts = self.execute([
            failed("stations", -60), self.stations, locations(0, bus(1, 12, 6)),
        ], [-60, 0])
        self.assertEqual(tracker_attempts, 2)
        self.assertEqual(frames[0]["selection_reason"], "api_unavailable")
        self.assertIsNone(frames[0]["last_received_at"])
        self.assertEqual(frames[1]["selected"]["vehicle_id"], "1")
        new_frames, _ = self.execute([
            record("stations", self.stations["payload"]["response"]["msgBody"]["busRouteStationList"], 59),
            locations(60, bus(1, 12, 5)),
        ], [60])
        self.assertNotEqual(frames[1]["stream_id"], new_frames[0]["stream_id"])
        self.assertEqual(new_frames[0]["update_id"], 1)

    def test_immediate_error_is_reported_without_overwriting_tracker_conflict(self):
        frames, _ = self.execute([
            self.stations, locations(0, bus(1, 12, 5)),
            failed("locations", -2),
            locations(60, bus(1, 12, 4), server_seconds=0),
            failed("locations", 120),
            locations(180, bus(1, 12, 4)),
        ], [0, 1, 60, 120, 180])
        self.assertEqual(frames[1]["selected"], frames[0]["selected"])
        self.assertEqual(frames[2]["selection_reason"], "trip_unconfirmed")
        self.assertEqual(frames[3]["selection_reason"], "api_unavailable")
        self.assertEqual(frames[3]["last_received_at"], frames[0]["last_received_at"])
        self.assertEqual(frames[4]["selected"]["remaining_seats"], 4)
        self.assertEqual(frames[3]["location_api_status"], "unavailable")
        self.assertEqual(frames[4]["location_api_status"], "ok")

    def test_single_failed_poll_keeps_fresh_selection_and_reports_status(self):
        frames, _ = self.execute([
            self.stations, locations(0, bus(1, 11, 5)), failed("locations", 60),
            locations(120, bus(1, 12, 4)),
        ], [0, 60, 120])
        self.assertEqual(frames[1]["selected"], frames[0]["selected"])
        self.assertEqual(frames[1]["location_api_status"], "last_poll_failed")
        self.assertIsNone(frames[1]["selection_reason"])
        self.assertEqual(frames[1]["last_received_at"], frames[0]["last_received_at"])
        self.assertEqual(frames[2]["location_api_status"], "ok")

    def test_invalid_live_output_is_rejected_before_loading_credentials(self):
        with patch.object(run_live.probe_api, "load_key") as load, redirect_stderr(StringIO()):
            with self.assertRaises(SystemExit) as raised:
                run_live.main(["--output", str(run_live.REPO_ROOT / "latest.json")])
        self.assertEqual(raised.exception.code, 2)
        load.assert_not_called()

    def test_replaces_complete_json_and_preserves_previous_file_on_write_failure(self):
        run_live.save_latest(self.output, {"update_id": 1})
        replace = run_live.os.replace

        def inspect_before_replace(source, target):
            self.assertEqual(source.parent, target.parent)
            self.assertEqual(json.loads(source.read_text()), {"update_id": 2})
            self.assertEqual(json.loads(target.read_text()), {"update_id": 1})
            replace(source, target)

        with patch.object(run_live.os, "replace", side_effect=inspect_before_replace) as mocked:
            run_live.save_latest(self.output, {"update_id": 2})
            mocked.assert_called_once()
        with self.assertRaises(ValueError):
            run_live.save_latest(self.output, {"score": float("nan")})
        self.assertEqual(json.loads(self.output.read_text()), {"update_id": 2})
        self.assertEqual(list(self.public.iterdir()), [self.output])
