"""가상 GBIS 응답으로 STEP 5의 온라인 입력 계약을 검증한다."""

from collections import Counter
from contextlib import redirect_stdout
from datetime import datetime, timedelta
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from src.live_bus_features import (
    KST, ORIGIN_ID, ROUTE_ID, TARGET_ID, LiveBusTracker, load_training_support,
    main, model_input, replay_records,
)


START = datetime(2026, 12, 3, 7, 29, tzinfo=KST)
STATIONS = {1: ORIGIN_ID, 13: TARGET_ID}


def station_id(seq):
    return STATIONS.get(seq, 1000 + seq)


def record(operation, items, seconds=0, *, server_seconds=None, code=0):
    names = {"stations": "busRouteStationList", "locations": "busLocationList",
             "arrivals": "busArrivalList"}
    received = START + timedelta(seconds=seconds)
    server = START + timedelta(seconds=seconds if server_seconds is None else server_seconds)
    return {
        "operation": operation,
        "received_at": received.isoformat(),
        "requested_at": (received - timedelta(milliseconds=100)).isoformat(),
        "payload": {"response": {
            "msgHeader": {"resultCode": code, "queryTime": server.replace(tzinfo=None).isoformat()},
            "msgBody": {names[operation]: items},
        }},
    }


def bus(vehicle, seq, seats=10, state=2, **fields):
    return {"routeId": ROUTE_ID, "vehId": vehicle, "stationSeq": seq,
            "stationId": station_id(seq), "stateCd": state, "remainSeatCnt": seats,
            "plateNo": f"test-plate-{vehicle}", **fields}


def locations(seconds, *buses, **kwargs):
    return record("locations", list(buses), seconds, **kwargs)


def arrival(**fields):
    return {"routeId": ROUTE_ID, "stationId": TARGET_ID, "staOrder": 13,
            "flag": "RUN", **fields}


