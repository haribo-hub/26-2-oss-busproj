# 6002번 광역버스 만석 위험 안내

6002번 강남행 광역버스가 동탄 예솔초.호반2차.대원2차 정류장에 도착했을 때 만석이 될 위험을 예측하고 안내하는 웹 서비스입니다.

숭실대학교 2026학년도 2학기 오픈소스기초설계 02분반 10팀에서 개발했습니다.
버스 정보 앱에서 현재 남은 좌석을 확인할 수 있지만, 내가 기다리는 정류장에 도착했을 때도 자리가 남아 있을지는 알기 어렵습니다. 지금 좌석이 남아 있더라도 앞 정류장에서 다른 승객들이 탑승하면 만석이 될 수 있기 때문입니다.

이러한 문제를 해결하기 위해 출근 시간대에 예솔초로 접근하는 버스를 추적하고, 현재 잔여 좌석과 과거 운행 기록을 이용해 도착 시 만석 위험을 예측하는 서비스를 만들었습니다.

- 예솔초에 다음으로 도착할 버스 추적
- 현재 버스 위치, 잔여 좌석 및 남은 정차 지점 안내
- 로지스틱 회귀를 이용한 만석 위험 예측
- 상세 분석에서 현재 좌석, 과거 시간대별 만석률, 로지스틱 회귀를 이용한 세 가지 예측 방법 비교
- 실시간 버스 정보 및 예측 결과 자동 갱신
- 정보가 부족하거나 차량을 특정하기 어려운 경우 판단 보류
- 실제 수집한 버스 운행 데이터를 기반으로 한 시뮬레이션
- 모바일과 PC를 지원하는 반응형 웹

## 실행 화면

최종 모델(B6 조건 2) 시뮬레이션의 41번째 기록은 2026년 12월 3일 오전 7시 40분(KST)에 수집한 버스 데이터입니다.

창의고에서 한신더휴로 이동 중인 버스에 3석이 남아 있었고, 예솔초까지 세 정차 지점을 남긴 상황에서 모델은 만석 위험이 있다고 판단했습니다. 같은 버스는 3분 뒤 한신더휴에서 0석으로 관측됐지만, 예솔초 도착 좌석은 수집되지 않아 실제 만석 여부는 확인하지 못했습니다.

화면에 표시된 50.47%는 모델이 계산한 위험 점수이며, 실제 만석 발생 확률과는 다를 수 있습니다.

![데스크톱 시뮬레이션 화면. 최종 모델로 현재 좌석 3석과 예솔초 도착 시 만석 위험을 나란히 표시](docs/images/replay-desktop.png)

<img src="docs/images/replay-mobile.png" width="390" alt="모바일 시뮬레이션 화면. 같은 기록의 현재 좌석 3석과 도착 시 만석 위험을 위아래로 표시">

현재 좌석 카드는 판정에 쓴 좌석과 그 출처를 함께 보여 줍니다. 이번 API 응답에 좌석이 없을 때 같은 운행에서 최근 확인한 좌석을 쓰면 "최근 확인 좌석"으로 표시합니다. 0석이면 현재 만석으로 안내하고, 도착 시 만석 위험 예측은 보류합니다(최종 모델은 0석 입력을 학습하지 않았습니다).

## 설치 및 실행

Docker와 Apache를 이용해 실행할 수 있습니다.

시뮬레이션 모드는 API 키 없이 사용할 수 있으며, 실시간 모드는 GBIS API 키가 필요합니다.

- Git
- Docker Engine
- Docker Compose v2
- 웹 브라우저

