"""6002번 실시간 판정을 공개 폴더의 latest.json에 갱신한다."""

import argparse
from datetime import datetime, timezone
from itertools import count
import json
import os
from pathlib import Path
import ssl
import sys
from tempfile import NamedTemporaryFile
import time
from uuid import uuid4

import joblib

from . import collect, probe_api
from .live_bus_features import KST, LiveBusTracker, read_response, record_time
from .predict import guidance


REPO_ROOT = Path(__file__).resolve().parents[1]
# 최종 모델: B6 조건 2(개선 입력 + 직접 관측 정답). 조건 이름은 모델 파일의 selected_condition을 쓴다.
MODEL_PATH = REPO_ROOT / "models" / "b6" / "a12_conditions.joblib"
INTERVAL_SECONDS = 60


def save_latest(path, result):
    """완성된 JSON만 브라우저가 열 수 있도록 같은 폴더에서 교체한다."""
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as file:
        temporary = Path(file.name)
        try:
            json.dump(result, file, ensure_ascii=False, allow_nan=False)
            file.write("\n")
            file.close()
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def save_raw(record):
    timestamp = datetime.fromisoformat(record["requested_at"]).astimezone(timezone.utc)
    prefix = record["operation"] + ("_error" if "error" in record else "")
    name = f"{prefix}_{collect.ROUTE_ID}_{timestamp:%Y%m%dT%H%M%S%fZ}.json"
    probe_api.save_record(collect.RAW_DIR / name, record)


def fetch_stations(key, context, support):
    record = probe_api.fetch_record("stations", collect.ROUTE_ID, key, context)
    try:
        tracker = LiveBusTracker(record, training_support=support)
    except (KeyError, TypeError, ValueError):
        tracker = None
        if "error" not in record:
            probe_api.record_error(record, "invalid_stations")
        print(f"경유 정류소 조회 보류 ({record['error']['reason']})", file=sys.stderr)
    save_raw(record)
    return tracker


def location_update(tracker, record, at):
    """기존 추적 규칙을 적용한 뒤 현재 조회의 오류를 안내 결과에 반영한다."""
    received = record_time(record)
    in_receipt_order = tracker.as_of is None or received >= tracker.as_of
    if in_receipt_order:
        tracker.update(record)
    update = tracker.current(max(at, tracker.as_of))
    if in_receipt_order:
        try:
            # 결과 없음(코드 4)은 추적기가 처리하는 정상 빈 목록이다.
            read_response(record, "busLocationList")
        except (KeyError, TypeError, ValueError):
            update["location_api_status"] = "last_poll_failed"
            # 직전 성공 위치로 판정할 차량이 남아 있으면 판정을 유지하고 실패 사실만 함께 알린다.
            # 판정할 차량이 없으면(위치 충돌·만료 포함) 이번 API 실패를 화면에 알린다.
            if update.get("selected_vehicle") is None or update.get("hold_reason") == "stale_position":
                update["hold_reason"] = "location_unavailable"
                update["location_api_status"] = "unavailable"
    last_received = tracker.location_received
    update["last_received_at"] = last_received.isoformat() if last_received else None
    return update


def run(output, artifact, key, context, limit):
    tracker = None
    stream_id = uuid4().hex
    condition = artifact["selected_condition"]
    for update_id in count(1):
        started = time.monotonic()
        if tracker is None:
            tracker = fetch_stations(key, context, artifact["support"][condition])
        if tracker is None:
            update = {"prediction_time": datetime.now(KST).isoformat(),
                      "hold_reason": "location_unavailable", "last_received_at": None}
        else:
            record = probe_api.fetch_record("locations", collect.ROUTE_ID, key, context)
            collect.check_location_result(record)
            update = location_update(tracker, record, datetime.now(KST))
            save_raw(record)
            if "error" in record:
                print(f"위치 조회 기록 ({record['error']['reason']})", file=sys.stderr)

        result = guidance(artifact, update, condition=condition, source_kind="live",
                          stream_id=stream_id, update_id=update_id)
        save_latest(output, result)
        model = result["results"]["logistic_regression"]
        status = model["abstain_reason"] or model["prediction_status"]
        print(f"갱신 {update_id} · {result['as_of']} · 모델 {condition} {status}", flush=True)
        if update_id == limit:
            return
        time.sleep(max(0, INTERVAL_SECONDS - (time.monotonic() - started)))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path, help="별도 공개 폴더의 latest.json")
    parser.add_argument("--count", type=int, help="검증용 발행 횟수. 생략하면 계속 실행")
    parser.add_argument("--ca-file", help="신뢰 인증서 PEM 파일")
    args = parser.parse_args(argv)
    if args.count is not None and args.count <= 0:
        parser.error("--count는 0보다 큰 정수여야 합니다.")

    try:
        parent = args.output.parent.resolve(strict=True)
        raw_dir = collect.RAW_DIR.resolve()
    except (OSError, RuntimeError):
        parser.error("먼저 저장소 밖에 별도 공개 폴더를 만드세요.")
    if (args.output.name != "latest.json" or not parent.is_dir()
            or parent.is_relative_to(REPO_ROOT) or REPO_ROOT.is_relative_to(parent)
            or raw_dir.is_relative_to(parent) or parent.is_relative_to(raw_dir)):
        parser.error("저장소와 분리된 공개 폴더의 latest.json을 지정하세요.")

    try:
        artifact = joblib.load(MODEL_PATH)
        key = probe_api.load_key(probe_api.ENV_FILE)
        context = ssl.create_default_context(cafile=args.ca_file)
        collect.RAW_DIR.mkdir(parents=True, exist_ok=True)
        run(parent / "latest.json", artifact, key, context, args.count)
    except KeyboardInterrupt:
        return 0
    except (AttributeError, EOFError, ImportError, KeyError, OSError, TypeError, ValueError) as exc:
        print(f"실시간 실행 중단 ({type(exc).__name__}). 모델·키·인증서·저장 폴더를 확인하세요.",
              file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
