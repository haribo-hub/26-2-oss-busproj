# B2 최종 모델 보관 (6002번 예솔초 만석 위험)

최종 서비스에는 이 폴더의 `seat_model.joblib`에 들어 있는 **조건 A(관측만) 로지스틱 회귀**를 쓴다. 같은 파일에 D·E 모델도 들어 있지만 비교 실험용이다. 리더 결정(2026-12-05)에 따라 이 모델은 다시 학습하지 않는다. 결과 파일도 덮어쓰지 않는다.

## 파일과 해시

| 파일 | SHA-256 | 내용 |
| --- | --- | --- |
| `models/b2/seat_model.joblib` (4,463바이트) | `bc0a33ddb9c7e3fcff3f2ac6dc7b72b93fbf31373217145c46024c4456a6b1bb` | A·D·E 모델 3개, 판정 기준, 과거 만석률 표, 학습 지원 범위 |
| `docs/b2-results/evaluation.json` | `5d693a1ec2bf9630552f2a0b0b1cef5e50f9371c7910ef04b92cae5a9b048657` | 과거 카드 태그 검증(7~8월)·평가(9~10월) |
| `docs/b2-results/replay_a.json` | `ef7d76d01cbcf3f8f4b2db789ac85ce3e094099b21077b5e38f442bbb4e19e54` | 실측 재생 요약, 조건 A |
| `docs/b2-results/replay_a.jsonl` | `2ce93587ddf1f2af74b4167a03c0292528395c8e7881485bad309330fd88758d` | 실측 재생 판정 384건, 조건 A (C 화면 입력) |
| `docs/b2-results/replay_d.json` | `9e1e48abf75f10d83aaaefcac2d468ef44ccb6ccbcc8062a52e8028b191d7593` | 실측 재생 요약, 조건 D |
| `docs/b2-results/replay_d.jsonl` | `2fc1a2db5218a6eac220c4d6e5c2378b549faed1d5ebcc6e2e1cb80d951d8b4e` | 실측 재생 판정 384건, 조건 D (비교용) |
| `docs/b2-results/replay_e.json` | `52f524507088feb85ffe88bed53a1d128e2a0986d8841eca2876ec00d5e5f751` | 실측 재생 요약, 조건 E |
| `docs/b2-results/replay_e.jsonl` | `2a46b210c4d42d3c83a6e3214bd0d4a4baa4e4e44eee2aa8ecf54c7c982d14eb` | 실측 재생 판정 384건, 조건 E (비교용) |

`replay_d.jsonl`과 `replay_e.jsonl`은 PR #22에는 넣지 않았던 파일이다. 같은 실행(2026-12-05 17:54)에서 만들어 로컬에 남아 있던 원본을 그대로 옮겼다.

## 학습 이력

