# B2 · 6002번 예솔초 만석 위험 모델 학습·검증

[Issue #21](https://github.com/leseok/26-2-oss-busproj/issues/21)의 실행 기록이다. 세 판정 방법은 [서비스 설계 기준서](service-design.md#공통-특징과-예측-방법)를 따른다. 방법은 현재 좌석 기준선(`current_seat`), 과거 시간대 만석률 기준선(`historical_rate`), 공통 로지스틱 회귀(`logistic_regression`)다. 로지스틱 회귀는 관측만(A), 기존 0석 추정 추가(D), 감소 추세 추정 추가(E)의 세 학습 조건으로 비교한다.

아래 수치는 2026-12-05 macOS 26.6의 Python 3.12.16 가상환경에서 실제로 실행한 결과다. 같은 날 VMware Ubuntu에서도 같은 명령으로 재현했다([Ubuntu 재현](#ubuntu-재현)).

## 입력

| 자료 | 출처 | SHA-256 |
| --- | --- | --- |
| STEP 4 특징 `prediction_features.csv` (18,326행) | PR #16 `698b558`의 `data/processed/6002/step4_2026/` | `f505a83a…5608` |
| 사건 `arrival_events.csv` (1,670행, D·E 추정 열 포함) | PR #16 `698b558`의 `data/processed/6002/step4_trends_2026/` | `edb5755f…0edb` |
| STEP 5 실시간 특징 `live_bus_features.py` | PR #20 `c741388`의 `src/` | `364d02ff…33b4` |
| 12월 3~4일 공개 실측 ZIP | `main`의 `data/live_validation/` | `24f6c58a…b00a`, `ceb0e175…4f93` |

PR #16과 #20은 아직 병합되지 않았다. B는 처음에 두 PR에 수정을 요청했다. 2026-12-05에 영향 범위를 확인한 뒤 한계를 기록하는 조건으로 승인했다(아래 [남은 문제](#남은-문제)). 최종 모델 파일과 해시, 사용 방법은 [`models/b2/`](../models/b2/README.md)에 보관했다. 버전은 `requirements-model.txt`의 pandas 2.3.3, numpy 2.5.5, scikit-learn 1.9.1, joblib 1.6.0이다. 처음에는 pandas 2.2.3으로 실행했다. 2.2.3은 Python 3.14용 배포 파일이 없어서 macOS와 Ubuntu 모두 2.3.3으로 바꿨다. macOS에서 2.3.3으로 다시 실행해 보니 테스트가 모두 통과했고, `b2-results/`의 결과 파일 5개가 바이트 단위로 같았다.

## 실행 방법

저장소 루트에서 실행한다. PR #16·#20의 파일은 아래처럼 Git에서 별도 폴더로 꺼낸다. 그러면 B2 브랜치에 A의 미병합 파일을 섞지 않을 수 있다.

~~~bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-model.txt
git remote add upstream https://github.com/leseok/26-2-oss-busproj.git  # 이미 있으면 생략
git fetch upstream
mkdir -p /tmp/b2/deps /tmp/b2/out
git show 698b558:data/processed/6002/step4_2026/prediction_features.csv > /tmp/b2/prediction_features.csv
git show 698b558:data/processed/6002/step4_trends_2026/arrival_events.csv > /tmp/b2/arrival_events.csv
git show c741388:src/live_bus_features.py > /tmp/b2/deps/live_bus_features.py

# 1) 학습: 1~6월 학습, 7~8월 판정 기준 선택
python -m src.train_seat_model --features /tmp/b2/prediction_features.csv \
  --events /tmp/b2/arrival_events.csv --output /tmp/b2/out/seat_model.joblib
# 2) 과거 카드 태그 평가: 7~8월 검증, 9~10월 평가
python -m src.evaluate_seat_model --features /tmp/b2/prediction_features.csv \
  --events /tmp/b2/arrival_events.csv --artifact /tmp/b2/out/seat_model.joblib \
  --output /tmp/b2/out/evaluation.json
# 3) 12월 3~4일 실측 재생: B → C 판정 JSON Lines와 첫 API 도착 대조
PYTHONPATH=/tmp/b2/deps python -m src.replay_seat_model --artifact /tmp/b2/out/seat_model.joblib \
  --condition a --updates /tmp/b2/out/replay_a.jsonl --summary /tmp/b2/out/replay_a.json \
  data/live_validation/2026-12-03.zip data/live_validation/2026-12-04.zip
~~~

`python -m src.predict --artifact … --source-kind live --stream-id …`는 표준 입력의 STEP 5 갱신을 한 줄씩 읽는다. 각 줄마다 C가 읽을 `GuidanceResult`를 한 줄씩 출력한다. 실행 결과는 [`b2-results/`](b2-results/)에 저장했다. `replay_a.jsonl`은 C가 화면 연동 시험에 쓸 수 있는 실측 재생 판정 384건이다.

## 결과 1 · 과거 카드 태그 (분할별)

같은 운행의 모든 예측 지점이 한 분할에 들어간다. 정답은 예솔초 카드 태그로 직접 관측한 잔여 좌석이 0인지 여부다. 추정 정답은 학습에만 쓰고 평가에는 쓰지 않는다. 판정 기준은 검증 구간에서 운행별 가중 F1로 정했다.

| 학습 조건 | 학습 행(양성) | 검증 기준 | 검증 F1 |
| --- | --- | --- | --- |
| A 관측만 | 3,954 (61) | 0.35 | 0.540 |
| D 기존 0석 추정 추가 | 3,993 (100) | 0.50 | 0.530 |
| E 감소 추세 추정 추가 | 4,028 (135) | 0.50 | 0.528 |

운영 모델은 **A**로 선택했다. 운영 후보는 A와 D로 한정했다. E는 민감도 비교용이다. PR #16에는 인접 태그 탐색 구간의 한쪽 경계가 없으면 E가 양성으로 바뀌는 문제가 남아 있다. E가 추가한 추정 10회는 모두 같은 운행의 14번 태그가 없는 경우라 이 문제의 영향을 받았을 수 있다. 실제로 몇 회가 영향을 받았는지는 원시 자료 없이 확인하지 못했다. 그래서 아래 E 수치는 이 한계를 포함한 비교 결과로만 쓴다. `historical_rate`의 기준은 0.05다.

아래 표는 다섯 방법이 모두 판정했고 관측 정답이 있는 **같은 운행·정류장 행**을 비교한 결과다. 단위는 행(운행 × 예측 지점)이다.

| 구간 | 방법 | 만석 적중 | 만석 놓침 | 오경보 | 정밀도 | 재현율 | F1 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 검증 7~8월 · 1,365행 · 293운행 · 만석 15행(5운행) | 현재 좌석 | 0 | 15 | 0 | – | 0.000 | 0.000 |
| | 과거 만석률 | 15 | 0 | 378 | 0.038 | 1.000 | 0.074 |
| | 회귀 A | 11 | 4 | 15 | 0.423 | 0.733 | 0.537 |
| | 회귀 D | 10 | 5 | 13 | 0.435 | 0.667 | 0.526 |
| | 회귀 E | 10 | 5 | 14 | 0.417 | 0.667 | 0.513 |
| 평가 9~10월 · 1,185행 · 234운행 · 만석 13행(3운행) | 현재 좌석 | 0 | 13 | 0 | – | 0.000 | 0.000 |
| | 과거 만석률 | 5 | 8 | 286 | 0.017 | 0.385 | 0.033 |
| | 회귀 A | 2 | 11 | 4 | 0.333 | 0.154 | 0.211 |
| | 회귀 D | 2 | 11 | 3 | 0.400 | 0.154 | 0.222 |
| | 회귀 E | 2 | 11 | 3 | 0.400 | 0.154 | 0.222 |

전체 후보 행에는 좌석 미관측으로 보류한 행도 들어간다. 그 범위에서 회귀 모델의 안내율은 검증 43.0%, 평가 38.8%다. 보류된 만석 행은 검증 40행, 평가 20행이다. 정류장별 수치는 `evaluation.json`의 `by_station`에 있다.

### 해석

- **현재 좌석 기준선은 만석을 한 건도 맞히지 못했다.** 예측 지점에서 좌석이 0석이었고 예솔초 태그까지 연결된 운행이 없다. [누락 조사 §4.1](research/예솔초%20잔여%20좌석%20기록%20누락%20원인%20조사.md)의 97건 문제가 평가표에 그대로 나타난 것이다. 이 기준선의 0%는 방법의 한계와 표본 선택의 효과가 섞인 값이다.
- **과거 만석률 기준선은 거의 모든 시간대에 경고한다.** 재현율은 높지만 오경보가 검증 378행, 평가 286행이다.
- **회귀 모델은 검증에서 두 기준선보다 균형이 좋다.** 하지만 평가 구간에서는 만석 3운행 중 11번 지점에서만 2행을 맞혔고 재현율이 0.154로 떨어졌다. 평가 구간의 만석은 **3운행**뿐이다. 이 표본으로 A·D·E의 차이나 일반적인 성능 향상을 결론 내릴 수 없다.
- A·D·E의 차이는 검증·평가 모두 1행 안팎이다. 추정 정답을 추가해도 관측 태그 기준 성능은 뚜렷하게 개선되지 않았다.

## 결과 2 · 12월 3~4일 실측 재생

공개 ZIP의 수신 순서대로 STEP 5 추적기와 B 판정을 실행했다. 이미 내보낸 판정만 같은 회차의 첫 예솔초 API 도착 관측과 사후 대조했다. 재생 자료는 학습과 기준 선택에 쓰지 않았다.

| 항목 | 값 |
| --- | --- |
| 재생 갱신 | 384건 (12/3 204건, 12/4 180건) |
| 판정한 갱신 수: 현재 좌석 / 과거 만석률 / 회귀 | 324 / 225 / 148 |
| 선택된 운행 | 29회 |
| 첫 도착 좌석을 관측했고 사전 판정이 있는 운행 | 11회 (모두 비만석) |
| 선택됐지만 첫 도착 상태를 관측하지 못한 운행 | 18회 |
| 대조 가능 판정 시점의 오경보: 현재 좌석 / 과거 만석률 / 회귀 | 0 / 3 / 0 |
| 회귀 만석 경고 갱신 A / D / E | 11 / 12 / 15 (모두 도착 미관측 운행) |

회귀 모델의 보류 사유는 다음과 같다(조건 A). 학습 지원 범위 밖 110건, 이동 중 좌석을 정차 관측에 연결하지 못한 경우 66건(`unknown_current_seats`), 좌석 관측 만료 43건, 차량 미선정 등 17건이다.

### 해석

- 직접 관측된 도착 11회가 모두 비만석이었다. 따라서 **실측 재생으로는 만석 재현율과 조기 경보 시간을 측정할 수 없다.** 확인한 것은 비만석 운행에서 회귀 모델의 오경보가 0건이었다는 점뿐이다.
- 회귀 모델이 경고를 낸 갱신은 모두 첫 도착 상태를 관측하지 못한 운행에 있다. 이 경고의 정오는 미확인이다.
- 실측 재생의 목적은 B → C 결과 객체가 차량 선택·전환·보류와 함께 끊기지 않고 나오는지 확인하는 것이다. 이 목적은 달성했다.

### 참고 · 실측 추정 만석 4운행의 경고 시각

선택된 29운행 중 4운행은 마지막 선택 시점의 좌석이 0석이었다. 네 운행 모두 예솔초(13번)의 도착 상태(`stateCd=1`)가 잡히지 않았다. 바로 다음 응답에서 13번 출발 상태(`stateCd=2`) 0석으로만 관측됐다. 기준서의 정답 규칙(첫 도착 상태의 좌석)으로는 **도착 미관측**이라 채점하지 않는다. 그래서 아래 표는 성능 지표가 아니라 **추정 만석 운행에서 각 방법이 언제 경고했는지의 참고 기록**이다.

새 예측은 하지 않았다. 기존 `replay_a.jsonl`(조건 A)의 판정과 공개 ZIP 원본의 13번 상태만 대조했다. 시각은 1분 간격 수신 시각(KST)이다. 앞선 시간은 13번 첫 관측까지 남은 분이다.

| 날짜 | 차량 | 선택 갱신 | 13번 첫 관측 | 현재 좌석 첫 경고 | 과거 만석률 첫 경고 | 회귀(A) 첫 경고 | 회귀 비고 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 12/3 | `233001354` | 1 | 07:01 출발 0석 | 07:00 (1분 전) | 07:00 (1분 전) | 없음 | 유일한 갱신에서 보류(`unknown_current_seats`) |
| 12/3 | `233010863` | 12 | 07:18 출발 0석 | 07:12 (6분 전) | 07:06 (12분 전) | 07:12 (6분 전) | 경고 5회, 보류 2회 |
| 12/3 | `233000687` | 13 | 07:48 출발 0석 | 07:43 (5분 전) | 없음 | 07:41 (7분 전, 11번 3석) | 12번 0석 갱신 3회에서는 점수 약 0.11로 비만석 판정 |
| 12/4 | `233000331` | 31 | 08:47 출발 0석 | 08:44 (3분 전) | 없음 | 없음 | 12번 0석 갱신 3회 모두 보류(`unknown_current_seats`) |

- 회귀 모델은 4운행 중 2운행에서 경고했다. 그중 `233000687`에서는 좌석이 0석이 되기 2분 전(11번 3석)에 경고했다. 회귀 경고가 현재 좌석 기준선보다 빨랐던 운행은 이 1건이다.
- **알려진 문제:** 같은 운행의 12번 0석 갱신에서 회귀 점수가 0.11로 떨어져 비만석으로 판정했다. 현재 0석이라는 사실과 예솔초 도착 시 만석 위험은 다른 판정이다. 회귀 모델만 보면 이 운행을 놓친다. 학습 자료에서 예측 지점 0석 운행이 예솔초 태그와 거의 연결되지 않은 문제([누락 조사 §4.1](research/예솔초%20잔여%20좌석%20기록%20누락%20원인%20조사.md))와 관련 있을 수 있지만, 원인은 확인하지 않았다. 리더 결정으로 재학습하지 않으며, 화면은 세 방법을 함께 보여 준다.
- 과거 만석률은 시간대 규칙이다. `233010863`에서는 좌석이 32석일 때부터 경고했다. 이 방법은 대조 가능한 비만석 운행에서도 오경보 3건을 냈다(위 표).
- 이 4운행은 리더가 요청한 "실시간 API 추정 만석 4운행"과 같은 운행으로 보인다. 다만 리더가 쓴 정의나 원 근거 자료는 저장소와 PR에서 찾지 못했다. 위 표는 "마지막 선택 좌석 0석 + 13번 도착 상태 미관측"이라는 B의 정의로 다시 뽑은 것이다.

재현 방법: 아래 코드를 저장소 루트에서 실행한다. 기존 파일만 읽는다.

~~~python
import json, zipfile
from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))
trips = {}
for line in open("docs/b2-results/replay_a.jsonl"):
    r = json.loads(line)
    if r["selected"]:
        trips.setdefault(r["selected"]["trip_id"], []).append(r)
seen_13 = {}
for day in ("2026-12-03", "2026-12-04"):
    z = zipfile.ZipFile(f"data/live_validation/{day}.zip")
    for name in sorted(n for n in z.namelist() if "/6002/locations_" in n):
        rec = json.loads(z.read(name))
        body = ((rec.get("payload") or {}).get("response") or {}).get("msgBody") or {}
        items = body.get("busLocationList") or []
        for bus in [items] if isinstance(items, dict) else items:
            if bus["stationSeq"] == 13:
                at = datetime.fromisoformat(rec["received_at"]).astimezone(KST).isoformat()
                seen_13.setdefault((at[:10], str(bus["vehId"])), []).append((at[11:19], bus["stateCd"], bus["remainSeatCnt"]))
for trip_id, rows in trips.items():
    if rows[-1]["selected"]["remaining_seats"] != 0:
        continue
    first = {m: next((r["as_of"][11:16] for r in rows if r["results"][m]["predicted_full"] is True), None)
             for m in ("current_seat", "historical_rate", "logistic_regression")}
    last = rows[-1]["as_of"][11:19]
    key = (rows[-1]["as_of"][:10], rows[-1]["selected"]["vehicle_id"])
    print(key, len(rows), first, [s for s in seen_13.get(key, []) if s[0] >= last][:1])
~~~

## B → C 보류 사유 매핑 (제안)

PR #20의 STEP 5 내부 사유는 [서비스 기준서의 표시 사유](service-design.md#모듈-간-입출력-제안)로 바꿔 C에 전달한다. 매핑은 `src/predict.py`의 `PUBLIC_REASONS`에 있다. A·C의 확인이 필요하다.

| STEP 5 내부 | C에 전달 |
| --- | --- |
| `location_unavailable` | `api_unavailable` |
| `position_conflict`, `trip_uncertain` | `trip_unconfirmed` |
| `stale_position`, `stale_seats` | `stale_observation` |
| `unattributed_moving_seats` | `unknown_current_seats` (현재 좌석 기준선은 표시 좌석으로 계속 판정) |

## Ubuntu 재현

2026-12-05에 VMware Fusion의 Ubuntu 26.04.1 LTS(aarch64, 커널 7.0.0-38, Python 3.14.4)에서 실행했다. PR 브랜치 `d6ebee3`을 새로 클론했고, 위 "실행 방법"의 명령을 그대로 썼다. Ubuntu에서는 `sudo apt-get install python3-venv`로 가상환경 모듈을 먼저 설치해야 했다.

패키지는 `requirements-model.txt`와 같은 pandas 2.3.3, numpy 2.5.5, scikit-learn 1.9.1, joblib 1.6.0을 설치했다.

| 확인 항목 | 결과 |
| --- | --- |
| `python -m unittest discover -s tests` | 50개 통과 |
| 학습의 선택 조건·판정 기준 | A, A 0.35 · D 0.50 · E 0.50 · 과거 만석률 0.05 (macOS와 같음) |
| `evaluation.json`, `replay_a.json` | macOS 결과와 바이트 단위로 같음 |
| `replay_a.jsonl` | 384줄 중 119줄에서 모델 점수의 마지막 자릿수만 다르다(최대 차이 2.3×10⁻¹⁵). 판정, 보류 사유, 차량 선택은 모두 같다. |

점수 차이는 CPU 구조와 수치 계산 라이브러리 차이에서 생기는 부동소수점 반올림 수준이다. 판정 기준과 비교하는 결과는 바뀌지 않았다.

## 상태

| 항목 | 상태 |
| --- | --- |
| 학습·과거 평가·실측 재생 코드와 단위 테스트 | 구현 완료, macOS에서 실행 확인 |
| A·D·E 같은 입력 시점 비교 | 실행 완료 (위 표) |
| C 화면에서 `replay_a.jsonl` 표시 | 확인. `main` `1de2028`에서 자동 로드, 384건 집계, 차량 미선택 숨김, 콘솔 오류 없음을 로컬 브라우저로 봤다(PR #25 병합 후) |
| 최종 모델과 결과 보관 | [`models/b2/`](../models/b2/README.md). 보관 파일로 결과 7개가 바이트 단위로 다시 나오는 것을 확인 |
| Ubuntu에서 같은 명령 재현 | 실행 확인 (VMware Ubuntu 26.04.1, 아래) |
| 직접 관측한 만석 도착에 대한 실측 검증 | 표본 0건, 미검증 |

## 남은 문제

2026-12-05 리더 결정으로 추가 데이터 분석, 결측 보정, 모델 성능 개선은 마무리했다. 아래 항목은 발표에서 한계로 밝히고 이후 과제로 남긴다.

- **PR #16 (승인, 한계 기록):** 한쪽 경계가 누락되면 E 추정이 양성으로 바뀐다. 운영 모델 A와 실측 재생에는 영향이 없다. E 비교 수치에만 한계로 표시했다.
- **PR #20 (승인, 한계 기록):** 선두 차량이 13번을 통과 상태(`stateCd=0`)로만 잡히면 뒤 차량으로 너무 일찍 전환된다. 또 같은 `queryTime`에 충돌하는 좌석 응답이 들어오면 이전 좌석을 그대로 쓴다. 12월 3~4일 공개 ZIP의 6002번 위치 응답 384개에서는 두 경우 모두 0건이라 이번 재생 결과에는 영향이 없다. 다른 날 실시간 운영에서는 생길 수 있다. A가 수정하면 같은 모델과 입력으로 다시 재생해 비교한다.
- 평가 구간의 만석이 3운행이고 실측 재생의 직접 관측 만석은 0운행이다. 만석 탐지 성능과 점수의 확률 신뢰성은 판단하지 않는다.
- 학습 지원 범위 밖 보류가 110건으로 많다.
- 12번 0석 갱신에서 회귀 점수가 낮게 나오는 사례가 있다([추정 만석 4운행](#참고--실측-추정-만석-4운행의-경고-시각)).
