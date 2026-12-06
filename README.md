# 6002번 광역버스 만석 위험 안내

**6002번 강남행 버스가 동탄 예솔초.호반2차.대원2차에 도착할 때 빈자리가 없을 위험**을 안내하는 웹 앱입니다. 숭실대학교 2026년 2학기 오픈소스기초설계 02분반 10팀이 개발했습니다.

기존 잔여 좌석 정보는 버스에서 마지막으로 관측된 값입니다. 지금 좌석이 남아 있어도 앞 정류장에서 승객이 타면 내가 기다리는 정류장에 도착할 때는 만석일 수 있습니다. 이 프로젝트는 출근 시간대에 예솔초로 접근하는 다음 차량을 추적하고, **현재 관측 좌석**과 **도착 시 만석 위험**을 함께 보여 줍니다.

- 차량의 현재 위치와 남은 정차 지점을 보여 줍니다.
- 로지스틱 회귀 판정과 위험 점수를 표시합니다. 상세 분석에서 현재 좌석 기준선과 과거 시간대 만석률 기준선을 비교할 수 있습니다.
- 차량을 특정하기 어렵거나 필수 관측값이 없으면 판단을 보류합니다.
- 저장소에 포함된 실측 기록을 재생하거나 GBIS API로 실시간 정보를 갱신할 수 있습니다.

## 실행 화면

2026년 12월 3일 07:41(KST) 실측 재생의 42번째 기록입니다. 한신더휴에 있는 버스에 **현재 3석**이 남아 있었고, 예솔초까지 두 정차 지점을 남긴 시점에서 모델이 **만석 위험**으로 판단했습니다. 55.32%는 이 시점의 모델 점수입니다.

![데스크톱 실측 재생 화면. 현재 좌석 3석과 예솔초 도착 시 만석 위험을 나란히 표시](docs/images/replay-desktop.png)

**모바일 반응형 화면**

<img src="docs/images/replay-mobile.png" width="390" alt="모바일 실측 재생 화면. 같은 기록의 현재 좌석 3석과 도착 시 만석 위험을 위아래로 표시">

## 설치 및 실행

