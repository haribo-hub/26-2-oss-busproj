# 6002번 과거 태그 데이터 · B 인계

최신 학습 특징은 [STEP 4 전체 접근 구간 CSV](../step4_2026/README.md)의 18,326행을 사용한다. 이 폴더의 사건 CSV는 최신 특징과 연결하며, 기존 4,998행의 특징 CSV는 비교용이다.

2026년 1~10월 월~금, 예솔초 도착 07:00 이상 09:00 미만(KST)의 6002번 강남행 자료다. [arrival_events.csv](arrival_events.csv)는 기본 운행 1,666회와 도착 시각이 없는 보조 연결 4회다. [prediction_features.csv](prediction_features.csv)는 기본 운행마다 창의고(10)·한신더휴(11)·베라체아파트(12) 시점의 입력 한 행씩, 총 4,998행이다.

## 출처와 공유 조건

경기도가 2026년 공공누리 제1유형으로 개방한 「좌석형 시내버스의 정류소별 운행 시간 및 잔여 좌석 이력」에서 6002번 자료를 추출·연결했다. 경기도 「버스노선 조회」의 경유정류소 순서도 사용했다. CSV는 팀이 추가한 추정·파생 열을 포함한다. 차량번호, 차량 ID, API 키, 이름, 원본 API 응답은 포함하지 않는다. 회차 ID는 원자료 파일명과 열 번호로 만들었다. 이 CSV를 재배포할 때는 출처와 가공 사실을 함께 표시한다. [과거 원자료](https://www.data.go.kr/data/15178764/fileData.do) · [공공누리 제1유형](https://www.kogl.or.kr/info/licenseType1.do) · [경기도 버스노선 조회](https://www.data.go.kr/data/15080662/openapi.do)

| 파일 | 크기(바이트) | SHA-256 |
| --- | ---: | --- |
| `arrival_events.csv` | 774,594 | `e5e662162c177cba3755b77e8f5cb6e61bb6655ba6b9714098cd04b4929121da` |
| `prediction_features.csv` | 847,678 | `757f958688efff23d08bd3a17da2f11c8c6fb1f9b4b80460abc12b2841b459a7` |

## 사건 CSV

CSV 빈칸은 미관측·해당 없음으로 읽는다. 정수 열에서 빈칸을 보존하려면 pandas의 `Int64`를 사용한다. 날짜는 YYYY-MM-DD이며 시각에는 KST 오프셋 `+09:00`이 있다.

| 열 | 자료형 | 의미 |
| --- | --- | --- |
| `event_id`, `trip_id` | 문자열 | 운행당 고유 ID. 현재 파일에서 두 값이 같으며 조인에는 `event_id` 사용 |
| `service_date`, `split` | 날짜, 문자열 | 운행일. `train` 1~6월, `validation` 7~8월, `test` 9~10월 |
| `route_id`, `direction`, `target_station_id`, `target_station_seq` | 문자열 3개, 정수 | 노선·방향·목표 ID와 순번 |
| `core_arrival_window` | 불리언 | 목표 도착 시각을 확인한 기본 범위 운행 |
| `target_arrival_at`, `target_departure_at`, `target_window_start_at`, `target_window_end_at` | 시각 또는 빈칸 | 기록표의 목표 도착·출발과 연결 구간의 양끝 |
| `target_dwell_seconds` | 정수 또는 빈칸 | 확인된 목표 정차 시간(초) |
| `label_source` | 문자열 | `observed_tag`, `inferred`, `unknown` |
| `target_tag_at`, `tag_match_method` | 시각 또는 빈칸, 문자열 또는 빈칸 | 첫 유효 태그 시각과 구간 연결 `exact_window` 또는 보조 연결 `bounded_window` |
| `tag_seats`, `tag_full_label`, `inferred_full` | 정수 또는 빈칸 | 태그 좌석, 관측 라벨(0·1), 만석 추정 라벨(1 또는 빈칸) |
| `candidate_b`, `candidate_c`, `candidate_d` | 불리언 | 전 기간의 조건별 추정 후보. B는 직전과 이후 모두 0석, C는 직전 0석, D는 예솔초 전 마지막 유효 좌석 0석 |
| `train_a`, `train_b`, `train_c`, `train_d`, `eval_observed` | 불리언 | 학습 조건별 사용 가능 운행 및 검증·평가용 관측 운행 |
| `last_zero_station_seq`, `last_zero_tag_at`, `last_zero_stops_before`, `last_zero_distance_band`, `last_zero_elapsed_seconds` | 순번·거리·초는 정수, 시각, 구간명은 문자열. 빈칸 허용 | 마지막 0석 태그의 위치·시각과 목표까지 거리 구간·경과 초 |
| `consecutive_zero_tag_count`, `consecutive_zero_stop_count`, `intermediate_stop_count`, `intermediate_observed_stop_count` | 정수 | 연속 0석 태그 수·고유 정류장 수, 마지막 0석 이후 목표 전 정류장 수·그중 관측 정류장 수 |
| `intermediate_observed_station_seqs` | 문자열 또는 빈칸 | 위 중간 관측 정류장 순번들을 `\|`로 연결 |
| `last_pre_target_station_seq`, `last_pre_target_tag_at`, `last_pre_target_seats` | 정수, 시각, 정수. 빈칸 허용 | 목표 전 최신 유효 태그의 위치·시각·좌석 |
| `zero_to_positive_before_target`, `reversal_zero_at`, `reversal_zero_station_seq`, `reversal_positive_at`, `reversal_positive_station_seq`, `reversal_positive_seats` | 불리언, 시각·정수·시각·정수·정수. 근거값은 빈칸 허용 | 목표 전 0석 뒤 양수가 발견됐는지와 첫 반례의 근거 |
| `same_trip_stop_14_tag_at`, `same_trip_stop_14_seats` | 시각과 정수. 빈칸 허용 | 같은 회차의 신안2차 태그 시각과 잔여 좌석 |
| `missing_reason`, `raw_ref` | 문자열. 사유는 빈칸 허용 | 목표 태그 미연결의 원인과 원자료 ZIP 내 파일·열 참조 |

## 특징 CSV

| 열 | 자료형 | 의미 |
| --- | --- | --- |
| `event_id`, `split` | 문자열 | 사건 조인 키, 동일 운행의 날짜 분할 |
| `prediction_station_seq`, `stops_left` | 정수 | 입력 정류장 순번, 예솔초까지 남은 실제 정차 지점 수 |
| `prediction_time`, `feature_observed_at`, `previous_observed_at` | 시각 또는 빈칸 | 기록표 출발 시각, 현재 태그와 이전 유효 태그 시각 |
| `snapshot_kind`, `input_missing_reason` | 문자열. 사유는 빈칸 허용 | 출발 시각까지 마지막 태그를 사용한 입력 방식과 보류 사유 |
| `current_seats`, `previous_seats`, `seat_delta` | 정수 또는 빈칸 | 현재 좌석, 앞 정류장의 최신 유효 좌석, 현재−이전 좌석 |
| `time_bucket` | HH:MM 문자열 또는 빈칸 | 출발 시각의 30분 단위 KST 구간 |

## 학습용 X와 y 만들기

A는 관측 태그만, B/C/D는 A에 각 후보의 만석 추정 라벨을 추가한다. `candidate_*`는 전 기간의 집계용이다. 학습할 때는 `train_*`와 유효한 현재 좌석을 선택한다. 조건 간 비교에서는 같은 날짜·시점·특징과 같은 평가 대상을 유지한다.

~~~python
from pathlib import Path

import pandas as pd

folder = Path("data/processed/6002/step2_2026")
events = pd.read_csv(folder / "arrival_events.csv", dtype={"event_id": "string"})
features = pd.read_csv(folder / "prediction_features.csv", dtype={"event_id": "string"})
joined = features.merge(
    events[["event_id", "split", "train_d", "tag_full_label", "inferred_full"]],
    on=["event_id", "split"], validate="many_to_one",
)
selected = joined.loc[joined["train_d"] & joined["current_seats"].notna()].copy()
selected["time_bucket_minutes"] = pd.to_timedelta(selected["time_bucket"] + ":00").dt.total_seconds() / 60
X = selected[["current_seats", "seat_delta", "stops_left", "time_bucket_minutes"]]
y = selected["tag_full_label"].fillna(selected["inferred_full"]).astype("int64")
print(len(X), selected["event_id"].nunique(), y.value_counts().sort_index().to_dict())
~~~

예제 실행 결과는 `2211 834 {0: 2120, 1: 91}`이다. 아래는 각 조건에서 현재 좌석이 있는 학습 입력이다. 입력 행 수에는 한 운행의 여러 예측 지점이 포함된다.

| 학습 조건 | 고유 운행 | 입력 행 | 추가 추정 운행 |
| --- | ---: | ---: | ---: |
| A | 820 | 2,176 | 0 |
| B | 821 | 2,179 | 1 |
| C | 829 | 2,203 | 9 |
| D | 834 | 2,211 | 14 |

B의 scikit-learn `Pipeline`에는 위에서 선택한 특징만 넘긴다. 회차·원본 파일 식별자, `split`, 출처·보류·포함 플래그, 목표 좌석·시각·정차 시간, 신안2차와 추정의 사후 근거는 조인·검증에 사용한다. `seat_delta`에 결측이 있는 경우의 대체나 보류 정책은 학습에서 결정한다.

- 검증과 최종 평가는 각각 `validation`과 `test`에서 `eval_observed`인 행의 `tag_full_label`로 채점한다. 현재 좌석이 빈 행은 보류 분모에 둔다. 같은 운행의 세 예측 시점은 함께 분할한다.
- 과거 만석률은 관측 태그만 사용한다. 학습 행에서는 예측 전에 확인된 더 앞선 날짜의 다른 운행만 집계한다. 검증·평가는 학습 통계를 고정해서 사용한다. 같은 운행의 입력 행을 만석률의 분모에 여러 번 세지 않는다.
- 과거 카드 태그는 예솔초 정차 중 기록이다. 기존 B1은 12번 첫 API 출발 수신과 13번 API 도착 확인을 사용한다. 실제 API 도착 성능은 별도 실시간 검증 자료로 평가한다. 추정 라벨이 현재 좌석의 0석 정보에 의존하므로, 추정 라벨 채점은 피하고 관측만 쓴 A와 같은 평가 행에서 비교한다.

[저장소 루트의 재생성 명령](../../../../README.md#a--6002번-과거-카드-태그-가공)과 [pandas 재현·검증 기록](../../../../docs/pandas-reproduction.md)을 참고한다.
