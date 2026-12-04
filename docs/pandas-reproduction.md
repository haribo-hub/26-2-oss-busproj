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