Git과 웹 브라우저가 필요합니다. 기본 실행 방법은 Docker Engine과 **Docker Compose v2**를 사용하는 방식입니다. Ubuntu에서 Docker를 준비하려면 [공식 설치 안내](https://docs.docker.com/engine/install/ubuntu/)를 참고하세요. 아래 명령은 Bash 또는 Zsh에서 저장소 루트를 기준으로 실행합니다.

### 1. 저장소 받기와 공개 폴더 준비

```bash
git clone https://github.com/leseok/26-2-oss-busproj.git
cd 26-2-oss-busproj
```

<details>
<summary>clone한 main에 compose.yaml이 아직 없는 경우</summary>

[Docker 통합 PR #40](https://github.com/leseok/26-2-oss-busproj/pull/40)의 실행 환경을 사용하려면 방금 clone한 저장소에서 아래 두 줄을 실행하고 이어서 공개 폴더를 준비하세요. 현재 체크아웃에서 바로 실행하려면 [Python 대체 실행](#python-대체-실행)을 사용할 수 있습니다.

```bash
git fetch origin pull/40/head
git switch --detach FETCH_HEAD
```

</details>

아래 명령은 웹에서 제공할 파일만 별도 폴더에 복사합니다. 두 모드에서 이 폴더와 사용자 ID를 공유하므로 실행 및 종료 명령은 같은 터미널에서 사용하세요.

```bash
export BUS_WEB_DIR="$(mktemp -d)"
export BUS_UID="$(id -u)" BUS_GID="$(id -g)"
mkdir -p "$BUS_WEB_DIR/docs/b2-results"
cp index.html app.js style.css "$BUS_WEB_DIR/"
cp docs/b2-results/replay_a.jsonl "$BUS_WEB_DIR/docs/b2-results/"
printf '%s\n' "$BUS_WEB_DIR"
```

### 2. 실측 재생 모드

API 키 없이 실행할 수 있습니다.

```bash
docker compose up -d web
```

[http://127.0.0.1:8081/](http://127.0.0.1:8081/)을 열면 12월 3~4일의 GBIS 관측을 바탕으로 만든 보관 재생 파일이 자동으로 열립니다. 슬라이더나 **다음** 버튼으로 42번째 기록을 선택하면 대표 화면과 같은 장면을 볼 수 있습니다.

종료할 때는 `docker compose down`을 실행합니다.

### 3. 실시간 모드

경기도 버스 **위치정보**와 **경유정류소목록** 조회가 승인된 서비스 키가 필요합니다. 저장소 루트에 `.env`를 만들고 아래 등호 뒤에 발급받은 키를 입력하세요. `.env`와 원본 수집 기록은 공개 폴더 밖에 보관합니다.

```dotenv
GBIS_SERVICE_KEY=
```

```bash
mkdir -p data/raw
docker compose --profile live up -d --build
docker compose --profile live logs --tail=15 predictor
```

[http://127.0.0.1:8081/?mode=live](http://127.0.0.1:8081/?mode=live)를 엽니다. 예측기가 첫 결과를 발행하면 브라우저가 읽어 화면을 갱신합니다. API 조회 실패나 정보 부족으로 판단이 보류될 수 있습니다.

종료할 때는 `docker compose --profile live down`을 실행합니다. Ubuntu에서 Docker 소켓 권한 오류가 발생하면 위 명령의 `docker`를 `sudo --preserve-env=BUS_WEB_DIR,BUS_UID,BUS_GID docker`로 바꿔 실행하세요.

### Python 대체 실행

**실측 재생**은 Python 3 표준 라이브러리만으로 실행됩니다. 1단계에서 준비한 공개 폴더를 사용합니다.

```bash
python3 -m http.server 8000 --bind 127.0.0.1 --directory "$BUS_WEB_DIR"
```

[http://127.0.0.1:8000/](http://127.0.0.1:8000/)에서 재생하고, 서버 터미널에서 **Ctrl+C**로 종료합니다.

**실시간 모드**를 사용하려면 서버를 켜 둔 채, 두 번째 터미널에서 같은 저장소 루트를 열고 `BUS_WEB_DIR`에 1단계 마지막 명령이 출력한 경로를 설정합니다(`export BUS_WEB_DIR="복사한 절대 경로"`). 위 실시간 단계와 같은 `.env`를 준비합니다. 모델 실행에는 Python 3.14와 저장소의 고정 의존성을 사용합니다.

```bash
python3.14 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-model.txt
python -m src.run_live --output "$BUS_WEB_DIR/latest.json"
```

[http://127.0.0.1:8000/?mode=live](http://127.0.0.1:8000/?mode=live)를 엽니다. 종료할 때는 예측기와 서버 터미널에서 각각 **Ctrl+C**를 누릅니다. [실측 ZIP에서 재생 파일 다시 만들기 및 기존 실행 절차](https://github.com/leseok/26-2-oss-busproj/blob/d481827958c1d70233923d7dbd5bfe7bcbd103f5/README.md#발표용-실측-재생)

## 주요 오픈소스

| OSS · 공식 저장소 | 제공 기능과 프로젝트 적용 | 라이선스 |
| --- | --- | --- |
| [pandas](https://github.com/pandas-dev/pandas) 2.3.3 | 표 형태의 관측을 다루는 `DataFrame`, 표 결합용 `merge`, 집계용 `groupby`를 사용합니다. 팀이 정한 운행 연결 및 관측 시점 규칙으로 과거 카드 태그와 운행기록을 가공해 학습용 사건·특징 CSV를 만들고, 시간대별 만석률을 집계합니다. | [BSD 3-Clause](https://github.com/pandas-dev/pandas/blob/main/LICENSE) |
| [scikit-learn](https://github.com/scikit-learn/scikit-learn) 1.9.1 | `Pipeline`으로 결측값 대치, 표준화, `LogisticRegression`을 묶어 학습과 예측에 같은 전처리를 적용합니다. 팀은 현재 좌석, 좌석 변화량, 남은 정차 수, 시간대 등의 입력을 만들고, 날짜별 분할과 위험 판정 기준 및 보류 규칙을 구현했습니다. | [BSD 3-Clause](https://github.com/scikit-learn/scikit-learn/blob/main/COPYING) |

팀은 라이브러리의 공개 API를 사용해 GBIS 수집, 운행 추적, 예측 보류, JSON 발행 및 웹 안내를 연결했습니다. 원본 예제의 재현 과정은 [pandas 재현 기록](docs/pandas-reproduction.md)과 [scikit-learn Ubuntu 재현 기록](docs/sklearn-reproduction.md)에서, 버스 모델에 적용한 내용은 [scikit-learn 활용 기록](docs/b2-sklearn-oss.md)에서 확인할 수 있습니다.

### 실행 환경

| OSS · 공식 저장소 | 프로젝트 적용 | 라이선스 |
| --- | --- | --- |
| [Docker Engine (Moby)](https://github.com/moby/moby) · [Docker Compose](https://github.com/docker/compose) | Apache와 Python 예측기의 실행 환경을 구성합니다. 기본은 웹 서비스만 실행하고, `live` 프로필에서 예측기를 함께 실행합니다. | Apache-2.0 ([Moby](https://github.com/moby/moby/blob/master/LICENSE), [Compose](https://github.com/docker/compose/blob/main/LICENSE)) |
| [Apache HTTP Server](https://github.com/apache/httpd) | 공식 `httpd:2.4` 이미지가 공유 공개 폴더의 HTML·CSS·JS와 결과 JSON을 브라우저에 제공합니다. | [Apache-2.0](https://github.com/apache/httpd/blob/trunk/LICENSE) |

## 시스템 구조

```mermaid
flowchart TD
    History["경기도 과거 카드 태그·운행기록"] --> Prep["pandas 데이터 가공"]
    Prep --> Train["scikit-learn 학습"]
    Train --> Model["보관 로지스틱 회귀 모델"]
    GBIS["GBIS 위치·경유 정류소 API"] --> Collect["Python 수집"]
    Collect --> Track["다음 도착 차량 추적·특징 생성"]
    Zip["저장된 GBIS 실측 ZIP"] --> Track
    Track --> Predict["예측 및 판단 보류"]
    Model --> Predict
    Predict -->|실시간| Live["latest.json"]
    Predict -->|실측 재생| Replay["replay_a.jsonl"]
    Live --> Apache["Apache 웹 서버"]
    Replay --> Apache
    Apache --> UI["브라우저 안내 화면"]
```

도착 시 만석의 평가 기준은 예솔초 도착 상태에서 유효하게 관측된 **잔여 좌석 0석**입니다. 공개 실측 재생에서 유효한 첫 도착 관측 11건은 모두 비만석이어서, 이 표본으로 실시간 만석 탐지 성능을 평가하기 어렵습니다. [평가 및 실험 결과](docs/b2-model-evaluation.md) · [서비스 설계와 판정 기준](docs/service-design.md)

## 팀원 및 출처

| 팀원 | 담당 업무 |
| --- | --- |
| [@leseok](https://github.com/leseok) | GBIS 수집, pandas 과거 데이터 가공, 차량 추적, 실시간 예측 및 실행 환경 통합 |
| [@haribo-hub](https://github.com/haribo-hub) | 현재 좌석·과거 만석률 기준선, 로지스틱 회귀 모델 학습·평가, 실측 재생 |
| [@UWEISHERE13](https://github.com/UWEISHERE13) | 안내 화면, 반응형 UI, 실측 재생 연동 및 실시간 자동 갱신 |

- **실시간 데이터**는 경기도 GBIS의 [버스위치정보 조회](https://www.data.go.kr/data/15080648/openapi.do)와 [버스노선 조회의 경유정류소목록](https://www.data.go.kr/data/15080662/openapi.do)을 사용합니다. 수집 날짜와 공개 범위는 [실측 자료 설명](data/live_validation/README.md)에 있습니다.
- **학습용 이력**은 공공데이터포털의 [경기도 좌석형 시내버스 정류소별 운행 시간 및 잔여 좌석 이력](https://www.data.go.kr/data/15178764/fileData.do)을 사용합니다. 공공누리 제1유형(출처 표시)입니다.
- **프로젝트 코드**는 [MIT License](LICENSE)를 따릅니다. 사용한 라이브러리와 실행 도구의 원본 및 라이선스는 [주요 오픈소스](#주요-오픈소스)에 있습니다.

[모델 실행·재현](models/b2/README.md) · [웹 시연 절차](docs/c4-web-check-and-demo.md) · [기존 상세 실행 및 개발 기록](https://github.com/leseok/26-2-oss-busproj/blob/d481827958c1d70233923d7dbd5bfe7bcbd103f5/README.md)
