"""기존 과거 좌석 조사에서 쓰인 ZIP 파싱과 회차 연결 규칙."""

from collections import Counter, defaultdict
import json
from pathlib import Path
import re
from zipfile import ZipFile

ROUTE_NAMES = {"233000136": "6002", "234001622": "m4137"}
ORIGIN_STATIONS = {"6002": 233003122, "m4137": 233001754}
TARGET_STATION_ID = 233002421
MONTH_FILES = {f"2026{month:02d}.csv" for month in range(1, 11)}
MORNING_START = 7 * 3600
MORNING_END = 9 * 3600
TAG_LINE = re.compile(rb"(?m)^(\d{8})\|(233000136|234001622)\|([^\r\n]*)")
REPORT_FILE = re.compile(r"(?:^|/)(233000136|234001622)_\d+_(2026\d{4})_STOP\.csv$")
CLOCK = re.compile(r"^([0-4]?\d):?([0-5]\d):?([0-5]\d)$")
TAG_HEADER = "운행일|노선ID|정류소ID|정류소순번|차량ID|카드태그시간|잔여 좌석 수"


def clock_seconds(value):
    match = CLOCK.fullmatch(value.strip())
    if match is None:
        return None
    hour, minute, second = map(int, match.groups())
    return 3600 * hour + 60 * minute + second


def in_morning(seconds):
    return seconds is not None and MORNING_START <= seconds < MORNING_END


