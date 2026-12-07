"""개선 전·후 재생 비교가 리더 기준 지표를 같은 정의로 세는지 확인한다."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from src.compare_replay_policy import compare, read_rows


def method(status="ready", full=False, reason=None):
    return {"prediction_status": status, "predicted_full": full if status == "ready" else None,
            "abstain_reason": reason, "score": None}


def row(update_id, hour, seats, lr, *, seq=10, source=None):
    selected = None if seats == "none" else {"station_seq": seq, "remaining_seats": seats}
    if selected and source:
        selected["seat_source"] = source
    return {"stream_id": "6002-2026-12-03-a", "update_id": update_id,
            "as_of": f"2026-12-03T{hour:02d}:05:00+09:00", "selected": selected,
            "results": {"current_seat": method(), "historical_rate": method(), "logistic_regression": lr}}


class CompareTests(unittest.TestCase):
    def test_counts_seat_holds_support_and_resolution(self):
        support = {(10, "08:00", 3): 4}
        before = [row(1, 8, 5, method("abstained", reason="unknown_current_seats")),
                  row(2, 8, 5, method("abstained", reason="stale_observation"), seq=11),
                  row(3, 8, None, method("abstained", reason="unknown_current_seats")),
                  row(4, 10, 3, method()),
                  row(5, 8, "none", method("abstained", reason="no_approaching_vehicle"))]
        after = [row(1, 8, 5, method(full=True), source="api_moving"),
                 row(2, 8, 5, method("abstained", reason="outside_training_support"), seq=11),
                 row(3, 8, None, method("abstained", reason="unknown_current_seats")),
                 row(4, 10, 3, method()),
                 row(5, 8, "none", method("abstained", reason="no_approaching_vehicle"))]
        index = lambda rows: {(r["stream_id"], r["update_id"]): r for r in rows}
        result = compare(index(before), index(after), support)
        holds = result["seat_holds_with_valid_api_seats"]
        self.assertEqual(holds["before"], 2)
        self.assertEqual(holds["before_in_training_support"], 1)
        self.assertEqual(holds["regression_ready_after"], 1)
        self.assertEqual(holds["still_abstained_after_by_reason"], {"outside_training_support": 1})
        lr = result["after"]["guidance"]["logistic_regression"]
        self.assertEqual(lr["all"], {"count": 2, "total": 5, "percent": 40.0})
        self.assertEqual(lr["commute_0700_0900"]["total"], 4)
        self.assertEqual(result["after"]["regression_alerts"], 1)
        self.assertEqual(result["regression_transitions"]["abstained_to_ready:unknown_current_seats"], 1)

    def test_rejects_different_update_lists(self):
        first = {("s", 1): row(1, 8, 5, method())}
        with self.assertRaises(ValueError):
            compare(first, {("s", 2): row(2, 8, 5, method())}, {})

    def test_replays_of_different_conditions_share_update_keys(self):
        # 같은 날 같은 순번의 갱신이면 stream_id 끝의 조건 이름(a, c2_new_observed)이 달라도 비교한다.
        with TemporaryDirectory() as folder:
            paths = []
            for condition in ("a", "c2_new_observed"):
                line = dict(row(1, 8, 5, method()), stream_id=f"6002-2026-12-03-{condition}")
                path = Path(folder) / f"{condition}.jsonl"
                path.write_text(json.dumps(line) + "\n", encoding="utf-8")
                paths.append(path)
            before, after = map(read_rows, paths)
        self.assertEqual(list(before), [("6002-2026-12-03", 1)])
        self.assertEqual(before.keys(), after.keys())


if __name__ == "__main__":
    unittest.main()
