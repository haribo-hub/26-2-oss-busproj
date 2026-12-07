"""공개 ZIP의 수신 기록을 재생하고, 기발행한 판단만 첫 API 도착 관측과 대조한다."""
import argparse
from collections import Counter, defaultdict
from datetime import datetime
import json
from pathlib import Path
from tempfile import NamedTemporaryFile
from zipfile import ZipFile


def load_live_features():
    # PR #20이 합쳐지기 전에는 해당 사본의 src 디렉터리를 PYTHONPATH로 전달한다.
    try:
        from src import live_bus_features
    except ImportError as exc:
        if exc.name != "src":
            raise
        import live_bus_features
    return live_bus_features


def read_day(archive_path, live):
    with ZipFile(archive_path) as archive:
        names = sorted(n for n in archive.namelist() if "/6002/" in "/" + n)
        stations = [n for n in names if Path(n).name.startswith("stations_") and n.endswith(".json")]
        if not stations:
            raise ValueError(f"{archive_path.name}: 6002번 경유 정류소 JSON이 없습니다.")
        records = [json.loads(archive.read(n)) for n in names
                   if Path(n).name.startswith(("locations_", "arrivals_")) and n.endswith(".json")]
        if not records:
            raise ValueError(f"{archive_path.name}: 위치·도착정보 JSON이 없습니다.")
        # 노선·순번은 고정된 노선 메타데이터다. 차량 상태는 수신 순서대로만 전달한다.
        stations_record = json.loads(archive.read(stations[0]))
    records.sort(key=lambda row: (live.record_time(row), row["operation"] == "arrivals"))
    return stations_record, records


def first_arrivals(record, tracker, live, arrivals):
    """추적기가 실제로 수용한 같은 회차의 첫 목표 도착을 고정한다. 결측도 덮어쓰지 않는다."""
    if record["operation"] != "locations" or tracker.location_status == "location_unavailable":
        return
    at = live.record_time(record)
    if tracker.location_received != at:
        return
    try:
        _, buses = live.read_response(record, "busLocationList")
    except (KeyError, TypeError, ValueError):
        return
    for bus in buses:
        if (live.api_number(bus.get("routeId")) != live.ROUTE_ID
                or live.api_number(bus.get("stationId")) != live.TARGET_ID
                or live.api_number(bus.get("stationSeq")) != live.TARGET_SEQ
                or live.api_number(bus.get("stateCd")) != 1):
            continue
        vehicle = live.api_number(bus.get("vehId"))
        trip = tracker.trips.get(vehicle)
        if (trip is None or trip.last_seen != at or trip.position.sequence != live.TARGET_SEQ
                or trip.position.state != 1 or trip.started_at.date() != at.date()):
            continue
        key = (vehicle, trip.started_at)
        arrivals.setdefault(key, (at, trip.position.seats))


def summarize(points, arrivals):
    """공통 시점의 만석 놓침·오경보와 운행별 첫 경보를 별도로 센다."""
    method_names = ("current_seat", "historical_rate", "logistic_regression")
    methods = {
        name: {"ready_points": 0, "abstained_points": 0, "full_misses": 0,
               "false_alarms": 0, "nonfull_trips_with_an_alert": 0,
               "first_alert_lead_seconds_on_full_runs": []}
        for name in method_names
    }
    common_ready = 0
    common_errors = {name: {"full_misses": 0, "false_alarms": 0} for name in method_names}
    labeled_points = 0
    labeled = 0
    full = 0
    for key, forecasts in points.items():
        if key not in arrivals:
            continue
        arrived_at, seats = arrivals[key]
        eligible = [row for row in forecasts if row[0].date() == arrived_at.date()
                    and row[0] < arrived_at]
        if seats is None or not eligible:
            continue
        labeled += 1
        labeled_points += len(eligible)
        actual = seats == 0
        full += int(actual)
        first_alert = {}
        for at, predictions in eligible:
            if all(predictions[name] is not None for name in method_names):
                common_ready += 1
                for name in method_names:
                    common_errors[name]["full_misses"] += int(actual and not predictions[name])
                    common_errors[name]["false_alarms"] += int(not actual and predictions[name])
            for name in method_names:
                predicted = predictions[name]
                counts = methods[name]
                if predicted is None:
                    counts["abstained_points"] += 1
                    continue
                counts["ready_points"] += 1
                counts["full_misses"] += int(actual and not predicted)
                counts["false_alarms"] += int(not actual and predicted)
                if predicted and name not in first_alert:
                    first_alert[name] = at
        for name, at in first_alert.items():
            if actual:
                methods[name]["first_alert_lead_seconds_on_full_runs"].append(
                    round((arrived_at - at).total_seconds(), 3))
            else:
                methods[name]["nonfull_trips_with_an_alert"] += 1
    return {
        "selected_trips": len(points),
        "unique_selected_location_points": sum(map(len, points.values())),
        "tracked_trips_with_first_arrival_state": len(arrivals),
        "tracked_trips_with_valid_first_arrival_seats": sum(seats is not None for _, seats in arrivals.values()),
        "selected_trips_without_first_arrival": sum(key not in arrivals for key in points),
        "selected_trips_with_missing_first_arrival_seats": sum(
            key in arrivals and arrivals[key][1] is None for key in points),
        "selected_trips_with_prior_prediction_and_valid_arrival": labeled,
        "direct_full_selected_trips": full,
        "direct_nonfull_selected_trips": labeled - full,
        "labeled_points": labeled_points,
        "all_three_ready_labeled_points": common_ready,
        "errors_on_all_three_ready_points": common_errors,
        "methods_on_labeled_points": methods,
        "label_source": "first_target_arrival_api_observation",
    }


