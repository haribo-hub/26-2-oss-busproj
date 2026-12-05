# A·B·C 연동 인계

서비스 동작과 제안 필드의 정의는 [서비스 설계의 공통 입출력](service-design.md#모듈-간-입출력-제안)을 따른다. 이 문서는 기존 자료를 변환하는 지점과 합동 검증 사례를 정리한다. 새 필드와 변환 경계는 구현 전 검토안이다.

## A에서 B로

| 기존 입력 | 연동 시 확인할 일 |
| --- | --- |
| GBIS 위치 응답 · [수집 PR #8](https://github.com/leseok/26-2-oss-busproj/pull/8) | `vehId`, `routeId`, `stationId`는 내부 문자열 ID로 변환한다. `stationSeq`·`stateCd`·`remainSeatCnt`를 공통 관측의 순번·상태·좌석으로 옮긴다. 원본 수신 시각과 서버 시각을 보존하며 `-1`과 누락은 `null`로 전달한다. 차량 전체를 담은 응답에서 운행과 다음 대상을 선택한 결과를 B에 넘긴다. |
| [STEP 4 특징 CSV와 STEP 2 사건 CSV](https://github.com/leseok/26-2-oss-busproj/blob/d8a493cad7f1b97cc03dc915e88727d197d6f873/data/processed/6002/step4_2026/README.md) | STEP 4의 `prediction_station_seq`는 기록표 출발 시점의 지점이다. 실시간 이동 중 구간의 다음 정차 지점으로 그대로 옮기지 않는다. `feature_observed_at`·`previous_observed_at`과 실시간 관측 수신 시각의 의미 차이를 검사한다. CSV 빈칸은 결측으로 읽고, 공통 모델의 특징 이름·단위·순서를 맞춘다. B는 과거 시간대 비율과 표본 수를 예측 시점 기준으로 붙인다. |
| [공개 실측 ZIP](https://github.com/leseok/26-2-oss-busproj/blob/39e3282/data/live_validation/README.md) | 재생 입력은 위치 원본 JSON과 경유정류소 자료를 쓴다. `stop_seats.csv`는 대조용이다. 좌석 첫 유효값과 첫 상태 수신 시각이 다를 수 있으므로 평가 정답은 원본 수신 순서와 상태로 확인한다. A·B는 대상 운행과 직접 도착 근거를 별도 확인한다. |

로컬 STEP 5 초안 `src/live_bus_features.py`는 `prediction_time`, `selected_vehicle`, `features`, `training_rows`, `hold_reason`, `model_input`을 내보낸다. 연동할 때 `prediction_time`을 공통 `as_of`에 대응시키고 `selected_vehicle`의 수신 시각·좌석과 별도 `features`를 사용한다. 원본 표시 좌석과 모형에 쓸 수 있는 좌석은 다를 수 있다. 예를 들어 이동 중의 새 좌석을 앞선 정차 관측과 연결할 수 없으면 초안은 `unattributed_moving_seats`로 보류한다. 현재 초안의 ETA 없는 차량 동률 처리, 지원 표본의 최소 기준, 모델 보류 사유와 전체 안내 보류 사유의 매핑을 A·B·C가 검토한다. 기존 초안의 필드 이름은 이 문서 정비에서 변경하지 않았다.

B1 CLI용 변환은 별도로 둔다. 내부 `station_seq`, `state_cd`, `received_at`은 B1의 `station_sequence`, `stateCd`, `observed_at`으로 매핑한다. 첫 12번 출발 행의 좌석이 빠졌으면 그 값을 유지한다. `arrival_verified`는 A·B가 근거를 확인한 사후 입력에만 설정한다. [B1 코드와 CLI](https://github.com/leseok/26-2-oss-busproj/blob/39e3282/README.md#b--현재-좌석-기준선-평가)

## B에서 C로

현재 루트 `app.js`는 `READY/PENDING`, `predicted_seats`, 가상 시각과 정류장 선택을 사용한다. C는 이 표시 흐름을 공통 결과로 연결하는 변환을 준비한다. 예솔초 화면에는 현재 차량·위치·잔여 좌석, 원본 수신 시각, 기준선 또는 모델의 판정·보류·출처를 표시한다. 좌석 미상은 `0석`과 구별하고 수신 시각이 없으면 미상으로 표시한다. 기준선과 모델 점수를 예측 잔여 좌석으로 변환하지 않는다. 실측 재생은 실시간과 구별하고, 시험용 가상 값·가상 성능 수치가 일반 안내에 섞이지 않게 한다. [C 작업 Issue #3](https://github.com/leseok/26-2-oss-busproj/issues/3) · [현재 웹 코드](https://github.com/leseok/26-2-oss-busproj/blob/39e3282/app.js)

## 합동 검증

| 입력 또는 상황 | 확인할 결과 |
| --- | --- |
| 선두 차량의 좌석 미상, 뒤 차량의 좌석 유효 | 선두 차량을 유지하고 좌석·예측 보류를 표시한다. |
| 같은 위치의 새 좌석, 이동 중 관측, 동일 응답 재수신 | 새 관측마다 갱신한다. 이동 중에도 구간과 지원 여부를 확인한다. 동일 응답은 중복 결과를 내지 않는다. |
| 같은 차량이 13번 도착 또는 확인된 이후 순번으로 진행 | 다음 접근 차량 상태가 이전 판정을 교체한다. 직접 도착 상태가 없었던 통과는 사후 정답 미관측으로 남는다. |
| 차량 순서가 모호하거나 조회가 실패·만료 | 이유를 표시하고 마지막 판정을 현재 위험으로 표시하지 않는다. 늦게 들어온 이전 차량 결과도 표시하지 않는다. |
| 원본에 0석·양수·누락, 학습 지원 없는 위치 | 0과 누락을 구분한다. 위치나 관측 상태가 지원 밖이면 공통 모델은 보류하고 사용 가능한 현재 정보는 표시한다. |
| STEP 4 학습 데이터와 12월 3~4일 재생 | A와 D의 입력·학습 조건·평가 분모를 기록한다. 재생 데이터를 학습·모델 선택에 사용하지 않고, 도착 정답을 예측 뒤에 대조한다. |

A는 익명화한 실측 예시와 상태별 가상 입력을 준비하고, B는 같은 예시의 세 방법 출력을 준비한다. C는 실제 결과 객체로 전환·보류를 재현한다. 한 사람이 Ubuntu에서 동일 커밋으로 모델 학습과 3~5분 웹 데모를 실행하고 다른 팀원이 결과를 확인한다. 아직 없는 실행 경로나 결과는 PR에 구현·검증 예정이라고 표시한다.
