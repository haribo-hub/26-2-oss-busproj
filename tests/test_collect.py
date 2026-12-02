"""모의 응답으로 6002번 반복 수집의 기록과 종료를 확인한다."""
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import call, patch
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, quote, urlsplit

from src import collect, probe_api


class CollectTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.raw = self.folder / "data" / "raw"
        self.env = self.folder / ".env"
        self.key = "test+secret/=="
        self.env.write_text(f"GBIS_SERVICE_KEY={self.key}\n", encoding="utf-8")
        self.stdout = io.StringIO()
        self.stderr = io.StringIO()

    def run_collect(self, count, interval="5"):
        with (
            patch.object(collect, "RAW_DIR", self.raw),
            patch.object(probe_api, "ENV_FILE", self.env),
            redirect_stdout(self.stdout),
            redirect_stderr(self.stderr),
        ):
            return collect.main(["--interval", interval, "--count", str(count)])

    def read_record(self, path):
        saved = path.read_text(encoding="utf-8")
        self.assertNotIn(self.key, saved)
        self.assertNotIn(quote(self.key, safe=""), saved)
        return json.loads(saved)

    def assert_utc(self, value):
        self.assertEqual(datetime.fromisoformat(value).utcoffset(), timedelta(0))

    @patch.dict(os.environ, {"GBIS_SERVICE_KEY": "ignored-environment-key"})
    @patch("src.probe_api.urlopen")
    @patch("src.collect.time.sleep")
    @patch("src.collect.time.monotonic", side_effect=[10, 11, 15, 21, 21])
    def test_uses_root_env_and_stops_after_count(self, clock, sleep, request):
        response = request.return_value.__enter__.return_value
        payloads = []
        for sequence, state, seats in [(12, 2, 5), (13, 1, 3), (13, 2, 0)]:
            vehicle = {"vehId": 123, "stationSeq": sequence, "stateCd": state, "remainSeatCnt": seats}
            if sequence == 13:
                vehicle["stationId"] = 233002421
            payloads.append({"response": {
                "msgHeader": {"resultCode": 0, "queryTime": "server time"},
                "msgBody": {"busLocationList": [vehicle]},
            }})
        response.read.side_effect = [json.dumps(payload).encode() for payload in payloads]

        self.assertEqual(self.run_collect(count=3), 0)
        self.assertEqual(request.call_count, 3)
        self.assertEqual(sleep.call_args_list, [call(4), call(0)])
        for requested in request.call_args_list:
            url = urlsplit(requested.args[0].full_url)
            self.assertTrue(url.path.endswith("/getBusLocationListv2"))
            self.assertEqual(parse_qs(url.query), {
                "routeId": ["233000136"], "format": ["json"], "serviceKey": [self.key],
            })

        paths = sorted(self.raw.glob("locations_233000136_*.json"))
        self.assertEqual(len(paths), 3)
        records = [self.read_record(path) for path in paths]
        self.assertEqual([record["payload"] for record in records], payloads)
        for record in records:
            self.assertEqual(record["query"], {"routeId": "233000136", "format": "json"})
            self.assert_utc(record["requested_at"])
            self.assert_utc(record["received_at"])
            self.assertLessEqual(record["requested_at"], record["received_at"])
            self.assertNotIn("error", record)

    @patch("src.probe_api.urlopen")
    @patch("src.collect.time.sleep")
    def test_logs_network_error_then_continues(self, sleep, request):
        reply = request.return_value
        reply.__enter__.return_value.read.return_value = b'{"response":{"msgHeader":{"resultCode":0}}}'
        request.side_effect = [URLError("https://example.test/?serviceKey=" + self.key), reply]

        self.assertEqual(self.run_collect(count=2), 1)
        self.assertEqual(request.call_count, 2)
        sleep.assert_called_once()
        self.assertEqual(len(list(self.raw.glob("locations_233000136_*.json"))), 1)
        error_path, = self.raw.glob("locations_error_233000136_*.json")
        record = self.read_record(error_path)
        self.assert_utc(record["requested_at"])
        self.assert_utc(record["error"]["failed_at"])
        self.assertIsNone(record["received_at"])
        self.assertIsNone(record["payload"])
        self.assertEqual(record["error"]["reason"], "network_error")
        self.assertNotIn(self.key, self.stdout.getvalue() + self.stderr.getvalue())

    @patch("src.probe_api.urlopen")
    def test_http_error_body_is_saved_with_redaction(self, request):
        authenticated_url = "https://example.test/?serviceKey=" + quote(self.key, safe="")
        body = io.BytesIO(f"<error>{authenticated_url}</error>".encode())
        request.side_effect = HTTPError(authenticated_url, 403, self.key, None, body)

        self.assertEqual(self.run_collect(count=1), 1)
        path, = self.raw.glob("locations_error_233000136_*.json")
        record = self.read_record(path)
        self.assert_utc(record["received_at"])
        self.assertEqual(record["response_text"], "<error>https://example.test/?serviceKey=[REDACTED]</error>")
        self.assertEqual(record["error"]["reason"], "http_error")
        self.assertEqual(record["error"]["http_status"], 403)
        self.assertNotIn(authenticated_url, self.stdout.getvalue() + self.stderr.getvalue())

    @patch("src.probe_api.urlopen")
    @patch("src.collect.time.sleep")
    def test_saves_api_result_error_and_non_json_response(self, sleep, request):
        payload = {"response": {"msgHeader": {"resultCode": 4, "resultMessage": "결과 없음"}}}
        response = request.return_value.__enter__.return_value
        response.read.side_effect = [json.dumps(payload).encode(), f"invalid {self.key}".encode()]

        self.assertEqual(self.run_collect(count=2), 1)
        paths = sorted(self.raw.glob("locations_error_233000136_*.json"))
        api_error, invalid_json = [self.read_record(path) for path in paths]
        self.assertEqual(api_error["error"]["reason"], "api_result_error")
        self.assertEqual(api_error["payload"], payload)
        self.assertEqual(invalid_json["error"]["reason"], "invalid_json")
        self.assertEqual(invalid_json["response_text"], "invalid [REDACTED]")
        self.assert_utc(api_error["received_at"])
        self.assert_utc(invalid_json["received_at"])

    @patch("src.probe_api.urlopen")
    def test_invalid_arguments_do_not_call_api(self, request):
        for count, interval in [(0, "5"), (1, "0"), (1, "inf"), (1, "nan")]:
            with self.subTest(count=count, interval=interval), self.assertRaises(SystemExit) as raised:
                self.run_collect(count=count, interval=interval)
            self.assertEqual(raised.exception.code, 2)
        request.assert_not_called()
        self.assertFalse(self.raw.exists())


if __name__ == "__main__":
    unittest.main()