| 항목 | 값 | 근거 |
| --- | --- | --- |
| 생성 시각 | 2026-12-05 17:53 KST, macOS 26.6 (arm64) | 원본 파일의 수정 시각 |
| 학습 코드 | `src/train_seat_model.py`, 커밋 `1143a8d` (PR #22, `main` `1de2028`에 병합) | 모델 생성 직후 커밋했다. 그 뒤 `src/`의 B2 파일 4개는 바뀌지 않았다. |
| 학습 자료 | PR #16 `698b558`의 `data/processed/6002/step4_2026/prediction_features.csv` (`f505a83a4f7e22d1cf2eb2e20ee173042e0e016931af67bfd2a6b04588ef5608`), `data/processed/6002/step4_trends_2026/arrival_events.csv` (`edb5755fb462300792b3472800b59c53b62be9faa0dc5c41d434e503310e0edb`) | [B2 기록의 입력 표](../../docs/b2-model-evaluation.md#입력) |
| 재생에 쓴 실시간 추적기 | PR #20 `c741388`의 `src/live_bus_features.py` (`364d02ffc8f33ab7663d7601c76452f3a5fe4ab8428f5d4643c23e5f3a5733b4`) | 같은 표 |
| Python | 3.12.16 | [B2 기록](../../docs/b2-model-evaluation.md) |
| scikit-learn / pandas | 1.9.1 / 2.2.3 | 모델 파일 안의 `sklearn_version`, `pandas_version` |
| numpy / joblib | 2.5.5 / 1.6.0 | 커밋 `1143a8d`의 `requirements-model.txt` |
| SciPy | 1.18.1 | 현재 같은 가상환경의 설치 버전. `requirements-model.txt`에 고정하지 않았다. 학습 당시 버전은 따로 기록하지 않았다. |
| 분할 | 학습 2026-01~06, 판정 기준 선택 07~08, 평가 09~10 | `src/train_seat_model.py` |
| 운영 조건 · 판정 기준 | A · 0.35 (D 0.50, E 0.50, 과거 만석률 0.05) | 모델 파일의 `selected_condition`, `thresholds` |
| 학습 행(양성) | A 3,954(61) · D 3,993(100) · E 4,028(135) | 모델 파일의 `training_summary` |

PR #22를 만들 때(같은 날 17:56) 새 폴더에서 학습부터 다시 실행했고, 이 파일과 해시가 같은 모델이 나왔다. 이번 보관 작업에서는 다시 학습하지 않았다.

## 보존 확인 (2026-12-05, macOS)

이 모델 파일만으로 평가와 A·D·E 재생을 다시 실행했다. 학습은 하지 않았다. 결과 7개(`evaluation.json`, `replay_{a,d,e}.json`, `replay_{a,d,e}.jsonl`)가 위 해시와 바이트 단위로 같았다. 확인 환경은 Python 3.12.16, scikit-learn 1.9.1, pandas 2.3.3, numpy 2.5.5, joblib 1.6.0, SciPy 1.18.1이다. 모델 파일은 pandas 2.2.3에서 만들었지만 2.3.3에서도 같은 결과가 나온다.

Ubuntu 26.04(Python 3.14.4)에서는 `replay_a.jsonl` 384줄 중 119줄의 점수 마지막 자릿수만 다르다. 판정과 보류는 같다. 자세한 내용은 [B2 기록의 Ubuntu 재현](../../docs/b2-model-evaluation.md#ubuntu-재현)에 있다. 이 Ubuntu 실행은 같은 명령으로 다시 학습한 모델로 한 것이다. 이 보관 파일은 같은 VM에서 `main` `1238565`로 따로 불러 확인했다. 해시가 맞고, 발표용 재생의 선택 차량·판정·보류 사유가 macOS와 384건 모두 같다. 자세한 내용은 [보관 모델과 최신 `main` 확인](../../docs/b2-model-evaluation.md#보관-모델과-최신-main-확인)에 있다.

## 사용 방법

저장소 루트에서 실행한다. 이 파일은 Git으로 함께 받는다. 별도 전달은 필요 없다.

~~~bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-model.txt
echo 'bc0a33ddb9c7e3fcff3f2ac6dc7b72b93fbf31373217145c46024c4456a6b1bb  models/b2/seat_model.joblib' | shasum -a 256 -c -
~~~

Ubuntu에서는 `shasum -a 256 -c -` 대신 `sha256sum -c -`를 쓴다.

**주의:** joblib 파일은 Python pickle이다. 불러오는 순간 코드가 실행될 수 있으므로 해시가 맞는 이 파일만 불러온다.

먼저 `git fetch origin main`으로 공식 저장소의 최신 이력을 받는다. PR #16·#20 병합 전이나 포크에서 실행할 때 고정 커밋이 없으면 아래 명령으로 공식 저장소의 PR 이력도 받는다.

~~~bash
git fetch https://github.com/leseok/26-2-oss-busproj.git refs/heads/main refs/pull/16/head refs/pull/20/head
~~~

**과거 카드 태그 평가 다시 보기** (학습 없음)

~~~bash
evaluation_dir=$(mktemp -d)
git show 698b558:data/processed/6002/step4_2026/prediction_features.csv > "$evaluation_dir/prediction_features.csv"
git show 698b558:data/processed/6002/step4_trends_2026/arrival_events.csv > "$evaluation_dir/arrival_events.csv"
python -m src.evaluate_seat_model --features "$evaluation_dir/prediction_features.csv" \
  --events "$evaluation_dir/arrival_events.csv" --artifact models/b2/seat_model.joblib \
  --output "$evaluation_dir/evaluation.json"
~~~

**보관된 12월 3~4일 실측 재생 결과 재현** (학습 없음)

기존 재생 결과는 `1de2028`의 예측 코드와 `c741388`의 추적기로 만들었다. 새 추적기가 설치된 작업 트리에서도 두 버전을 고정하도록 임시 폴더에 코드를 꺼낸다. D·E를 비교할 때는 `--condition`과 출력 파일의 조건 문자를 함께 바꾼다.

~~~bash
artifact="$PWD/models/b2/seat_model.joblib"
replay_dir=$(mktemp -d)
git archive 1de2028 src data/live_validation | tar -xf - -C "$replay_dir"
git show c741388:src/live_bus_features.py > "$replay_dir/src/live_bus_features.py"
(
  cd "$replay_dir" &&
  python -m src.replay_seat_model --artifact "$artifact" --condition a \
    --updates replay_a.jsonl --summary replay_a.json \
    data/live_validation/2026-12-03.zip data/live_validation/2026-12-04.zip
)
~~~

**최신 추적기로 발표용 실측 재생** (학습 없음, PR #20 병합 이후)

~~~bash
demo_dir=$(mktemp -d)
python -m src.replay_seat_model --artifact models/b2/seat_model.joblib --condition a \
  --updates "$demo_dir/replay_a.jsonl" --summary "$demo_dir/replay_a.json" \
  data/live_validation/2026-12-03.zip data/live_validation/2026-12-04.zip
printf '%s\n' "$demo_dir/replay_a.jsonl"
~~~

`c1bed78` 기준 384건 중 차량 미선택 21건, 현재 좌석·과거 만석률·회귀 판정은 각각 321·221·147건이다. 브라우저의 파일 열기에서 위 경로의 JSONL을 선택한다. 보관한 기존 재생 파일의 17건 및 324·225·148건 집계는 그대로 보존한다.

**저장된 STEP 5 갱신을 한 줄씩 판정** (C 연동과 같은 출력 형식)

~~~bash
python -m src.predict --artifact models/b2/seat_model.joblib --condition a \
  --source-kind observed_replay --stream-id replay-6002 < approach_updates.jsonl
~~~

출력 필드와 보류 규칙은 [B2 기록](../../docs/b2-model-evaluation.md)과 [서비스 설계 기준서](../../docs/service-design.md#모듈-간-입출력-제안)를 따른다.

### 보관본과 최신 추적기 재생 비교

PR #20 `c1bed78`의 `live_bus_features.py`(SHA-256 `90bfa352c71619de8334708fa8a3aebc3ef06481b9449c7d94b704a16ed7e8df`)를 쓰고, 모델 A와 ZIP 2개는 그대로 두고 재생했다(2026-12-05, macOS). 이 실행의 결과 파일은 저장소에 넣지 않았다.

| 항목 | 보관본 (`c741388`) | 최신 추적기 (`c1bed78`) |
| --- | --- | --- |
| 갱신 | 384 | 384 |
| 차량 미선택 | 17 | 21 |
| 판정 수: 현재 좌석 / 과거 만석률 / 회귀 | 324 / 225 / 148 | 321 / 221 / 147 |
| 회귀 만석 경고 갱신 | 11 | 10 |
| 선택 운행, 도착 대조 결과 | 29운행, 직접 관측 11운행 모두 비만석 | 같음 |
| `replay_a.jsonl` SHA-256 | `2ce93587…758d` | `3b2bba5e…8c0a` |

바뀐 것은 갱신 20·214·215·224번 4건뿐이다. 네 시점 모두 13번에 교차로 통과 상태(`stateCd=0`)인 차량이 있었다. 이전 추적기는 이 차량을 지나간 것으로 보고 뒤 차량을 골랐다. 최신 추적기는 통과가 확인될 때까지 이 차량을 다음 도착 후보로 남겨 판정을 보류한다. 해당 차량은 후속 응답에서 14번 또는 15번으로 이동했다. 214번의 바로 다음 응답인 215번에서는 13번 상태 0이 한 번 더 관측됐다. 이 구간에 13번 도착 상태는 관측되지 않았다. C의 시연에 쓰는 프레임 25~49와 추정 만석 4운행의 갱신은 바뀌지 않았다.
