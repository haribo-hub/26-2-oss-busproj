# B · scikit-learn 오픈소스 이해 보완 (발표 근거)

이 문서는 기존 기록에서 비어 있던 부분만 채운다. 비어 있던 부분은 대안 비교, 원본 저장소 구조, 실제 사용한 클래스의 소스 위치와 동작, 네 가지 구분이다. 이미 있는 내용은 다시 쓰지 않고 연결만 한다.

- 공식 예제의 Ubuntu 원본 재현: [sklearn-reproduction.md](sklearn-reproduction.md) (B1)
- 재사용 코드, 공식 예제·KHUDA 조사, 평가 기준 대응: [b-prediction-plan.md §1~2](b-prediction-plan.md)
- 학습·평가·실측 재생 결과: [b2-model-evaluation.md](b2-model-evaluation.md)
- 최종 모델 파일과 사용 방법: [models/b2/README.md](../models/b2/README.md)

기준 버전은 실제로 쓴 **scikit-learn 1.9.1**이다. GitHub 태그 `1.9.1`의 커밋은 `f0668270731746c1b4517f0e9e2cd5b8c2ba3784`다. 아래 소스 줄 번호는 이 태그 기준이다. 2026-12-05에 가상환경에 설치된 파일 5개(`pipeline.py`, `impute/_base.py`, `preprocessing/_data.py`, `linear_model/_logistic.py`, `linear_model/_base.py`)가 태그의 같은 파일과 SHA-256이 같음을 확인했다. **팀은 scikit-learn 내부 소스를 수정하지 않았다.** 라이브러리를 설치해 공개 API를 호출했을 뿐이다.

## 1. 네 가지 구분

| 구분 | 내용 | 근거 |
| --- | --- | --- |
| **오픈소스가 제공하는 기존 기능** | `make_pipeline`/`Pipeline`, `SimpleImputer`, `StandardScaler`, `LogisticRegression`(`fit`, `predict_proba`), joblib의 `dump`/`load`. 결측값 대치, 표준화, 로지스틱 손실 최적화, 확률 점수 계산은 모두 라이브러리 코드다. | 아래 §4 |
| **공식 예제를 조사하고 재현한 부분** | *Lagged features for time series forecasting*(자전거 대여 수요) 원본 파일을 수정 없이 Ubuntu 24.04에서 실행했다. 결과는 `CV MAPE: 0.368 ± 0.072`다. 과거 관측을 특징으로 쓰는 방식과 시간순 분할을 읽었다. | [sklearn-reproduction.md](sklearn-reproduction.md) |
| **우리 프로젝트에 맞게 적용·변경한 부분** | 예제의 "예측 시점 이전 정보만 사용, 미래 구간으로 검증" 원리를 버스에 적용했다. 회귀(대여량) 대신 분류(예솔초 0석 여부)를 한다. `HistGradientBoostingRegressor` 대신 `LogisticRegression`을 쓴다. `TimeSeriesSplit` 대신 월 단위 날짜 분할을 쓰고 같은 운행을 한 분할에 묶는다. MAPE 대신 만석 놓침·오경보·보류·F1을 센다. 예제 코드는 복사하지 않았다. | 아래 §5 |
| **팀이 직접 구현한 기능** | 학습 자료 검증과 분할, 전날까지만 쓰는 과거 만석률, 검증 구간의 운행 가중 F1로 판정 기준 선택, 같은 행 기준 다섯 방법 비교, 실시간 갱신마다 세 방법을 판정하는 `guidance`, 판정 보류 규칙과 사유 매핑, 실측 ZIP 재생과 사후 대조, C 화면용 `GuidanceResult` 출력 | 아래 §6, `src/train_seat_model.py`, `src/evaluate_seat_model.py`, `src/predict.py`, `src/replay_seat_model.py` |

