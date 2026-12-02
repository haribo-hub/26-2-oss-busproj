"""6002번 버스 위치 API를 지정한 간격과 횟수로 수집한다."""
import argparse
from datetime import datetime
import math
import ssl
import sys
import time

from . import probe_api

ROUTE_ID = "233000136"
RAW_DIR = probe_api.ENV_FILE.parent / "data" / "raw"


def check_location_result(record):
    """HTTP 성공 응답에도 들어올 수 있는 GBIS 결과 오류를 기록한다."""
    if "error" in record:
        return
    try:
        code = record["payload"]["response"]["msgHeader"]["resultCode"]
    except (KeyError, TypeError):
        probe_api.record_error(record, "missing_result_code")
        return
    if type(code) is not int and not (isinstance(code, str) and code.isdecimal()):
        probe_api.record_error(record, "invalid_result_code")
    elif code not in (0, "0"):
        # 원본 결과 코드와 메시지는 payload에 있다.
        probe_api.record_error(record, "api_result_error")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--interval", required=True, type=float, help="조회 시작 사이의 목표 간격(초)")
    parser.add_argument("--count", required=True, type=int, help="실패를 포함한 조회 횟수")
    parser.add_argument("--ca-file", help="신뢰 인증서 PEM 파일")
    args = parser.parse_args(argv)
    if not math.isfinite(args.interval) or args.interval <= 0:
        parser.error("--interval은 0보다 큰 유한한 초 값이어야 합니다.")
    if args.count <= 0:
        parser.error("--count는 0보다 큰 정수여야 합니다.")

    try:
        key = probe_api.load_key(probe_api.ENV_FILE, use_environment=False)
    except (OSError, ValueError):
        print("저장소 루트 .env에 GBIS_SERVICE_KEY를 설정하세요.", file=sys.stderr)
        return 1
    try:
        context = ssl.create_default_context(cafile=args.ca_file)
        RAW_DIR.mkdir(parents=True, exist_ok=True)
    except (OSError, ValueError):
        print("인증서 설정 또는 data/raw 폴더를 확인하세요.", file=sys.stderr)
        return 1

    failures = 0
    for attempt in range(args.count):
        started = time.monotonic()
        record = probe_api.fetch_record("locations", ROUTE_ID, key, context)
        check_location_result(record)
        prefix = "locations"
        if "error" in record:
            failures += 1
            prefix = "locations_error"
        timestamp = datetime.fromisoformat(record["requested_at"]).strftime("%Y%m%dT%H%M%S%fZ")
        path = RAW_DIR / f"{prefix}_{ROUTE_ID}_{timestamp}.json"
        try:
            probe_api.save_record(path, record)
        except (OSError, ValueError):
            print("data/raw에 기록을 저장하지 못해 수집을 중단했습니다.", file=sys.stderr)
            return 1
        if attempt + 1 < args.count:
            # 느린 조회가 끝나면 바로 이어서 조회하고, 정해진 횟수만 실행한다.
            elapsed = time.monotonic() - started
            time.sleep(max(0, args.interval - elapsed))

    print(f"data/raw에 조회 {args.count}건 저장했습니다 (정상 {args.count - failures}건, 실패 {failures}건).")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
