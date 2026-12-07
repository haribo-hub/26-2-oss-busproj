# B7 · 최종 웹 연동과 통합 검증

리더 지시(C9 → B7)에 따라 C 부재 중 B가 최종 웹 연동과 통합 검증을 맡았다. 새 기능, 화면 재설계, 재학습은 하지 않았다. 아래 확인은 모두 Claude Code로 실행했으며, 실행하지 않은 항목은 [미검증](#미검증-항목)에 따로 적었다.

- 작업 브랜치: `feat/b7/final-web-integration` (최신 `main` `ada2fb6`에서 분기)
- 최종 모델: `models/b6/a12_conditions.joblib`, 조건 `c2_new_observed` (B6, PR #48)
- 재생 파일: `docs/b6-results/replay_c2_new_observed.jsonl` (384줄)

## C 작업 보존

C의 열린 PR 두 개를 `main`과 충돌 없이 합친 뒤 그 위에서 작업했다. C의 커밋과 작성자는 그대로 남고, B7이 병합되면 두 PR도 병합된 것으로 표시된다. C의 원격 브랜치는 수정하거나 지우지 않았다.

| PR | 브랜치 | 내용 | B7 처리 |
| --- | --- | --- | --- |
| #43 | `feat/c8/sim-wording` | 시뮬레이션 용어, 실시간 상단 문구, 판단 보류 안내 (C8) | 병합 커밋으로 포함, 내용 변경 없음 |
| #32 | `docs/c5/live-refresh-plan` | 실시간 자동 갱신 설계와 발표 자료 근거 (C5) | 병합 커밋으로 포함, 내용 변경 없음 |

## B가 바꾼 것

C7·C8 화면 구조, 색상, 문구 체계는 그대로 두고 최종 모델 연동에 필요한 부분만 바꿨다.

| 파일 | 변경 |
| --- | --- |
| `app.js` | 자동으로 여는 재생 파일을 `docs/b6-results/replay_c2_new_observed.jsonl`로 변경 |
| `app.js` | 좌석 표시에 `selected.effective_seats`(판정에 쓴 좌석)를 쓰고, 없으면 `remaining_seats`를 쓴다 |
| `app.js` | `seat_source`를 표시: API 정차 관측, API 이동 중 관측, 최근 확인 좌석(같은 정류장·이전 정류장·0석 유지) |
| `app.js` | 0석이면 "현재 만석"으로 안내하고, 도착 시 위험 카드의 보류 사유를 "현재 만석(0석)이라 도착 시 만석 위험 예측은 보류합니다."로 표시 |
| `app.js` | 실시간 모드에서 `location_api_status=last_poll_failed`이면 상단에 "최근 조회 실패 · 직전 버스 정보로 안내 중"을 표시하고, 상세 분석 진단 줄에 API 수신 상태를 덧붙임 |
| `index.html` | 파일 열기 버튼 이름을 새 재생 파일명으로 변경 |
| `README.md` | 실행 화면 설명(41번째 기록), 공개 폴더 복사 경로, 재생 파일 다시 만들기 링크, 최종 모델과 성능 한계 표, 팀원 역할 |
| `docs/images/replay-*.png` | 최종 모델 재생 41번째 기록을 Ubuntu Firefox headless로 다시 촬영 (데스크톱 1440×900, 모바일 390×984) |
| `docs/b6-a12-retrain.md`, `docs/c4-web-check-and-demo.md` | 재생 파일이 바뀌었다는 안내 한 줄 |

모델, 판정 기준 0.35, 차량 추적, `GuidanceResult` 형식, 보관 모델·결과(`models/b2`, `docs/b2-results`, `models/b6`, `docs/b6-results`)는 바꾸지 않았다. `app.js`는 C의 CRLF 줄바꿈을 유지했다.

C5 문서(`docs/c5-live-refresh-and-presentation.md`)와 C4 문서의 시연 절차는 기존 `replay_a.jsonl` 기준 기록이므로 본문을 고치지 않았다.

## 검증 결과

### macOS (B의 PC)

- Python 3.12.16, scikit-learn 1.9.1, pandas 2.3.3
- `python -m unittest discover -s tests`: 135개 통과
- 내장 브라우저(로컬 `http.server`)에서 확인, 콘솔 오류 없음
  - 시뮬레이션 자동 로드: 384건, `stream_id` `6002-2026-12-03-c2_new_observed`
  - 41번째 기록: 3석, "이동 중 API 관측", 만석 위험 50.47%
  - 44번째 기록: 0석, 현재 만석, 도착 시 위험 카드는 0석 보류 문구
  - 가상 기록으로 `carried_previous_stop`(최근 확인 좌석)과 `carried_zero`(0석 유지) 표시 확인
- 실시간 모드: 41번째 기록의 시각을 현재로 바꾸고 `location_api_status=last_poll_failed`로 만든 가상 `latest.json`으로 `?mode=live`를 확인했다. 상단 "최근 조회 실패 · 직전 버스 정보로 안내 중", 진단 줄의 API 수신 상태, 3석, 만석 위험이 표시됐다. **실제 GBIS 응답이 아니다.**

### Ubuntu (VMware, 원본 로그 [b7-results/ubuntu-verify.log](b7-results/ubuntu-verify.log))

- Ubuntu 26.04.1 LTS aarch64, Python 3.14.4, scikit-learn 1.9.1, pandas 2.3.3, numpy 2.5.5, joblib 1.6.0, scipy 1.18.1
- 작업 트리 스냅숏을 VM에 복사해 실행했다. 입력 파일 해시는 저장소와 같았다.
- 전체 테스트: 135개 통과
- B6 학습 재현(`/tmp`에만 출력, 저장소 파일은 덮어쓰지 않음)
  - `evaluation.json`: 저장소와 SHA-256 동일(`e479e888…`), 선택 조건 `c2_new_observed`
  - 모델 파일은 바이트가 달랐다(`ddee7055…` vs 저장소 `527c1475…`). 판정 기준, 조건별 입력, 최소 학습 좌석, 선택 조건은 같았다.
- 384건 재생 비교(저장소 `replay_c2_new_observed.jsonl` 대비)
  - 차량 선택, 판정, 보류 사유가 384건 모두 같았다.
  - 회귀 점수 최대 차이 4.44×10⁻¹⁶. 바이트 단위로는 다르다(B2 Ubuntu 재현과 같은 현상).
  - 회귀 안내 198/384건
- 웹 정적 서버(`python3 -m http.server`): `index.html`, `app.js`, `style.css`, 재생 파일 모두 200 응답
  - 이 로그의 `app.js` 크기(42405바이트)는 CRLF 줄바꿈을 복구하기 전 사본이다. 내용 변경은 없고, Docker 확인에서는 CRLF 사본(43412바이트)을 썼다.
- README 이미지는 이 VM의 Firefox headless로 찍었다.

### Docker·Apache

원본 로그: [b7-results/docker-apache.log](b7-results/docker-apache.log). 같은 Ubuntu VM에 `docker.io` 29.1.3과 `docker-compose-v2` 2.40.3을 설치하고, 저장소의 `Dockerfile`과 `compose.yaml`을 그대로 썼다. 공개 폴더는 README 1단계처럼 준비했다.

- `predictor` 이미지 다시 빌드: 성공
- 이미지 안의 모델: `src.run_live.MODEL_PATH`가 `models/b6/a12_conditions.joblib`(SHA-256 `527c1475…`, 저장소와 같음)이고 `selected_condition`은 `c2_new_observed`
- `web`(httpd 2.4, Apache/2.4.71)이 `index.html`, `app.js`, `style.css`, `docs/b6-results/replay_c2_new_observed.jsonl`을 200으로 제공
- 백엔드 → Apache 연결: `predictor` 컨테이너가 최종 모델로 수집 ZIP 384건을 재생했다(회귀 안내 198건, 저장소 기록과 같음). 41번째 기록의 시각만 현재로 바꾼 `latest.json`을 공개 폴더에 쓰고, Apache가 이를 200으로 제공했다(3석, `api_moving`, 만석 위험, 점수 0.5047).
- compose의 `.env` 바인드 때문에 VM 사본에만 빈 `.env`를 만들었다가 지웠다. 실제 키가 아니며, 실제 GBIS 조회(`src.run_live` 기본 실행)는 하지 않았다.

첫 실행은 스크립트 오류로 실패했다. `sudo`가 환경변수(`BUS_UID`, `BUS_GID`, `BUS_WEB_DIR`)를 지워 compose가 값을 읽지 못했다. 변수를 `sudo env …`로 직접 넘겨 다시 실행했고, 위 결과는 두 번째 실행이다. 저장소의 compose 설정 문제는 아니다(docker 그룹에 든 사용자는 `sudo` 없이 README 절차대로 실행한다).

## 이슈 상태 (리더 보고용)

- #15, #3: 리더가 2026-12-07 A13 마감 점검에서 닫았다. 남은 Ubuntu·웹·Docker 통합은 이 B7에서 처리했다.
- #31 [C5]: 아직 열려 있다. 관련 PR #32가 B7에 포함되므로 B7 병합 뒤 닫을 수 있다.
- PR #43, #32: B7 병합 시 함께 병합 처리된다.

## 미검증 항목

- 실제 GBIS API 실시간 실행(`src.run_live`, Docker `predictor` 기본 명령): B의 PC와 VM에 API 키(`.env`)가 없어 실행하지 않았다. 실시간 경로는 가상 `latest.json`과 수집 ZIP 재생으로 만든 `latest.json`으로만 확인했다.
- Docker `web`에서 `?mode=live` 화면을 브라우저로 열어 보지는 않았다. Apache가 `latest.json`을 제공하는 것과, 같은 형식의 파일로 실시간 화면이 표시되는 것(macOS)을 따로 확인했다.
- 웹 화면의 실제 브라우저 확인은 macOS 내장 브라우저와 Ubuntu Firefox headless 촬영뿐이다. 팀원이 직접 화면을 조작해 확인하지는 않았다.
- 성능: 평가 구간 직접 관측 만석이 3운행뿐이라 최종 모델의 개선을 주장할 수 없다. 공개 재생 자료에서 도착 좌석을 확인한 11운행은 모두 비만석이었다.
