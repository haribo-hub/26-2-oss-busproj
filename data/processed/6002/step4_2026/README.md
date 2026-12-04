# 6002번 전체 접근 구간 · B 학습 데이터 인계

A·D·E 학습은 [최신 추세 보정 사건 CSV와 인계](../step4_trends_2026/README.md)를 사용한다. 이 폴더의 18,326행 특징 CSV는 해당 사건 표와 연결한다.

최신 학습 입력은 이 폴더의 [prediction_features.csv](prediction_features.csv) **18,326행**이다. 기존 [arrival_events.csv](../step2_2026/arrival_events.csv) **1,670행**과 연결한다. STEP 4에서 원본으로 다시 만든 사건 CSV는 기존 파일과 바이트 단위로 같아 같은 파일을 사용한다. 10·11·12번 기준 입력 4,998행은 [이전 실험 비교용](../step2_2026/prediction_features.csv)으로 보관한다.

| 사용할 파일 | 크기(바이트) | SHA-256 |
| --- | ---: | --- |
| `step4_2026/prediction_features.csv` | 2,800,660 | `f505a83a4f7e22d1cf2eb2e20ee173042e0e016931af67bfd2a6b04588ef5608` |
| `step2_2026/arrival_events.csv` | 774,594 | `e5e662162c177cba3755b77e8f5cb6e61bb6655ba6b9714098cd04b4929121da` |

