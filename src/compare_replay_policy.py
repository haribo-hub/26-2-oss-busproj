"""같은 실측 재생의 B → C 판단 두 개(개선 전·후)를 갱신 단위로 비교한다.

두 파일은 같은 ZIP을 `src.replay_seat_model`로 재생한 결과여야 한다. 새 예측은 하지 않고
이미 기록된 판정만 센다.
"""
import argparse
from collections import Counter
from datetime import datetime
import json
from pathlib import Path

from src.seat_baseline import valid_seat_count

METHODS = ("current_seat", "historical_rate", "logistic_regression")
SEAT_HOLDS = {"unknown_current_seats", "stale_observation"}


def read_rows(path):
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    # stream_id 끝의 학습 조건 이름은 빼고 날짜와 갱신 순번으로 맞춘다. 다른 조건의 재생끼리도 비교할 수 있다.
    return {(row["stream_id"].rsplit("-", 1)[0], row["update_id"]): row for row in rows}


def commute(row):
    at = datetime.fromisoformat(row["as_of"])
    return 7 <= at.hour < 9


def ready(row, method):
    return row["results"][method]["prediction_status"] == "ready"


def supported(row, support):
    """학습 지원 조건: (정차 지점 순번, 30분 구간, 요일)이 조건 A 학습 행에 있다."""
    selected = row["selected"]
    at = datetime.fromisoformat(row["as_of"])
    bucket = f"{at.hour:02d}:{at.minute // 30 * 30:02d}"
    return bool(selected and support.get((selected["station_seq"], bucket, at.weekday())))


def seat_hold_with_api_seats(row):
    """API 좌석이 유효한데 회귀가 좌석 사유로 보류한 갱신(리더 기준 106건의 정의)."""
    selected = row["selected"]
    result = row["results"]["logistic_regression"]
    return bool(selected and valid_seat_count(selected.get("remaining_seats"))
                and result["prediction_status"] == "abstained" and result["abstain_reason"] in SEAT_HOLDS)


def rate(count, total):
    return {"count": count, "total": total, "percent": round(100 * count / total, 2) if total else None}


def summarize(rows):
    keys = sorted(rows)
    morning = [key for key in keys if commute(rows[key])]
    lr = [rows[key]["results"]["logistic_regression"] for key in keys]
    return {
        "guidance": {method: {"all": rate(sum(ready(rows[k], method) for k in keys), len(keys)),
                              "commute_0700_0900": rate(sum(ready(rows[k], method) for k in morning),
                                                        len(morning))}
                     for method in METHODS},
        "regression_abstain_reasons": dict(Counter(r["abstain_reason"] for r in lr if r["abstain_reason"])),
        "regression_alerts": sum(bool(r["predicted_full"]) for r in lr),
        "selected_api_zero_seats": sum(bool(rows[k]["selected"]) and rows[k]["selected"]["remaining_seats"] == 0
                                       for k in keys),
        "seat_sources": dict(Counter((rows[k]["selected"] or {}).get("seat_source", "api_stop")
                                     for k in keys if rows[k]["selected"])),
    }


def compare(before, after, support):
    if before.keys() != after.keys():
        raise ValueError("두 재생 결과의 갱신 목록이 다릅니다. 같은 ZIP으로 재생했는지 확인하세요.")
    seat_holds = [key for key in sorted(before) if seat_hold_with_api_seats(before[key])]
    in_support = [key for key in seat_holds if supported(before[key], support)]
    resolved = [key for key in seat_holds if ready(after[key], "logistic_regression")]
    still = Counter(after[key]["results"]["logistic_regression"]["abstain_reason"]
                    for key in seat_holds if key not in resolved)
    changed = Counter()
    for key in sorted(before):
        old, new = (row["results"]["logistic_regression"] for row in (before[key], after[key]))
        if old["prediction_status"] == "ready" and new["prediction_status"] == "ready":
            changed["both_ready"] += 1
            changed["both_ready_same_decision"] += old["predicted_full"] == new["predicted_full"]
        elif old["prediction_status"] == "ready":
            changed[f"ready_to_abstained:{new['abstain_reason']}"] += 1
        elif new["prediction_status"] == "ready":
            changed[f"abstained_to_ready:{old['abstain_reason']}"] += 1
    return {
        "before": summarize(before),
        "after": summarize(after),
        "seat_holds_with_valid_api_seats": {
            "before": len(seat_holds),
            "before_in_training_support": len(in_support),
            "regression_ready_after": len(resolved),
            "regression_ready_after_in_training_support": sum(key in resolved for key in in_support),
            "still_abstained_after_by_reason": dict(still),
        },
        "regression_transitions": dict(changed),
    }


def main(argv=None):
    import joblib

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact", type=Path, required=True, help="학습 지원 범위를 읽을 모델 파일")
    parser.add_argument("--condition", default="a", help="--artifact에서 지원 범위를 읽을 학습 조건")
    parser.add_argument("--before", type=Path, required=True, help="개선 전 replay JSON Lines")
    parser.add_argument("--after", type=Path, required=True, help="개선 후 replay JSON Lines")
    args = parser.parse_args(argv)
    support = joblib.load(args.artifact)["support"][args.condition]
    result = compare(read_rows(args.before), read_rows(args.after), support)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
