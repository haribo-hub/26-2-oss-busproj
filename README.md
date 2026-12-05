# 6002번 광역버스 만석 위험 안내

숭실대학교 2026-2 오픈소스기초설계 02분반 10팀 프로젝트다. 예솔초에서 기다리는 승객에게 다음으로 도착할 6002번 강남행 차량의 현재 정보와 도착 시 만석 위험을 안내한다. 차량 선택·갱신·전환, 예측 보류, 공통 인터페이스와 발표 범위는 [서비스 설계 기준서](docs/service-design.md)에서 관리한다.

## 현재 상태

2026-12-04 기준 원격 `main` `39e3282`에는 단건 API 조회, 12번 첫 출발 B1 평가기, 가상 웹 화면, 12월 3~4일 실측 자료, scikit-learn 공식 예제의 Ubuntu 재현 기록이 병합돼 있다. 위치 반복 수집은 [PR #8](https://github.com/leseok/26-2-oss-busproj/pull/8), 과거 STEP 4 가공기는 [PR #16](https://github.com/leseok/26-2-oss-busproj/pull/16)의 미병합 작업이다. 아래 명령은 해당 코드가 있는 작업 트리에서 실행한다.

12월 7일 발표 전 필수 구현은 다음 차량 선택·관측마다 갱신·차량 전환, 두 기준선과 공통 로지스틱 회귀, pandas 학습 데이터 통합, 관측만/추정 추가 학습 비교, 웹 연동, 실측 재생, Ubuntu 실행 검증이다. 실시간 API 연동이 불안정하면 동일한 예측·웹 경로에서 실제 수집 기록을 재생한다. STEP 4의 가공 완료와 서비스 연동·실측 성능 검증은 별도 상태로 관리한다. [발표 완료 기준](docs/service-design.md#담당과-12월-7일-발표-완료-기준)

## 시작하기

[API 조회 도구](src/probe_api.py)는 Python 3의 표준 라이브러리를 사용한다. 전체 오프라인 테스트는 아래 과거 가공 절에서 pandas를 설치한 가상환경에서 실행한다. API 키는 필요 없다.

~~~bash
python3 -m unittest discover -s tests -v
~~~

## A · STEP 5 실시간 예측 입력

다음 차량 선택과 STEP 4 호환 입력은 위치 JSON을 재생하거나 수집 폴더를 구독해 확인할 수 있다. Python 3.10 이상에서 `python3 -m src.live_bus_features --help`로 옵션을 확인한다. [공개 검증 ZIP 재생 절차와 B·C 입출력](docs/live-bus-features.md)

## B · 현재 좌석 기준선 평가

이 오프라인 평가기의 고정 비교 시점은 강남행 6002번의 **12번 베라체아파트 첫 출발 관측**이다. 이 시점에 13번 예솔초.호반2차.대원2차 도착 시 만석 여부를 예측한다. 순번 12 출발 시 잔여 좌석이 0석이면 만석, 양의 정수이면 비만석으로 예측한다. 잔여 좌석이 누락되거나 유효한 정수가 아니면 그 운행은 보류한다. 나중에 받은 좌석값으로 첫 예측을 바꾸지 않는다.

오프라인 평가기의 JSON 배열에는 **운행당 한 건**을 넣는다. `trip_id`는 운행일·방향·회차로 구분한 식별자이고, `vehicle_id`는 차량 식별자다. `before`에는 관측 객체 하나 또는 같은 운행·차량·노선·운행일의 도착 전 관측 목록을 넣는다. `observed_at`은 시간대를 포함한 **응답 수신 시각**이다. 평가기는 목록 순서와 관계없이 `station_sequence`가 정수 12이고 `stateCd`가 2(출발)인 관측 중 수신 시각이 가장 이른 것을 사용한다. 상태 코드는 정수 또는 문자열(`2` 또는 `"2"`)로 받을 수 있다.

아래 가상 운행에서는 08:00에 순번 12에서 2석으로 출발을 관측하고, 08:03에 목표 정류장에서 0석으로 도착을 확인했다.

~~~json
[
  {
    "before": {
      "trip_id": "demo-20261123-out-1", "vehicle_id": "demo-bus",
      "route_id": "233000136", "station_sequence": 12, "stateCd": 2,
      "observed_at": "2026-11-23T08:00:00+09:00", "remaining_seats": 2
    },
    "arrival": {
      "trip_id": "demo-20261123-out-1", "vehicle_id": "demo-bus",
      "route_id": "233000136", "station_id": "233002421", "station_sequence": 13, "stateCd": 1,
      "observed_at": "2026-11-23T08:03:00+09:00", "remaining_seats": 0
    },
    "arrival_verified": true
  }
]
~~~

예시를 `/tmp/seat-demo.json`에 저장하고 저장소 루트에서 실행한다.

~~~bash
python3 -m src.seat_baseline /tmp/seat-demo.json
~~~

이 예시의 예상 출력에서 `scored_runs`와 `full_misses`는 각각 1이다. 출발 때 2석이라 비만석을 예측했지만, 도착 때는 0석이었다. 두 API 좌석값을 대조한 `seat_matches`는 0, `seat_mismatches`는 1이다. `full_abstentions`와 `missing_departure_runs`는 모두 0이다.

**A와 도착을 검토하는 방법**

1. 성공한 API 응답의 운행일(한국 시각)·노선·방향·차량·정류장 순서로 같은 운행을 연결한다. 같은 차량이 다시 운행한 기록은 새 운행으로 분리한다.
2. 목표 정류장 ID `233002421`, 정수 순번 13, `stateCd` 1 또는 `"1"`(도착)을 확인한다. 순번 12 출발보다 나중에 같은 운행일·노선·운행·차량에서 수신한 관측이어야 한다. A·B가 이를 검토해 `arrival_verified`를 `true`로 표시하고 유효한 도착 좌석값이 있으면 평가용 정답으로 쓴다. 12번에서 14번으로 건너뛰거나 도착 목록에서 사라졌다면 `arrival`을 `null`로 둔다. `stateCd`가 빠진 과거 기록만으로는 출발이나 도착을 확인할 수 없다. 원시 자료는 팀이 승인한 경로에서 대조한다.

**평가 결과 읽기**

- `missing_departure_runs`는 강남행 운행을 식별했지만 순번 12 출발을 관측하지 못한 운행 수다. 도착 기록만 있으면 `before`를 `null`로 둔다. 안내율과 보류율의 분모인 `eligible_runs`에는 순번 12 출발을 관측한 고유 운행만 들어간다. 안내율은 `guided_runs / eligible_runs`, 보류율은 `abstained_runs / eligible_runs`다.
- `verified_labels`는 대상 출발을 관측한 운행 중 도착 정답을 확인한 건수다. 이 중 출발 좌석이 불명이라 예측을 보류했고 실제로는 만석이었던 건수는 `full_abstentions`에 집계한다.
- `scored_runs`는 출발 좌석과 도착 정답이 모두 있는 운행 수다. 이 운행들에서 만석 놓침(`full_misses`)과 오경보(`false_alarms`)를 세며, `accuracy`는 만석 여부를 맞힌 건수를 `scored_runs`로 나눈 값이다. `seat_matches`와 `seat_mismatches`는 같은 운행들에서 출발과 도착의 잔여 **좌석 수**가 각각 일치하거나 다른 건수다. 예를 들어 2석에서 1석이 되면 비만석 예측은 맞고 좌석 수는 다르다. 비율의 분모가 0이면 결과는 `null`이다.

11월 22일 표본에는 평가용 도착 정답이 0건이었다. 최신 검증 자료와 과거 카드 태그 학습·실측 평가의 범위는 [서비스 설계 기준서](docs/service-design.md#정답과-평가)를 참고한다. 자전거 대여 수요를 사용한 [scikit-learn 공식 예제의 Ubuntu 재현 기록](docs/sklearn-reproduction.md)은 별도로 확인할 수 있다.

## B · 만석 위험 모델 학습·검증

PR #16의 STEP 4 학습 자료로 세 방법을 학습·평가한다. 세 방법은 현재 좌석, 과거 시간대 만석률, 공통 로지스틱 회귀다. 회귀 모델은 관측만(A)·0석 추정 추가(D)·감소 추세 추정 추가(E)의 세 조건으로 비교한다. 같은 모델로 12월 3~4일 실측 기록을 재생해 C가 읽을 판정을 만든다. 추가 패키지는 `python -m pip install -r requirements-model.txt`로 설치한다.

~~~bash
python -m src.train_seat_model --features <prediction_features.csv> --events <arrival_events.csv> --output <모델.joblib>
python -m src.evaluate_seat_model --features <prediction_features.csv> --events <arrival_events.csv> --artifact <모델.joblib> --output <평가.json>
PYTHONPATH=<PR #20 src 사본> python -m src.replay_seat_model --artifact <모델.joblib> --condition a \
  --updates <판정.jsonl> --summary <대조.json> data/live_validation/2026-12-03.zip data/live_validation/2026-12-04.zip
~~~

입력을 꺼내는 명령, 실행 결과, 해석과 남은 문제는 [B2 학습·검증 기록](docs/b2-model-evaluation.md)에 있다. 최종 모델 파일(`models/b2/seat_model.joblib`)과 해시, 다시 학습하지 않고 쓰는 명령은 [모델 보관 기록](models/b2/README.md)에 있다. scikit-learn 원본 구조와 팀 구현의 구분은 [오픈소스 이해 보완](docs/b2-sklearn-oss.md)에 정리했다.

## 실제 API 조회

저장소 루트에 `.env`를 만들고 본인의 키를 입력한다. 환경변수 `GBIS_SERVICE_KEY`가 있으면 그 값을 먼저 사용한다. 키는 채팅이나 Git에 넣지 않는다. 아래 조회 명령은 저장소 루트에서 실행한다.

~~~dotenv
GBIS_SERVICE_KEY=
~~~

확인한 값은 노선 ID `233000136`, 목표 정류장 ID `233002421`, 목표 순번 `13`, 회차 순번 `39`다. 아래 명령으로 노선과 정류장을 다시 조회하고 차량 위치와 도착정보를 각각 저장할 수 있다.

~~~bash
mkdir -p data/raw
python3 -m src.probe_api routes 6002 --output data/raw/routes_6002.json
python3 -m src.probe_api stations 233000136 --output data/raw/stations_6002.json
python3 -m src.probe_api locations 233000136 --output data/raw/locations_6002.json
python3 -m src.probe_api arrivals 233002421 --output data/raw/arrivals_6002.json
~~~

저장된 payload의 결과코드와 실제 노선·기점·종점을 확인한다. 실제 routeId를 확인한 다음 stations 명령으로 정류장 순서와 방향을 확인하고, locations 명령으로 좌석·위치 응답을 확인한다. arrivals 명령에는 실제 stationId를 사용한다. 제안서 그림의 정류소 표시번호 55340을 stationId로 대입하지 않는다.

조회 종류는 `routes`, `stations`, `locations`, `arrivals` 중 하나이며, 그다음에 노선번호 또는 해당 API ID를 입력한다. 기존 파일은 덮어쓰지 않으므로 다시 조회할 때는 새 파일명을 사용한다. 다른 폴더에서는 `src/probe_api.py`의 절대 경로로 실행할 수 있다. 기본 `.env`는 항상 저장소 루트에서 읽으며, 상대 `--output` 경로는 명령을 실행한 폴더를 기준으로 해석한다.

~~~bash
python3 -m src.probe_api --help
~~~

JSON 저장 성공은 API 업무 결과의 성공이나 도착 정답 검증을 의미하지 않는다. 도구는 반복 수집, 운행 연결, 학습, 만석 판정을 하지 않는다. 수집 주기와 호출 한도는 서비스별 승인 내역을 확인한 뒤 정한다.

## A · 6002번 과거 카드 태그 가공

예솔초 도착 시각이 2026년 1~10월 월~금 07:00 이상 09:00 미만(KST)인 6002번 강남행을 가공한다. [경기도 원자료](https://www.data.go.kr/data/15178764/fileData.do)의 `노선별 자료_2026.zip`과 `운행기록표_2026.zip`을 같은 폴더에 둔다. 저장소 루트에서 가상환경과 정류장 자료를 준비한다.

~~~bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install pandas==2.2.3
mkdir -p data/2026-12-03/6002
unzip -j -n data/live_validation/2026-12-03.zip '2026-12-03/6002/stations_*.json' -d data/2026-12-03/6002
python -m src.prepare_bus_history --archives ~/Downloads
python -m unittest discover -s tests -v
~~~

최신 CSV는 기본으로 `data/processed/6002/step4_trends_2026_local/`에 저장된다. 다시 실행할 때는 `--output`으로 새 폴더를 지정한다. [최신 A·D·E 인계 명세](data/processed/6002/step4_trends_2026/README.md)에서 최신 사건 표, 18,326행의 공통 특징, 가림 검증과 조인 예제를 확인할 수 있다. [10·11·12번 기준 자료](data/processed/6002/step2_2026/README.md)는 이전 결과 대조용이다. [pandas 원본 예제 재현 기록](docs/pandas-reproduction.md)에는 기존 macOS 실행 결과가 있다.

### STEP 4 · 예솔초 전 전체 접근 구간

기존 특징 생성은 10·11·12번에서만 실행했다. 확장 가공기는 6002번 경유정류소 응답에서 예솔초(13번) 전 실제 정차 지점인 1번과 3~12번을 읽어, 1,666회에 대해 총 18,326개 후보 행을 만든다. 2번 기점진입전은 경유 지점이라 제외한다. 같은 사건의 모든 행은 같은 날짜 분할에 둔다. `arrival_events.csv`는 기존 1,670행과 바이트 단위로 같고, 공통 10·11·12번의 4,998행도 기존 열 값이 동일하다.

| 특징 | 출발 시점 기준 정의 |
| --- | --- |
| `current_seats`, `feature_observed_at` | 같은 정류장에서 출발 시각까지 확인한 마지막 유효 좌석과 그 태그 시각. 미관측은 빈칸 |
| `previous_seats`, `previous_station_seq`, `previous_observed_at` | 같은 회차의 더 앞선 실제 정차 지점에서 확인한 마지막 유효 좌석, 해당 순번과 시각 |
| `seat_delta` | 현재 좌석 − 이전 유효 좌석. 두 값 중 하나가 비면 빈칸 |
| `stops_left` | 현재 지점 다음부터 예솔초(포함)까지의 실제 정차 지점 수 |
| `prediction_time`, `time_bucket`, `weekday` | 기록표 출발 시각, 30분 KST 구간, KST 요일(월=0, 일=6) |
| `seat_observation_age_seconds` | 예측 시각 − 가장 최근 유효 좌석 관측 시각(초). 현재 좌석이 비면 이전 관측 시각을 사용하며, 현재 좌석 칸은 빈칸 유지 |

시각 열은 KST 오프셋이 있는 문자열, 좌석·순번·요일·정차 지점 수·경과 시간은 정수이며 확인하지 못한 값은 빈칸이다. `event_id`와 `split`으로 두 CSV를 연결하고, `train_a`~`train_d`를 선택한다. 검증·평가에는 `eval_observed`인 관측 라벨만 쓴다. 공통 모델의 입력 후보는 좌석과 변화량, 남은 실제 정차 지점 수, 시간대·요일, 관측 경과 시간이다. 순번·관측 시각은 위치 및 시간 확인에 쓰고, 원본 ID·분할·추정 근거와 목표 정류장의 사후 관측은 모델 입력에서 제외한다.

| 학습 조건 | 기존 운행 / 입력 행 | 전체 접근 운행 / 입력 행 |
| --- | ---: | ---: |
| A | 820 / 2,176 | 822 / 3,954 |
| B | 821 / 2,179 | 823 / 3,961 |
| C | 829 / 2,203 | 831 / 3,985 |
| D | 834 / 2,211 | 836 / 3,993 |

학습 표는 현재 좌석이 유효한 고유 운행과 입력 행을 각각 센 결과다. 10·11·12번에는 유효 좌석 입력이 없던 관측 라벨 운행 두 건이 앞 정류장에서 추가됐다. D의 학습용 추정 운행은 14회다. macOS에서 같은 분할 유지, 관측 시각이 예측 시각 이하인지, 이전 값과 현재 결측의 분리, 테스트 39개 통과를 확인했다. 전체 후보 행은 학습 10,923행, 검증 3,740행, 평가 3,663행이다. 유효 좌석이 있는 행은 각각 4,663행, 1,610행, 1,424행이다.

현재 규칙에서 동탄2차고지는 출발 시각을 확보하지 못했고, 호수자이·아이원은 출발 시각이나 예측 시점의 회차 연결 근거가 부족해 유효 입력이 없다. 4~9번도 유효 좌석과 관측 만석 사례가 적다. 해당 구간과 주말의 성능은 확인하지 않았다.

서비스에서는 예솔초에 다음 도착할 차량을 선정한 뒤 API 갱신마다 동일한 특징 구조로 판단할 계획이다. 과거 학습 표의 특징은 기록표상 출발 시점의 카드 태그이며, 이동 중·교차로 통과 시점은 실시간 API 재생으로 검증해야 한다. 실시간에서는 수신 시각, 운행 정합성, 이미 지난 실제 정차 지점을 확인해 같은 단위로 특징을 만든다. API 정류장 순번을 그대로 남은 정류장 수로 해석하기 전에 이동·출발·도착 상태와 함께 대조한다. 현재 좌석이 비면 이전값과 경과 시간을 보존하고 보류한다. [경기버스정보 위치 API 매뉴얼](https://www.gbis.go.kr/gbis2014/publicService.action?cmd=mBusLocation)

과목 안내 19·24·27쪽에 대응하는 개선 근거는 정류장 하드코딩을 노선 데이터로 바꾼 구현, 기존 결과 보존, 입력 지원 범위 확대의 수치와 검증 기록이다. 모델 학습과 실시간 적용 결과는 별도 평가한다.

### STEP 4 추가 · 동일 회차의 좌석 감소 추세

E는 기존 D의 마지막 관측 0석에 최근 좌석 감소와 남은 정류장별 예상 소진을 종합한 학습 후보를 더한다. 마지막 좌석 수의 고정 상한은 없다. 07:00~09:00 기본 범위에서 10회를 추가했고 학습 유효 운행은 D 836회에서 E 841회로 늘었다. 9~10월 가림 시험에서 선택된 한 건은 비만석이었다. E는 동일한 관측 평가셋으로 A·D와 비교할 학습 실험이다.

새 사건 CSV는 기존 A~D의 모든 열과 값을 보존하고 E 관련 사후 정보만 추가했다. 공통 특징 CSV는 기존 18,326행과 바이트 단위로 일치했다. macOS에서 저장소 테스트 46개가 통과했다. [미관측 추적, 가림 검증, B 인계](data/processed/6002/step4_trends_2026/README.md)

## 팀 역할과 협업

역할 가안과 완료 조건은 [서비스 설계 기준서](docs/service-design.md#담당과-12월-7일-발표-완료-기준), 기존 입력에서 웹 결과까지의 연결은 [A·B·C 연동 인계](docs/integration-handoff.md)를 참고한다. 팀 미팅에서 담당과 공통 계약을 확인하고, 브랜치·리뷰·병합에는 [AGENTS.md](AGENTS.md)를 따른다.

## 자료 공유 범위

강의자료, 제출 제안서, 내부 개발 착수안은 팀이 승인한 공유 경로에서 확인한다.

.env, 원본 강의자료·제안서, data/raw/는 기본 Git 제외 대상이다. .gitignore는 이미 추적 중인 파일을 제거하지 않는다. 공개 허락이 필요한 강의자료와 API 데이터의 이용 조건은 각각 확인한다. API 데이터의 공개 가능성을 강의자료의 공개 허락으로 해석하지 않는다.

개발 기능은 수집·운행 연결·도착 정답·기준선·간단한 모델·최소 안내·비교 실험에 집중한다. Apache, MariaDB, Docker, 클라우드 배포, 여러 노선과 복잡한 프론트엔드는 이번 필수 범위에서 제외한다.