과거 자료는 경기도가 2026년에 공공누리 제1유형으로 개방한 「좌석형 시내버스의 정류소별 운행 시간 및 잔여 좌석 이력」을 추출·결합한 가공물이다. 정차 지점 구분에는 경기도 「버스노선 조회」 경유정류소 순서를 사용했다. 최신 특징 CSV에는 차량번호·차량 ID·API 키를 포함하지 않는다. [경기도 원자료](https://www.data.go.kr/data/15178764/fileData.do) · [공공누리 제1유형](https://www.kogl.or.kr/info/licenseType1.do) · [경기도 버스노선 조회](https://www.data.go.kr/data/15080662/openapi.do)

## 공통 모델의 입력

| 모델 입력 후보 | 의미 |
| --- | --- |
| `current_seats`, `previous_seats`, `seat_delta` | 출발 시각까지 현재 지점의 마지막 유효 태그, 같은 회차 앞 정차 지점의 마지막 유효 태그, 현재 − 이전 좌석 |
| `stops_left` | 현재 지점 다음부터 예솔초를 포함해 남은 실제 정차 지점 수 |
| `time_bucket`, `weekday` | 예측 시각의 30분 KST 구간, KST 요일(월 0, 일 6) |
| `seat_observation_age_seconds` | 예측 시각과 최신 유효 좌석 관측 시각의 차이(초). 현재 좌석이 비면 이전 관측 시각으로 계산 |

새 열은 `previous_station_seq`, `weekday`, `seat_observation_age_seconds` 세 개다. 이전 관측 순번은 검증용이고, 기존 `previous_observed_at`과 함께 확인한다. 현재 좌석을 관측하지 못하면 `current_seats`와 `seat_delta`는 빈칸이다. 식별자, 분할, 출처 및 보류 플래그, 목표 도착 정보와 추정 근거는 입력 특징에서 제외한다. 기존 사건 열과 추가하지 않은 특징 열의 자료형은 [기준 명세](../step2_2026/README.md)에 있다.

## 학습·검증·평가 선택

1. `event_id`와 `split`으로 두 CSV를 연결한다. 같은 운행의 여러 시점은 같은 날짜 분할에 둔다.
2. 학습은 `train_a`~`train_d` 중 한 조건을 선택하고, 유효한 현재 좌석이 있는 행으로 시작한다. 관측 라벨을 우선하고 선택된 추정 행에서만 `inferred_full`을 사용한다.
3. 7~8월 검증과 9~10월 평가는 각 분할의 `eval_observed`와 `tag_full_label`을 사용한다. 현재 좌석이 없는 행은 보류 분모에 포함한다. 과거 만석률은 순서가 앞선 학습 날짜의 고유 관측 운행으로 만들고 검증·평가 통계는 학습 구간에서 고정한다.

저장소 루트에서 실행할 pandas 예제다. `condition`만 바꾸면 A~D의 입력과 라벨을 만들 수 있다.

~~~python
from pathlib import Path

import pandas as pd

base = Path("data/processed/6002")
events = pd.read_csv(base / "step2_2026/arrival_events.csv", dtype={"event_id": "string"})
features = pd.read_csv(base / "step4_2026/prediction_features.csv", dtype={"event_id": "string"})
condition = "d"
flag = f"train_{condition}"
joined = features.merge(
    events[["event_id", "split", flag, "tag_full_label", "inferred_full"]],
    on=["event_id", "split"], validate="many_to_one",
)
selected = joined.loc[joined[flag] & joined["current_seats"].notna()].copy()
selected["time_bucket_minutes"] = pd.to_timedelta(selected["time_bucket"] + ":00").dt.total_seconds() / 60
X = selected[[
    "current_seats", "previous_seats", "seat_delta", "stops_left",
    "time_bucket_minutes", "weekday", "seat_observation_age_seconds",
]]
y = selected["tag_full_label"].fillna(selected["inferred_full"]).astype("int64")
print(len(X), selected["event_id"].nunique(), y.value_counts().sort_index().to_dict())
~~~

D 예제에서 확인한 결과는 `3993 836 {0: 3893, 1: 100}`이다. 한 운행에서 여러 지점의 입력을 만들므로 입력 행과 고유 운행을 함께 센다.

## 정류장별 가용성

각 지점의 후보는 1,666행이다. 실제 만석은 유효 좌석 입력이 있는 행에 연결된 예솔초 0석 태그를 센 수다.

| 순번·정류장 | 현재 좌석 유효 | 실제 만석 |
| --- | ---: | ---: |
| 1 동탄2차고지 | 0 (0.0%) | 0 |
| 3 호수자이.아이원 | 0 (0.0%) | 0 |
| 4 금호어울림.계룡리슈빌 | 144 (8.6%) | 2 |
| 5 아이파크.센트럴시티 | 284 (17.0%) | 1 |
| 6 자연앤자이.센트리체 | 587 (35.2%) | 1 |
| 7 호수공원행복주택.레이크시티 | 786 (47.2%) | 2 |
| 8 레이크파크뷰 | 801 (48.1%) | 2 |
| 9 서희스타힐스.단독주택 | 935 (56.1%) | 2 |
| 10 창의고 | 1,301 (78.1%) | 24 |
| 11 한신더휴 | 1,430 (85.8%) | 27 |
| 12 베라체아파트 | 1,429 (85.8%) | 28 |

학습 자료는 정차 지점의 기록표상 출발 시각에 맞춘 과거 카드 태그다. 서비스에서는 다음 도착 차량을 선택해 이동 중을 포함해 API가 갱신될 때 같은 구조로 판단할 계획이다. 1·3번에는 유효 좌석 입력이 없고 4~9번의 실제 만석 사례는 적다. 이동 중의 특징 생성, 실제 API 도착 성능과 Ubuntu 실행은 추가 검증 범위다.

## 재생성

저장소 루트에서 [가상환경·정류장 자료 준비](../../../../README.md#a--6002번-과거-카드-태그-가공)를 따른 뒤 원본 ZIP 두 개로 실행한다.

~~~bash
python -m src.prepare_bus_history --archives ~/Downloads
python -m unittest discover -s tests -v
~~~

기본 결과는 Git에서 제외하는 `data/processed/6002/step4_2026_local/`에 생성된다. 기존 결과가 있으면 `--output`에 새 디렉터리를 지정한다. Git에는 출처를 표시한 확정 특징 CSV를 게시한다.