def replay(artifact, condition, zip_paths, emit):
    from src.predict import guidance

    live = load_live_features()
    by_date = {}
    count = 0
    ready = Counter()
    points = defaultdict(list)
    arrivals = {}
    processed = set()
    for path in zip_paths:
        stations, records = read_day(path, live)
        day = live.record_time(records[0]).date()
        if day.isoformat() in by_date or any(live.record_time(row).date() != day for row in records):
            raise ValueError("각 ZIP에는 서로 다른 하루의 수신 기록이 필요합니다.")
        tracker = live.LiveBusTracker(stations, training_support=artifact["support"][condition])
        stream_id = f"6002-{day.isoformat()}-{condition}"
        by_date[day.isoformat()] = len(records)
        for update_id, record in enumerate(records, 1):
            update = tracker.update(record)
            update["last_received_at"] = (tracker.location_received.isoformat()
                                          if tracker.location_received else None)
            output = guidance(artifact, update, condition=condition, source_kind="observed_replay",
                              stream_id=stream_id, update_id=update_id)
            emit(output)
            predictions = {name: method["predicted_full"] for name, method in output["results"].items()}
            ready.update(name for name, predicted in predictions.items() if predicted is not None)
            count += 1
            at = live.record_time(record)
            selected = update["selected_vehicle"]
            if selected is not None:
                vehicle = int(selected["vehicle_id"])
                trip = tracker.trips[vehicle]
                observed = datetime.fromisoformat(selected["received_at"])
                point = (vehicle, trip.started_at, observed)
                if (trip.started_at.date() == observed.date() == at.date() and observed <= at
                        and point not in processed):
                    points[point[:2]].append((at, predictions))
                    processed.add(point)
            # 도착은 B 판단을 내보낸 뒤 평가 장부에만 넣는다.
            first_arrivals(record, tracker, live, arrivals)
    return {"condition": condition, "updates": count, "updates_by_date": by_date,
            "ready_updates": dict(ready), **summarize(points, arrivals)}


def main():
    import joblib

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact", type=Path, required=True, help="팀이 학습한 joblib 모델 파일")
    parser.add_argument("--condition", help="학습 조건(B2: a·d·e, B6: 모델 파일의 조건 이름). 생략하면 모델 파일의 선택 조건")
    parser.add_argument("--updates", type=Path, required=True, help="B → C 판단 JSON Lines 출력 경로")
    parser.add_argument("--summary", type=Path, required=True, help="API 관측 대조 집계 JSON 출력 경로")
    parser.add_argument("zips", nargs="+", type=Path)
    args = parser.parse_args()
    if args.updates.resolve() == args.summary.resolve():
        parser.error("--updates와 --summary는 서로 다른 파일이어야 합니다.")
    if {args.updates.resolve(), args.summary.resolve()} & {p.resolve() for p in [args.artifact, *args.zips]}:
        parser.error("출력 경로가 입력 파일과 같습니다.")
    artifact = joblib.load(args.artifact)
    args.condition = args.condition or artifact["selected_condition"]
    if args.condition not in artifact["models"]:
        parser.error(f"모델 파일에 없는 학습 조건입니다: {args.condition}")
    args.updates.parent.mkdir(parents=True, exist_ok=True)
    args.summary.parent.mkdir(parents=True, exist_ok=True)
    # 잘못된 ZIP이나 모델 때문에 이미 저장된 결과가 중간 출력으로 바뀌지 않게 한다.
    staged = []
    try:
        with NamedTemporaryFile("w", dir=args.updates.parent, encoding="utf-8", delete=False) as output:
            staged.append(Path(output.name))
            def emit(row):
                print(json.dumps(row, ensure_ascii=False, allow_nan=False), file=output)
            summary = replay(artifact, args.condition, args.zips, emit)
        with NamedTemporaryFile("w", dir=args.summary.parent, encoding="utf-8", delete=False) as report:
            staged.append(Path(report.name))
            print(json.dumps(summary, ensure_ascii=False, indent=2, allow_nan=False), file=report)
        staged[0].replace(args.updates)
        staged[1].replace(args.summary)
    finally:
        for file in staged:
            file.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
