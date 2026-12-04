# pandas 공식 예제 재현과 6002번 과거 데이터 가공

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

거래·호가 예제는 같은 종목에서 거래 당시까지 나온 마지막 호가를 선택한다. 팀 코드는 회차가 확인된 태그를 준비한 뒤 `merge_asof`로 각 출발 시각까지 현재 정류장의 최신 태그와 더 앞 정류장의 최신 태그를 각각 찾는다. 날짜, 방향, 차량, 회차, 정차 구간은 먼저 팀 규칙으로 확인한다.

`groupby()`는 동일 운행이나 날짜 구간별 집계에 적합하다. `ffill()`을 쓰면 정렬된 같은 회차의 보조 열에 직전 값을 전파할 수 있다. 현재 좌석 열에 적용하면 한신더휴의 0석이 누락된 베라체의 관측처럼 보인다. 이 가공기는 관측 빈칸을 보존하고, 직전 유효값은 별도 열로 읽는다.

pandas v2.2.3 저장소의 `pandas/core/reshape/merge.py`에는 시간 기준 병합 API가, `pandas/core/groupby/`에는 그룹 연산이 있다. `pandas/_libs/`는 하위 연산, `pandas/tests/`는 기능 검증, `doc/`는 공식 문서를 관리한다. 배포 라이선스는 BSD 3-Clause다. 팀의 추가 로직은 실제 차량과 회차 확인, 공란 시각의 보조 구간, A~D와 라벨 출처, 시간순 분할, 출발 시점의 입력 생성이다. [pandas v2.2.3 소스](https://github.com/pandas-dev/pandas/tree/v2.2.3) · [라이선스](https://github.com/pandas-dev/pandas/blob/v2.2.3/LICENSE)

## 데이터 가공과 B 인계

1. 기존 ZIP 파서와 정류장·시간·차량 연결을 사용해 2026년 1~10월 월~금 07:00 이상 09:00 미만(KST) 6002번 예솔초 도착 회차를 읽는다.
2. 목표 도착·출발 시각 일부가 없으면 확인된 목표 시각과 인접 정류장 시각으로 범위를 좁힌다. 앞선 두 곳의 일치 근거와 후보 회차의 유일성을 확인한 뒤 실제 태그를 연결한다. 도착 시각이 비어 있고 보조 구간 전체가 오전 범위에 들어오는 복구 행은 `core_arrival_window=False`로 보존한다.
3. 관측 태그가 없는 기본 범위에서 B·C·D 후보를 계산한다. B는 직전 베라체가 0석이고 같은 회차의 이후 신안2차도 0석, C는 베라체의 마지막 유효 좌석이 0석, D는 예솔초 전 마지막 유효 좌석이 0석이다. C·D는 정차 시간이나 신안2차 관측 유무와 관계없이 평가한다. 0석 이후 새 양수가 확인되면 이전 0석 관측의 유지 가정이 끝난다.
4. 창의고·한신더휴·베라체의 출발 시점마다 그 시점까지 쌓인 태그로 차량부터 확인한다. `merge_asof`로 특징을 만들고, 빈칸은 보류한다. 남은 정차 지점 수는 경유·미정차 지점을 건너뛰고 예솔초를 포함해 센다.

사건 표의 `tag_full_label`과 `inferred_full`을 합치기 전에 `train_a/b/c/d` 중 비교할 조건을 먼저 선택한다. `candidate_b/c/d`는 어느 기간에서든 후보 근거를 보여주기 때문에 학습 여부에는 `train_*`를 사용한다. `eval_observed`인 행에서 관측 태그만 채점한다. 전·후 관측과 추정 근거는 사건 표에 둔다.

| B가 읽을 입력 | 값의 의미 |
| --- | --- |
| `current_seats` | 그 출발 시각까지 해당 정류장에서 마지막으로 관측한 태그 좌석 |
| `seat_delta` | 현재 좌석에서 더 앞 정류장의 마지막 유효 좌석을 뺀 값 |
| `stops_left`, `time_bucket` | 예솔초까지 남은 정차 지점 수, 출발 시각의 KST 30분 구간 |
| `event_id`, `split`, `prediction_station_seq` | 라벨 연결, 날짜 분할, 지점별 비교에 사용 |

과거 시간대 만석률은 B가 관측 태그의 학습 자료로 계산한다. 12번의 과거 태그와 B1의 실시간 첫 출발 응답은 관측 시점이 다르다. 기존 B1 JSON에 가상의 API 상태나 확인된 도착 라벨을 만들지 않는다. 한 가지 모델로 세 정류장을 비교할 때 같은 회차의 모든 행을 같은 날짜 분할에 두고, 운행 수와 입력 행 수를 함께 보고한다. 입력이 없는 행은 보류 분모에 남긴다.

## 2026년 1~10월 원본 가공 결과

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

이 기록은 공식 과목 자료 19쪽의 OSS 조사·원본 재현·팀 통합·검증·실행 절차에 대한 근거다. 24쪽의 평가 예시에 연결하려면 팀원의 Ubuntu 재실행, A·B 교차 확인, 실측 예측 데모와 성능 비교 기록이 추가로 필요하다. [과목 자료 목록](../references/README.md) · [교수님 질의응답 학생 메모](../references/professor_notes.md)

최종 검토에서 가공기가 아직 main에 없는 수집 모듈을 가져오는 문제가 확인됐다. 정류장 응답 읽기를 과거 가공 코드에서 수행해 의존성을 분리했다. 또한 같은 차량 ID가 겹치는 두 회차에 대응하는 경우 번호판 표기가 서로 달라도 한 태그를 양쪽 회차에 붙이지 않도록 처리했다. 예측 특징은 경쟁 회차 확인에도 예측 시각까지의 자료를 사용한다. 최신 main에 포함된 공개 정류장 ZIP에서 응답을 꺼내 원본 가공과 테스트를 실행했다.
