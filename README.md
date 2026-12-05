# 6002번 광역버스 만석 위험 안내

숭실대학교 2026-2 오픈소스기초설계 02분반 10팀 프로젝트다. 예솔초에서 기다리는 승객에게 다음으로 도착할 6002번 강남행 차량의 현재 정보와 도착 시 만석 위험을 안내한다. 차량 선택·갱신·전환, 예측 보류, 공통 인터페이스와 발표 범위는 [서비스 설계 기준서](docs/service-design.md)에서 관리한다.

## 현재 상태

2026-12-05 기준 원격 `main` `1de2028`에는 단건 API 조회, B1 평가기, 12월 3~4일 실측 자료, scikit-learn 공식 예제의 Ubuntu 재현 기록, B2 모델과 실측 재생 웹 화면이 병합돼 있다. 위치 반복 수집은 [PR #8](https://github.com/leseok/26-2-oss-busproj/pull/8)과 아래 실행 절을 참고한다. 과거 STEP 4 가공기와 실시간 특징 코드는 각각 [PR #16](https://github.com/leseok/26-2-oss-busproj/pull/16), [PR #20](https://github.com/leseok/26-2-oss-busproj/pull/20)에 있다. 해당 코드가 있는 작업 트리에서 각 명령을 실행한다.

12월 7일 발표 전 필수 구현은 다음 차량 선택·관측마다 갱신·차량 전환, 두 기준선과 공통 로지스틱 회귀, pandas 학습 데이터 통합, 관측만/추정 추가 학습 비교, 웹 연동, 실측 재생, Ubuntu 실행 검증이다. 실시간 API 연동이 불안정하면 동일한 예측·웹 경로에서 실제 수집 기록을 재생한다. STEP 4의 가공 완료와 서비스 연동·실측 성능 검증은 별도 상태로 관리한다. [발표 완료 기준](docs/service-design.md#담당과-12월-7일-발표-완료-기준)

## 시작하기

[API 조회 도구](src/probe_api.py)는 Python 3의 표준 라이브러리를 사용한다. 저장소 루트에서 아래 명령으로 API 키 없이 오프라인 테스트를 실행할 수 있다.

~~~bash
python3 -m unittest discover -s tests -v
~~~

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

입력을 꺼내는 명령, 실행 결과, 해석과 남은 문제는 [B2 학습·검증 기록](docs/b2-model-evaluation.md)에 있다.

저장소 루트에서 `python3 -m http.server --bind 127.0.0.1`을 실행하고 브라우저에서 `http://localhost:8000/index.html`을 연다. 웹 화면이 `docs/b2-results/replay_a.jsonl`을 자동으로 읽는다. 필요하면 화면의 파일 열기 버튼에서 같은 파일을 선택한다. [웹 실행·실측 재생 검증](https://github.com/leseok/26-2-oss-busproj/pull/25)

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

단건 조회에서 JSON을 저장한 뒤에는 `payload`의 API 결과코드를 확인한다. 도착 정답은 같은 운행의 유효한 도착 관측을 대조해 확인한다.

## 6002번 위치 반복 수집

Ubuntu에서 저장소 루트의 `.env`에 위치 API 사용이 승인된 `GBIS_SERVICE_KEY`를 설정한다. 반복 수집은 이 파일에서 키를 읽으며 Python 3 표준 라이브러리로 실행된다. 위치 API 호출 한도가 허용할 때 아래 명령은 6002번 노선(`233000136`)을 10초 간격으로 총 3번 조회한다.

~~~bash
python3 -m src.collect --interval 10 --count 3
~~~

`--interval`은 조회 시작 사이의 목표 간격(초)이다. 조회와 저장이 간격보다 오래 걸리면 끝난 뒤 다음 요청을 시작한다. `--count`에는 실패도 포함하며, 마지막 저장을 마치면 종료한다. 정상 조회만 기록하면 종료 코드는 `0`, 조회 실패가 한 건이라도 있거나 설정·저장에 실패하면 `1`이다. 저장 자체에 실패하면 그 자리에서 중단한다. Python의 기본 CA로 HTTPS 검증이 안 되는 환경에서는 `--ca-file`에 신뢰 인증서 PEM 경로를 지정할 수 있다.

- 정상 조회는 `data/raw/locations_233000136_<UTC 요청시각>.json`에 저장한다. `requested_at`과 `received_at`은 UTC 기준 요청 시각과 응답 수신 시각이다. API 원본 필드와 서버 시각(`queryTime`)은 `payload`에서 확인한다.
- 실패 기록은 `data/raw/locations_error_233000136_<UTC 요청시각>.json`에 저장한다. `error`에 실패 시각과 이유를 남기며, 응답이 없으면 `received_at`은 `null`이다. 오류 응답도 받은 본문을 보관한다. JSON으로 읽을 수 없는 본문은 인증키를 가린 `response_text`에 남긴다. GBIS 결과 없음(`resultCode=4`)도 실패 파일에 기록한다. [경기버스정보 위치 API 매뉴얼](https://www.gbis.go.kr/gbis2014/publicService.action?cmd=mBusLocation)

위 시험 명령의 정상 결과는 종료 코드 `0`, 콘솔의 `정상 3건, 실패 0건`, 이번 실행에서 생성된 정상 JSON 3개다. 각 JSON에서 `query.routeId`가 `233000136`, `payload.response.msgHeader.resultCode`가 `0` 또는 `"0"`이며 요청·수신 UTC 시각이 기록됐는지 확인한다. 실패 시 파일의 `error.reason`을 확인하고 키와 원본 응답은 로컬에 둔다.

같은 차량의 12번 출발과 예솔초.호반2차.대원2차(`stationId=233002421`, 순번 `13`) 도착을 비교할 수 있도록 노선 전체의 차량 응답을 저장한다. 도착 정답 생성은 A와 B가 실측 원본으로 운행과 도착을 검증한 뒤 진행한다.

2026-12-02 macOS 시험 조회 3회는 모두 저장됐다. 12:37 KST 예솔초 도착 상태에서 36석을 관측했다. 같은 운행의 12번 출발 관측이 없어 출발·도착 평가 쌍은 0건이었다. Ubuntu 실측 결과는 이 시험과 별도로 기록한다.

## 6002번 과거 카드 태그 가공

예솔초 도착 시각이 2026년 1~10월 월~금 07:00 이상 09:00 미만(KST)인 6002번 강남행을 가공한다. [경기도 원자료](https://www.data.go.kr/data/15178764/fileData.do)의 `노선별 자료_2026.zip`, `운행기록표_2026.zip`을 같은 폴더에 두고, 보관한 6002번 경유 정류장 응답을 `data/2026-12-03/6002/`에 둔다. 공개 ZIP이 있는 작업 트리에서는 아래처럼 경유 정류장 자료를 준비할 수 있다. Ubuntu에서 아래 절차로 STEP 4 가공을 재현할 때는 PR #16의 `d8a493c` 또는 그 변경이 포함된 코드를 사용한다.

~~~bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install pandas==2.2.3
mkdir -p data/2026-12-03/6002
unzip -j -n data/live_validation/2026-12-03.zip '2026-12-03/6002/stations_*.json' -d data/2026-12-03/6002
python -m src.prepare_bus_history --archives ~/Downloads --output data/processed/6002/step4_2026_local
~~~

다시 가공할 때는 `--output`에 새 디렉터리를 지정한다. 학습에는 PR #16에 게시된 `step4_2026/prediction_features.csv`와 `step2_2026/arrival_events.csv`를 사용한다. STEP 4는 예솔초 전 실제 정차 지점 11곳의 18,326개 후보 행이며 사건 CSV는 1,670행이다. 기존 10·11·12번 특징은 초기 비교에 쓴다. 파일 해시·필드·조인 예제는 [STEP 4 인계 명세](https://github.com/leseok/26-2-oss-busproj/blob/d8a493cad7f1b97cc03dc915e88727d197d6f873/data/processed/6002/step4_2026/README.md)를 참고한다. [pandas 공식 예제 재현 기록](https://github.com/leseok/26-2-oss-busproj/blob/d8a493c/docs/pandas-reproduction.md)에는 당시 실행 결과가 있다.

## 팀 역할과 협업

역할 가안과 완료 조건은 [서비스 설계 기준서](docs/service-design.md#담당과-12월-7일-발표-완료-기준), 기존 입력에서 웹 결과까지의 연결은 [A·B·C 연동 인계](docs/integration-handoff.md)를 참고한다. 팀 미팅에서 담당과 공통 계약을 확인하고, 브랜치·리뷰·병합에는 [AGENTS.md](AGENTS.md)를 따른다.

## 자료 공유 범위

강의자료, 제출 제안서, 내부 개발 착수안은 팀이 승인한 공유 경로에서 확인한다.

.env, 원본 강의자료·제안서, data/raw/는 기본 Git 제외 대상이다. .gitignore는 이미 추적 중인 파일을 제거하지 않는다. 공개 허락이 필요한 강의자료와 API 데이터의 이용 조건은 각각 확인한다. API 데이터의 공개 가능성을 강의자료의 공개 허락으로 해석하지 않는다.

개발 기능은 수집·운행 연결·도착 정답·기준선·간단한 모델·최소 안내·비교 실험에 집중한다. Apache, MariaDB, Docker, 클라우드 배포, 여러 노선과 복잡한 프론트엔드는 이번 필수 범위에서 제외한다.
