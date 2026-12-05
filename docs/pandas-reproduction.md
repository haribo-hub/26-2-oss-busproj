# pandas 공식 예제 재현과 6002번 과거 데이터 가공

## pandas 선정 이유와 대안

같은 6002번 운행에서도 정류장별 카드 태그 시각과 운행기록표의 출발 시각은 다르다. 필요한 연산은 정류장별 출발 시각까지 확인된 마지막 유효 태그를 찾고, 관측된 0석과 빈칸을 함께 보존하는 것이다. pandas를 선택한 이유는 시간 기준 결합, 결측이 있는 정수 열, 결과 키 검사를 같은 표에서 처리할 수 있기 때문이다.

| 방법 | 팀 작업에 적용할 때의 차이 |
| --- | --- |
| pandas `merge_asof` | 회차·예측 지점별 시점 결합을 두 번 수행하고, 결과를 `Int64` 좌석 열과 키 유일성 검사에 연결한다. 공식 거래·호가 예제와 팀의 회귀 테스트로 각각 동작을 확인했다. [시간 결합 문서](https://pandas.pydata.org/pandas-docs/version/2.2.3/reference/api/pandas.merge_asof.html) |
| Polars `join_asof` | 그룹과 정렬된 시각으로 이전 값을 찾는 결합을 지원한다. 이 가공기를 Polars로 옮기려면 키별 정렬, 결측 표현, 기존 CSV의 값 보존을 다시 확인해야 한다. [Polars 시간 결합 문서](https://docs.pola.rs/api/python/stable/reference/dataframe/api/polars.DataFrame.join_asof.html) |
| Python 표준 라이브러리 | 현재도 ZIP·CSV 읽기에 사용한다. 같은 일을 이 방식으로 이어 가면 시각이 같은 경우와 결측을 포함한 그룹별 최근 관측 탐색, 결과 키 검사를 팀 코드에서 직접 구현해야 한다. [팀의 원본 읽기 코드](https://github.com/leseok/26-2-oss-busproj/blob/d8a493cad7f1b97cc03dc915e88727d197d6f873/src/prepare_bus_history.py#L315-L353) |

비교 기준은 가공에 필요한 기능과 팀이 검증해야 하는 구현 범위다.

## 공식 예제 실행

macOS 27.2.1 arm64의 번들 Python 3.12.14, pandas 2.2.3, NumPy 2.3.5에서 실행했다. 로컬 VMware Fusion의 `vmrun -T fusion list`가 시작 오류를 반환해 Ubuntu에서는 실행하지 못했다. Ubuntu에서는 README의 가상환경을 활성화한 뒤 같은 명령을 사용한다.

설치된 pandas 2.2.3에서 함수의 원본 docstring을 읽고 그대로 실행했다. 아래 명령은 두 함수의 예제를 실행하고 거래·호가 예제의 세 결과를 출력한다.

~~~bash
python - <<'PY'
import doctest
import platform
import numpy as np
import pandas as pd
from pandas.core.groupby.generic import DataFrameGroupBy

print(platform.platform(), platform.python_version(), pd.__version__, np.__version__)
for function in (pd.merge_asof, DataFrameGroupBy.ffill):
    test = doctest.DocTestParser().get_doctest(
        function.__doc__, {"pd": pd, "np": np}, function.__qualname__, "pandas", 0,
    )
    runner = doctest.DocTestRunner(optionflags=doctest.NORMALIZE_WHITESPACE)
    runner.run(test, clear_globs=False)
    if runner.summarize(verbose=True).failed:
        raise SystemExit(1)
    if function is pd.merge_asof:
        trades, quotes = test.globs["trades"], test.globs["quotes"]
        for parameters in (
            {},
            {"tolerance": pd.Timedelta("2ms")},
            {"tolerance": pd.Timedelta("10ms"), "allow_exact_matches": False},
        ):
            print(pd.merge_asof(trades, quotes, on="time", by="ticker", **parameters))
PY
~~~

| 공식 예제 | 실행 결과 |
| --- | --- |
| `merge_asof` | 총 20개 예제 검사 통과. 거래·호가 예제에서 기본 연결은 5행 중 4행, 2ms 제한은 3행, 10ms 제한과 동일 시각 제외를 함께 적용하면 1행에 호가가 연결됐다. |
| `GroupBy.ffill` | 총 9개 예제 검사 통과. 예제의 두 번째 그룹에서 첫 A 빈칸은 유지됐고, 후반 A 빈칸은 3으로 채워졌다. `limit=1`은 연속 빈칸 중 첫 칸만 채웠다. |

처음에는 `merge_asof`의 마지막 표에서 숫자 열 정렬 공백이 달랐다. 표시 공백을 정규화해 원래 값과 행을 비교했다. `ffill` 단독 실행에서 공식 예제의 `np`를 넘기지 않아 발생한 이름 오류는 NumPy를 예제 네임스페이스에 추가해 해결했다. 예제 본문을 수정하지 않았다. [거래·호가 예제](https://pandas.pydata.org/pandas-docs/version/2.2.3/reference/api/pandas.merge_asof.html) · [GroupBy.ffill 예제](https://pandas.pydata.org/pandas-docs/version/2.2.3/reference/api/pandas.core.groupby.DataFrameGroupBy.ffill.html)

## 라이브러리와 팀 코드의 역할

아래 연결은 pandas **v2.2.3**과 PR #16의 **STEP 4 `d8a493c`** 기준이다. 라이선스는 BSD 3-Clause다. [pandas 원본과 라이선스](https://github.com/pandas-dev/pandas/blob/v2.2.3/LICENSE) · [팀의 `build_features()`](https://github.com/leseok/26-2-oss-busproj/blob/d8a493cad7f1b97cc03dc915e88727d197d6f873/src/prepare_bus_history.py#L272-L312)

| pandas 원본 모듈 | 팀 코드와 연결되는 지점 |
| --- | --- |
| `pandas/core/reshape/merge.py`, `pandas/_libs/join.pyx` | 앞 파일은 `merge_asof` API와 결합 조건을, 뒤 파일은 실제 매칭 연산을 구현한다. 팀의 `build_features()`는 `merge_asof`를 두 번 호출한 뒤 `DataFrame.merge(how="left", validate="one_to_one")`로 전체 후보 행에 결과를 붙인다. 이때 두 표의 회차·예측 지점 키가 각각 유일한지 검사한다. [병합 API 소스](https://github.com/pandas-dev/pandas/blob/v2.2.3/pandas/core/reshape/merge.py) · [하위 결합 연산](https://github.com/pandas-dev/pandas/blob/v2.2.3/pandas/_libs/join.pyx) |
| `pandas/core/arrays/integer.py` | 결측을 허용하는 정수 배열을 정의한다. `build_features()`는 현재·이전 좌석을 `Int64`로 변환해 정수 0과 결측을 구분하고 두 값이 있을 때 좌석 변화량을 계산한다. [결측 정수 소스](https://github.com/pandas-dev/pandas/blob/v2.2.3/pandas/core/arrays/integer.py) |
| `pandas/core/groupby/`, `pandas/tests/reshape/merge/` | 그룹 단위 집계와 값 전파, 시간 결합 테스트의 위치다. 팀 가공기는 결과 집계에 `groupby()`를 사용하고, `GroupBy.ffill` 공식 예제로 값 전파의 의미를 확인했다. [그룹 연산 소스](https://github.com/pandas-dev/pandas/blob/v2.2.3/pandas/core/groupby/groupby.py) · [시간 결합 원본 테스트](https://github.com/pandas-dev/pandas/blob/v2.2.3/pandas/tests/reshape/merge/test_merge_asof.py) |

### `merge_asof`에 전달하는 회차·정류장·시점 조건

거래·호가 예제에서 왼쪽의 거래 한 건에 같은 종목의 마지막 호가를 붙인다. 기본값인 `direction="backward"`와 `allow_exact_matches=True`는 정렬된 오른쪽 표에서 왼쪽 시각과 **같거나 그보다 이른** 시각 중 가장 늦은 행을 선택한다. `by`에 지정한 그룹 키도 일치해야 하며 후보가 없으면 왼쪽 행에 빈칸이 남는다. [pandas 동작 명세](https://pandas.pydata.org/pandas-docs/version/2.2.3/reference/api/pandas.merge_asof.html)

1. **회차 확인.** `snapshot_records()`는 6002번 강남행 운행기록표의 출발 시각을 기준으로 `DayEvidence.vehicle_at()`을 호출한다. 현재 지점까지의 정류장 중 정류장 ID·순번·정차 시간창이 맞는 두 곳 이상에서 근거가 쌓인 차량 후보가 한 대여야 한다. `event_id`는 기록표 파일명과 운행 열로 회차를 식별한다. 후보가 불명확하거나 다른 회차와 태그가 경합하면 해당 근거는 입력에서 빠진다. [운행·정차 근거 코드](https://github.com/leseok/26-2-oss-busproj/blob/d8a493cad7f1b97cc03dc915e88727d197d6f873/src/audit_bus_history.py#L140-L208)
2. **정류장 조건.** `build_features()`는 `by=["event_id", "prediction_station_seq"]`로 묶는다. 첫 번째 결합에는 예측 지점과 같은 순번의 유효 태그를, 두 번째 결합에는 같은 회차에서 순번이 더 앞선 실제 정차 지점의 유효 태그를 넣는다. 각각 `current_seats`와 `previous_seats`가 된다. [팀의 두 시점 결합](https://github.com/leseok/26-2-oss-busproj/blob/d8a493cad7f1b97cc03dc915e88727d197d6f873/src/prepare_bus_history.py#L272-L300)
3. **시점 조건.** 왼쪽은 운행기록표의 출발 시각 `prediction_time`, 오른쪽은 유효 태그의 관측 시각이다. 양쪽을 KST 시각으로 정리하고 시각순으로 정렬한 뒤 결합한다. 앞 단계에서도 해당 정류장의 도착~출발 구간과 예측 시각까지의 태그만 넘긴다. 출발 시각이 비거나 목표 도착 시각과 같거나 늦으면 입력 시각을 비워 두며, 마지막 왼쪽 결합에서 후보 행은 보존한다. [예측 시점 생성과 결과 결합](https://github.com/leseok/26-2-oss-busproj/blob/d8a493cad7f1b97cc03dc915e88727d197d6f873/src/prepare_bus_history.py#L242-L312)

### 대표 회귀 사례 · 11번 현재 좌석 미관측

기존 `test_delta_uses_last_earlier_stop_without_filling_current`의 가상 운행에서 **10번 창의고의 마지막 태그는 3석**, **11번 한신더휴의 현재 태그는 미관측**이다. 같은 회차의 정류장별 현재 좌석 열에 `GroupBy.ffill`을 적용한다고 가정하면 10번의 3석이 11번의 현재값으로 들어간다. 그 값으로 변화량을 계산하면 `3 - 3 = 0`이 되어, 두 지점 사이의 좌석 변화까지 확인한 것처럼 보인다. [기존 회귀 테스트](https://github.com/leseok/26-2-oss-busproj/blob/d8a493cad7f1b97cc03dc915e88727d197d6f873/tests/test_prepare_bus_history.py#L151-L168) · [pandas 값 전파 동작](https://pandas.pydata.org/pandas-docs/version/2.2.3/reference/api/pandas.core.groupby.DataFrameGroupBy.ffill.html)

팀의 `build_features()`는 11번 행의 `current_seats`와 `seat_delta`를 빈칸으로 유지하고, `previous_seats=3`과 `previous_station_seq=10`을 보존한다. 두 열을 분리하면 **현재 판정에 필요한 관측의 유무**와 **변화량 계산에 쓸 수 있는 이전 근거**를 함께 표현할 수 있다. 이전 관측 시각을 이용해 계산한 경과 시간 **70초**도 기존 테스트가 확인했으며, 이 시간은 이전 관측의 나이를 나타낸다. [팀의 결합·변화량·경과 시간 계산](https://github.com/leseok/26-2-oss-busproj/blob/d8a493cad7f1b97cc03dc915e88727d197d6f873/src/prepare_bus_history.py#L283-L312)

1. **학습 입력 검증.** B2는 pandas 특징 CSV의 두 좌석 열에서 `-1`을 결측으로 정리하고, 두 값의 차이를 다시 계산한다. `fit_models()`는 유효한 `current_seats`가 있는 행을 먼저 고른 뒤 scikit-learn 파이프라인의 `fit()`을 호출한다. 따라서 이 가상 사례와 같은 행은 현재 좌석을 중앙값으로 채워 학습에 들어갈 여지가 없다. [B2 특징 검증](https://github.com/leseok/26-2-oss-busproj/blob/a627cfb/src/train_seat_model.py#L91-L119) · [학습 행 선별과 파이프라인](https://github.com/leseok/26-2-oss-busproj/blob/a627cfb/src/train_seat_model.py#L183-L213)
2. **API 재생의 판정 보류.** 재생 경로에서는 STEP 5가 API 관측에서 현재·이전 좌석을 별도로 만들고 B2에 전달한다. 차량은 선택됐으나 현재 좌석 관측이 없는 경우, B2의 가상 입력 테스트는 현재 좌석 기준선과 로지스틱 회귀가 `unknown_current_seats`로 보류되는 것을 확인했다. 회귀 입력 검사는 `predict_proba()`보다 앞에 있고, `abstain()`은 판정과 점수를 `null`로 반환한다. 과거 시간대 기준선은 그 시간대의 자료로 별도 판단한다. [STEP 5 입력 생성](https://github.com/leseok/26-2-oss-busproj/blob/c741388f918a4e09604db64aabe095c6853f0492/src/live_bus_features.py#L382-L423) · [B2 판정·응답 코드](https://github.com/leseok/26-2-oss-busproj/blob/a627cfb/src/predict.py#L75-L159) · [B2 결측 테스트](https://github.com/leseok/26-2-oss-busproj/blob/a627cfb/tests/test_predict.py#L92-L99)
3. **사용자 안내.** 재생기는 B2 결과를 JSONL에 기록한다. 웹은 선택 차량의 좌석이 `null`이면 **좌석 미상**, 관측값이 0이면 **0석**을 표시한다. 이 사유로 보류된 카드에는 **보류**와 현재 좌석 정보가 미상이라는 설명이 표시되고, 점수 칸에는 대시가 표시된다. [재생 결과 전달 코드](https://github.com/leseok/26-2-oss-busproj/blob/a627cfb/src/replay_seat_model.py#L143-L157) · [웹 좌석 표시](https://github.com/leseok/26-2-oss-busproj/blob/1de2028af5adc5710cdaf71cb10fb115f7dec3a0/app.js#L233-L249) · [웹 보류 사유](https://github.com/leseok/26-2-oss-busproj/blob/1de2028af5adc5710cdaf71cb10fb115f7dec3a0/app.js#L4-L15) · [판정 카드와 점수 표시](https://github.com/leseok/26-2-oss-busproj/blob/1de2028af5adc5710cdaf71cb10fb115f7dec3a0/app.js#L272-L306)

이 사례의 팀 기여는 **pandas에서 보존한 관측의 의미를 모델 실행 조건과 화면 안내까지 이어 준 것**이다. 기존 근거는 PR #16의 가공 회귀 테스트, B2의 가상 보류 테스트와 Ubuntu 테스트 50개 통과, 웹에서 실측 판정 384건 로드 기록이다. 웹 리뷰에 따르면 그 실측 파일에서 선택 차량의 현재 좌석이 미상인 갱신은 0건이었다. 따라서 위 11번 사례의 근거는 가공·판정 테스트와 표시 코드이며, 384건은 실제 기록의 웹 연동을 확인한 범위다. [PR #16 검증](https://github.com/leseok/26-2-oss-busproj/pull/16) · [B2 Ubuntu 기록](https://github.com/leseok/26-2-oss-busproj/blob/a627cfb/docs/b2-model-evaluation.md#ubuntu-재현) · [웹 리뷰](https://github.com/leseok/26-2-oss-busproj/pull/23#pullrequestreview-6202035177) · [웹 수정 후 재생 확인](https://github.com/leseok/26-2-oss-busproj/pull/25)

## 데이터 가공과 B 인계

1. 기존 ZIP 파서와 정류장·시간·차량 연결을 사용해 2026년 1~10월 월~금 07:00 이상 09:00 미만(KST) 6002번 예솔초 도착 회차를 읽는다.
2. 목표 도착·출발 시각 일부가 없으면 확인된 목표 시각과 인접 정류장 시각으로 범위를 좁힌다. 앞선 두 곳의 일치 근거와 후보 회차의 유일성을 확인한 뒤 실제 태그를 연결한다. 도착 시각이 비어 있고 보조 구간 전체가 오전 범위에 들어오는 복구 행은 `core_arrival_window=False`로 보존한다.
3. 관측 태그가 없는 기본 범위에서 B·C·D 후보를 계산한다. B는 직전 베라체가 0석이고 같은 회차의 이후 신안2차도 0석, C는 베라체의 마지막 유효 좌석이 0석, D는 예솔초 전 마지막 유효 좌석이 0석이다. C·D는 정차 시간이나 신안2차 관측 유무와 관계없이 평가한다. 0석 이후 새 양수가 확인되면 이전 0석 관측의 유지 가정이 끝난다.
4. 최초 가공은 10~12번 출발 시점을 사용했다. STEP 4는 실제 경유정류소 응답에서 예솔초 이전 실제 정차 지점을 골라 같은 방식을 적용한다. 예측 지점 하나마다 회차와 당시의 좌석 근거를 확인하고, 남은 정차 지점 수는 경유·미정차 지점을 건너뛰어 예솔초까지 센다. [STEP 4 후보 지점 생성 코드](https://github.com/leseok/26-2-oss-busproj/blob/d8a493cad7f1b97cc03dc915e88727d197d6f873/src/prepare_bus_history.py#L315-L353)

사건 표의 `tag_full_label`과 `inferred_full`을 합치기 전에 `train_a/b/c/d` 중 비교할 조건을 먼저 선택한다. `candidate_b/c/d`는 어느 기간에서든 후보 근거를 보여주기 때문에 학습 여부에는 `train_*`를 사용한다. `eval_observed`인 행에서 관측 태그만 채점한다. 전·후 관측과 추정 근거는 사건 표에 둔다.

| B가 읽을 입력 | 값의 의미 |
| --- | --- |
| `current_seats` | 그 출발 시각까지 해당 정류장에서 마지막으로 관측한 태그 좌석 |
| `previous_seats`, `previous_station_seq`, `previous_observed_at` | 같은 회차의 앞 정차 지점에서 확인한 마지막 유효 좌석과 그 위치·시각 |
| `seat_delta` | 현재 좌석에서 더 앞 정류장의 마지막 유효 좌석을 뺀 값 |
| `stops_left`, `time_bucket`, `weekday` | 예솔초까지 남은 정차 지점 수, 출발 시각의 KST 30분 구간과 요일 |
| `seat_observation_age_seconds` | 예측 시각과 확인된 좌석 관측 시각의 차이 |
| `event_id`, `split`, `prediction_station_seq` | 라벨 연결, 날짜 분할, 지점별 비교에 사용 |

과거 시간대 만석률은 B가 관측 태그의 학습 자료로 계산한다. 12번의 과거 태그는 기록표 출발까지의 마지막 태그이고 B1의 기준은 실시간 API의 첫 출발 응답이다. 같은 회차의 모든 행은 같은 날짜 분할에 두고, 운행 수와 입력 행 수를 함께 보고한다. 입력이 없는 행은 보류 분모에 남긴다.

## 2026년 1~10월 원본 가공 결과

다음은 최초 세 지점 가공과 예솔초 태그 보조 연결의 기록이다. 전체 접근 지점 확장의 전후 비교는 아래 STEP 4 검증에 있다.

기존 정차 구간을 그대로 적용하면 기본 범위 1,666회에서 0석 28회, 양수 1,325회, 미연결 313회를 재현했다. 보조 연결로 양수 태그 5회를 복구했다. 도착 시각을 확인한 기본 범위에서 1회, 도착 시각이 비어 별도 보존한 운행에서 4회다.

| 시기 | 기본 운행 | 관측 0석 | 관측 양수 | B 후보 | C 후보 | D 후보 | D 적용 후 보류 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1~6월 | 993 | 20 | 805 | 1 | 9 | 14 | 154 |
| 7~8월 | 340 | 5 | 288 | 0 | 2 | 5 | 42 |
| 9~10월 | 333 | 3 | 233 | 0 | 7 | 21 | 76 |
| 합계 | 1,666 | 28 | 1,326 | 1 | 18 | 40 | 272 |

D 후보의 마지막 0석 관측은 12번 18회, 11번 21회, 10번 1회였다. 예솔초까지 실제 정차 지점 수로는 직전 18회, 2~4개 전 22회, 5개 이상 전 0회다. 이 40회에서 마지막 0석 이후 예솔초 전까지 좌석을 관측한 중간 정류장이 없었다. 각 회차의 연속 0석 관측은 한 건이었다. 마지막 0석부터 예솔초 도착까지 146~499초였다. 신안2차는 같은 회차의 0석이 확인된 1회와 미관측 39회였다.

예솔초 전의 같은 회차에서 0석 다음 양수가 기록된 사례는 기본 범위에서 발견하지 못했다. 예솔초 이후에는 6월 16일 08:46:18 예솔초 0석과 08:49:19 신안2차 1석이 같은 회차로 연결된 사례가 1회 있었다. 이후 상태가 달라질 수 있으며, 중간 관측이 없는 운행의 만석 유지와 모델 성능은 이번 결과로 검증할 수 없다.

| 예측 지점 | 전체 입력 행 | 현재 좌석 있음 | 관측 라벨 학습 행 | D 추정 학습 행 |
| --- | ---: | ---: | ---: | ---: |
| 10번 창의고 | 1,666 | 1,301 | 675 | 12 |
| 11번 한신더휴 | 1,666 | 1,430 | 739 | 14 |
| 12번 베라체아파트 | 1,666 | 1,429 | 762 | 9 |

가상 회차를 포함한 최신 main 기반 저장소 테스트 38개가 통과했다. CSV에서는 회차·예측 지점 중복, 출발 시각 이후 관측의 입력 혼입, 관측·추정 라벨의 중복, 학습 범위 밖 추정 사용이 없는지 검사했다. 기존 1,353개 예솔초 태그 값이 보존됐음을 대조했고, 같은 원본을 별도 경로에 재가공했을 때 두 CSV가 바이트 단위로 같았다. 테스트와 원본 가공은 위 macOS 환경에서 실행했다.

최종 검토에서 가공기가 아직 main에 없는 수집 모듈을 가져오는 문제가 확인됐다. 정류장 응답 읽기를 과거 가공 코드에서 수행해 의존성을 분리했다. 또한 같은 차량 ID가 겹치는 두 회차에 대응하는 경우 번호판 표기가 서로 달라도 한 태그를 양쪽 회차에 붙이지 않도록 처리했다. 예측 특징은 경쟁 회차 확인에도 예측 시각까지의 자료를 사용한다. 최신 main에 포함된 공개 정류장 ZIP에서 응답을 꺼내 원본 가공과 테스트를 실행했다.

## STEP 4 범위 확대와 기존 결과 보존

PR #16의 STEP 4는 같은 기본 운행 **1,666회**에 대해 예측 지점 후보를 확대했다. 앞 정차 지점의 순번, KST 요일, 좌석 관측 경과 시간 세 열을 추가해 이전 좌석의 근거와 예측 시점의 입력 상태를 확인할 수 있다. [STEP 4 전후 재검증 PR #16](https://github.com/leseok/26-2-oss-busproj/pull/16) · [고정 버전 입력 명세와 정류장별 가용성](https://github.com/leseok/26-2-oss-busproj/blob/d8a493cad7f1b97cc03dc915e88727d197d6f873/data/processed/6002/step4_2026/README.md)

| 항목 | 기존 → STEP 4 | 의미와 확인 근거 |
| --- | --- | --- |
| **후보 정차 지점** | **3 → 11곳** | 기존 10·11·12번에서 예솔초 이전 실제 정차 지점인 1번·3~12번으로 확대했다. 2번 기점진입전은 경유 지점이다. 후보 행은 운행당 3개에서 11개로 늘어 전체 **4,998 → 18,326행**이 됐다. |
| **유효 현재 좌석 입력이 있는 지점** | **3 → 9곳** | 현재 좌석을 한 건 이상 확인한 지점을 센 값이다. 4~9번에서 입력이 확보됐고, 1·3번은 후보 행은 있으나 유효 현재 좌석은 0행이었다. |
| **기존 세 지점 결과** | **4,998행 보존** | 확장 CSV의 10·11·12번을 회차·예측 지점으로 대조해 **기존 열 값이 일치**함을 확인했다. 세 열을 추가했고, 별도 사건 표 `arrival_events.csv`는 기존 파일과 **바이트 단위로 일치**했다. |

PR에 기록된 검증 환경은 macOS arm64, Python 3.12.14, pandas 2.2.3이다. 원본 ZIP 두 개로 다시 가공해 회차·정류장 키의 유일성, 같은 운행의 날짜 분할 유지, 예측 시각 이후 관측 배제, 학습용 추정과 평가용 관측 라벨 분리를 확인했다. 해당 확장 시점의 저장소 테스트는 **기존 38개, 확장 후 39개 통과**다. 위 최초 로컬 가공의 26개는 별도 작업본 기록이다. [PR #16 검증 기록](https://github.com/leseok/26-2-oss-busproj/pull/16) · [미래 관측·결측 회귀 테스트](https://github.com/leseok/26-2-oss-busproj/blob/d8a493cad7f1b97cc03dc915e88727d197d6f873/tests/test_prepare_bus_history.py#L144-L175)

공식 안내 24쪽의 **오픈소스 이해**에는 선정 근거, 원본 구조, 공식 예제 재현, 실제 호출을 연결할 수 있다. **개선·창의성**에는 pandas의 공개 API 위에 팀이 설계한 운행 연결·시점·좌석 결측 규칙과, 기존 결과를 보존하며 넓힌 가공 범위가 해당한다. 위 수치가 입증하는 범위는 과거 카드 태그의 **입력 생성과 기존 값 보존**이다. [과목 자료 목록](../references/README.md) · [교수님 질의응답 학생 메모](../references/professor_notes.md)

## 2026-12-04 후속 검증 · E 실험 기록

당시 비교한 조건은 **A(관측만), D(마지막 유효 0석 기반), E(D + 좌석 감소 추세)**다. 이 절의 수치는 기존 E 규칙을 적용한 실험 기록이다. E에는 마지막 잔여 좌석 수의 고정 상한이 없다. 추정 라벨은 학습 실험에서만 사용한다. 검증·최종 평가는 관측 태그로 진행하고, 추정 근거와 목표 이후 정보는 모델 입력에서 제외한다.

### 조건별 탈락 원인

07:00~09:00 기본 운행 1,666회를 원본 ZIP에서 다시 연결하고, 게시된 E 판정 10회를 재현한 뒤 D 보류 272회와 E 보류 262회를 교차 집계했다. 감소율은 유효 좌석 관측이 3개 이상인 운행, 소진량은 양의 감소 추세와 필요한 정류장 통계가 있는 운행에서 계산했다. 탈락 사유는 서로 겹친다.

| 조건 | D 보류 272회 | E 보류 262회 |
| --- | ---: | ---: |
| 유효 좌석 관측 3개 미만 | 89 | 89 |
| 최근 두 구간이 각각 정류장당 5석 이상 감소하지 않음 | 143 | 143 |
| 예상 좌석 소진이 예솔초 전에 이뤄지지 않음 | 40 | 40 |
| 연속 미관측 조건 미충족 | 146 | 146 |
| 같은 회차의 신안2차 양수 | 108 | 108 |
| 주변 시간창에 미연결 태그 후보 | 37 | 37 |
| 차량·회차 연결 불가 | 73 | 73 |
| 기타 별도 사유 | 0 | 0 |

E 보류 262회 중 233회가 두 가지 이상에 해당했다. 134회는 마지막 유효 관측 뒤 예솔초만 남았다. 신안2차 양수 108회 중 93회는 감소율에도, 86회는 연속 미관측에도 걸렸다. 조건을 한 번에 하나씩 풀었을 때 감소율 완화로 추정 후보가 1회 늘었다. 신안2차 양수 제외만 풀었을 때는 새 후보가 없었다.

### 신안2차 양수 기록 재검증

108회 모두 예솔초 이후 신안2차 정차 시간창에서 같은 차량 ID의 태그를 확인했다. 예솔초 전 차량 ID 확인, 시간창의 유일성, 정류장 순서를 함께 만족한 운행은 103회였다. 다섯 회는 이 추가 확인 조건 일부가 부족했다. 같은 시간창의 다른 차량 태그는 회차 좌석으로 연결하지 않았으며, 신안2차에서 별도로 운행을 시작했는지는 원자료만으로 확정할 수 없다.

예솔초와 신안2차의 관측을 모두 연결한 1,133회 중 6회는 좌석이 1~2석 증가했다. **6월 16일에는 예솔초 0석 뒤 신안2차 1석**을 같은 회차에서 확인했다. 신안2차 양수는 예솔초 도착 좌석을 직접 입증하는 값과 구분하며, 현행 E에서는 사후 보류 근거로 사용한다. 양수 완전 제외, 양수일 때 보수적 감소량으로 재계산, 양수 미사용을 비교했을 때 기존 감소 규칙에서는 모두 동일한 10회를 골랐다.

### 감소율 완화 대안과 오판

감소 기준은 1~3월 관측 태그에서 만들었다. 4~6월의 관측 운행 412회(만석 14회)에서 7~11번 유효 태그 이후를 가리고 추정했다. 여러 가림 지점에서 선택된 운행은 한 번만 셌다.

| 실험 조건 | D 대비 신규 추정 후보 | D 대비 유효 학습 추가 운행 | 가림 검증에서 고른 실제 만석 / 비만석 |
| --- | ---: | ---: | ---: |
| 기존 E · 최근 두 구간 각각 정류장당 5석 이상 감소 | 10 | 5 | 2 / 2 |
| 최근 감소 평균·가중평균 또는 관측 두 개 허용 | 11 | 6 | 3 / 4 |
| 가중평균과 신안2차 양수 보조 판단 또는 미사용 | 11 | 6 | 3 / 5 |
| 추세로 거른 뒤 소진량에 정류장별 과거 중앙값만 사용 | 11 | 6 | 0 / 1 |
| 기존 E에 가중평균·15초 이하 정차를 모두 만족한 건 추가 | 11 | 6 | 2 / 2 |
| 가중평균에서 예솔초 도착 지점까지 소진 허용 | 12 | 7 | 9 / 13 |

감소율 완화로 추가된 실제 미관측 후보는 5월 7일의 **29석 → 17석 → 6석 → 2석** 운행이다. 가림 검증에서는 5월 21일 한신더휴 6석 운행이 완화안의 만석 후보로 추가됐지만 예솔초 관측값은 1석이었다. 짧은 정차를 결합한 안은 4~6월 관측 검증 자료에 15초 이하 정차 사례가 없어 새 조건을 직접 검증하지 못했다. 예솔초에서 소진돼도 허용하는 안은 더 많은 후보를 만들지만 오판이 늘고 예측 목표인 예솔초 도착 시점의 해석도 달라진다.

4~6월 결과로 유지 권고안을 고정한 뒤 7~8월과 9~10월을 가림 진단에 사용했다. 기존 E가 고른 실제 만석/비만석은 각각 **1 / 1**, **0 / 1**이었다. 가중평균안은 **2 / 2**, **0 / 0**이었다. 최종 평가 기간의 진단으로 조건을 조정하지 않았다. 가림 검증의 관측 운행과 실제 태그 미관측 운행은 관측 과정이 다를 수 있으므로 이 수치는 실제 서비스 정확도를 입증하지 않는다.

### 최종 인계 범위

평균·가중평균 완화는 실제 학습 후보 한 회를 더했지만, 4~6월 가림 검증에서 관측 만석 한 회와 비만석 두 회가 더 선택됐다. 이 결과와 신안2차 양수 제외 완화로 학습 후보가 늘지 않은 점을 근거로 기존 E를 채택했다. 기본 범위의 관측 만석 **28회**와 E의 **D 대비 추가 후보 10회, 유효 학습 운행 5회**를 기준으로 인계한다. B2의 기존 A·D·E 비교와 Ubuntu 재현 결과는 고정 입력과 함께 남겨 두었다. [B2 학습·검증 기록](https://github.com/leseok/26-2-oss-busproj/blob/1de2028/docs/b2-model-evaluation.md)

### 운영 조건과 후속 작업

2026-12-05 교차 리뷰 기준으로 운영 모델 A는 `train_a`가 참인 학습 행의 관측 라벨 `tag_full_label`만 사용한다. E의 추정 라벨은 **민감도 비교 실험에만** 사용한다. 이 발표에서는 기존 모델 A와 `698b558`의 학습 입력, 기존 평가·실측 재생 기록을 고정한다. [B2 고정 입력](https://github.com/leseok/26-2-oss-busproj/blob/1de2028/docs/b2-model-evaluation.md#입력) · [운영 모델 선정](https://github.com/leseok/26-2-oss-busproj/blob/1de2028/docs/b2-model-evaluation.md#결과-1--과거-카드-태그-분할별)

인접 시간창의 앞·뒤 경계 중 하나가 빠지면 가공기가 확인 가능한 쪽의 미연결 태그까지 건너뛰어 E를 추정 만석으로 포함할 수 있다. B의 가상 재현에서는 13번 정차 직전의 8석 태그가 14번 도착 시각 누락으로 무시됐다. 기존 E 추가 후보 중 실제 영향 건수는 미확인이다. 발표 전에는 기존 실험 수치를 그대로 인용하고 이 한계를 표시한다. 경계 누락 처리와 앞·뒤 경계 각각의 회귀 테스트는 발표 후 개선으로 남긴다. [B 오류 재현](https://github.com/leseok/26-2-oss-busproj/pull/16#pullrequestreview-6200672582) · [B 승인과 후속 요청](https://github.com/leseok/26-2-oss-busproj/pull/16#pullrequestreview-6203207825)