class LiveBusTests(unittest.TestCase):
    def setUp(self):
        self.stations = record("stations", [
            {"stationSeq": seq, "stationId": station_id(seq), "turnSeq": 39,
             "stationName": "기점진입전(미정차)" if seq == 2 else f"정류장 {seq}"}
            for seq in range(1, 46)
        ])
        self.support = Counter({(seq, bucket, 3): 2
                                for seq in range(4, 13) for bucket in ("07:00", "07:30")})
        self.tracker = LiveBusTracker(self.stations, training_support=self.support)

    def test_selects_all_approach_stops_and_excludes_reverse_direction(self):
        row = self.tracker.update(locations(0, bus(1, 1), bus(2, 2, state=0),
                                            bus(3, 43), bus(4, 14), bus(5, 12, stationId=-1)))
        self.assertEqual(row["selected_vehicle"]["vehicle_id"], "2")
        self.assertEqual(row["features"]["stops_left"], 11)
        self.assertEqual(row["features"]["prediction_station_seq"], 1)
        # 2번(미정차) 통과 좌석은 1번 출발 뒤 좌석으로 쓴다. 이 시험의 학습 범위는 4~12번이다.
        self.assertEqual(row["features"]["current_seats"], 10)
        self.assertEqual(row["features"]["seat_source"], "api_moving")
        self.assertEqual(row["hold_reason"], "outside_training_support")

    def test_target_arrival_switches_and_old_approach_does_not_return(self):
        first = self.tracker.update(locations(0, bus(1, 12, state=0), bus(2, 10)))
        self.assertEqual(first["selected_vehicle"]["vehicle_id"], "1")
        switched = self.tracker.update(locations(20, bus(1, 13, 0, state=1), bus(2, 11)))
        self.assertEqual(switched["selected_vehicle"]["vehicle_id"], "2")
        self.assertEqual(switched["features"]["current_seats"], 10)
        fallback = self.tracker.update(locations(30, bus(1, 12, 0), bus(2, 11)))
        self.assertEqual(fallback["selected_vehicle"]["vehicle_id"], "2")

    def test_target_crossing_holds_until_arrival_departure_or_later_progress(self):
        for sequence, state in ((13, 1), (13, 2), (14, 0)):
            with self.subTest(sequence=sequence, state=state):
                tracker = LiveBusTracker(self.stations, training_support=self.support)
                first = tracker.update(locations(0, bus(1, 12, 7), bus(2, 10)))
                self.assertEqual(first["selected_vehicle"]["vehicle_id"], "1")

                crossing = tracker.update(locations(60, bus(1, 13, 7, state=0), bus(2, 11)))
                self.assertEqual(crossing["hold_reason"], "ambiguous_next_vehicle")
                self.assertIsNone(crossing["selected_vehicle"])
                self.assertIsNone(crossing["features"])
                self.assertIsNone(model_input(crossing))
                self.assertFalse(tracker.trips[1].closed)

                missing = tracker.update(locations(90, bus(2, 11)))
                self.assertEqual(missing["hold_reason"], "ambiguous_next_vehicle")
                switched = tracker.update(locations(120, bus(1, sequence, 0, state=state), bus(2, 12)))
                self.assertEqual(switched["selected_vehicle"]["vehicle_id"], "2")
                self.assertIsNone(switched["hold_reason"])
                self.assertTrue(tracker.trips[1].closed)
                self.assertEqual(tracker.trips[1].started_at, START)

                repeat = tracker.update(locations(130, bus(1, 13, 7, state=0), bus(2, 12)))
                self.assertEqual(repeat["selected_vehicle"]["vehicle_id"], "2")

    def test_missing_leader_is_not_a_confirmed_arrival(self):
        self.tracker.update(locations(0, bus(1, 12), bus(2, 10)))
        missing = self.tracker.update(locations(50, bus(2, 11)))
        self.assertEqual(missing["hold_reason"], "ambiguous_next_vehicle")
        self.assertIsNone(missing["selected_vehicle"])
        confirmed = self.tracker.update(locations(100, bus(1, 14), bus(2, 12)))
        self.assertEqual(confirmed["selected_vehicle"]["vehicle_id"], "2")

    def test_missing_current_seats_keep_same_stop_value_without_skipping_first_bus(self):
        self.tracker.update(locations(0, bus(1, 10, 14), bus(2, 9, 4)))
        self.tracker.update(locations(20, bus(1, 11, 8), bus(2, 10, 3)))
        for seconds, missing in ((30, -1), (40, None), (50, True)):
            row = self.tracker.update(locations(seconds, bus(1, 11, missing), bus(2, 10, 3)))
            features = row["features"]
            self.assertEqual(row["selected_vehicle"]["vehicle_id"], "1")
            self.assertIsNone(row["selected_vehicle"]["remaining_seats"])
            self.assertEqual(row["selected_vehicle"]["effective_seats"], 8)
            self.assertEqual(features["seat_source"], "carried_same_stop")
            self.assertEqual(features["current_seats"], 8)
            self.assertEqual(features["seat_delta"], -6)
            self.assertEqual(features["seat_observation_age_seconds"], seconds - 20)
            self.assertIsNone(row["hold_reason"])
            self.assertEqual(model_input(row)["current_seats"], 8)
        # 같은 운행의 위치 응답이 계속 오면 120초가 지나도 좌석을 유지한다.
        later = self.tracker.update(locations(141, bus(1, 11, -1), bus(2, 10, 3)))
        self.assertEqual(later["features"]["current_seats"], 8)
        self.assertEqual(later["features"]["seat_source"], "carried_same_stop")
        self.assertIsNone(later["hold_reason"])

    def test_recent_seats_are_carried_to_later_stops_of_the_same_trip(self):
        self.tracker.update(locations(0, bus(1, 9, 20)))
        self.tracker.update(locations(20, bus(1, 10, 14, state=1)))
        departed = self.tracker.update(locations(40, bus(1, 10, -1, state=2)))
        self.assertEqual(departed["features"]["current_seats"], 14)
        self.assertEqual(departed["features"]["seat_source"], "carried_same_stop")
        next_stop = self.tracker.update(locations(300, bus(1, 11, -1, state=1)))
        features = next_stop["features"]
        self.assertEqual(features["prediction_station_seq"], 11)
        self.assertEqual(features["current_seats"], 14)
        self.assertEqual(features["seat_source"], "carried_previous_stop")
        self.assertEqual(features["previous_seats"], 14)
        self.assertEqual(features["previous_station_seq"], 10)
        self.assertEqual(features["seat_delta"], 0)
        self.assertEqual(features["stop_gap"], 1)
        self.assertEqual(departed["features"]["stop_gap"], 0)
        self.assertEqual(features["seat_observation_age_seconds"], 280)
        self.assertEqual(next_stop["selected_vehicle"]["effective_seats"], 14)
        self.assertIsNone(next_stop["selected_vehicle"]["remaining_seats"])
        self.assertIsNone(next_stop["hold_reason"])
        fresh = self.tracker.update(locations(320, bus(1, 11, 9, state=2)))
        self.assertEqual(fresh["features"]["seat_source"], "api_stop")
        self.assertEqual(fresh["features"]["stop_gap"], 0)
        self.assertEqual(fresh["features"]["seat_delta"], -5)
        # 위치 응답이 끊기면 유지한 좌석이 있어도 위치 만료로 보류한다.
        self.assertEqual(self.tracker.current(START + timedelta(seconds=441))["hold_reason"],
                         "stale_position")
        new_trip = self.tracker.update(locations(800, bus(1, 12, -1)))
        self.assertEqual(new_trip["hold_reason"], "trip_uncertain")
        self.assertIsNone(new_trip["features"]["current_seats"])

    def test_zero_seats_are_kept_until_new_valid_seats(self):
        self.tracker.update(locations(0, bus(1, 9, 3)))
        self.tracker.update(locations(20, bus(1, 10, 0)))
        for seconds, seq, state in ((200, 10, 0), (260, 11, 1), (320, 11, 2)):
            row = self.tracker.update(locations(seconds, bus(1, seq, -1, state=state)))
            self.assertEqual(row["features"]["current_seats"], 0)
            self.assertEqual(row["features"]["seat_source"], "carried_zero")
            self.assertEqual(row["selected_vehicle"]["effective_seats"], 0)
            self.assertIsNone(row["selected_vehicle"]["remaining_seats"])
        fresh = self.tracker.update(locations(380, bus(1, 12, 2)))
        self.assertEqual(fresh["features"]["current_seats"], 2)
        self.assertEqual(fresh["features"]["seat_source"], "api_stop")
        self.assertEqual(fresh["features"]["previous_seats"], 0)
        other = LiveBusTracker(self.stations, training_support=self.support)
        other.update(locations(0, bus(1, 10, 0)))
        other.update(locations(20, bus(1, 11, 4)))
        rose = other.update(locations(40, bus(1, 12, -1)))["features"]
        self.assertEqual((rose["current_seats"], rose["seat_source"]), (4, "carried_previous_stop"))

    def test_moving_repeats_use_distinct_stops_and_original_timestamp(self):
        self.tracker.update(locations(0, bus(4, 10, 8)))
        departure = self.tracker.update(locations(20, bus(4, 11, 6)))
        moving = self.tracker.update(locations(65, bus(4, 11, 6, state=0)))
        features = moving["features"]
        self.assertEqual(moving["selected_vehicle"]["trip_id"], departure["selected_vehicle"]["trip_id"])
        self.assertEqual(features["current_seats"], 6)
        self.assertEqual(features["previous_seats"], 8)
        self.assertEqual(features["previous_station_seq"], 10)
        self.assertEqual(features["previous_observed_at"], START.isoformat())
        self.assertEqual(features["seat_delta"], -2)
        self.assertEqual(features["seat_observation_age_seconds"], 45)
        self.assertEqual(model_input(moving), {
            "current_seats": 6, "previous_seats": 8, "seat_delta": -2,
            "stops_left": 2, "time_bucket_minutes": 450.0, "weekday": 3,
            "seat_observation_age_seconds": 45,
        })

    def test_moving_seats_belong_to_the_last_passed_stop(self):
        self.tracker.update(locations(0, bus(1, 10, 9)))
        changed = self.tracker.update(locations(10, bus(1, 10, 7, state=0)))
        self.assertEqual(changed["selected_vehicle"]["remaining_seats"], 7)
        self.assertEqual(changed["features"]["current_seats"], 7)
        self.assertEqual(changed["features"]["seat_source"], "api_moving")
        self.assertEqual(changed["features"]["seat_observation_age_seconds"], 0)
        self.assertIsNone(changed["hold_reason"])
        moving = self.tracker.update(locations(20, bus(1, 11, 9, state=0)))
        self.assertEqual(moving["features"]["current_seats"], 9)
        self.assertEqual(moving["features"]["previous_seats"], 7)
        self.assertEqual(moving["features"]["previous_station_seq"], 10)
        next_stop = self.tracker.update(locations(30, bus(1, 12, 0)))
        self.assertEqual(next_stop["features"]["seat_delta"], -9)
        self.assertEqual(next_stop["features"]["previous_station_seq"], 11)
        self.assertEqual(model_input(next_stop)["current_seats"], 0)

    def test_seat_changes_at_one_stop_keep_the_earlier_stop_as_previous(self):
        self.tracker.update(locations(0, bus(1, 9, 16)))
        arriving = self.tracker.update(locations(35, bus(1, 10, 14, state=1)))
        departing = self.tracker.update(locations(55, bus(1, 10, 6)))
        self.assertEqual(arriving["features"]["seat_delta"], -2)
        self.assertEqual(departing["features"]["seat_delta"], -10)
        self.assertEqual(departing["features"]["previous_station_seq"], 9)
        self.assertEqual(departing["features"]["previous_observed_at"], START.isoformat())

    def test_stale_seat_and_stale_position_use_separate_evidence(self):
        self.tracker.update(locations(0, bus(1, 11, 8)))
        repeated = self.tracker.update(locations(121, bus(1, 11, 8)))
        # 같은 좌석을 새 응답이 다시 알려 줬으므로 만료가 아니다. 경과 시간은 처음 받은 때부터 잰다.
        self.assertIsNone(repeated["hold_reason"])
        self.assertEqual(repeated["features"]["seat_observation_age_seconds"], 121)
        self.assertEqual(repeated["features"]["seat_confirmed_at"],
                         (START + timedelta(seconds=121)).isoformat())
        self.assertEqual(self.tracker.current(START + timedelta(seconds=242))["hold_reason"], "stale_position")

    def test_eta_matches_target_direction_vehicle_and_freshness(self):
        tied = self.tracker.update(locations(0, bus(1, 12, 2), bus(2, 12, -1)))
        self.assertEqual(tied["hold_reason"], "ambiguous_next_vehicle")
        self.assertIsNone(tied["selected_vehicle"])
        wrong_target = arrival(staOrder=57, vehId1=2, locationNo1=1, predictTimeSec1=5,
                               vehId2=1, locationNo2=1, predictTimeSec2=90)
        first = self.tracker.update(record("arrivals", wrong_target, 1))
        self.assertEqual(first["hold_reason"], "ambiguous_next_vehicle")
        position_mismatch = arrival(vehId1=2, locationNo1=8, predictTimeSec1=5,
                                    vehId2=1, locationNo2=1, predictTimeSec2=90)
        row = self.tracker.update(record("arrivals", position_mismatch, 2))
        self.assertEqual(row["hold_reason"], "ambiguous_next_vehicle")
        valid = arrival(plateNo1="test-plate-2", locationNo1=1, predictTime1=1,
                        vehId2=1, locationNo2=1, predictTimeSec2=90)
        row = self.tracker.update(record("arrivals", valid, 3))
        self.assertEqual(row["selected_vehicle"]["vehicle_id"], "2")
        self.assertEqual(row["selected_vehicle"]["eta_seconds"], 60)
        self.assertEqual(row["hold_reason"], "unknown_current_seats")
        later = self.tracker.update(locations(124, bus(1, 12), bus(2, 11)))
        self.assertEqual(later["selected_vehicle"]["vehicle_id"], "1")
        self.assertIsNone(later["selected_vehicle"]["eta_seconds"])

    def test_no_eta_for_position_leader_does_not_skip_to_behind_vehicle(self):
        self.tracker.update(locations(0, bus(1, 12), bus(2, 11)))
        snapshot = arrival(vehId1=2, locationNo1=2, predictTimeSec1=25)
        row = self.tracker.update(record("arrivals", snapshot, 1))
        self.assertEqual(row["selected_vehicle"]["vehicle_id"], "1")

    def test_restarts_after_origin_return_and_gap_without_sharing_seats(self):
        first = self.tracker.update(locations(0, bus(4, 11, 5)))
        self.tracker.update(locations(20, bus(4, 13, 0, state=1)))
        self.tracker.update(locations(40, bus(4, 1, 38)))
        next_trip = self.tracker.update(locations(60, bus(4, 5, 29)))
        self.assertNotEqual(first["selected_vehicle"]["trip_id"], next_trip["selected_vehicle"]["trip_id"])
        self.assertEqual(next_trip["features"]["previous_seats"], 38)
        self.assertEqual(next_trip["features"]["previous_station_seq"], 1)
        gap = self.tracker.update(locations(400, bus(4, 6, 20)))
        self.assertEqual(gap["hold_reason"], "trip_uncertain")
        self.assertNotEqual(next_trip["selected_vehicle"]["trip_id"], gap["selected_vehicle"]["trip_id"])
        self.assertIsNone(gap["features"]["previous_seats"])

    def test_does_not_mix_vehicles_and_splits_at_korean_midnight(self):
        d = (datetime(2026, 12, 4, 0, 0, tzinfo=KST) - START).total_seconds()
        row = self.tracker.update(locations(d - 10, bus(1, 9, 34), bus(2, 4, 7)))
        independent = self.tracker.update(locations(d - 5, bus(1, 9, 34), bus(2, 10, 8)))
        self.assertEqual(independent["features"]["previous_seats"], 7)
        row2 = self.tracker.update(locations(d, bus(1, 10, 30)))
        self.assertNotEqual(row2["selected_vehicle"]["trip_id"], row["selected_vehicle"]["trip_id"])
        self.assertIsNone(row2["features"]["previous_seats"])

    def test_outside_support_and_no_support_keep_diagnostic_features(self):
        unsupported = self.tracker.update(locations(0, bus(1, 3)))
        self.assertEqual(unsupported["hold_reason"], "outside_training_support")
        self.assertEqual(unsupported["training_rows"], 0)
        self.assertEqual(unsupported["features"]["stops_left"], 10)
        tracker = LiveBusTracker(self.stations)
        unconfigured = tracker.update(locations(0, bus(1, 12)))
        self.assertEqual(unconfigured["hold_reason"], "training_support_unconfigured")
        self.assertIsNone(model_input(unconfigured))

    def test_duplicate_older_server_response_and_failed_poll_do_not_replace_observation(self):
        first = self.tracker.update(locations(20, bus(1, 11, 9), server_seconds=29))
        duplicate = self.tracker.update(locations(40, bus(1, 11, 9), server_seconds=29))
        self.assertEqual(duplicate["selected_vehicle"], first["selected_vehicle"])
        self.assertEqual(duplicate["features"]["feature_observed_at"], first["features"]["feature_observed_at"])
        self.assertEqual(duplicate["features"]["seat_observation_age_seconds"], 20)
        late = self.tracker.update(locations(45, bus(1, 12, 0), server_seconds=28))
        self.assertEqual(late["selected_vehicle"], first["selected_vehicle"])
        self.assertEqual(late["features"]["seat_observation_age_seconds"], 25)
        failure = locations(50, code=1)
        failure["received_at"] = None
        failure["error"] = {"reason": "network_error", "failed_at": (START + timedelta(seconds=50)).isoformat()}
        failed = self.tracker.update(failure)
        # 마지막 성공 응답(20초)이 아직 유효하므로 수신 실패 한 번으로 판정을 멈추지 않는다.
        self.assertIsNone(failed["hold_reason"])
        self.assertEqual(failed["location_api_status"], "last_poll_failed")
        self.assertEqual(failed["features"]["current_seats"], 9)
        expired = self.tracker.current(START + timedelta(seconds=141))
        self.assertEqual(expired["hold_reason"], "location_unavailable")
        self.assertEqual(expired["location_api_status"], "unavailable")
        empty = self.tracker.update(locations(60, code=4))
        self.assertEqual(empty["hold_reason"], "no_approaching_vehicle")
        self.assertIsNone(empty["selected_vehicle"])

    def test_same_server_time_seat_conflict_holds_until_newer_location(self):
        self.tracker.update(locations(0, bus(1, 10, 9)))
        first = self.tracker.update(locations(20, bus(1, 11, 7), server_seconds=19))
        self.assertEqual(model_input(first)["current_seats"], 7)
        for received, server, seats in ((40, 19, 0), (45, 19, 7), (50, 18, 0)):
            with self.subTest(received=received):
                row = self.tracker.update(locations(received, bus(1, 11, seats), server_seconds=server))
                self.assertEqual(row["hold_reason"], "position_conflict")
                self.assertIsNone(row["selected_vehicle"])
                self.assertIsNone(row["features"])
                self.assertIsNone(model_input(row))
                self.assertEqual(self.tracker.location_received, START + timedelta(seconds=20))

        failure = self.tracker.update(locations(52, code=1))
        self.assertEqual(failure["hold_reason"], "position_conflict")
        undated = locations(55, bus(1, 11, 0))
        del undated["payload"]["response"]["msgHeader"]["queryTime"]
        self.assertEqual(self.tracker.update(undated)["hold_reason"], "position_conflict")

        recovered = self.tracker.update(locations(60, bus(1, 11, 7), server_seconds=59))
        self.assertEqual(recovered["selected_vehicle"]["trip_id"], first["selected_vehicle"]["trip_id"])
        self.assertEqual(model_input(recovered)["current_seats"], 7)
        self.assertEqual(model_input(recovered)["seat_observation_age_seconds"], 0)
        self.assertEqual(recovered["features"]["previous_seats"], 9)

    def test_conflicting_seats_do_not_become_previous_stop_seats(self):
        self.tracker.update(locations(0, bus(1, 10, 9)))
        self.tracker.update(locations(20, bus(1, 11, 7), server_seconds=19))
        self.tracker.update(locations(40, bus(1, 11, 0), server_seconds=19))

        recovered = self.tracker.update(locations(60, bus(1, 12, 5)))
        self.assertEqual(model_input(recovered)["current_seats"], 5)
        self.assertEqual(recovered["features"]["previous_station_seq"], 10)
        self.assertEqual(model_input(recovered)["previous_seats"], 9)

    def test_conflicting_positions_hold_until_the_next_consistent_snapshot(self):
        self.tracker.update(locations(0, bus(1, 9, 14)))
        conflicted = self.tracker.update(locations(30, bus(1, 10, 3), bus(1, 11, 4), bus(2, 7)))
        self.assertEqual(conflicted["hold_reason"], "position_conflict")
        self.assertIsNone(model_input(conflicted))
        recovered = self.tracker.update(locations(60, bus(1, 11, 4), bus(2, 8)))
        self.assertEqual(recovered["selected_vehicle"]["vehicle_id"], "1")
        self.assertIsNone(recovered["features"]["previous_seats"])

    def test_replay_is_sorted_by_receipt_and_is_prefix_invariant(self):
        records = [locations(0, bus(1, 10, 8)), locations(30, bus(1, 11, 7)),
                   locations(60, bus(1, 13, 0), bus(2, 12))]
        second = LiveBusTracker(self.stations, training_support=self.support)
        prefix = [second.update(row) for row in records[:2]]
        with TemporaryDirectory() as folder:
            paths = [Path(folder) / f"{i}.json" for i in range(3)]
            for path, row in zip(paths, reversed(records)):
                path.write_text(json.dumps(row))
            results = [self.tracker.update(row) for row in replay_records(paths)]
        self.assertEqual(results[:2], prefix)
        self.assertEqual(results[2]["selected_vehicle"]["vehicle_id"], "2")
        with self.assertRaises(ValueError):
            self.tracker.update(records[0])

    def test_follow_uses_current_time_after_restoring_backlog(self):
        class FixedClock(datetime):
            @classmethod
            def now(cls, tz=None):
                return (START + timedelta(seconds=130)).astimezone(tz)

        with TemporaryDirectory() as name:
            folder = Path(name)
            stations = folder / "stations.json"
            stations.write_text(json.dumps(self.stations))
            (folder / "locations_old.json").write_text(json.dumps(locations(0, bus(1, 11, 8))))
            new_path = folder / "locations_new.json"

            def next_poll(_seconds):
                if new_path.exists():
                    raise KeyboardInterrupt
                new_path.write_text(json.dumps(locations(124, bus(1, 12, 6))))

            stdout = StringIO()
            with (patch("src.live_bus_features.datetime", FixedClock),
                  patch("src.live_bus_features.time.sleep", side_effect=next_poll),
                  patch("src.live_bus_features.load_training_support", return_value=self.support),
                  redirect_stdout(stdout)):
                self.assertEqual(main([
                    "--stations", str(stations), "--follow", str(folder),
                    "--training-features", "mock-features.csv", "--training-events", "mock-events.csv",
                ]), 0)

        startup, fresh = map(json.loads, stdout.getvalue().splitlines())
        self.assertEqual(startup["hold_reason"], "stale_position")
        self.assertIsNone(startup["model_input"])
        self.assertEqual(startup["prediction_time"], FixedClock.now(KST).isoformat())
        self.assertEqual(fresh["model_input"]["current_seats"], 6)
        self.assertEqual(fresh["model_input"]["previous_seats"], 8)
        self.assertEqual(fresh["model_input"]["seat_observation_age_seconds"], 6)

    def test_support_uses_chosen_train_rows_with_valid_current_seats(self):
        with TemporaryDirectory() as folder:
            events = Path(folder) / "events.csv"
            features = Path(folder) / "features.csv"
            events.write_text("event_id,split,train_a,train_d\n"
                              "a,train,True,True\nb,train,False,True\nc,test,True,True\n")
            features.write_text(
                "event_id,split,prediction_station_seq,time_bucket,weekday,current_seats,"
                "previous_seats,seat_delta,stops_left,seat_observation_age_seconds\n"
                "a,train,11,07:00,3,0,4,-4,2,10\n"
                "b,train,10,07:00,3,4,8,-4,3,10\n"
                "a,train,3,07:00,3,,2,,10,40\n"
                "c,test,12,07:00,3,0,3,-3,1,10\n")
            self.assertEqual(load_training_support(features, events), {(11, "07:00", 3): 1})
            self.assertEqual(load_training_support(features, events, "d"),
                             {(11, "07:00", 3): 1, (10, "07:00", 3): 1})


if __name__ == "__main__":
    unittest.main()