입력 자료의 가공(STEP 4, pandas)과 실시간 차량 추적(STEP 5)은 A의 작업이다(PR #16, #20). 화면은 C의 작업이다(PR #25). B는 이 둘 사이를 잇는다.

## 2. 선정 이유와 대안 비교

제출 제안서에서 "scikit-learn으로 분류한다"고 약속했다([b-prediction-plan.md §1](b-prediction-plan.md)의 제안서 인용). 그 안에서 로지스틱 회귀를 고른 이유는 아래와 같다.

| 후보 | 장점 | 이번에 택하지 않은 이유 | 실행 비교 |
| --- | --- | --- | --- |
| **scikit-learn `LogisticRegression` + `Pipeline` (선택)** | 결측 대치·표준화·모델을 한 객체로 묶는다. 그래서 학습과 실시간 판정이 같은 전처리를 쓴다. `predict_proba` 점수로 판정 기준을 검증 구간에서 따로 고를 수 있다. 계수가 8개뿐이라 초급 팀원도 설명할 수 있다. | – | 실행함 |
| scikit-learn `HistGradientBoostingClassifier` | 공식 예제와 같은 계열이다. 결측값을 직접 다루고 비선형 관계를 학습한다. | 학습 양성이 61행(A)뿐이라 과적합 위험이 크다. 동작 설명이 어렵다. | 하지 않음 |
| statsmodels `Logit` | 같은 로지스틱 회귀이고 계수의 통계 요약이 자세하다. | 결측 대치·표준화를 같은 API로 묶어 실시간 판정에 그대로 쓰는 구조가 없다. 제안서의 약속과도 다르다. | 하지 않음 |
| 딥러닝 프레임워크 (PyTorch 등) | 복잡한 시계열 패턴을 학습할 수 있다. | 특징 8개, 학습 약 4천 행 규모에 비해 과하다. Ubuntu 재현 부담이 크다. | 하지 않음 |
| 규칙 기준선 (현재 좌석 0석, 과거 시간대 만석률) | 설명이 쉽고 학습이 필요 없다. | 버리지 않고 비교 기준선으로 함께 운영한다. | 실행함 (§7) |

"택하지 않은 이유"는 자료 규모와 문서를 근거로 한 팀의 판단이다. 대안 모델을 실제로 학습해 비교하지는 않았다. 리더 결정(2026-12-05)으로 모델 개선 실험은 하지 않는다.

## 3. 원본 GitHub 저장소 구조 (1.9.1)

[scikit-learn/scikit-learn @ 1.9.1](https://github.com/scikit-learn/scikit-learn/tree/1.9.1)의 최상위 구조 중 이번 작업과 관련된 부분이다.

| 경로 | 역할 | 이번 작업과의 관계 |
| --- | --- | --- |
| `sklearn/` | 라이브러리 본체. 기능별 하위 패키지로 나뉜다. | 아래 4개 하위 경로의 클래스를 사용 |
| `sklearn/pipeline.py` | 여러 단계를 하나의 추정기로 묶는 `Pipeline`, `make_pipeline` | 전처리 2단계 + 모델 |
| `sklearn/impute/` | 결측값 대치(`SimpleImputer`, `MissingIndicator` 등) | 이전 정류장 좌석이 없는 경우 처리 |
| `sklearn/preprocessing/` | 표준화·인코딩(`StandardScaler` 등) | 특징 크기 맞추기 |
| `sklearn/linear_model/` | 선형 모델. `_logistic.py`에 `LogisticRegression`, `_base.py`에 공통 예측 코드 | 분류 모델 |
| `sklearn/_loss/` | 손실 함수 구현(`HalfBinomialLoss` 등) | 로지스틱 손실 계산에 간접 사용 |
| `sklearn/linear_model/tests/test_logistic.py`, `sklearn/tests/test_pipeline.py` | 원본 개발진의 단위 테스트 | 읽기 참고. 팀은 실행하지 않음 |
| `examples/applications/plot_time_series_lagged_features.py` | 공식 자전거 수요 예제 | Ubuntu에서 원본 재현 |
| `doc/` | 공식 문서 원본 | API 설명 참고 |
| `COPYING` | BSD 3-Clause 라이선스 | §8 |
| `benchmarks/`, `asv_benchmarks/`, `build_tools/`, `maint_tools/` | 성능 측정·빌드·관리 도구 | 사용하지 않음 |

## 4. 실제 사용한 클래스·함수의 소스 위치와 동작

팀 코드의 호출은 `src/train_seat_model.py`의 한 줄이다.

~~~python
make_pipeline(SimpleImputer(strategy="median", add_indicator=True, keep_empty_features=True),
              StandardScaler(), LogisticRegression(max_iter=1000, random_state=0))
~~~

`LogisticRegression`의 나머지 설정은 1.9.1 기본값이다([`__init__` L1277](https://github.com/scikit-learn/scikit-learn/blob/1.9.1/sklearn/linear_model/_logistic.py#L1277)). 규제 세기 `C=1.0`, `l1_ratio=0.0`(L2 규제), 최적화 방법 `solver="lbfgs"`, 클래스 가중치 없음(`class_weight=None`)이다.

데이터가 흐르는 순서대로 정리했다.

| 단계 | 소스 위치 (1.9.1) | 핵심 동작 |
| --- | --- | --- |
| 파이프라인 생성 | [`make_pipeline` L1460](https://github.com/scikit-learn/scikit-learn/blob/1.9.1/sklearn/pipeline.py#L1460), [`Pipeline` L93](https://github.com/scikit-learn/scikit-learn/blob/1.9.1/sklearn/pipeline.py#L93) | 단계 이름을 자동으로 붙여 `Pipeline`을 만든다(`simpleimputer`, `standardscaler`, `logisticregression`). |
| 학습 | [`Pipeline.fit` L582](https://github.com/scikit-learn/scikit-learn/blob/1.9.1/sklearn/pipeline.py#L582) → [`_fit` L516](https://github.com/scikit-learn/scikit-learn/blob/1.9.1/sklearn/pipeline.py#L516)의 [L561](https://github.com/scikit-learn/scikit-learn/blob/1.9.1/sklearn/pipeline.py#L561) → [L645](https://github.com/scikit-learn/scikit-learn/blob/1.9.1/sklearn/pipeline.py#L645) | 앞 단계마다 `fit_transform`으로 학습하고 변환한 뒤, 그 결과로 마지막 모델의 `fit`을 부른다. 학습 때 계산한 중앙값·평균·표준편차가 객체에 저장된다. |
| 결측 대치 | [`SimpleImputer` L171](https://github.com/scikit-learn/scikit-learn/blob/1.9.1/sklearn/impute/_base.py#L171), [`fit` L431](https://github.com/scikit-learn/scikit-learn/blob/1.9.1/sklearn/impute/_base.py#L431), [`_dense_fit`의 중앙값 L546](https://github.com/scikit-learn/scikit-learn/blob/1.9.1/sklearn/impute/_base.py#L546), [`transform` L601](https://github.com/scikit-learn/scikit-learn/blob/1.9.1/sklearn/impute/_base.py#L601)의 [L684](https://github.com/scikit-learn/scikit-learn/blob/1.9.1/sklearn/impute/_base.py#L684)·[L688](https://github.com/scikit-learn/scikit-learn/blob/1.9.1/sklearn/impute/_base.py#L688) | 학습 자료에서 열별 중앙값을 구한다(결측은 마스크로 빼고 계산). 변환 때 빈칸을 그 값으로 채운다. `add_indicator=True`라 "원래 비어 있었음" 표시 열([`MissingIndicator` L787](https://github.com/scikit-learn/scikit-learn/blob/1.9.1/sklearn/impute/_base.py#L787))을 뒤에 붙인다. 그래서 이전 좌석이 없던 행과 실제 값이 중앙값인 행이 구별된다. `keep_empty_features=True`면 학습 때 전부 비어 있던 열도 지우지 않고 남긴다. |
| 표준화 | [`StandardScaler` L742](https://github.com/scikit-learn/scikit-learn/blob/1.9.1/sklearn/preprocessing/_data.py#L742), [`fit` L903](https://github.com/scikit-learn/scikit-learn/blob/1.9.1/sklearn/preprocessing/_data.py#L903) → [`partial_fit` L931](https://github.com/scikit-learn/scikit-learn/blob/1.9.1/sklearn/preprocessing/_data.py#L931), [`transform` L1092](https://github.com/scikit-learn/scikit-learn/blob/1.9.1/sklearn/preprocessing/_data.py#L1092)의 [L1132](https://github.com/scikit-learn/scikit-learn/blob/1.9.1/sklearn/preprocessing/_data.py#L1132)·[L1134](https://github.com/scikit-learn/scikit-learn/blob/1.9.1/sklearn/preprocessing/_data.py#L1134) | 열별 평균과 표준편차를 구한다. 변환 때 `(값 - 평균) / 표준편차`로 바꾼다. 좌석 수, 분 단위 시간대(07:00이면 420), 관측 경과 초처럼 크기가 다른 특징을 같은 척도로 맞춘다. |
| 로지스틱 회귀 학습 | [`LogisticRegression` L974](https://github.com/scikit-learn/scikit-learn/blob/1.9.1/sklearn/linear_model/_logistic.py#L974), [`fit` L1333](https://github.com/scikit-learn/scikit-learn/blob/1.9.1/sklearn/linear_model/_logistic.py#L1333) → [L1523](https://github.com/scikit-learn/scikit-learn/blob/1.9.1/sklearn/linear_model/_logistic.py#L1523) → [`_logistic_regression_path` L219](https://github.com/scikit-learn/scikit-learn/blob/1.9.1/sklearn/linear_model/_logistic.py#L219), [`LinearModelLoss(HalfBinomialLoss())` L508](https://github.com/scikit-learn/scikit-learn/blob/1.9.1/sklearn/linear_model/_logistic.py#L508), [`optimize.minimize` L584](https://github.com/scikit-learn/scikit-learn/blob/1.9.1/sklearn/linear_model/_logistic.py#L584) | 정답(만석 1, 비만석 0)에 대한 로지스틱 손실에 L2 규제를 더한다. 이 값을 SciPy의 L-BFGS로 최소화해 계수(`coef_`)와 절편(`intercept_`)을 구한다. `max_iter=1000`은 최적화 반복 상한이다. |
| 점수 계산 | [`predict_proba` L1573](https://github.com/scikit-learn/scikit-learn/blob/1.9.1/sklearn/linear_model/_logistic.py#L1573) → [L1600](https://github.com/scikit-learn/scikit-learn/blob/1.9.1/sklearn/linear_model/_logistic.py#L1600) → [`_predict_proba_lr` L429](https://github.com/scikit-learn/scikit-learn/blob/1.9.1/sklearn/linear_model/_base.py#L429), [`decision_function` L366](https://github.com/scikit-learn/scikit-learn/blob/1.9.1/sklearn/linear_model/_base.py#L366)의 [L391](https://github.com/scikit-learn/scikit-learn/blob/1.9.1/sklearn/linear_model/_base.py#L391), [L438](https://github.com/scikit-learn/scikit-learn/blob/1.9.1/sklearn/linear_model/_base.py#L438) | 두 클래스일 때 `z = X·coef + intercept`를 구한다. 시그모이드 `1 / (1 + e^-z)`로 0~1 점수를 만든다. 파이프라인의 [`predict_proba` L883](https://github.com/scikit-learn/scikit-learn/blob/1.9.1/sklearn/pipeline.py#L883)이 앞 단계 변환을 먼저 적용하고 [L926](https://github.com/scikit-learn/scikit-learn/blob/1.9.1/sklearn/pipeline.py#L926)에서 모델을 부른다. |
| 모델 저장·불러오기 | joblib 1.6.0 [`dump` L480](https://github.com/joblib/joblib/blob/1.6.0/joblib/numpy_pickle.py#L480), [`load` L680](https://github.com/joblib/joblib/blob/1.6.0/joblib/numpy_pickle.py#L680) | 학습된 파이프라인을 압축한 pickle로 저장하고 불러온다. 설치 파일이 태그 파일과 같음을 확인했다. |

**라이브러리가 하지 않는 일과 팀이 한 일.** `LogisticRegression.predict`는 점수 0.5를 기준으로 나눈다. 팀은 `predict`를 쓰지 않는다. `predict_proba` 점수를 검증 구간에서 고른 기준(A는 0.35)과 비교한다. 그 점수는 학습 자료의 0석 태그 비율에 맞춰진 값이다. 실제 만석 확률로 해석하지 않는다(C 화면도 같은 문구를 표시한다).

## 5. 공식 자전거 수요 예제와 팀 구현의 관계

| 항목 | 공식 예제 (원본) | 팀 구현 (적용·변경) |
| --- | --- | --- |
| 문제 | 다음 1시간 자전거 대여량 (회귀) | 예솔초 도착 시 잔여 좌석 0석 여부 (분류) |
| 자료 | OpenML 44063, 시간 단위 한 시계열 | STEP 4(pandas, A 작업): 운행 × 예측 정류장 18,326행, 사건 1,670행 |
| 과거 정보 특징 | Polars `shift`로 1시간 전 등 지연값과 이동 통계 | 같은 운행의 앞선 다른 정류장 좌석과 변화량, 전날까지의 과거 시간대 만석률 |
| 모델 | `HistGradientBoostingRegressor` | `SimpleImputer` → `StandardScaler` → `LogisticRegression` |
| 검증 분할 | `TimeSeriesSplit(n_splits=3, gap=48)` | 학습 1~6월, 판정 기준 선택 7~8월, 평가 9~10월. 같은 운행은 한 분할에 묶는다. |
| 지표 | MAPE | 만석 놓침, 오경보, F1, 보류 수와 분모 |
| 출력 | 예측값 그래프 | 갱신마다 세 방법의 판정·점수·보류 사유(`GuidanceResult` JSON Lines) |

공통점은 **예측 시점 이후의 정보를 특징과 분할에 섞지 않는다**는 원리 하나다. 예제의 코드와 설정값은 가져오지 않았다. 버스 자료에 그대로 적용하면 생기는 문제(다른 회차의 값이 지연값으로 들어감)는 [b-prediction-plan.md의 작은 재현 입력](b-prediction-plan.md#작은-재현-입력과-개선-확인)에 있다.

## 6. 팀이 직접 추가·통합한 실시간 예측과 판정 보류

라이브러리는 "특징 표를 받아 점수를 내는" 부분만 한다. 실시간 서비스로 만들기 위해 팀이 작성한 부분은 다음과 같다.

| 기능 | 위치 | 동작 |
| --- | --- | --- |
| 갱신마다 새로 판정 | `src/predict.py` `guidance` | A의 STEP 5 갱신 한 건마다 세 방법을 처음부터 판정한다. 직전 판정을 이월하지 않는다. |
| 세 방법 동시 판정 | 같은 함수 | 현재 좌석(B1의 `predict_full`), 과거 시간대 만석률(학습 시 저장한 표), 회귀(`regression_result`) |
| 판정 보류 | `regression_result`, `guidance` | 차량 미선택·운행 불확실(`trip_unconfirmed`), 관측이 120초보다 오래됨(`stale_observation`), 이동 중 좌석을 정차 관측에 연결 못 함(`unknown_current_seats`), 위치 불일치(`position_unknown`), 학습에 없던 정류장·시간대·요일 조합(`outside_training_support`), 과거 표본 5건 미만(`insufficient_history`)이면 판정하지 않는다. 사유를 그대로 C에 넘긴다. |
| 보류 사유 매핑 | `PUBLIC_REASONS`, `public_reason` | A의 내부 사유를 서비스 기준서의 표시 사유로 바꾼다. |
| 0석과 미상 구분 | `predict_full`, `display_vehicle` | 0석은 "현재 관측 만석", 좌석 없음(`null`)은 "좌석 미상"으로 따로 넘긴다. |
| 학습 시점 누수 방지 | `src/train_seat_model.py` `prepare_data` | 과거 만석률은 같은 시간대의 **전날까지** 누계만 쓴다. KST 예측 날짜와 운행일이 다르면 거부한다. |
| 판정 기준 선택 | `_validation_rule` | 7~8월 관측 정답에서 운행마다 가중치 합을 1로 둔 F1이 가장 높은 기준을 고른다. |
| 같은 행 비교 | `src/evaluate_seat_model.py` | 다섯 방법(현재 좌석, 과거 만석률, 회귀 A·D·E)이 모두 판정한 같은 운행·정류장 행만 비교한다. |
| 실측 재생과 사후 대조 | `src/replay_seat_model.py` | 공개 ZIP을 수신 순서대로 재생한다. 이미 내보낸 판정만 첫 예솔초 도착 관측과 대조한다. |

단위 테스트는 `tests/test_train_seat_model.py`, `tests/test_evaluate_seat_model.py`, `tests/test_predict.py`, `tests/test_replay_seat_model.py`에 있다.

## 7. 기준선과 비교한 검증 결과

자세한 표와 해석은 [b2-model-evaluation.md](b2-model-evaluation.md)에 있다. 다섯 방법이 모두 판정한 같은 행으로 비교했다.

| 구간 | 현재 좌석 | 과거 만석률 | 회귀 A (운영) |
| --- | --- | --- | --- |
| 검증 7~8월 · 1,365행 · 만석 5운행 | 적중 0 / 놓침 15 / 오경보 0 | 15 / 0 / 378 | 11 / 4 / 15 (F1 0.537) |
| 평가 9~10월 · 1,185행 · 만석 3운행 | 0 / 13 / 0 | 5 / 8 / 286 | 2 / 11 / 4 (F1 0.211) |
| 12월 3~4일 실측 재생, 직접 관측 11운행(모두 비만석) | 오경보 0 | 오경보 3 | 오경보 0 |

- 회귀 모델은 두 기준선보다 놓침과 오경보의 균형이 낫다. 하지만 평가 구간의 만석이 3운행뿐이라 **성능 향상을 주장하지 않는다.**
- 실측 재생에는 직접 관측된 만석 도착이 없다. 추정 만석 4운행의 경고 시각은 참고 기록으로만 남겼다([b2-model-evaluation.md](b2-model-evaluation.md#참고--실측-추정-만석-4운행의-경고-시각)).

## 8. 라이선스와 출처

| 대상 | 버전 | 라이선스 | 출처 |
| --- | --- | --- | --- |
| scikit-learn | 1.9.1 | BSD 3-Clause, "Copyright (c) 2007-2026 The scikit-learn developers" | [COPYING](https://github.com/scikit-learn/scikit-learn/blob/1.9.1/COPYING) · [LogisticRegression 문서](https://scikit-learn.org/1.9/modules/generated/sklearn.linear_model.LogisticRegression.html) · [Pipeline 문서](https://scikit-learn.org/1.9/modules/generated/sklearn.pipeline.Pipeline.html) |
| 공식 예제 | 1.9.1 태그의 `examples/applications/plot_time_series_lagged_features.py` | scikit-learn과 같음 | [예제 소스](https://github.com/scikit-learn/scikit-learn/blob/1.9.1/examples/applications/plot_time_series_lagged_features.py) · [예제 설명](https://scikit-learn.org/1.9/auto_examples/applications/plot_time_series_lagged_features.html) |
| joblib | 1.6.0 | BSD 3-Clause, "Copyright (c) 2008-2021, The joblib developers" | [LICENSE.txt](https://github.com/joblib/joblib/blob/1.6.0/LICENSE.txt) |
| pandas | 2.3.3 (모델 파일 생성 시 2.2.3) | BSD 3-Clause | [b-prediction-plan.md](b-prediction-plan.md)의 출처 표 |
| 버스 실측 자료 | 경기도 버스위치정보 조회 API | 공공데이터포털 이용허락범위 "제한 없음" 표시 | [data/live_validation/README.md](../data/live_validation/README.md) |

numpy·SciPy의 라이선스 원문은 이번에 확인하지 않았다.

## 확인하지 못한 것

- 교수님 공식 안내 PDF, 질의응답 메모(`references/professor_notes.md`), 제출 제안서 원문은 이 작업 환경에 없다. 평가 기준과 제안서 약속은 [b-prediction-plan.md §1](b-prediction-plan.md)의 인용으로만 확인했다.
- §2의 대안 모델은 실행해 비교하지 않았다.
- scikit-learn 원본 단위 테스트는 실행하지 않았다.
