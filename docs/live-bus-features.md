# STEP 5 · 6002번 다음 차량과 실시간 예측 입력

6002번 강남행(`233000136`)의 수집 응답을 받아 예솔초.호반2차.대원2차(`233002421`, 순번 13)에 다음으로 도착할 차량과 STEP 4 호환 입력을 갱신한다. [최신 STEP 4의 입력 명세와 정류장별 가용성](https://github.com/leseok/26-2-oss-busproj/blob/d8a493cad7f1b97cc03dc915e88727d197d6f873/data/processed/6002/step4_2026/README.md) · [서비스 설계 기준](https://github.com/leseok/26-2-oss-busproj/blob/f7158ebc8ec346138a9b604f7e098aeccc52c083/docs/service-design.md)

## 실행

Ubuntu 또는 macOS 저장소 루트에서 Python 3.10 이상으로 실행한다. 수집 JSON 재생과 입력 생성 자체에는 API 키, pandas, scikit-learn이 필요 없다. 새 체크아웃에서는 공개 검증 ZIP의 6002번 JSON을 임시 폴더에 푼다.

```bash
replay_dir=$(mktemp -d)
for day in 2026-12-03 2026-12-04; do
  unzip -q "data/live_validation/$day.zip" "$day/6002/*.json" -d "$replay_dir"
done
stations=$(find "$replay_dir/2026-12-03/6002" -name 'stations_*.json' | sort | tail -1)
python3 -m src.live_bus_features --stations "$stations" \
  --replay "$replay_dir"/2026-12-0{3,4}/6002/locations_*.json \
  --training-features data/processed/6002/step4_2026/prediction_features.csv \
  --training-events data/processed/6002/step2_2026/arrival_events.csv \
  > /tmp/6002-live-features.jsonl
python3 -m unittest discover -s tests -p 'test_live_bus_features.py' -v
```

위 경로의 두 학습 CSV는 [PR #16 최신 인계본](https://github.com/leseok/26-2-oss-busproj/pull/16)의 파일 또는 동일한 로컬 파일을 지정한다. 이전 작업 트리에서 `step2_2026/prediction_features.csv`만 확인되면 STEP 4 특징 CSV를 별도로 지정해야 한다. CSV 옵션 두 개를 생략해도 차량과 진단용 특징을 재생할 수 있으며, 이때 B 모델 입력은 학습 범위 미확인으로 보류된다. 위치 수집기 PR #8과 과거 가공 PR #16은 별도 단계로, STEP 5는 해당 PR의 Python 코드를 가져오지 않는다.

- 기존 수집기가 쓰는 6002번 전용 폴더를 연동하려면 `--replay …` 자리에 `--follow 경로`를 넣는다. 시작 전 저장본은 이력 복원에 쓰고 첫 출력부터 현재 시각을 기준으로 유효 시간을 확인한다. 이후에는 새로 완성된 JSON마다 현재 시각으로 다시 계산한다. 이미 처리한 시각보다 앞선 파일이 늦게 도착하면 실시간 판단에서는 건너뛰고 오프라인에서 재생할 수 있다.
- 앱에서 레코드를 직접 전달할 때는 `LiveBusTracker(stations_record, training_support=…)`를 한 번 만들고, 레코드 한 건마다 `update(record)`를 호출한다. CLI의 `--stdin`은 동일한 레코드를 JSON Lines로 받는다. 수신이 끊긴 동안에는 `current(시간대가 있는 현재 시각)`으로 유효 시간을 판단할 수 있다.
- `--condition a|b|c|d`는 B가 학습에 사용한 조건에 맞춘다. 기본 A는 관측 라벨 학습 행을 기준으로 한다. `--max-age-seconds` 기본 120초는 약 60초 수집 간격에 맞춘 운영 초기값이다. 실측 성능으로 조정한 임계값은 아니다.

## 위치와 운행

1. 경유정류소 응답의 `stationSeq`는 노선 안의 순번이고 `turnSeq=39`는 회차 지점이다. 강남행 접근 순번 1~12의 `stationSeq`와 `stationId`가 일치하는 차량을 후보로 삼는다. 2번은 기점진입전 경유 지점으로 위치 후보에 포함한다. 위치 `stateCd`는 0 교차로 통과, 1 정류소 도착, 2 정류소 출발이다. 선두 차량이 13번에서 상태 0으로 관측되면 `ambiguous_next_vehicle`로 보류한다. 같은 운행이 13번에 도착·출발하거나 이후 순번으로 진행하면 접근 목록에서 제외한다. 직접 도착 좌석은 13번의 상태 1에서 확인한다. [경유정류소 매뉴얼](https://www.gbis.go.kr/gbis2014/publicService.action?cmd=mBusRouteStation) · [위치 매뉴얼](https://www.gbis.go.kr/gbis2014/publicService.action?cmd=mBusLocation)
2. 기본은 가장 큰 접근 순번이다. 같은 순번에서는 출발 상태를 우선한다. 남은 선두 후보 모두의 ETA가 일치하는 위치에서 확인되면 도착 예상 시간이 짧은 차량을 고른다. ETA가 없거나 ETA도 같으면 `ambiguous_next_vehicle`로 보류한다. 도착정보의 `staOrder`는 요청 정류장의 노선 순번이다. 같은 노선·목표 ID·순번 13의 `RUN` 또는 `PASS` 항목에서 `vehId1/2`와 `locationNo1/2`를 현재 위치 후보와 대조한다. 차량 ID가 빠진 경우 후보 중 유일하게 일치하는 `plateNo1/2`를 쓴다. 위치 차이가 순번 하나 이내이고 같은 회차에서 수신한 유효한 ETA만 반영한다. ETA 초 값이 없으면 분 값을 환산하며 좌석은 위치 응답에서 가져온다. 선두가 후속 목록에서 사라지면 마지막 위치의 유효 시간 동안 뒤 차량의 예측을 보류한다. [정류소별 도착정보 매뉴얼](https://www.gbis.go.kr/gbis2014/publicService.action?cmd=mBusArrivalStation)
3. 차량은 `vehId`, 운행은 노선·차량·그 운행의 첫 수신 시각을 포함한 `trip_id`로 추적한다. KST 날짜 변경, 기점 재진입, 순번 역행, 5분 초과 공백은 이전 좌석 기록과 연결을 끊는 근거다. 목표에 도달한 차량의 순번이 잠시 목표 앞으로 돌아와도 기점 복귀나 회차 순번 이후 공백 등 새 운행 근거가 생기기 전에는 재선택하지 않는다. 앞선 정류장들에서 충분히 따라오지 못한 운행은 이전 좌석 없이 시작할 수 있다.
4. 위치와 도착정보는 수신 시각 순으로 처리한다. 서버 `queryTime`은 각 응답 유형 안에서 중복·과거 응답을 판별하는 데 쓴다. 동일한 서버 시각의 같은 위치 응답은 관측 시각을 갱신하지 않는다. 같은 시각의 위치·좌석 정보가 충돌하면 `position_conflict`로 보류하고 더 새로운 정상 위치 응답에서 다시 판단한다. 이 자료에서 서버 시각이 수집기 수신 시각보다 앞서 표기된 정도는 약 8~45초로 달라, 시각 차이를 좌석 나이로 계산하면 음수가 된다. 특징 관측과 예측 시각은 수집기 수신 시각을 사용한다. 좌석을 보기 전에 차량을 선택하므로 선두의 좌석이 미관측이어도 뒤차로 바꾸지 않는다.

## B·C 입출력

`update()`는 아래 객체를 반환한다. 선택 차량이 없으면 `selected_vehicle`와 `features`는 `null`이다. JSON 시각은 KST 오프셋이 포함된 ISO 8601 문자열이다.

| 출력 | 의미 |
| --- | --- |
| `prediction_time` | 레코드 수신 또는 실패 처리 시각. `current(at)` 호출 시에는 전달받은 판단 시각 |
| `selected_vehicle` | `vehicle_id`, `trip_id`, `station_id`는 문자열, `station_seq`, `state_cd`는 정수. `remaining_seats`는 원본 위치 응답의 0 이상 정수 또는 `null`. `effective_seats`·`seat_source`는 판정에 쓰는 좌석과 그 출처(아래 `features`와 같음). `received_at`은 그 위치 행의 수신 시각. `eta_seconds`는 일치한 도착정보의 남은 초 또는 `null` |
| `features` | 아래 STEP 4 호환 특징과 관측 근거 |
| `training_rows` | 설정한 학습 조건에서 같은 정류장·KST 30분 구간·요일의 유효 학습 입력 수. 학습 범위 미설정 또는 후보가 없으면 `null` |
| `hold_reason` | 입력을 B에게 전달할 수 있으면 `null`, 그 외에는 아래 보류 코드 |
| `location_api_status` | `ok`, `last_poll_failed`(마지막 위치 조회 실패, 직전 성공 위치가 아직 유효), `unavailable`(수신 실패로 판정 불가) |

| 특징·근거 | 계산 |
| --- | --- |
| `current_seats`, `feature_observed_at`, `seat_confirmed_at`, `seat_source` | 기준 정차 지점(현재 순번 이하의 가장 가까운 실제 정차 지점)에서 마지막으로 받은 유효 좌석. 도착·출발·통과 응답 모두 쓰며, 통과(0) 좌석은 그 지점 출발 뒤 좌석이다(B5 재생 근거: 통과는 항상 같은 순번의 도착·출발 뒤에 나왔다). `feature_observed_at`은 그 값을 처음 받은 시각, `seat_confirmed_at`은 같은 값을 마지막으로 다시 받은 시각이다. 이번 응답 좌석이 없으면 같은 운행의 위치 응답이 유효한 동안 새 유효 좌석이 나올 때까지 최근 좌석을 유지한다. 다음 정차 지점으로 넘어가도, 120초가 지나도 유지한다. 그 사이 승차는 관측하지 못한 값이다. 출처는 `api_stop`, `api_moving`, `carried_same_stop`, `carried_previous_stop`, `carried_zero`. 운행이 바뀌면 좌석 기록은 새 운행에서 다시 시작한다. |
| `previous_seats`, `previous_station_seq`, `previous_observed_at` | 같은 운행의 더 앞 기준 정차 지점 중 가장 최근 순번에서 마지막으로 받은 유효 좌석(그 지점 출발 뒤 좌석 포함)·순번·처음 받은 시각. 학습 자료의 "앞 정류장 마지막 태그"와 같은 의미다. |
| `stop_gap` | 현재 좌석을 받은 기준 정차 지점에서 예측 기준 정차 지점까지 지난 실제 정차 지점 수. 같은 지점 좌석은 0, 앞 지점에서 이어받은 좌석은 1 이상이다. 현재 좌석이 비면 `null`. A12 학습 자료의 `v2_stop_gap`과 같은 의미이며, B6 개선 입력 모델만 쓴다([B6 기록](b6-a12-retrain.md)). |
| `seat_delta` | 현재 − 이전. 하나라도 비면 `null`. |
| `prediction_station_seq`, `stops_left` | 특징의 기준 정차 순번과, 그 뒤 예솔초를 포함해 남은 실제 정차 지점 수. 2번 경유 위치의 기준은 1번이며 남은 지점은 11개다. |
| `time_bucket`, `weekday` | 예측 시각의 KST 30분 구간(`HH:MM`)과 월요일 0~일요일 6 |
| `seat_observation_age_seconds` | 판단 시각 − 현재 좌석 값을 처음 받은 시각(학습 자료의 마지막 태그 경과 시간과 같은 의미). 현재 좌석이 비면 앞 정류장 좌석 기준. 둘 다 비면 `null`. 만료 판단은 이 값이 아니라 `seat_confirmed_at`으로 한다. |

**B 모델**은 `model_input(result)`로 STEP 4의 `X` 예제와 순서가 같은 숫자 열 7개를 받는다. `current_seats`, `previous_seats`, `seat_delta`, `stops_left`, `time_bucket_minutes`, `weekday`, `seat_observation_age_seconds` 순이다. `time_bucket_minutes`는 실수이고, 이전 관측이 없으면 `previous_seats`와 `seat_delta`가 `None`이다. B의 pandas·scikit-learn 파이프라인에서 학습에 쓴 결측 처리와 열 순서를 그대로 적용한다. 보류 시 반환값은 `None`이다. CLI는 동일한 값을 `model_input` 열로 출력한다.

~~~python
row = model_input(tracker.update(record))
if row is not None:
    X_live = pd.DataFrame([row], dtype="float64")
~~~

**C 화면**은 `selected_vehicle.remaining_seats`, `received_at`, `eta_seconds`와 `hold_reason`을 읽는다. 좌석 숫자 0은 유효하고 `null`은 공란이다. `hold_reason`이 있으면 위험도 대신 사유를 표시한다. 예를 들어 조회 실패·위치 만료가 나면 마지막 수신 시각과 함께 이전 응답임을 안내한다.

서비스 공통 계약 가안에서 `as_of`는 `prediction_time`에 대응한다. `selected`의 화면용 원본 좌석과 시각은 `selected_vehicle`에서 가져오고, 정차 관측 근거와 STEP 4 특징은 `features`에서 가져온다. 세 방법의 예측·판정 결과는 B가 통합 시 생성한다. [A·B·C 연동 인계](https://github.com/leseok/26-2-oss-busproj/blob/f7158ebc8ec346138a9b604f7e098aeccc52c083/docs/integration-handoff.md)

| 보류 코드 | 화면에 전달할 의미 |
| --- | --- |
| `location_unavailable`, `stale_position` | 마지막 성공 위치가 120초를 넘긴 뒤의 조회 실패·미수신, 또는 위치 응답의 유효 시간 초과. 한 번의 조회 실패는 직전 성공 위치가 유효하면 보류하지 않고 `location_api_status`로 알린다. |
| `no_approaching_vehicle`, `ambiguous_next_vehicle`, `position_conflict`, `trip_uncertain` | 접근 차량 없음, 다음 차량 미확정, 같은 시각의 위치·좌석 정보 충돌, 또는 회차 연결이 불확실함 |
| `unknown_current_seats`, `stale_seats` | 같은 운행에서 유효 좌석을 한 번도 받지 못함, 또는 API 좌석을 다시 확인한 지 120초 초과. `unattributed_moving_seats`는 B5부터 생성하지 않는다. |
| `training_support_unconfigured`, `outside_training_support` | 학습 범위 설정 전, 또는 해당 정류장·시간대·요일의 유효 학습 행 없음 |

### 실측 출력 예시

수집 원본에서 만든 JSON 두 건이다. 차량·회차 식별자에 쓰인 차량 ID만 V1·V2로 바꿨다. CLI는 `model_input`을 함께 출력한다. Python에서는 같은 값을 `model_input(result)`로 얻는다.

**입력 가능 · 08:34 교차로 통과**

```json
{
  "prediction_time": "2026-12-03T08:34:00.692094+09:00",
  "selected_vehicle": {"vehicle_id": "V1", "trip_id": "233000136-V1-2026-12-03T08:17:00.597230+09:00", "station_seq": 9, "station_id": "233001608", "state_cd": 0, "remaining_seats": 38, "received_at": "2026-12-03T08:34:00.692094+09:00", "eta_seconds": null},
  "features": {"prediction_station_seq": 9, "current_seats": 38, "previous_seats": 43, "seat_delta": -5, "stops_left": 4, "time_bucket": "08:30", "weekday": 3, "seat_observation_age_seconds": 119.983504, "feature_observed_at": "2026-12-03T08:32:00.708590+09:00", "previous_station_seq": 8, "previous_observed_at": "2026-12-03T08:29:00.716842+09:00"},
  "training_rows": 25,
  "hold_reason": null,
  "model_input": {"current_seats": 38, "previous_seats": 43, "seat_delta": -5, "stops_left": 4, "time_bucket_minutes": 510.0, "weekday": 3, "seat_observation_age_seconds": 119.983504}
}
```

**입력 보류 · 07:18 교차로 통과**

```json
{
  "prediction_time": "2026-12-03T07:18:00.264529+09:00",
  "selected_vehicle": {"vehicle_id": "V2", "trip_id": "233000136-V2-2026-12-03T07:01:00.210360+09:00", "station_seq": 7, "station_id": "233001710", "state_cd": 0, "remaining_seats": 61, "received_at": "2026-12-03T07:18:00.264529+09:00", "eta_seconds": null},
  "features": {"prediction_station_seq": 7, "current_seats": null, "previous_seats": 64, "seat_delta": null, "stops_left": 6, "time_bucket": "07:00", "weekday": 3, "seat_observation_age_seconds": 360.016041, "feature_observed_at": null, "previous_station_seq": 6, "previous_observed_at": "2026-12-03T07:12:00.248488+09:00"},
  "training_rows": 29,
  "hold_reason": "unattributed_moving_seats",
  "model_input": null
}
```

두 번째 행에서 C가 표시할 원본 좌석은 61석이며, 64석은 6번의 이전 정차 관측이다. B 입력은 `null`이고 C는 이동 좌석의 정차 근거 부족을 표시한다.

## 실행 검증

macOS arm64, Python 3.12.14, pandas 2.2.3에서 STEP 4 CSV와 위치 JSON으로 검증했다. 위치 수집의 전체 저장분을 썼으므로 12월 3일에는 10:00 이후 추가 추적 자료도 포함한다. 기본 A와 120초 설정이며, 아래 건수의 단위는 갱신 행이다. `model_input` 건수는 위험 예측 제공 건수와 별개다.

| 지표 | 12월 3일 | 12월 4일 | 합계 |
| --- | ---: | ---: | ---: |
| 원본 위치 응답·실패 재생 | 204 | 180 | 384 |
| 유효 차량을 선택한 위치 응답 | 196 | 172 | 368 |
| 선택한 차량의 상태 0 | 58 | 54 | 112 |
| B 모델 입력 생성 | 73 | 75 | 148 |
| 상태 0에서 B 모델 입력 생성 | 5 | 10 | 15 |
| 보류 | 131 | 105 | 236 |

- 정상 위치 응답에서 선택한 368행의 차량은 모두 당시 원본의 강남행 접근 최대 순번과 일치했다. 첫 13번 직접 도착 상태를 포착한 12회 중 1회는 당일 첫 응답이었다. 직전 당일 선택과 비교할 수 있는 11회 모두 동일 차량이 도착 상태로 관측됐고, 그 응답에서 뒤 접근 차량으로 전환했다. 이 지표에는 도착 상태를 포착하지 못한 운행과 여러 차량이 수집 사이에 도착했을 가능성이 반영되지 않는다.
- 12월 3일 08:34의 9번 교차로 통과 응답은 08:32의 같은 정차 지점과 동일한 38석이었다. 직전 값은 8번에서 확인한 43석이고 변화량은 −5석이다. 별도로 07:32의 7번 교차로 통과에서는 07:25에 유효했던 63석이 420.21초 지나 보류됐다.
- 12월 3일 07:58의 선두는 12번 36석이었다. 07:59에 같은 차량의 13번 도착 36석을 수신하자 8번의 다음 차량으로 전환했다. 8번 차량의 이전 좌석은 공란이었다. 별도로 07:16의 12번 교차로 통과 입력에서 실제 0석과 같은 운행의 11번 0석을 보존했다.
- 현재 좌석 근거 302개와 이전 좌석 근거 338개를 같은 차량의 수신 원본과 대조했다. 이전 순번은 기준 순번보다 앞섰고, 각 근거는 해당 회차 시작 이후이면서 판단 시각 이하였다. 6개의 재생 구간에서 뒤쪽 응답을 제거해도 앞선 출력이 같았다. 같은 날 한 차량이 여러 회차로 선택된 사례는 2대였고 날짜 변경에 따른 분리는 가상 회귀 테스트로도 확인했다.
- B의 STEP 4 CSV에서 A 3,954행, D 3,993행의 지원 건수를 재계산했다. pandas로 148개 입력을 표로 변환해 STEP 4 예제의 7개 열 이름·순서와 숫자 자료형을 대조했다.
- 12월 3~4일에는 ETA 원본이 없다. 별도 보관한 11월 22일 15:46 위치·도착정보에서 11번 차량 ID가 일치했고 ETA 213초를 연결했다. ETA가 선택 순서를 바꾸는 경우, 좌석이 비어 있는 선두 유지, 다른 방향 ETA·중복 응답·서버 역순 응답·목표 이후 차량 제외는 가상 입력으로 검증했다.
- 파일 구독을 시작할 때 저장본의 수신 시각으로 유효 시간을 판단하면 과거 행이 현재 입력으로 나갈 수 있었다. 시작 시 이력만 복원하고 최초 출력과 이후 갱신에서 현재 시각으로 만료를 재검사했다. 가상 회귀 테스트에서 오래된 저장본은 `stale_position`으로 보류되고, 이후 저장된 새 파일은 정상 입력으로 바뀌었다.
- STEP 5 가상 회귀 테스트 19개를 포함해 원격 `main`을 기준으로 만든 별도 브랜치에서 전체 46개가 통과했다. PR #16 최신 커밋에 STEP 5 코드·테스트만 얹은 사본에서는 58개, 기존 로컬 작업 폴더에서는 45개가 통과했다. 별도 브랜치에서 공개 ZIP을 풀어 재생한 A의 출력은 로컬 실측 재생과 바이트 단위로 같았다.

## 보류 조건 검토

각 갱신에 기록된 최우선 보류 사유 한 개를 집계했다.

| 사유 | 건수 | 전체 384건 중 | 보류 236건 중 |
| --- | ---: | ---: | ---: |
| 학습 범위 밖 | 110 | 28.65% | 46.61% |
| 이동 좌석을 정차 근거에 연결할 수 없음 | 66 | 17.19% | 27.97% |
| 좌석 만료 | 43 | 11.20% | 18.22% |
| 접근 차량 없음 | 8 | 2.08% | 3.39% |
| 선두 순서 미확인 | 7 | 1.82% | 2.97% |
| 조회 실패 | 1 | 0.26% | 0.42% |
| 운행 회차 불확실 | 1 | 0.26% | 0.42% |
| 현재 좌석 미관측 / 위치 만료 / 위치 충돌 | 0 | 0.00% | 0.00% |
| 합계 | 236 | 61.46% | 100.00% |

실측에서 선택된 차량의 좌석은 모두 API에 값이 있었다. 이동 좌석 66건은 원본 좌석값이 있으나 그 값과 연결할 같은 회차의 정차 관측 근거가 부족한 경우다. 지원 범위 밖 110건 중 106건은 09:00 이후였고, 4건은 유효 학습 입력이 없는 정류장 3번이었다. 07:00 이상 09:00 미만만 집계하면 240건 중 148건(61.67%)이 입력 가능하다.

| 검토한 조건 | 허용 기준 | 입력 가능 | 제공률 |
| --- | --- | ---: | ---: |
| 기존 | 정류장·30분 구간·요일의 정확한 조합에 학습 행이 있어야 함 | 148 / 384 | 38.54% |
| 완화 후보 1 | 해당 정류장·30분 구간에 학습 행이 있고 요일은 전체 학습 구간에 있어야 함 | 148 / 384 | 38.54% |
| 완화 후보 2 | 정류장·30분 구간·요일이 각각 전체 학습 구간에 있어야 함 | 148 / 384 | 38.54% |
| 신선도 민감도 비교 | 조합 기준을 유지하고 좌석에만 1초 여유를 둠 | 163 / 384 | 42.45% |

학습 CSV의 `split=train`에서 선택한 A·D 조건의 유효 현재 좌석 행으로 각 후보 집합을 만들었다. 세 지원 정책에서 기존 `outside_training_support`만 새 조건으로 다시 판단했으며 A·D 모두 결과가 같았다. 1초 여유는 기존 `stale_seats` 43건 중 같은 조합의 학습 행이 있고 좌석 나이가 121초 이하인 15건만 추가한 비교다. 이들의 좌석 나이는 120.014~120.202초였다. 위치·ETA 만료, 차량 선택, 좌석 미관측·정차 근거 부족 조건은 모두 유지했다.

공통 로지스틱 회귀는 관측된 시간과 위치를 입력 특징으로 공유하므로 세 축의 정확한 조합을 필수로 볼 수학적 이유는 없다. 다만 두 날짜에서 조합 기준을 풀어도 추가 제공이 없었고, 시간대나 위치 자체를 풀면 학습 근거 밖으로 나간다. 운영 기본값은 현재 기준을 유지한다. B와 함께 학습·검증 데이터에서 축별 지원을 점검하고 후보 1과 1초 여유를 검증한 뒤 바꿀지 결정한다. 위 비율은 입력 제공률이며 실제 만석 적중률은 산출하지 않았다.

## 평가 근거와 남은 작업

제안서 §4 다·§5 가/나에서 약속한 운행 연결, 당시 위치·좌석을 이용한 입력 생성, 불완전한 정보의 보류를 수집 원본과 연결했다. pandas 2.2.3의 `merge_asof`를 적용한 STEP 4 학습 특징과 동일한 열을 팀의 실시간 처리 규칙으로 생성하고, scikit-learn에 넘기는 변환 경계를 구현했다. 두 OSS는 BSD 3-Clause를 사용한다. 공식 안내 19쪽의 팀 고유 통합·검증, 24쪽의 평가 기준 예시, 27쪽의 원본 대비 변경·효과 설명과 교수님 메모 §§2~5의 구현·협업 근거에 재생 수치와 가상 회귀 테스트를 사용할 수 있다. [pandas 원본 재현·라이선스](https://github.com/leseok/26-2-oss-busproj/blob/d8a493cad7f1b97cc03dc915e88727d197d6f873/docs/pandas-reproduction.md) · [scikit-learn 1.9.1 공식 예제 Ubuntu 재현·라이선스](sklearn-reproduction.md)

학습 입력은 정류장 출발 시각까지의 카드 태그이고 실시간 입력은 API 수신 관측이다. 이동 중 물리 위치와 좌석의 원 측정 시각은 위치 응답만으로 알 수 없다. 1·3번은 카드 태그 유효 현재 좌석이 0행이며 4~9번은 전체 자료에서 관측 만석이 지점당 1~2행이다. `training_rows`는 최소한 자료가 있는지 확인하는 근거이며 표본 부족에 따른 성능은 B가 평가해야 한다. 두 날짜에는 모델 학습·선택·경보 기준을 맞추지 않았다.

남은 범위는 B의 실제 전처리·모델 연결과 C의 화면 연동, Ubuntu 재실행, 같은 운행에서 실제 만석 표본과 ETA 동시 수집을 포함한 사후 비교다.
