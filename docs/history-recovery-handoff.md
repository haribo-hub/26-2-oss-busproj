# B 담당자 인계 · 6002번 A12 v2

A12 v2의 원본 복원 작업을 마쳤다. B의 비교 실험에 필요한 최종 CSV는 [a12_b_2026](../data/processed/6002/a12_b_2026/)에 버전 관리한다. 6002번 강남행 예솔초 도착을 기준으로 학습은 1~6월, 검증은 7~8월, 평가는 9~10월이다. 한 운행의 여러 시점은 같은 분할에 속한다. 과거 입력의 기록 시각을 가용 시각으로 가정했으며, 운영 적용 시에는 API 수신 시각을 기준으로 확인한다. [경기도 원자료 및 이용 조건](https://www.data.go.kr/data/15178764/fileData.do)

## 좌석 방식과 라벨 선택

| 비교 선택 | 입력 또는 정답 열 | 행 선택 |
| --- | --- | --- |
| 단순 ffill | `seats_ffill` | 같은 운행의 실제 현재 태그를 우선하고, 없으면 기준 시각까지의 최근 이전 태그 사용 |
| 경유 후 좌석 추정 | `seats_after_stop` | 실제 출발에서 경유 추정값이 제공되면 사용하고, 그 외 행은 `seats_ffill` 유지 |
| 직접 라벨로 학습 | `label_observed` | `eligible_train_observed=True` |
| 직접 + 추정 라벨로 학습 | `label_train_observed_or_inferred` | `eligible_train_observed_or_inferred=True` |
| 추정 라벨 행만 확인 | `label_train_inferred` | 학습 분할에서 라벨이 있는 행. 좌석 사용 여부는 `seats_ffill` 결측으로 확인 |
| 검증·평가 | `label_eval_observed` | `validation`·`test`의 직접 목표 태그만 사용. 미확인 사건은 공란 |

두 좌석 열의 입력 가용 행은 같다. 좌석 추정 방식과 라벨 방식을 독립적으로 고르면 2×2 비교가 가능하다. 각 방식에서 직접 라벨만 선택하면 5,586행·825운행, 직접+추정 라벨을 선택하면 5,655행·841운행이다. 추정 양성 중 좌석 입력이 있는 것은 69행·16운행이다. 직접 0석, 이전 실제 태그에서 이어받은 0석, 결측값은 숫자와 출처로 구분한다. 추정 라벨은 같은 운행의 마지막 유효 0석 태그와 목표 태그 미관측을 근거로 만들었다. v2의 선택형 경유 추정값은 라벨에 영향을 주지 않는다.

작업 브랜치를 받은 후 저장소 루트에서 실행한다. 좌석 열 또는 라벨 조건을 바꾸되 같은 행과 나머지 입력 열을 유지한다.

```python
import pandas as pd

rows = pd.read_csv("data/processed/6002/a12_b_2026/b_inputs.csv", low_memory=False)
seat_column = "seats_ffill"  # 또는 "seats_after_stop"
label_column, eligible = "label_observed", "eligible_train_observed"
# 관측+추정 비교
# label_column, eligible = "label_train_observed_or_inferred", "eligible_train_observed_or_inferred"
sample = rows.loc[rows[eligible]]
X = sample[[seat_column, "stops_left", "v2_observation_age_seconds", "v2_stop_gap"]]
y = sample[label_column].astype("Int64")
print(len(X), sample["event_id"].nunique(), y.value_counts().sort_index().to_dict())
```

## 평가에서 확인한 한계

9~10월 카드 태그를 가린 중간 정류장 549행에서 실제 0석은 **7행**이었다. 단순 ffill과 경유 후 추정 모두 그 7행을 양수로 복원했다. `observed_zero_misses.csv`에 관측 0석과 두 방식의 추정값을 나란히 넣었다. 단순 ffill은 앞 정류장 양수값을 유지하고, 경유 추정은 양수 앵커에서 시작한 값에 1석 하한을 적용한다. 경유 후 정확 일치율이 0%에서 12.57%로, MAE가 6.58석에서 3.07석으로 개선됐지만 이 가림 표본에서 두 방식의 실제 0석 재현은 각각 **0/7**이다. 예솔초 만석 예측 성능은 B가 직접 목표 라벨로 별도 평가한다.

| 평가에서 좌석을 확보하지 못한 원인 | 행 |
| --- | ---: |
| 회차의 첫 기록 위치보다 앞선 후보 | 935 |
| 기준 시각까지 연결할 첫 태그가 없었던 후보 | 500 |
| 동일 회차를 특정할 수 없었던 후보 | 108 |
| 실제 정차를 확인할 시각·태그가 없었던 후보 | 8 |
| 합계 | **1,551** |

평가 후보 3,663행 중 2,112행에 좌석 입력이 있다. 위 1,551행에는 원본 시각과 식별 상태를 남겼다. 이 중 8행의 사용 가능한 부분 입력은 같은 회차의 앞선 실제 위치에서 얻은 좌석이다. 예를 들어 9월 8일 41열의 순번 10은 도착·출발 기록이 없었지만, 같은 회차의 순번 9에서 34석이 확인됐다. 해당 좌석은 순번 9의 실제 시점으로 전달한다.

## CSV 사전

| 파일 | 키와 내용 |
| --- | --- |
| `b_inputs.csv` | `event_id, prediction_station_seq`가 유일한 고정 후보 18,326행. `snapshot_id`는 실제 시점에 연결된 행에만 있다. |
| `evaluation_missing_seats.csv` | 평가 미확보 키 1,551개와 배타적 원인, 중첩 시각·위치 증거. `next_recorded_arrival_audit_only`와 `first_later_linked_tag_audit_only_at`는 원인 확인에만 사용한다. |
| `partial_inputs.csv` | `partial_existing_snapshot_id`가 유일한 실제 위치 18개. 평가 8개를 포함한다. `partial_evidence_at`, `partial_last_known_position`, `partial_last_valid_seats` 순서로 근거를 확인한다. 미확보 표의 같은 ID와 연결한다. |
| `observed_zero_misses.csv` | 평가 가림의 실제 0석 7행과 두 방식의 양수 복원값. |
| `SHA256SUMS` | 공개 CSV 4개의 SHA-256. |

`b_inputs.csv`에서 좌석·라벨·정류장·경과 초는 결측을 허용하는 정수, `prediction_time`과 `*_at` 계열은 시각 또는 공란, `eligible_*`와 `after_stop_estimate_available`은 불리언이다. 시각은 한국시간 오프셋을 포함한다. `v2_last_direct_tag_at`, `v2_last_direct_station_seq`, `v2_recovery_known_at`은 마지막 직접 근거와 그 근거를 쓸 수 있던 기준 시각이다. `v2_seat_source`는 직접 태그, 전방 채움, 추가로 연결한 직접 또는 앞 태그를 알려준다. `observed_seat_delta`는 서로 다른 지점의 v1 직접 관측 쌍을 보존한 열로, 좌석 추정값을 사용해 새로 계산하지 않았다. `after_stop_estimate_available`은 출발에서 사용할 경유 추정 열이 있는지 표시한다. 추정값이 ffill과 같은 행도 있다.

학습 및 평가 시 `event_id`는 운행 단위 분리와 집계에 쓴다. 정답·적격 여부·감사 표의 사후 사건은 입력 특징에서 제외한다. 공개 가공물의 출처는 경기도 「좌석형 시내버스의 정류소별 운행 시간 및 잔여 좌석 이력」(2026, 공공누리 제1유형)이다. 팀이 시간 기준 연결, 좌석 결측 처리 및 학습 표 구성을 추가했다. 공개 CSV에는 원본 ZIP, 수집 응답, 차량번호·차량 ID·차량 가명, 수업 자료와 모델 파일을 넣지 않았다. 경기도 경유 정류소 조회는 순번 확인에 사용했다.

## 체크섬 확인과 재현

학습은 Git에서 받은 CSV로 시작한다. 저장소 루트에서 체크섬을 확인한다.

```bash
(cd data/processed/6002/a12_b_2026 && shasum -a 256 -c SHA256SUMS)
```

다시 가공하려면 가상환경과 `requirements-model.txt`, 경기도 카드 태그·운행기록표 원본 ZIP 두 개가 필요하다. 기존 v2 출력이 있으면 내보내기 단계부터 실행한다. 가공기는 새 출력 디렉터리를 받는다.

```bash
station_tmp=$(mktemp -d)
unzip -q data/live_validation/2026-12-03.zip -d "$station_tmp"
python -m src.history_recovery --archives "$HOME/Downloads" --stations-day "$station_tmp/2026-12-03"
python -m src.history_recovery_followup --archives "$HOME/Downloads" --stations-day "$station_tmp/2026-12-03"
python -m src.export_a12_handoff --input data/processed/6002/history_recovery_v2_2026_local \
  --output data/processed/6002/a12_b_handoff_local
for name in b_inputs.csv evaluation_missing_seats.csv partial_inputs.csv observed_zero_misses.csv; do
  cmp "data/processed/6002/a12_b_2026/$name" "data/processed/6002/a12_b_handoff_local/$name"
done
python -m unittest discover -s tests -v
```

`src.history_recovery`는 저장소에 버전 관리된 STEP 4와 STEP 4 Trends를 기본 대조 기준으로 사용한다. 원본 데이터 가공 이력과 시각창 설정은 저장소의 `docs/history-recovery.md` 및 `docs/history-recovery-v2.md`에 있다. 내보내기 과정에서만 쓰는 전체 가림 CSV와 집계 JSON은 로컬 가공 경로에 생성한다. 코드 검토 브랜치는 `feat/a12/history-recovery`, 바탕 커밋은 `a216309`이다.