def read_tags(path, route_id=None):
    tags = defaultdict(set)
    raw_zeros = defaultdict(Counter)
    line_pattern = TAG_LINE
    if route_id is not None:
        route_bytes = re.escape(route_id.encode("ascii"))
        line_pattern = re.compile(rb"(?m)^(\d{8})\|(" + route_bytes + rb")\|([^\r\n]*)")
    with ZipFile(path) as archive:
        if not MONTH_FILES <= set(archive.namelist()):
            raise ValueError("월별 ZIP에 202601.csv~202610.csv가 필요합니다.")
        for member in sorted(MONTH_FILES):
            with archive.open(member) as stream:
                if stream.readline().decode("utf-8-sig").strip() != TAG_HEADER:
                    raise ValueError(f"{member}에서 예상한 태그 열을 찾을 수 없습니다.")
                carry = b""
                # 여러 노선이 담긴 월별 파일을 통째로 메모리에 읽지 않는다.
                while True:
                    chunk = stream.read(4 * 1024 * 1024)
                    block = carry + chunk
                    boundary = block.rfind(b"\n") + 1 if chunk else len(block)
                    for day, route, fields in line_pattern.findall(block[:boundary]):
                        sid, sequence, vehicle, raw_time, raw_seats = fields.decode().strip().split("|")
                        row_route_id = route.decode()
                        timestamp = clock_seconds(raw_time)
                        if not sid or not sequence.isdecimal() or not vehicle or timestamp is None:
                            continue
                        seats = int(raw_seats) if raw_seats.isascii() and raw_seats.isdecimal() else None
                        tags[row_route_id, day.decode()].add((sid, int(sequence), vehicle, timestamp, seats))
                        if raw_seats == "0":
                            raw_zeros[row_route_id][int(sequence), sid, timestamp // 3600] += 1
                    if not chunk:
                        break
                    carry = block[boundary:]
    return tags, raw_zeros


def station_map(folder, route_name, *, actual_stops_only=False):
    files = sorted((folder / route_name).glob("stations_*.json"))
    if not files:
        raise ValueError(f"{route_name} 경유 정류장 원본 JSON이 필요합니다.")
    record = json.loads(files[0].read_text(encoding="utf-8"))
    response = record["payload"]["response"]
    raw_stops = response["msgBody"]["busRouteStationList"]
    if not isinstance(raw_stops, list) or record.get("error"):
        raise ValueError(f"{route_name} 경유 정류장 응답이 불완전합니다.")
    stops = {}
    origins = []
    targets = []
    for stop in raw_stops:
        sequence = int(stop["stationSeq"])
        station_id = int(stop["stationId"])
        name = stop["stationName"]
        if sequence in stops or not name:
            raise ValueError(f"{route_name} 경유 정류장 순번 또는 이름이 올바르지 않습니다.")
        stops[sequence] = (station_id, name)
        if sequence >= int(stop["turnSeq"]):
            continue
        if station_id == ORIGIN_STATIONS[route_name]:
            origins.append(sequence)
        if station_id == TARGET_STATION_ID:
            targets.append(sequence)
    if len(origins) != 1 or len(targets) != 1 or origins[0] >= targets[0]:
        raise ValueError(f"{route_name} 기점과 예솔초의 강남·서울역 방향을 확인할 수 없습니다.")
    target = targets[0]
    if not set(range(origins[0], target + 2)) <= stops.keys():
        raise ValueError(f"{route_name} 목표와 인접 정류장 순번이 비었습니다.")
    stations = {
        str(station_id): sequence
        for sequence, (station_id, name) in stops.items()
        if sequence <= target + 1
        and (not actual_stops_only or not any(marker in name for marker in ("(경유)", "(미정차)")))
    }
    return target, stations


class DayEvidence:
    """한 운행기록표에서 정차 시간과 차량 ID의 일치 근거를 모은다."""

    def __init__(self, tags, report, stations, target):
        self.slots = {}
        self.intervals = defaultdict(list)
        self.plates = [field.strip() for field in report[0][4:]]
        self.readings = defaultdict(set)
        self.column_support = defaultdict(lambda: defaultdict(set))
        self.timed_support = defaultdict(lambda: defaultdict(list))
        daily_support = defaultdict(set)
        last = 0
        for arrival, departure in zip(report, report[1:]):
            if len(arrival) != len(report[0]) or len(departure) != len(arrival):
                continue
            sid, event = (field.strip() for field in arrival[1:3])
            if event != "도착" or departure[1].strip() != sid or departure[2].strip() != "출발":
                continue
            starts = list(map(clock_seconds, arrival[4:]))
            ends = list(map(clock_seconds, departure[4:]))
            for column, (start, end) in enumerate(zip(starts, ends)):
                if start is not None and end is not None and start <= end:
                    self.intervals[sid].append((column, start, end))
            if sid in stations and last < target + 1:
                sequence = stations[sid]
                if sequence <= last:
                    raise ValueError("운행기록표의 강남·서울역 방향 정류장 순서가 바뀌었습니다.")
                self.slots[sequence] = (sid, starts, ends)
                last = sequence
        if not all(seq in self.slots for seq in (target - 1, target, target + 1)):
            raise ValueError("목표 또는 인접 정류장의 도착·출발 행이 없습니다.")

        for sid, sequence, vehicle, tag, seats in tags:
            columns = [col for col, start, end in self.intervals[sid] if start <= tag <= end]
            if len(columns) == 1:
                col = columns[0]
                self.column_support[col][vehicle].add(sid)
                if stations.get(sid) == sequence:
                    self.timed_support[col][vehicle].append((sequence, tag))
                if self.plates[col]:
                    daily_support[self.plates[col], vehicle].add(sid)
            if seats is not None:
                self.readings[sid, sequence, vehicle].add((tag, seats))
        self.ids_per_plate = defaultdict(set)
        self.plates_per_id = defaultdict(set)
        for (plate, vehicle), stops in daily_support.items():
            if len(stops) >= 2:
                self.ids_per_plate[plate].add(vehicle)
                self.plates_per_id[vehicle].add(plate)

    def vehicle(self, column):
        candidates = {v for v, stops in self.column_support[column].items() if len(stops) >= 2}
        plate = self.plates[column]
        day_ids = self.ids_per_plate[plate]
        if len(day_ids) == 1:
            vehicle = next(iter(day_ids))
            if self.plates_per_id[vehicle] == {plate}:
                candidates.add(vehicle)
        return next(iter(candidates)) if len(candidates) == 1 else None

    def vehicle_at(self, column, sequence, cutoff):
        """예측 시각까지 유일하게 일치한 두 정류장으로 그 회차 차량을 찾는다."""
        candidates = [
            vehicle for vehicle, matches in self.timed_support[column].items()
            if len({stop for stop, tag in matches if stop <= sequence and tag <= cutoff}) >= 2
        ]
        return candidates[0] if len(candidates) == 1 else None

    def competing_trip(self, column, other, vehicle, through, cutoff):
        plate = self.plates[column]
        if plate and self.plates[other] == plate:
            return True
        other_vehicle = self.vehicle(other) if cutoff is None else self.vehicle_at(other, through, cutoff)
        return other_vehicle == vehicle

    def seats(self, column, vehicle, *, through=None, cutoff=None):
        points = {}
        if vehicle is None:
            return points
        last_tag = -1
        for sequence, (sid, arrivals, departures) in self.slots.items():
            if through is not None and sequence > through:
                continue
            start, end = arrivals[column], departures[column]
            if start is None or end is None:
                continue
            records = sorted(
                (tag, seats) for tag, seats in self.readings[sid, sequence, vehicle]
                if start <= tag <= end and (cutoff is None or tag <= cutoff) and not any(
                    other != column and lo <= tag <= hi
                    and self.competing_trip(column, other, vehicle, through or sequence, cutoff)
                    for other, lo, hi in self.intervals[sid]
                )
            )
            if not records or len({tag for tag, _ in records}) != len(records):
                continue
            if records[0][0] < last_tag:
                return {}
            points[sequence] = records
            last_tag = records[-1][0]
        return points
