# 6002번 광역버스 만석 위험 안내

숭실대학교 2026-2 오픈소스기초설계 02분반 10팀 프로젝트다. 예솔초에서 기다리는 승객에게 다음으로 도착할 6002번 강남행 차량의 현재 정보와 도착 시 만석 위험을 안내한다. 차량 선택·갱신·전환, 예측 보류, 공통 인터페이스와 발표 범위는 [서비스 설계 기준서](docs/service-design.md)에서 관리한다.

## 현재 상태

6002번 강남행의 위치 수집, 과거 학습 자료 가공, 다음 차량 추적, 두 기준선과 모델 A, 실측 재생 웹 화면을 통합했다. 실시간 백엔드는 GBIS 위치 응답으로 `latest.json`을 갱신한다. 브라우저 자동 갱신은 별도 작업이다. 12월 7일 발표는 12월 3~4일 GBIS 수집 기록을 보관 모델 A로 재생한다. [발표 완료 기준](docs/service-design.md#담당과-12월-7일-발표-완료-기준)

## 시작하기

저장소 루트에서 가상환경을 만들고 고정된 모델 패키지를 설치한다. Ubuntu에서 가상환경을 만들 수 없으면 먼저 `sudo apt install python3-venv`를 실행한다. 아래 테스트와 실측 재생에는 API 키가 필요 없다.

~~~bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-model.txt
python -m unittest discover -s tests -v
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

## 발표용 실측 재생

위 가상환경에서 보관 모델 A의 해시를 확인한 뒤 최신 추적기로 발표용 파일을 만든다. 보관된 평가·재생 파일은 그대로 유지한다. macOS에서는 아래 `sha256sum -c -` 대신 `shasum -a 256 -c -`를 사용한다.

~~~bash
printf '%s  %s\n' bc0a33ddb9c7e3fcff3f2ac6dc7b72b93fbf31373217145c46024c4456a6b1bb \
  models/b2/seat_model.joblib | sha256sum -c - &&
demo_dir=$(mktemp -d) &&
python -m src.replay_seat_model --artifact models/b2/seat_model.joblib --condition a \
  --updates "$demo_dir/replay_a.jsonl" --summary "$demo_dir/replay_a.json" \
  data/live_validation/2026-12-03.zip data/live_validation/2026-12-04.zip &&
printf '%s\n' "$demo_dir/replay_a.jsonl"
~~~

~~~bash
export BUS_WEB_DIR="$(mktemp -d)"
mkdir -p "$BUS_WEB_DIR/docs/b2-results"
cp index.html app.js style.css "$BUS_WEB_DIR/"
cp docs/b2-results/replay_a.jsonl "$BUS_WEB_DIR/docs/b2-results/"
printf 'BUS_WEB_DIR=%s\n' "$BUS_WEB_DIR"
python3 -m http.server 8000 --bind 127.0.0.1 --directory "$BUS_WEB_DIR"
~~~

브라우저에서 `http://127.0.0.1:8000/index.html`을 열고 **replay_a.jsonl 파일 열기**로 첫 명령이 출력한 경로의 파일을 선택한다. 페이지가 처음 자동으로 읽는 파일은 보관본이다. 최신 발표용 파일은 384개 갱신, 차량 미선택 21건, 현재 좌석·과거 만석률·회귀 판정 각각 321·221·147건이다. 첫 도착을 직접 관측한 평가 대상 11운행은 모두 비만석이었다.

Ubuntu 통합 검증에서는 같은 커밋에서 전체 테스트, 보관 모델 로드, 위 재생과 브라우저 표시를 확인한다. 시연은 차량 전환, 보류 시 이전 차량 정보 제거, 남은 정차 수, 실측과 가상 샘플 출처 표시를 확인한다. [시연 순서](docs/c4-web-check-and-demo.md#4-시연-절차-35분-실측-재생)

과거 카드 태그 평가와 기존 추적기 기준 결과를 재현하는 명령은 [모델 보관 기록](models/b2/README.md#사용-방법)에 있다. 관측만(A)·0석 추정 추가(D)·감소 추세 추정 추가(E)의 비교와 한계는 [B2 평가 기록](docs/b2-model-evaluation.md)을 참고한다. [scikit-learn 원본 구조와 팀 구현](docs/b2-sklearn-oss.md)

## Ubuntu에서 Apache Docker로 실행

기존 발표 절차에 Docker 실행 방법을 추가한다. VMware Ubuntu 26.04에서 Docker가 설치되어 있지 않으면 Ubuntu 패키지로 준비한다. [Docker 설치 안내](https://docs.docker.com/engine/install/ubuntu/)

~~~bash
sudo apt-get update
sudo apt-get install -y curl docker.io docker-compose-v2
~~~

11주차 자료 45~51쪽과 11월 9일 42:47에서는 Apache가 웹 폴더의 HTML을 브라우저로 제공한다. 12주차 자료 15~16쪽은 Docker 이미지·컨테이너와 `run`, `ps`, `-p`를 설명한다. 11월 16일 48:19~51:28에서는 공식 `httpd` 이미지로 호스트의 웹 폴더를 `/usr/local/apache2/htdocs`에 연결하고 포트를 매핑한다. 이번 구성은 해당 실습에 기존 웹 파일과 재생 파일, 예측 결과를 적용한다. [공식 httpd 이미지](https://hub.docker.com/_/httpd)

저장소 루트에서 새 웹 전용 폴더에 공개할 파일을 복사한다. 이 폴더에는 `.env`, 모델, 원본 데이터 또는 이 파일들을 가리키는 심볼릭 링크를 넣지 않는다.

~~~bash
export BUS_WEB_DIR="$(mktemp -d)"
export BUS_UID="$(id -u)" BUS_GID="$(id -g)"
mkdir -p "$BUS_WEB_DIR/docs/b2-results"
cp index.html app.js style.css "$BUS_WEB_DIR/"
cp docs/b2-results/replay_a.jsonl "$BUS_WEB_DIR/docs/b2-results/"
printf 'BUS_WEB_DIR=%s\n' "$BUS_WEB_DIR"
~~~

수업 방식으로 Apache만 실행한다. `-d`는 백그라운드 실행, `-p`는 Ubuntu의 로컬 포트 `8081`을 컨테이너의 `80`에 연결, `-v`는 폴더 연결, `:ro`는 읽기 전용이다. `8081`은 기존 발표용 서버 포트 `8000`과 겹치지 않게 선택했다. `--user`는 Apache에 Ubuntu 계정과 동일한 숫자 UID/GID를 준다. 기존 Python이 `latest.json`을 소유자 전용 파일로 교체하기 때문에 Apache가 같은 UID로 읽어야 한다. `PidFile`은 해당 계정이 쓸 수 있는 `/tmp`에 Apache 프로세스 번호를 기록한다.

~~~bash
docker run -d --name bus-6002-apache \
  --user "$BUS_UID:$BUS_GID" -p 127.0.0.1:8081:80 \
  -v "$BUS_WEB_DIR:/usr/local/apache2/htdocs:ro" \
  httpd:2.4 httpd-foreground -c 'PidFile /tmp/httpd.pid'
docker ps --filter name=bus-6002-apache
curl -fsSI http://127.0.0.1:8081/
~~~

Ubuntu 브라우저에서 `http://127.0.0.1:8081/`을 열면 보관 재생 파일을 읽는다. 기존 `python -m src.run_live --output "$BUS_WEB_DIR/latest.json"`을 같은 Ubuntu 계정으로 실행하면 **실시간** 화면도 해당 파일을 읽는다. 첫 발행 전에는 `latest.json` 요청이 HTTP 404이며, 발행 뒤에는 `curl -fsSI http://127.0.0.1:8081/latest.json`으로 HTTP 200을 확인할 수 있다. 폴더 전체를 연결하므로 Python이 완성된 파일로 `latest.json`을 교체해도 Apache는 새 파일을 읽는다.

Dockerfile은 11월 16일 44:58~47:09의 `FROM`, `RUN`, `CMD`를, Compose는 52:36~54:50의 복수 서비스 구성을 적용한다. 위의 단독 컨테이너가 실행 중이면 `docker rm -f bus-6002-apache`로 그 컨테이너를 제거하고 같은 포트에서 Compose를 실행한다.

~~~bash
docker compose up -d web
docker compose ps
~~~

Python 예측기까지 실행하려면 기존 방식으로 승인된 키를 저장소의 `.env`에 준비한 뒤 아래 명령을 실행한다. `--profile live`가 Python을 포함하고, `--build`가 Dockerfile로 Python 이미지를 만든다. Python은 공유 폴더에 `latest.json`을 쓰고 Apache는 그 폴더를 읽는다. `.env`와 `data/raw`는 Python에만 별도로 연결한다.

~~~bash
mkdir -p data/raw
docker compose --profile live up -d --build
docker compose --profile live logs --tail=15 predictor
curl -fsSI http://127.0.0.1:8081/latest.json
docker compose --profile live down
~~~

Ubuntu에서 Docker 소켓 권한 오류가 나면 위 `docker` 명령을 `sudo --preserve-env=BUS_WEB_DIR,BUS_UID,BUS_GID docker`로 실행한다. 새 터미널에서는 먼저 같은 `BUS_WEB_DIR`과 사용자 ID를 설정한다.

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

2026-12-02 macOS 시험 조회 3회는 모두 저장됐다. 12:37 KST 예솔초 도착 상태에서 36석을 관측했다. 같은 운행의 12번 출발 관측이 없어 출발·도착 평가 쌍은 0건이었다. 최종 통합 때 VMware 실행 도구가 시작 오류를 반환해 Ubuntu 실제 API 호출은 미검증이다. 팀 Ubuntu에서 위 3회 명령을 실행하고 결과를 기록한다.

## A · 실시간 백엔드 실행

위의 발표용 실측 재생과 같은 공개 폴더를 사용한다. HTTP 서버는 공개 폴더만 서비스한다. 폴더에는 정적 파일을 복사하고 저장소·`.env`·원본을 가리키는 심볼릭 링크를 두지 않는다. 백엔드는 저장소 밖의 `latest.json`만 갱신하고 원본 조회 기록은 `data/raw/`에 저장한다.

별도 터미널에서 저장소 루트의 가상환경을 활성화하고, 서버에 지정한 공개 폴더의 절대 경로를 `BUS_WEB_DIR`에 설정한다. 위치와 경유 정류소 API를 사용할 수 있는 키가 필요하다.

~~~bash
python -m src.run_live --output "$BUS_WEB_DIR/latest.json" --count 3
curl -fsS http://127.0.0.1:8000/latest.json | python -m json.tool
~~~

`--count 3`은 발행 세 번 뒤 종료하는 검증 옵션이다. 약 2분에 걸쳐 `갱신 1`부터 `갱신 3`이 찍힌다. 각 위치 요청 시작 간격은 60초이며, 계속 수집할 때는 `--count`를 생략하고 Ctrl+C로 종료한다. 인증서 오류가 있으면 신뢰할 수 있는 PEM을 `--ca-file`로 지정한다.

응답 한 건은 기존 `GuidanceResult` 형식이다. 같은 실행에서는 `stream_id`가 고정되고 `update_id`는 1부터 증가한다. `as_of`는 판단 시각, `last_received_at`은 마지막으로 수용한 위치 응답 시각이다. 조회 실패 시 보류를 발행하며 기존 마지막 수신 시각은 유지한다. 위치·좌석의 120초 기준은 기존 추적기와 예측기가 적용한다. 파일의 변경이 멈추면 웹은 자체 만료 검사를 적용한다. 실제 GBIS 입력은 `live`, 기존 실측 재생은 `observed_replay`로 표시한다.

아래는 C가 보류 표시를 확인할 때 사용할 수 있는 가상 예시다.

~~~json
{
  "stream_id": "sample-6002",
  "update_id": 2,
  "source_kind": "synthetic",
  "route_id": "233000136",
  "direction": "gangnam",
  "target_station_id": "233002421",
  "target_station_seq": 13,
  "as_of": "2026-12-07T07:01:00+09:00",
  "last_received_at": "2026-12-07T07:00:00+09:00",
  "selected": null,
  "selection_reason": "api_unavailable",
  "results": {
    "current_seat": {"prediction_status": "abstained", "predicted_full": null, "abstain_reason": "api_unavailable", "score": null},
    "historical_rate": {"prediction_status": "abstained", "predicted_full": null, "abstain_reason": "api_unavailable", "score": null},
    "logistic_regression": {"prediction_status": "abstained", "predicted_full": null, "abstain_reason": "api_unavailable", "score": null}
  }
}
~~~

12월 7일 07:00~09:00 KST에 실제 GBIS 검증을 할 때는 정상 위치 기록과 `source_kind=live`인 갱신, 예솔초 도착 전 `results.logistic_regression.prediction_status=ready`를 확인한다. 결과가 계속 보류되면 `abstain_reason`과 수신 시각을 기록한다. HTTP 서버에서 `/.env`, `/models/b2/seat_model.joblib`, `/data/raw/` 요청은 모두 404여야 한다.

## A · 6002번 과거 카드 태그 가공

예솔초 도착 시각이 2026년 1~10월 월~금 07:00 이상 09:00 미만(KST)인 6002번 강남행을 가공한다. [경기도 원자료](https://www.data.go.kr/data/15178764/fileData.do)의 `노선별 자료_2026.zip`과 `운행기록표_2026.zip`을 같은 폴더에 둔다. 아래는 과거 자료 가공을 재현할 때 쓰는 명령이다. 발표용 재생에는 보관 모델과 실측 ZIP을 사용한다. 당시 가공 환경인 Python 3.12와 pandas 2.2.3은 모델 실행 환경과 별도 가상환경에 설치한다.

~~~bash
history_env=$(mktemp -d)/venv
python3.12 -m venv "$history_env"
source "$history_env/bin/activate"
python -m pip install pandas==2.2.3
mkdir -p data/2026-12-03/6002
unzip -j -n data/live_validation/2026-12-03.zip '2026-12-03/6002/stations_*.json' -d data/2026-12-03/6002
python -m src.prepare_bus_history --archives ~/Downloads
deactivate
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

추적기는 예솔초에 다음으로 도착할 차량을 고르고 위치 갱신마다 같은 특징 구조를 생성한다. 과거 학습 표는 기록표상 출발 시점의 카드 태그를 사용한다. 이동 중·교차로 통과 처리와 판단 보류는 12월 3~4일 API 기록 재생에서 확인했다. 실시간에서는 수신 시각, 운행 정합성, 이미 지난 실제 정차 지점을 확인해 같은 단위로 특징을 만든다. API 정류장 순번을 그대로 남은 정류장 수로 해석하기 전에 이동·출발·도착 상태와 함께 대조한다. 현재 좌석이 비면 이전값과 경과 시간을 보존하고 보류한다. [경기버스정보 위치 API 매뉴얼](https://www.gbis.go.kr/gbis2014/publicService.action?cmd=mBusLocation)

과목 안내 19·24·27쪽에 대응하는 개선 근거는 정류장 하드코딩을 노선 데이터로 바꾼 구현, 기존 결과 보존, 입력 지원 범위 확대의 수치와 검증 기록이다. 모델 학습과 실측 기록 재생 결과는 [B2 평가 기록](docs/b2-model-evaluation.md)에 있다.

### STEP 4 추가 · 동일 회차의 좌석 감소 추세

E는 기존 D의 마지막 관측 0석에 최근 좌석 감소와 남은 정류장별 예상 소진을 종합한 학습 후보를 더한다. 마지막 좌석 수의 고정 상한은 없다. 07:00~09:00 기본 범위에서 10회를 추가했고 학습 유효 운행은 D 836회에서 E 841회로 늘었다. 9~10월 가림 시험에서 선택된 한 건은 비만석이었다. E는 동일한 관측 평가셋으로 A·D와 비교할 학습 실험이다.

새 사건 CSV는 기존 A~D의 모든 열과 값을 보존하고 E 관련 사후 정보만 추가했다. 공통 특징 CSV는 기존 18,326행과 바이트 단위로 일치했다. macOS에서 저장소 테스트 46개가 통과했다. [미관측 추적, 가림 검증, B 인계](data/processed/6002/step4_trends_2026/README.md)

## 팀 역할과 협업

역할 가안과 완료 조건은 [서비스 설계 기준서](docs/service-design.md#담당과-12월-7일-발표-완료-기준), 기존 입력에서 웹 결과까지의 연결은 [A·B·C 연동 인계](docs/integration-handoff.md)를 참고한다. 팀 미팅에서 담당과 공통 계약을 확인하고, 브랜치·리뷰·병합에는 [AGENTS.md](AGENTS.md)를 따른다.

## 자료 공유 범위

강의자료, 제출 제안서, 내부 개발 착수안은 팀이 승인한 공유 경로에서 확인한다.

.env, 원본 강의자료·제안서, data/raw/는 기본 Git 제외 대상이다. .gitignore는 이미 추적 중인 파일을 제거하지 않는다. 공개 허락이 필요한 강의자료와 API 데이터의 이용 조건은 각각 확인한다. API 데이터의 공개 가능성을 강의자료의 공개 허락으로 해석하지 않는다.

개발 기능은 수집·운행 연결·도착 정답·기준선·간단한 모델·최소 안내·비교 실험에 집중한다. Apache, MariaDB, Docker, 클라우드 배포, 여러 노선과 복잡한 프론트엔드는 이번 필수 범위에서 제외한다.