Ubuntu에서 Docker를 설치하는 방법은 [Docker 공식 설치 문서](https://docs.docker.com/engine/install/ubuntu/)를 참고해 주세요.

### 1. 저장소 받기와 공개 폴더 준비

아래 명령어는 Bash 또는 Zsh 환경에서 프로젝트의 최상위 폴더를 기준으로 실행합니다.

```bash
git clone https://github.com/leseok/26-2-oss-busproj.git
cd 26-2-oss-busproj
```

웹 서버에서 필요한 파일만 제공할 수 있도록 별도의 공개 폴더를 준비합니다. Python 예측 프로그램과 Apache 웹 서버는 이 폴더와 사용자 ID를 공유합니다.

```bash
export BUS_WEB_DIR="$(mktemp -d)"
export BUS_UID="$(id -u)" BUS_GID="$(id -g)"
mkdir -p "$BUS_WEB_DIR/docs/b6-results"
cp index.html app.js style.css "$BUS_WEB_DIR/"
cp docs/b6-results/replay_c2_new_observed.jsonl "$BUS_WEB_DIR/docs/b6-results/"
printf '%s\n' "$BUS_WEB_DIR"
```

이후 실행 및 종료 명령어는 같은 터미널에서 입력해 주세요.

### 2. 시뮬레이션 모드

실제 수집한 버스 운행 데이터를 기반으로 만석 위험 예측 서비스를 체험할 수 있습니다. 2026년 12월 3~4일에 GBIS API로 수집한 실제 운행 데이터를 시간순으로 입력해 당시 운행 상황을 재현합니다. 임의로 만든 가상 테스트 데이터와는 구분해 표시합니다. API 키는 필요하지 않습니다.

```bash
docker compose up -d web
```

웹 브라우저에서 아래 주소로 접속합니다.

<http://127.0.0.1:8081/>

저장된 버스 운행 기록이 자동으로 열립니다. 슬라이더나 다음 버튼을 이용해 41번째 기록으로 이동하면 위의 실행 화면과 같은 장면을 확인할 수 있습니다.

종료 방법:

```bash
docker compose down
```

### 3. 실시간 모드

실시간으로 버스 정보를 조회하려면 경기도 버스 위치정보와 경유정류소목록 조회가 승인된 서비스 키가 필요합니다.

프로젝트 폴더에 .env 파일을 만들고 아래 등호 뒤에 발급받은 키를 입력합니다.

```dotenv
GBIS_SERVICE_KEY=
```

API 키가 포함된 .env 파일과 원본 수집 데이터는 공개 폴더 밖에 보관합니다.

```bash
mkdir -p data/raw
docker compose --profile live up -d --build
docker compose --profile live logs --tail=15 predictor
```

웹 브라우저에서 아래 주소로 접속합니다.

<http://127.0.0.1:8081/?mode=live>

예측 프로그램이 약 60초마다 GBIS 위치 API를 한 번 조회하고 결과를 latest.json에 저장합니다. 브라우저는 5초마다 이 파일만 다시 읽으므로, 브라우저를 여러 개 열어도 GBIS API 호출은 늘어나지 않습니다. 화면 상단에는 "버스 정보 자동 갱신 중"과 마지막으로 버스 정보를 받은 시각이 표시됩니다. API 조회에 실패하거나 정보가 오래되면 정상 갱신으로 표시하지 않고, 예측에 필요한 정보가 부족한 경우에는 판단을 보류합니다.

종료 방법:

```bash
docker compose --profile live down
```

<details>
<summary>Docker 실행 시 권한 오류가 발생하는 경우</summary>

Ubuntu에서 Docker 소켓에 대한 권한 오류가 발생하면 위 명령어의 docker를 아래와 같이 바꿔 실행합니다.

```bash
sudo --preserve-env=BUS_WEB_DIR,BUS_UID,BUS_GID docker
```

</details>

### Python 대체 실행

Docker를 사용하지 않고 Python으로도 실행할 수 있습니다.

<details>
<summary>Python 실행 방법</summary>

시뮬레이션 모드는 별도의 라이브러리 설치 없이 Python 3의 표준 라이브러리만으로 실행할 수 있습니다.

1단계에서 준비한 공개 폴더를 이용해 Python HTTP 서버를 실행합니다.

```bash
python3 -m http.server 8000 --bind 127.0.0.1 --directory "$BUS_WEB_DIR"
```

접속 주소: <http://127.0.0.1:8000/>

종료할 때는 서버를 실행한 터미널에서 Ctrl+C를 누릅니다.
실시간 예측에는 Python 3.14와 프로젝트에서 지정한 버전의 라이브러리가 필요합니다.

HTTP 서버를 실행한 상태에서 새로운 터미널을 열고 같은 프로젝트 폴더로 이동합니다.

BUS_WEB_DIR에 1단계의 마지막 명령어에서 출력한 공개 폴더의 경로를 입력합니다.

```bash
export BUS_WEB_DIR="복사한 절대 경로"
```

Docker 실시간 모드와 동일하게 .env 파일에 API 키를 입력합니다.

가상환경을 생성하고 필요한 라이브러리를 설치한 뒤 예측 프로그램을 실행합니다.

```bash
python3.14 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-model.txt
python -m src.run_live --output "$BUS_WEB_DIR/latest.json"
```

접속 주소: <http://127.0.0.1:8000/?mode=live>

종료할 때는 예측 프로그램과 웹 서버를 실행한 터미널에서 각각 Ctrl+C를 누릅니다.

수집 ZIP에서 최종 모델의 시뮬레이션 파일(replay_c2_new_observed.jsonl)을 다시 만드는 명령은 [B6 실행 방법](docs/b6-a12-retrain.md#실행-방법)에 있습니다. 기존 모델의 실행 방법은 [이전 README](https://github.com/leseok/26-2-oss-busproj/blob/d481827958c1d70233923d7dbd5bfe7bcbd103f5/README.md#발표용-실측-재생)를 참고하세요.

</details>

## 6002번 과거 데이터 복원

과거 입력 복원, 검증 결과, B 담당자용 CSV 스키마와 Ubuntu 재현 명령은 [과거 데이터 복원 인계](docs/history-recovery.md)를 참고하세요.

[A12 후속 복원 결과](docs/history-recovery-v2.md)와 [B 최종 인계 명세](docs/history-recovery-handoff.md)에서 검증 근거, 비교 조건, CSV 내보내기 명령을 확인할 수 있습니다.

## 주요 오픈소스

### pandas

과거 버스 운행 기록과 잔여 좌석 데이터를 가공하기 위해 사용했습니다.

pandas에서 제공하는 다음 기능을 활용했습니다.

- `DataFrame`: 표 형태의 버스 데이터 관리
- `merge_asof`: 시점을 기준으로 운행 기록과 카드 태그 기록 결합
- `groupby`: 시간대별 만석률 계산

팀에서 같은 버스 운행에 해당하는 기록을 연결하는 방법과 좌석 정보를 가져올 시점을 정했습니다. 이를 바탕으로 과거 데이터를 가공하고 모델 학습에 필요한 CSV 파일을 만들었습니다.

공식 저장소: [pandas-dev/pandas](https://github.com/pandas-dev/pandas)

사용 버전: 2.3.3

라이선스: [BSD 3-Clause](https://github.com/pandas-dev/pandas/blob/main/LICENSE)

[pandas 공식 예제 재현 기록](docs/pandas-reproduction.md)

### scikit-learn

예솔초에 도착했을 때 버스가 만석이 될 위험을 예측하는 모델을 만들기 위해 사용했습니다.

- LogisticRegression을 이용한 모델 학습 및 예측
- 누락된 데이터를 채우는 결측값 처리
- 입력 데이터의 크기 차이를 줄이기 위한 표준화
- Pipeline을 이용해 데이터 전처리와 모델 학습 및 예측 과정 연결

Pipeline을 사용하여 모델을 학습할 때와 예측할 때 같은 방식으로 데이터를 처리하도록 구성했습니다.

팀에서는 현재 잔여 좌석, 이전 정류장에서의 좌석 변화량, 남은 정차 지점 수, 시간대 등 예측에 사용할 정보를 정했습니다.

또한 날짜를 기준으로 학습 데이터와 평가 데이터를 나누고, 현재 좌석과 과거 시간대별 만석률을 이용한 예측 방법을 로지스틱 회귀 모델과 비교했습니다.

모델의 점수를 바탕으로 만석 위험을 판단하는 기준과 정보가 부족할 때 판단을 보류하는 규칙도 직접 구현했습니다.

공식 저장소: [scikit-learn/scikit-learn](https://github.com/scikit-learn/scikit-learn)

사용 버전: 1.9.1

라이선스: [BSD 3-Clause](https://github.com/scikit-learn/scikit-learn/blob/main/COPYING)

[Ubuntu 예제 재현 기록](docs/sklearn-reproduction.md) · [프로젝트 적용 기록](docs/b2-sklearn-oss.md)
pandas와 scikit-learn의 예제를 직접 재현한 뒤 프로젝트에 적용했습니다.

두 라이브러리에서 제공하는 공개 API를 사용했으며, GBIS 데이터 수집, 차량 추적, 위험 판정, 판단 보류, JSON 파일 생성 및 웹 화면 연동은 팀에서 직접 구현했습니다.

### 실행 환경

| 오픈소스 | 사용 목적 | 라이선스 |
| --- | --- | --- |
| [Docker Engine (Moby)](https://github.com/moby/moby) | Python과 라이브러리의 버전을 맞추고 같은 실행환경을 만들기 위해 사용 | [Apache-2.0](https://github.com/moby/moby/blob/master/LICENSE) |
| [Docker Compose](https://github.com/docker/compose) | Python 예측 프로그램과 Apache 웹 서버를 함께 실행하기 위해 사용 | [Apache-2.0](https://github.com/docker/compose/blob/main/LICENSE) |
| [Apache HTTP Server](https://github.com/apache/httpd) | HTML, CSS, JavaScript 및 예측 결과를 브라우저에 제공하기 위해 사용 | [Apache-2.0](https://github.com/apache/httpd/blob/trunk/LICENSE) |

수업에서 배운 Dockerfile, 볼륨 매핑, 포트 매핑 등을 프로젝트에 적용했습니다.

Python 예측 프로그램과 Apache 웹 서버를 각각의 컨테이너에서 실행하도록 구성했습니다. Apache는 공식 httpd:2.4 이미지를 사용하며, 두 컨테이너는 공유 폴더를 통해 예측 결과를 전달합니다.

기본 실행 방식에서는 웹 서버만 실행하고, 실시간 모드에서는 Docker Compose의 live 프로필을 이용해 Python 예측 프로그램을 함께 실행합니다.

## 시스템 구조

```mermaid
flowchart TD
    History["경기도 과거 카드 태그 및 운행기록"] --> Prep["pandas 데이터 가공"]
    Prep --> Train["scikit-learn 모델 학습"]
    Train --> Model["저장된 로지스틱 회귀 모델"]
    GBIS["GBIS 위치·경유정류소 API"] --> Collect["Python 데이터 수집"]
    Collect --> Track["차량 추적 및 예측에 필요한 정보 생성"]
    Zip["저장된 GBIS 실측 ZIP"] --> Track
    Track --> Predict["만석 위험 예측 및 판단 보류"]
    Model --> Predict
    Predict -->|실시간| Live["latest.json"]
    Predict -->|시뮬레이션| Replay["replay_c2_new_observed.jsonl"]
    Live --> Apache["Apache 웹 서버"]
    Replay --> Apache
    Apache --> UI["웹 브라우저"]
```

## 최종 모델과 성능 한계

최종 모델은 A12 개선 자료로 다시 학습한 로지스틱 회귀(B6 조건 2)입니다(`models/b6/a12_conditions.joblib`, 조건 `c2_new_observed`). 같은 운행의 최근 유효 좌석과 그 좌석을 받은 뒤 지난 정류장 수를 입력에 넣었고, 학습 정답은 예솔초 카드 태그로 직접 관측한 좌석만 썼습니다. 실시간 모드(`src/run_live.py`, Docker)와 시뮬레이션 파일 모두 이 모델을 사용합니다.

모델의 성능을 평가할 때는 버스가 예솔초에 도착한 시점에 잔여 좌석이 실제로 0석으로 확인된 경우를 만석으로 판단합니다.

| 2026년 9~10월 평가 (직접 관측 정답만) | 최종 모델 | 기존 모델 A |
| --- | --- | --- |
| 판정 비율 | 65.9% | 52.3% |
| 모든 회귀 모델이 판정한 같은 행에서 맞힌 만석 행 | 4 | 2 |
| 같은 행의 오경보 | 9 | 4 |
| 경보를 받은 비만석 운행 | 8 | 4 |
| 경보를 받은 만석 운행 | 2/3 | 2/3 |

- 평가 구간의 직접 관측 만석은 3운행(33행)뿐이라 최종 모델이 기존 모델보다 낫다고 결론 내릴 수 없습니다. 7~8월 검증 구간에서는 기존 모델 A의 점수가 더 높았습니다.
- 최종 모델은 오경보가 늘었습니다.
- 0석 입력은 학습 자료에 없어 회귀가 판정하지 않고, 현재 만석으로만 안내합니다.

공개된 시뮬레이션 자료(실제 운행 데이터)에서 예솔초에 처음 도착한 시점의 좌석을 확인할 수 있었던 11건은 모두 좌석이 남아 있었습니다.

따라서 현재 실측 자료만으로는 실제 만석 차량을 얼마나 정확하게 예측할 수 있는지 평가하기 어렵습니다.

또한 화면에 표시되는 위험 점수는 모델이 계산한 값이며, 실제 만석 발생 확률과는 다를 수 있습니다.

- [최종 모델 학습·비교와 한계](docs/b6-a12-retrain.md)
- [최종 웹 연동·통합 검증 기록](docs/b7-final-integration.md)
- [기존 모델 평가 및 실험 결과](docs/b2-model-evaluation.md)
- [서비스 설계 및 판단 기준](docs/service-design.md)

## 팀원 및 출처

| 팀원 | 담당 업무 |
| --- | --- |
| [@leseok](https://github.com/leseok) | GBIS 데이터 수집, pandas를 이용한 과거 데이터 가공, 차량 추적, 실시간 예측 및 실행환경 통합 |
| [@haribo-hub](https://github.com/haribo-hub) | 현재 좌석 및 과거 만석률을 이용한 예측 방법 구현, 로지스틱 회귀 모델 학습 및 평가, 실측 데이터 기반 시뮬레이션 검증, 실시간 좌석 보완 규칙과 최종 모델 재학습, 최종 웹 연동·통합 검증(B7) |
| [@UWEISHERE13](https://github.com/UWEISHERE13) | 웹 화면 개발, 반응형 UI, 시뮬레이션 연동 및 실시간 자동 갱신 |

- [경기도 버스위치정보 조회](https://www.data.go.kr/data/15080648/openapi.do)
- [경기도 버스노선 조회의 경유정류소목록](https://www.data.go.kr/data/15080662/openapi.do)

데이터를 수집한 날짜와 공개 범위는 [실측 자료 설명](data/live_validation/README.md)에서 확인할 수 있습니다.

- [경기도 좌석형 시내버스 정류소별 운행 시간 및 잔여 좌석 이력](https://www.data.go.kr/data/15178764/fileData.do)

공공누리 제1유형(출처 표시)에 따라 사용했습니다.

- [최종 모델 실행 및 재현 방법](docs/b6-a12-retrain.md#실행-방법) · [기존 모델](models/b2/README.md)
- [웹 시연 방법](docs/c4-web-check-and-demo.md)
- [기존 상세 실행 방법 및 개발 기록](https://github.com/leseok/26-2-oss-busproj/blob/d481827958c1d70233923d7dbd5bfe7bcbd103f5/README.md)

프로젝트 코드는 [MIT License](LICENSE)를 따릅니다. 사용한 오픈소스의 공식 저장소와 라이선스는 [주요 오픈소스](#주요-오픈소스) 항목에서 확인할 수 있습니다.
