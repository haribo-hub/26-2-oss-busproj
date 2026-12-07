# 6002번 A12 v2 학습용 데이터

[b_inputs.csv](b_inputs.csv)는 2026년 1~10월 평일 6002번 강남행의 예솔초 접근 후보 18,326행이다. 같은 행에서 `seats_ffill`과 `seats_after_stop`을 교체할 수 있다. `eligible_train_observed`와 `eligible_train_observed_or_inferred`로 학습 조건을 선택한다. 상대 경로와 전체 열의 의미는 [B 최종 데이터 명세](../../../../docs/history-recovery-handoff.md)에 있다.

[미확보 사유](evaluation_missing_seats.csv), [실제 이전 위치의 부분 입력](partial_inputs.csv), [가림 실험의 실제 0석 7행](observed_zero_misses.csv), [데이터 체크섬](SHA256SUMS)을 함께 제공한다. 평가 사후 시각 및 감사 열은 모델 입력에서 제외한다.

원자료 제공기관은 경기도다. 좌석형 시내버스의 정류소별 운행 시간 및 잔여 좌석 이력의 카드 태그와 일별 운행기록을 팀이 시점 기준으로 연결·가공했다. 공공누리 제1유형 출처표시 조건으로 사용한다. [경기도 원자료](https://www.data.go.kr/data/15178764/fileData.do) · [공공누리 제1유형](https://www.kogl.or.kr/info/licenseType1.do)
