# 6002번 광역버스 만석 위험 안내

숭실대학교 2026-2 오픈소스기초설계 02분반 10팀 프로젝트다. 목표는 한 방향·한 목표 정류장의 도착 시 API 잔여 좌석이 0석일 위험을 안내하는 것이다. 개인의 실제 탑승 성공을 예측하지 않는다.

## 현재 상태

2026-11-22 재조회에서 버스노선·버스위치정보·버스도착정보 API가 모두 정상 응답했다. 6002번 동탄2차고지 → 신분당선강남역(중) 방면의 목표 정류장은 예솔초.호반2차.대원2차다. 도착정보와 위치정보에서 접근 차량 두 대를 연결했고, 그중 한 대가 11번에서 12번 정류장으로 진행하는 것을 확인했다. 이번 표본에서 목표 도착 순간의 좌석은 관측되지 않아 평가용 정답은 0건이다.

## 시작하기

[API 조회 도구](src/probe_api.py)는 Python 3의 표준 라이브러리를 사용한다. 전체 오프라인 테스트는 아래 과거 가공 절에서 pandas를 설치한 가상환경에서 실행한다. API 키는 필요 없다.

~~~bash
python3 -m unittest discover -s tests -v
~~~

## B · 현재 좌석 기준선 평가

강남행 6002번의 **12번 베라체아파트 출발을 처음 관측한 시점**에 13번 예솔초.호반2차.대원2차 도착 시 만석 여부를 예측한다. 순번 12 출발 시 잔여 좌석이 0석이면 만석, 양의 정수이면 비만석으로 예측한다. 잔여 좌석이 누락되거나 유효한 정수가 아니면 그 운행은 보류한다. 나중에 받은 좌석값으로 첫 예측을 바꾸지 않는다.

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

11월 22일 팀 기록에는 평가용 도착 정답이 0건이다. 실제 비교는 만석·비만석이 여러 날짜에 걸쳐 관측된 뒤 진행한다. 학습은 과거 날짜, 평가는 이후 날짜로 나누고 한 운행은 한쪽에만 둔다. 현재 좌석 기준선과 모델에는 같은 평가 운행과 예측 시점을 적용한다. 자전거 대여 수요를 사용한 [scikit-learn 공식 예제의 Ubuntu 재현 기록](docs/sklearn-reproduction.md)은 별도로 확인할 수 있다.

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

재생성한 CSV는 기본으로 `data/processed/6002/step2_2026_local/`에 저장된다. 같은 명령을 다시 실행할 때는 `--output`으로 새 폴더를 지정한다. [공개 CSV와 B 인계 명세](data/processed/6002/step2_2026/README.md)에는 각 열과 A~D 선택 방법, 예제 코드가 있다. [pandas 원본 재현과 검증 기록](docs/pandas-reproduction.md)에는 macOS에서 실행한 결과가 있다.

## 팀 역할과 협업

아래는 역할 분담 가안이다. 팀 미팅에서 담당자를 정하고, 작업 범위와 완료 조건을 GitHub 이슈에 기록한다.

| 역할 | 첫 작업 |
| --- | --- |
| A · 수집 | 같은 차량의 도착 전 관측과 목표 정류장 도착 시 좌석을 수집한다. |
| B · 검증·예측 | A와 도착 기록을 검증하고 현재 좌석 기준선과 비교 평가를 준비한다. |
| C · 웹·통합 | 가상 데이터로 HTML·CSS 반응형 웹 화면을 만들고, 현재 좌석·확인 시각·예측 보류 사유를 표시한다. |

작업 브랜치, 리뷰 및 병합 절차는 [AGENTS.md](AGENTS.md)를 따른다.

## 자료 공유 범위

강의자료, 제출 제안서, 내부 개발 착수안은 팀이 승인한 공유 경로에서 확인한다.

.env, 원본 강의자료·제안서, data/raw/는 기본 Git 제외 대상이다. .gitignore는 이미 추적 중인 파일을 제거하지 않는다. 공개 허락이 필요한 강의자료와 API 데이터의 이용 조건은 각각 확인한다. API 데이터의 공개 가능성을 강의자료의 공개 허락으로 해석하지 않는다.

개발 기능은 수집·운행 연결·도착 정답·기준선·간단한 모델·최소 안내·비교 실험에 집중한다. Apache, MariaDB, Docker, 클라우드 배포, 여러 노선과 복잡한 프론트엔드는 이번 필수 범위에서 제외한다.
