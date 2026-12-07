// =========================================================================
// 1. 서비스 기준서 코드 매핑 (보류 사유, 위치 유형, 출처 구분)
// =========================================================================
// 이용자 화면에는 아래 한국어 문구만 보인다. 내부 코드는 접힌 상세 분석과 JSON 보기에만 남긴다.
const REASON_LABELS = {
  no_approaching_vehicle: "현재 접근 중인 버스가 없습니다.",
  ambiguous_next_vehicle: "다음 도착 차량을 확인하고 있습니다.",
  trip_unconfirmed: "버스 운행 정보를 확인하고 있습니다.",
  api_unavailable: "버스 정보를 불러오지 못했습니다.",
  stale_observation: "최신 버스 정보를 확인할 수 없습니다.",
  unknown_current_seats: "만석 예측에 필요한 좌석 정보가 부족합니다.",
  // 현재 응답만으로는 시간대와 위치 중 어느 쪽이 범위 밖인지 구분할 수 없다.
  outside_training_support: "현재 시간대 또는 버스 위치에서는 만석 예측을 지원하지 않습니다.",
  insufficient_history: "이 시간대의 과거 운행 기록이 부족합니다.",
  model_not_trained: "예측 모델을 준비하고 있습니다.",
  position_unknown: "현재 버스 위치에서는 만석 예측이 어렵습니다.",
  model_uncertain: "예측 결과가 불확실하여 안내를 보류합니다."
};
const REASON_FALLBACK = "지금은 만석 예측을 안내할 수 없습니다.";

// API 좌석은 확인됐지만 모델 입력을 만들지 못한 경우를 좌석 누락과 구분한다.
const SEATS_KNOWN_INPUT_MISSING = "현재 좌석은 확인했지만, 만석 예측에 필요한 관측 정보가 아직 부족합니다.";
const ZERO_SEAT_HOLD = "현재 만석(0석)이라 도착 시 만석 위험 예측은 보류합니다.";

const POSITION_LABELS = {
  at_stop: "정류장 정차 중 (at_stop)",
  between_stops: "정류장 이동 중 (between_stops)",
  unknown: "위치 상태 미상 (unknown)"
};

const SOURCE_LABELS = {
  observed_replay: "시뮬레이션",
  synthetic: "가상 테스트",
  live: "실시간",
  realtime: "실시간"
};

const METHODS = ["current_seat", "historical_rate", "logistic_regression"];

// 남은 정차 지점 수 표시용 (서비스 기준서: 예솔초 순번 13, 2번은 미정차 경유 지점)
const DEFAULT_TARGET_STATION_SEQ = 13;
const NON_STOP_STATION_SEQS = [2];

// 기본 자동 탐색 경로. 최종 모델(B6 조건 2) 실측 재생 결과를 연다(B7).
const AUTO_REPLAY_PATHS = [
  "./docs/b6-results/replay_c2_new_observed.jsonl",
  "../docs/b6-results/replay_c2_new_observed.jsonl",
  "./replay_c2_new_observed.jsonl"
];

// 판정에 쓴 좌석의 출처(B5). API 원본 좌석과 같은 운행에서 유지한 최근 좌석을 구분한다(B7).
const SEAT_SOURCE_LABELS = {
  api_stop: "정류장 정차 중 API 관측",
  api_moving: "이동 중 API 관측",
  carried_same_stop: "최근 확인 좌석 (같은 정류장)",
  carried_previous_stop: "최근 확인 좌석 (이전 정류장)",
  carried_zero: "최근 확인 좌석 (0석 유지)"
};

// =========================================================================
// 2. 파일 로드 전 확인용 기본 샘플 (GuidanceResult 형식과 동일)
//    실측이 아닌 가상 테스트 값이므로 source_kind를 synthetic으로 둔다.
// =========================================================================
const SAMPLE_RECORDS = [
  {
    as_of: "2026-12-03T07:40:00+09:00",
    last_received_at: "2026-12-03T07:39:42+09:00",
    source_kind: "synthetic",
    selected: {
      vehicle_id: "경기70바1001",
      position_kind: "between_stops",
      station_seq: 9,
      next_station_seq: 10,
      remaining_seats: 12,
      received_at: "2026-12-03T07:39:42+09:00",
      eta_seconds: 310
    },
    selection_reason: null,
    results: {
      current_seat: { prediction_status: "ready", predicted_full: false, abstain_reason: null, score: null },
      historical_rate: { prediction_status: "ready", predicted_full: false, abstain_reason: null, score: 0.24 },
      logistic_regression: { prediction_status: "ready", predicted_full: false, abstain_reason: null, score: 0.31 }
    }
  },
  {
    as_of: "2026-12-03T07:52:00+09:00",
    last_received_at: "2026-12-03T07:51:45+09:00",
    source_kind: "synthetic",
    selected: {
      vehicle_id: "경기70바1002",
      position_kind: "at_stop",
      station_seq: 11,
      next_station_seq: 12,
      remaining_seats: 0,
      received_at: "2026-12-03T07:51:45+09:00",
      eta_seconds: 180
    },
    selection_reason: null,
    results: {
      current_seat: { prediction_status: "ready", predicted_full: true, abstain_reason: null, score: null },
      historical_rate: { prediction_status: "ready", predicted_full: true, abstain_reason: null, score: 0.82 },
      logistic_regression: { prediction_status: "abstained", predicted_full: null, abstain_reason: "outside_training_support", score: null }
    }
  },
  {
    as_of: "2026-12-03T08:05:00+09:00",
    last_received_at: "2026-12-03T08:04:10+09:00",
    source_kind: "synthetic",
    selected: {
      vehicle_id: "경기70바1003",
      position_kind: "unknown",
      station_seq: 10,
      next_station_seq: 11,
      remaining_seats: null,
      received_at: "2026-12-03T08:04:10+09:00",
      eta_seconds: null
    },
    selection_reason: null,
    results: {
      current_seat: { prediction_status: "abstained", predicted_full: null, abstain_reason: "unknown_current_seats", score: null },
      historical_rate: { prediction_status: "abstained", predicted_full: null, abstain_reason: "insufficient_history", score: null },
      logistic_regression: { prediction_status: "abstained", predicted_full: null, abstain_reason: "stale_observation", score: null }
    }
  },
  {
    as_of: "2026-12-03T08:15:00+09:00",
    last_received_at: "2026-12-03T08:14:30+09:00",
    source_kind: "synthetic",
    selected: null,
    selection_reason: "no_approaching_vehicle",
    results: {
      current_seat: { prediction_status: "abstained", predicted_full: null, abstain_reason: "no_approaching_vehicle", score: null },
      historical_rate: { prediction_status: "abstained", predicted_full: null, abstain_reason: "no_approaching_vehicle", score: null },
      logistic_regression: { prediction_status: "abstained", predicted_full: null, abstain_reason: "no_approaching_vehicle", score: null }
    }
  }
];

// =========================================================================
// 3. 상태 관리
// =========================================================================
const state = {
  records: [],
  currentIndex: 0,
  isPlaying: false,
  timerId: null,
  intervalMs: 650,
  isLoadedFile: false
};

// =========================================================================
// 4. 유틸리티 함수
// =========================================================================
// 판정에 쓴 좌석(effective_seats). 이전 형식 파일처럼 없으면 API 원본 좌석을 쓴다(B7).
function seatCount(sel) {
  const seats = sel && "effective_seats" in sel ? sel.effective_seats : sel?.remaining_seats;
  return Number.isInteger(seats) && seats >= 0 ? seats : null;
}

function isCarriedSeat(sel) {
  return typeof sel?.seat_source === "string" && sel.seat_source.startsWith("carried_");
}

function hasSeatCount(sel) {
  return seatCount(sel) !== null;
}

// 이용자용 문구. 내부 코드는 붙이지 않는다.
function formatReason(code, record) {
  if (code === "unknown_current_seats" && hasSeatCount(record?.selected)) return SEATS_KNOWN_INPUT_MISSING;
  // 최종 모델은 0석 입력을 학습하지 않아 도착 시 위험을 보류한다. 현재 만석은 좌석 카드가 안내한다(B7).
  if (code === "outside_training_support" && seatCount(record?.selected) === 0) return ZERO_SEAT_HOLD;
  return REASON_LABELS[code] || REASON_FALLBACK;
}

// 상세 분석용 문구. 시험·진단을 위해 내부 코드를 함께 보여 준다.
function formatReasonDetail(code, record) {
  return code ? `${formatReason(code, record)} (${code})` : formatReason(code, record);
}

function formatTimeText(val) {
  if (!val) return "-";
  return String(val)
    .replace("T", " ")
    .replace(/\.\d+/, "")
    .replace(/([+-]\d{2}:\d{2}|Z)$/, "");
}

function formatEta(etaSeconds) {
  if (typeof etaSeconds !== "number" || Number.isNaN(etaSeconds)) {
    return "정보 없음";
  }
  if (etaSeconds < 60) {
    return `약 ${Math.round(etaSeconds)}초`;
  }
  const mins = Math.floor(etaSeconds / 60);
  const secs = Math.round(etaSeconds % 60);
  return secs > 0 ? `약 ${mins}분 ${secs}초` : `약 ${mins}분`;
}

// 다음 정차 지점부터 예솔초(목표)까지 포함해 센 정차 지점 수. 위치 근거가 없으면 null.
function countStopsLeft(sel, targetSeq) {
  const target = Number.isInteger(targetSeq) ? targetSeq : DEFAULT_TARGET_STATION_SEQ;
  if (!sel || sel.position_kind === "unknown" || !Number.isInteger(sel.next_station_seq)) return null;
  if (sel.next_station_seq > target) return null;
  let count = 0;
  for (let seq = sel.next_station_seq; seq <= target; seq++) {
    if (!NON_STOP_STATION_SEQS.includes(seq)) count++;
  }
  return count;
}

function parseJsonl(text) {
  const lines = text.split(/\r?\n/).map((line) => line.trim()).filter(Boolean);
  const parsed = [];
  for (let i = 0; i < lines.length; i++) {
    parsed.push(JSON.parse(lines[i]));
  }
  return parsed;
}

// =========================================================================
// 5. 전체 집계 통계 계산
// =========================================================================
function renderSummaryStats() {
  const total = state.records.length;
  let unselected = 0;
  let readyCurrent = 0;
  let readyHistory = 0;
  let readyLogreg = 0;

  for (const rec of state.records) {
    if (!rec.selected) unselected++;
    if (rec.results?.current_seat?.prediction_status === "ready") readyCurrent++;
    if (rec.results?.historical_rate?.prediction_status === "ready") readyHistory++;
    if (rec.results?.logistic_regression?.prediction_status === "ready") readyLogreg++;
  }

  document.getElementById("stat-total").textContent = `${total}건`;
  document.getElementById("stat-unselected").textContent = `${unselected}건`;
  document.getElementById("stat-ready-current").textContent = `${readyCurrent}건`;
  document.getElementById("stat-ready-history").textContent = `${readyHistory}건`;
  document.getElementById("stat-ready-logreg").textContent = `${readyLogreg}건`;
}

// =========================================================================
// 6. 단일 프레임 렌더링 (기준서 규칙 엄격 적용)
//    핵심 안내(오른쪽 카드)는 운영 모델인 로지스틱 회귀 판정만 쓴다.
//    현재 좌석·과거 만석률 기준선은 접힌 상세 분석에서만 보여 준다.
// =========================================================================

// 6002번 서울 방향 정류장명: GBIS busRouteStationList 응답
// (data/live_validation/2026-12-03.zip, stations_20261203T010335951148Z.json) 순번 1~13.
// 2번은 미정차 경유 지점이라 노선도에 그리지 않는다.
const ROUTE_6002_ID = "233000136";
const STATION_NAMES_6002 = {
  1: "동탄2차고지",
  3: "호수자이.아이원",
  4: "금호어울림.계룡리슈빌",
  5: "아이파크.센트럴시티",
  6: "자연앤자이.센트리체",
  7: "호수공원행복주택.레이크시티",
  8: "레이크파크뷰",
  9: "서희스타힐스.단독주택",
  10: "창의고",
  11: "한신더휴",
  12: "베라체아파트",
  13: "예솔초.호반2차.대원2차"
};

function stationName(record, seq) {
  if (record.route_id && record.route_id !== ROUTE_6002_ID) return null;
  return STATION_NAMES_6002[seq] || null;
}

function shortStationName(record, seq) {
  const full = stationName(record, seq);
  return full ? full.split(".")[0] : `${seq}번`;
}

function formatClock(val) {
  const text = formatTimeText(val);
  return text === "-" ? "-" : text.slice(11) || text;
}

function formatScorePercent(score) {
  return typeof score === "number" && !Number.isNaN(score) ? `${(score * 100).toFixed(2)}%` : null;
}

function renderFrame(index) {
  if (!state.records.length) return;
  state.currentIndex = Math.max(0, Math.min(index, state.records.length - 1));
  const record = state.records[state.currentIndex];

  const slider = document.getElementById("frame-slider");
  slider.max = String(Math.max(0, state.records.length - 1));
  slider.value = String(state.currentIndex);
  document.getElementById("frame-counter").textContent = `${state.currentIndex + 1} / ${state.records.length}`;

  const sourceBadge = document.getElementById("source-kind-badge");
  const sourceLabel = SOURCE_LABELS[record.source_kind] || record.source_kind || "미지정";
  if (state.isLoadedFile && record.source_kind !== "synthetic") {
    sourceBadge.textContent = sourceLabel;
    sourceBadge.className = "mode-pill";
  } else {
    sourceBadge.textContent = state.isLoadedFile ? sourceLabel : `${sourceLabel} (샘플)`;
    sourceBadge.className = "mode-pill is-sample";
  }
  const update = document.getElementById("update-status");
  update.textContent = `${sourceLabel} · ${state.currentIndex + 1} / ${state.records.length}번째 기록`;
  update.className = "update-status";

  // 시뮬레이션에서는 그 기록이 수집된 당시의 시각이다. 실시간 모드는 renderLive에서 덮어쓴다.
  document.getElementById("last-time-label").textContent = "관측 시각";
  document.getElementById("last-received-time").textContent = formatClock(record.last_received_at);
  document.getElementById("as-of-time").textContent = formatTimeText(record.as_of);

  renderSeatCard(record);
  renderRiskCard(record.results?.logistic_regression || null, record);
  renderRoute(record);

  for (const method of METHODS) {
    renderMethodRow(method, record.results?.[method] || null, record);
  }

  const sel = record.selected;
  document.getElementById("vehicle-id").textContent = sel ? sel.vehicle_id || "식별 불가" : "-";
  document.getElementById("position-kind").textContent =
    sel ? POSITION_LABELS[sel.position_kind] || sel.position_kind || "미상" : "-";
  document.getElementById("station-seq-info").textContent =
    sel ? `${sel.station_seq ?? "-"} → ${sel.next_station_seq ?? "-"}` : "-";
  document.getElementById("eta-seconds").textContent = sel ? formatEta(sel.eta_seconds) : "-";
  document.getElementById("vehicle-received-at").textContent = sel ? formatTimeText(sel.received_at) : "-";

  document.getElementById("json-preview").textContent = JSON.stringify(record, null, 2);
}

function renderSeatCard(record) {
  const card = document.getElementById("seat-card");
  const value = document.getElementById("remaining-seats");
  const note = document.getElementById("seat-sub-note");
  const meta = document.getElementById("vehicle-meta");
  const sel = record.selected;

  if (!sel) {
    card.className = "summary-card seat-card is-none";
    value.textContent = "—";
    note.textContent = "안내 대상 차량 없음";
    meta.textContent = "";
    return;
  }
  const seats = seatCount(sel);
  const carried = isCarriedSeat(sel);
  if (seats === null) {
    card.className = "summary-card seat-card is-unknown";
    value.textContent = "좌석 미상";
    note.textContent = "좌석 정보가 수신되지 않았습니다 (0석과 다름)";
  } else if (seats === 0) {
    card.className = "summary-card seat-card is-zero";
    value.textContent = "0석";
    note.textContent = carried ? "현재 만석 · 최근 확인한 0석을 유지 중입니다" : "현재 만석 · 지금 빈 좌석이 없습니다";
  } else {
    card.className = "summary-card seat-card";
    value.textContent = `${seats}석`;
    note.textContent = carried ? "최근 확인 좌석 · 이번 응답에는 좌석 정보가 없습니다" : "현재 차량 관측 정보";
  }
  const source = SEAT_SOURCE_LABELS[sel.seat_source];
  meta.textContent = `차량 ${sel.vehicle_id || "식별 불가"} · ${formatClock(sel.received_at)} 수신`
    + (seats !== null && source ? ` · ${source}` : "");
}

function renderRiskCard(res, record) {
  const card = document.getElementById("risk-card");
  const verdict = document.getElementById("risk-verdict");
  const score = document.getElementById("risk-score");
  const note = document.getElementById("risk-note");
  const percent = formatScorePercent(res?.score);

  if (!res || res.prediction_status !== "ready" || typeof res.predicted_full !== "boolean") {
    card.className = "summary-card risk-card is-hold";
    verdict.textContent = "판단 보류";
    score.textContent = "위험 점수 —";
    note.textContent = formatReason(res?.abstain_reason, record);
  } else if (res.predicted_full) {
    card.className = "summary-card risk-card is-full";
    verdict.textContent = "만석 위험";
    score.textContent = `위험 점수 ${percent ?? "—"}`;
    note.textContent = "도착할 때 빈 좌석이 없을 위험이 있습니다.";
  } else {
    card.className = "summary-card risk-card is-safe";
    verdict.textContent = "여유 예상";
    score.textContent = `위험 점수 ${percent ?? "—"}`;
    note.textContent = "도착할 때 좌석 여유가 있을 것으로 예상합니다.";
  }
}

// 수평 노선도: 이전 정차 지점 1곳 → 현재 위치 → 남은 정차 지점 → 예솔초
function renderRoute(record) {
  const track = document.getElementById("route-track");
  const empty = document.getElementById("route-empty");
  const caption = document.getElementById("route-caption");
  const sel = record.selected;
  const target = Number.isInteger(record.target_station_seq) ? record.target_station_seq : DEFAULT_TARGET_STATION_SEQ;
  const stops = [];
  for (let seq = 1; seq <= target; seq++) if (!NON_STOP_STATION_SEQS.includes(seq)) stops.push(seq);

  const anchor = sel?.station_seq;
  const atStop = sel?.position_kind === "at_stop";
  const between = sel?.position_kind === "between_stops";
  const anchorIdx = stops.indexOf(anchor);
  const usable = sel && (atStop || between) && anchorIdx !== -1 && anchor <= target &&
    (!between || (Number.isInteger(sel.next_station_seq) && sel.next_station_seq > anchor));

  track.replaceChildren();
  if (!usable) {
    track.hidden = true;
    empty.hidden = false;
    const isHoldOnly = !sel;
    empty.querySelector(".route-empty-title").textContent = isHoldOnly ? "안내 대상 차량 없음" : "차량 위치 미상";
    document.getElementById("selection-reason-text").textContent = isHoldOnly
      ? formatReason(record.selection_reason, record)
      : "정류장 기준 버스 위치를 확인하고 있습니다.";
    empty.className = record.selection_reason?.startsWith("live_") || record.selection_reason === "api_unavailable"
      ? "route-empty is-error" : "route-empty";
    caption.textContent = "목표 정류장까지의 이동 흐름";
    return;
  }
  track.hidden = false;
  empty.hidden = true;

  // 보여 줄 정차 지점: 이전 1곳 + 현재(또는 통과한) 지점 + 이후 지점(많으면 중간 생략)
  const ahead = stops.slice(anchorIdx + 1);
  let shown = ahead;
  if (ahead.length > 4) shown = [ahead[0], ahead[1], "gap", ahead[ahead.length - 1]];
  const nodes = [];
  if (anchorIdx > 0) nodes.push(stops[anchorIdx - 1]);
  nodes.push(anchor);
  if (anchor !== target) nodes.push(...shown);
  const anchorPos = anchorIdx > 0 ? 1 : 0;
  const step = 100 / Math.max(1, nodes.length - 1);
  const busPos = Math.min(100, (anchorPos + (between ? 0.5 : 0)) * step);

  const add = (cls, left, text) => {
    const el = document.createElement("div");
    el.className = cls;
    el.style.left = `${left}%`;
    if (text !== undefined) el.textContent = text;
    track.appendChild(el);
    return el;
  };
  add("route-line", 0).style.left = "0";
  add("route-progress", 0).style.width = `${busPos}%`;

  nodes.forEach((seq, i) => {
    const left = i * step;
    if (seq === "gap") {
      add("route-node is-gap", left, "⋯").title = `${ahead.length - 3}곳 생략`;
      return;
    }
    const isTarget = seq === target;
    const isCurrent = atStop && i === anchorPos;
    let cls = "route-node";
    if (isTarget) cls += " is-target";
    else if (isCurrent) cls += " is-current";
    else if (i <= anchorPos) cls += " is-passed";
    const node = add(cls, left);
    node.title = `${seq}번 ${stationName(record, seq) || ""}`.trim();

    // 이동 중이면 양옆 정차 지점 이름은 "이동 중" 아래에 함께 쓰므로 따로 붙이지 않는다(겹침 방지).
    const besideBus = between && !isTarget && (i === anchorPos || i === anchorPos + 1);
    if (besideBus) return;
    const label = add(isTarget || isCurrent ? "route-label is-key" : "route-label", left);
    if (isTarget) {
      label.textContent = shortStationName(record, seq);
    } else if (isCurrent) {
      label.textContent = "현재 위치";
      const sub = document.createElement("span");
      sub.className = "sub";
      sub.textContent = shortStationName(record, seq);
      label.appendChild(sub);
    } else {
      label.textContent = shortStationName(record, seq);
    }
    label.title = node.title;
  });

  if (between) {
    const label = add("route-label is-key", busPos, "이동 중");
    const sub = document.createElement("span");
    sub.className = "sub";
    sub.textContent = `${shortStationName(record, anchor)} → ${shortStationName(record, sel.next_station_seq)}`;
    label.appendChild(sub);
  }
  add("bus-marker", busPos, "버스").setAttribute("aria-label", "현재 버스 위치");

  const left = countStopsLeft(sel, record.target_station_seq);
  caption.replaceChildren();
  caption.append("목표 정류장까지의 이동 흐름 · 예솔초까지 남은 정차 ");
  const strong = document.createElement("strong");
  strong.textContent = left === null ? "미상" : `${left}곳`;
  caption.appendChild(strong);
}

function renderMethodRow(methodKey, res, record) {
  const verdict = document.getElementById(`verdict-${methodKey}`);
  const reason = document.getElementById(`reason-${methodKey}`);
  const scoreEl = document.getElementById(`score-${methodKey}`);

  if (!res || res.prediction_status !== "ready" || typeof res.predicted_full !== "boolean") {
    verdict.textContent = "보류";
    verdict.className = "method-verdict abstained";
    reason.textContent = formatReasonDetail(res?.abstain_reason, record);
  } else if (res.predicted_full) {
    verdict.textContent = "만석 위험";
    verdict.className = "method-verdict full";
    reason.textContent = "목표 정류장 도착 시 만석(0석) 위험으로 판정했습니다.";
  } else {
    verdict.textContent = "여유";
    verdict.className = "method-verdict safe";
    reason.textContent = "목표 정류장 도착 시 잔여 좌석 여유로 판정했습니다.";
  }
  // 과거 시간대 기준선의 score는 과거 만석률이다. 보류일 때는 표시하지 않는다(0%로 바꾸지 않음).
  const percent = formatScorePercent(res?.score);
  const label = methodKey === "historical_rate" ? "과거 만석률" : "위험 점수";
  scoreEl.textContent = percent ? `${label} ${percent}` : "";
}

// =========================================================================
// 7. 재생 제어 (재생/일시정지/빠른 이동)
// =========================================================================
function stopPlayback() {
  state.isPlaying = false;
  if (state.timerId) {
    clearInterval(state.timerId);
    state.timerId = null;
  }
  document.getElementById("btn-play").textContent = "▶ 재생";
}

function startPlayback() {
  if (!state.records.length) return;
  if (state.currentIndex >= state.records.length - 1) {
    state.currentIndex = 0;
  }
  state.isPlaying = true;
  document.getElementById("btn-play").textContent = "⏸ 일시정지";

  state.timerId = setInterval(() => {
    if (state.currentIndex >= state.records.length - 1) {
      stopPlayback();
      return;
    }
    renderFrame(state.currentIndex + 1);
  }, state.intervalMs);
}

function jumpToNextMatching(predicate, emptyMessage) {
  if (!state.records.length) return;
  stopPlayback();
  const total = state.records.length;
  for (let offset = 1; offset <= total; offset++) {
    const idx = (state.currentIndex + offset) % total;
    if (predicate(state.records[idx])) {
      renderFrame(idx);
      return;
    }
  }
  alert(emptyMessage);
}

function loadRecords(records, statusText, isRealFile) {
  stopPlayback();
  state.records = records;
  state.currentIndex = 0;
  state.isLoadedFile = isRealFile;

  const statusEl = document.getElementById("load-status");
  statusEl.textContent = statusText;
  statusEl.className = isRealFile ? "load-status ok" : "load-status";

  renderSummaryStats();
  renderFrame(0);
}

// =========================================================================
// 8. 자동 파일 탐색 및 이벤트 연결
// =========================================================================
async function tryAutoLoadReplay() {
  for (const path of AUTO_REPLAY_PATHS) {
    try {
      const response = await fetch(path);
      if (!response.ok) continue;
      const text = await response.text();
      const parsed = parseJsonl(text);
      if (parsed.length > 0) {
        loadRecords(
          parsed,
          `실제 운행 데이터 자동 로드 완료 (${path} · 총 ${parsed.length}건)`,
          true
        );
        return;
      }
    } catch (_) {
      // file:// 직접 열기 또는 파일 미존재 시 샘플 모드로 안전하게 fallback
    }
  }

  loadRecords(
    SAMPLE_RECORDS,
    "가상 테스트 샘플 4건(실제 운행 데이터 아님)을 표시 중입니다. 'replay_c2_new_observed.jsonl 파일 열기' 버튼으로 실제 운행 데이터 384건을 불러오세요.",
    false
  );
}

document.getElementById("jsonl-file-input").addEventListener("change", async (e) => {
  const file = e.target.files?.[0];
  if (!file) return;
  try {
    const text = await file.text();
    const parsed = parseJsonl(text);
    if (!parsed.length) throw new Error("유효한 JSONL 레코드가 없습니다.");
    loadRecords(parsed, `파일 로드 완료: ${file.name} (총 ${parsed.length}건)`, true);
  } catch (err) {
    alert(`JSONL 파일을 읽는 중 오류가 발생했습니다: ${err.message}`);
  }
});

document.getElementById("btn-play").addEventListener("click", () => {
  if (state.isPlaying) stopPlayback();
  else startPlayback();
});

document.getElementById("btn-prev").addEventListener("click", () => {
  stopPlayback();
  renderFrame(state.currentIndex - 1);
});

document.getElementById("btn-next").addEventListener("click", () => {
  stopPlayback();
  renderFrame(state.currentIndex + 1);
});

document.getElementById("btn-reset").addEventListener("click", () => {
  stopPlayback();
  renderFrame(0);
});

document.getElementById("frame-slider").addEventListener("input", (e) => {
  stopPlayback();
  renderFrame(Number(e.target.value));
});

document.getElementById("speed-select").addEventListener("change", (e) => {
  state.intervalMs = Number(e.target.value);
  if (state.isPlaying) {
    stopPlayback();
    startPlayback();
  }
});

document.getElementById("btn-jump-full").addEventListener("click", () => {
  jumpToNextMatching(
    (r) => METHODS.some((m) => r.results?.[m]?.prediction_status === "ready" && r.results?.[m]?.predicted_full === true),
    "현재 데이터에서 만석 위험 판정 기록을 찾지 못했습니다."
  );
});

document.getElementById("btn-jump-abstain").addEventListener("click", () => {
  jumpToNextMatching(
    (r) => METHODS.some((m) => r.results?.[m]?.prediction_status === "abstained"),
    "현재 데이터에서 보류 기록을 찾지 못했습니다."
  );
});

document.getElementById("btn-jump-unselected").addEventListener("click", () => {
  jumpToNextMatching(
    (r) => !r.selected,
    "현재 데이터에서 차량 미선택(selected: null) 기록을 찾지 못했습니다."
  );
});

document.getElementById("btn-jump-unknown-seat").addEventListener("click", () => {
  jumpToNextMatching(
    (r) => r.selected && seatCount(r.selected) === null,
    "현재 데이터에서 좌석 미상(remaining_seats: null) 기록을 찾지 못했습니다."
  );
});

const jsonDrawer = document.getElementById("json-drawer");
document.getElementById("btn-toggle-json").addEventListener("click", (e) => {
  const isHidden = jsonDrawer.hidden;
  jsonDrawer.hidden = !isHidden;
  e.target.textContent = isHidden ? "현재 프레임 JSON 닫기" : "현재 프레임 JSON 보기";
});

// =========================================================================
// 9. 실시간 모드 (index.html?mode=live)
//    백엔드(src/run_live.py)가 공개 폴더에 원자적으로 교체하는 latest.json 한 건을
//    같은 상대 경로로 주기 조회한다. 서버 종류와 무관하게 ./latest.json만 사용한다.
//    아래 live_* 사유 코드는 화면 전용이며 A·B 인터페이스로 내보내지 않는다.
// =========================================================================
const LIVE_URL = "./latest.json";
const LIVE_POLL_MS = 5000;
const LIVE_FETCH_TIMEOUT_MS = 4500;
const LIVE_MAX_AGE_SECONDS = 120;
const LIVE_CLOCK_TOLERANCE_SECONDS = 5;
const KNOWN_SOURCE_KINDS = ["live", "observed_replay", "synthetic"];

// 오류·대기 때도 이전 차량 정보와 판정은 지운다(liveHoldRecord). 원인은 상세 분석에 남긴다.
Object.assign(REASON_LABELS, {
  live_waiting: "버스 정보를 기다리고 있습니다.",
  live_fetch_failed: "버스 정보를 불러오지 못했습니다.",
  live_invalid_response: "버스 정보를 불러오지 못했습니다."
});

const live = {
  timerId: null,
  inFlight: false,
  streamId: null,
  retiredStreamIds: new Set(),
  updateId: null,
  accepted: null,      // 마지막으로 수용한 정상 GuidanceResult
  everReceived: false,
  lastPollAt: null,
  lastPollOk: null,
  note: ""
};

function isLiveMode() {
  return new URLSearchParams(window.location.search).get("mode") === "live";
}

// 마이크로초 등 3자리를 넘는 소수 초도 모든 브라우저에서 읽히도록 줄인다.
function parseIsoTime(value) {
  if (typeof value !== "string" || !value) return null;
  const normalized = value.replace(/(\.\d{3})\d+/, "$1");
  if (!/([+-]\d{2}:\d{2}|Z)$/.test(normalized)) return null;  // 시간대 없는 값은 받지 않는다
  const ms = Date.parse(normalized);
  return Number.isNaN(ms) ? null : ms;
}

function validateGuidanceResult(obj) {
  if (!obj || typeof obj !== "object" || Array.isArray(obj)) return "JSON 객체 한 건이 아닙니다";
  if (typeof obj.stream_id !== "string" || !obj.stream_id) return "stream_id 누락";
  if (!Number.isInteger(obj.update_id) || obj.update_id < 1) return "update_id가 1 이상의 정수가 아닙니다";
  if (!KNOWN_SOURCE_KINDS.includes(obj.source_kind)) return "source_kind 값이 올바르지 않습니다";
  if (parseIsoTime(obj.as_of) === null) return "as_of 시각 형식 오류";
  if (obj.last_received_at !== null && parseIsoTime(obj.last_received_at) === null) {
    return "last_received_at 시각 형식 오류";
  }
  if (obj.selected !== null && (typeof obj.selected !== "object" || Array.isArray(obj.selected))) {
    return "selected 형식 오류";
  }
  if (obj.selected && (typeof obj.selected.vehicle_id !== "string" || !obj.selected.vehicle_id)) {
    return "selected.vehicle_id 누락";
  }
  if (obj.selection_reason !== null && typeof obj.selection_reason !== "string") return "selection_reason 형식 오류";
  if (!obj.results || typeof obj.results !== "object") return "results 누락";
  for (const method of METHODS) {
    const res = obj.results[method];
    if (!res || typeof res !== "object") return `results.${method} 누락`;
    if (res.prediction_status === "ready") {
      if (typeof res.predicted_full !== "boolean") return `results.${method} 판정값 오류`;
      if (!obj.selected) return "차량 미선택인데 판정 완료 결과가 있습니다";
    } else if (res.prediction_status === "abstained") {
      if (res.predicted_full !== null || res.score !== null) return `results.${method} 보류 값 오류`;
    } else {
      return `results.${method}.prediction_status 오류`;
    }
  }
  return null;
}

// 미래 시각은 오래된 관측보다 먼저 처리해 스트림 순서 판정에 사용하지 않는다.
function liveExpiry(record, nowMs) {
  const checks = [["판단 시각(as_of)", record.as_of], ["위치 수신 시각(last_received_at)", record.last_received_at]];
  let expired = null;
  for (const [label, value] of checks) {
    if (value === null || value === undefined) continue;
    const age = (nowMs - parseIsoTime(value)) / 1000;
    if (age < -LIVE_CLOCK_TOLERANCE_SECONDS) {
      return { future: true, message: `${label}이 현재 시각보다 ${Math.round(-age)}초 앞섭니다(시계 확인)` };
    }
    if (age > LIVE_MAX_AGE_SECONDS && expired === null) {
      expired = { future: false, message: `${label}이 ${Math.round(age)}초 전입니다` };
    }
  }
  return expired;
}

// 이전 차량·판정을 남기지 않는 화면 전용 보류 레코드
function liveHoldRecord(base, reason) {
  const results = {};
  for (const method of METHODS) {
    results[method] = { prediction_status: "abstained", predicted_full: null, abstain_reason: reason, score: null };
  }
  return {
    stream_id: base?.stream_id ?? null,
    update_id: base?.update_id ?? null,
    source_kind: base?.source_kind ?? "live",
    as_of: base?.as_of ?? null,
    last_received_at: base?.last_received_at ?? null,
    selected: null,
    selection_reason: reason,
    results
  };
}

function secondsAgo(value, nowMs) {
  const ms = parseIsoTime(value);
  return ms === null ? "-" : `${Math.max(0, Math.round((nowMs - ms) / 1000))}초 전`;
}

function renderLive(displayRecord, statusClass) {
  state.records = [displayRecord];
  state.isLoadedFile = true;
  renderFrame(0);

  const badge = document.getElementById("source-kind-badge");
  const kind = displayRecord.source_kind;
  badge.textContent = kind === "live" ? "실시간" : `${SOURCE_LABELS[kind] || kind} (실시간 조회)`;
  badge.className = kind === "live" ? "mode-pill is-live" : "mode-pill is-sample";
  document.getElementById("frame-counter").textContent =
    displayRecord.update_id ? `갱신 #${displayRecord.update_id}` : "갱신 없음";

  // 백엔드가 발행은 했지만 GBIS 조회에 실패한 결과는 정상 갱신으로 보이지 않게 한다.
  const backendFailed = statusClass === "ok" && displayRecord.selection_reason === "api_unavailable";
  const backendStale = statusClass === "ok" && displayRecord.selection_reason === "stale_observation";
  const headerClass = backendFailed || backendStale ? "error" : statusClass;
  const reason = displayRecord.selection_reason;
  // 백엔드의 이번 GBIS 조회가 실패했지만 직전 위치로 판정을 유지한 경우(B5 location_api_status)를 알린다(B7).
  const apiStatus = displayRecord.location_api_status;
  let headline;
  if (headerClass === "ok" && apiStatus === "last_poll_failed") headline = "최근 조회 실패 · 직전 버스 정보로 안내 중";
  else if (headerClass === "ok") headline = "버스 정보 자동 갱신 중";
  else if (reason === "live_waiting") headline = "버스 정보를 기다리는 중";
  else if (reason === "live_fetch_failed" || reason === "live_invalid_response" || backendFailed) {
    headline = "버스 정보를 불러오지 못했습니다";
  } else headline = "최신 버스 정보를 확인할 수 없습니다";

  const update = document.getElementById("update-status");
  update.textContent = headline;
  update.className = `update-status ${headerClass === "ok" ? "is-ok" : headerClass === "error" ? "is-error" : ""}`;

  // 마지막 업데이트 = 수용한 결과의 위치 수신 시각(실제 버스 정보 수신). 브라우저 조회 시각이 아니다.
  document.getElementById("last-time-label").textContent = "마지막 업데이트";
  document.getElementById("last-received-time").textContent = formatClock(live.accepted?.last_received_at);

  // 기술 정보는 접힌 상세 분석에만 둔다.
  const nowMs = Date.now();
  const pollText = live.lastPollAt
    ? `latest.json 마지막 조회 ${new Date(live.lastPollAt).toLocaleTimeString("ko-KR", { hour12: false })} ${live.lastPollOk ? "성공" : "실패"}`
    : "latest.json 조회 전";
  const freshness = live.accepted
    ? ` · 판단 ${secondsAgo(live.accepted.as_of, nowMs)} · 위치 수신 ${secondsAgo(live.accepted.last_received_at, nowMs)}`
      + ` · 갱신 #${live.accepted.update_id}`
    : "";
  const diagnostic = `화면 조회 주기 ${LIVE_POLL_MS / 1000}초(버스 정보 수집은 백엔드 약 60초) · ${pollText}${freshness}`
    + `${apiStatus ? ` · API 수신 상태 ${apiStatus}` : ""}`
    + `${live.note ? ` · ${live.note}` : ""}${reason ? ` · 상태 코드 ${reason}` : ""}`;
  const diag = document.getElementById("live-diagnostics");
  diag.hidden = false;
  diag.textContent = diagnostic;
  const statusEl = document.getElementById("load-status");
  statusEl.textContent = diagnostic;
  statusEl.className = `load-status ${statusClass}`;
}

function showLiveHold(reason, note, record = live.accepted) {
  live.note = note;
  renderLive(liveHoldRecord(record, reason), reason === "live_waiting" ? "" : "error");
}

async function fetchLatest() {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), LIVE_FETCH_TIMEOUT_MS);
  try {
    const sep = LIVE_URL.includes("?") ? "&" : "?";
    const response = await fetch(`${LIVE_URL}${sep}_=${Date.now()}`, {
      cache: "no-store",
      headers: { "Cache-Control": "no-cache" },
      signal: controller.signal
    });
    if (!response.ok) return { kind: "http", status: response.status };
    const text = await response.text();
    try {
      return { kind: "ok", data: JSON.parse(text) };
    } catch (_) {
      return { kind: "invalid", detail: "JSON 해석 실패" };
    }
  } catch (_) {
    return { kind: "network" };
  } finally {
    clearTimeout(timeout);
  }
}

async function pollLive() {
  if (live.inFlight) return;  // 이전 요청이 끝나기 전에는 새 요청을 보내지 않는다
  live.inFlight = true;
  const startedAt = Date.now();
  try {
    const outcome = await fetchLatest();
    live.lastPollAt = Date.now();
    live.lastPollOk = outcome.kind === "ok";
    handleLiveOutcome(outcome);
  } finally {
    live.inFlight = false;
    const delay = Math.max(0, LIVE_POLL_MS - (Date.now() - startedAt));
    live.timerId = setTimeout(pollLive, delay);
  }
}

function handleLiveOutcome(outcome) {
  if (outcome.kind === "http") {
    if (outcome.status === 404 && !live.everReceived) {
      showLiveHold("live_waiting", "첫 결과 대기 (404)");
    } else {
      showLiveHold("live_fetch_failed", `HTTP ${outcome.status}`);
    }
    return;
  }
  if (outcome.kind === "network") {
    showLiveHold("live_fetch_failed", "네트워크 오류 또는 응답 시간 초과");
    return;
  }
  if (outcome.kind === "invalid") {
    showLiveHold("live_invalid_response", outcome.detail);
    return;
  }

  const problem = validateGuidanceResult(outcome.data);
  if (problem) {
    showLiveHold("live_invalid_response", problem);
    return;
  }

  const incoming = outcome.data;
  const nowMs = Date.now();
  live.everReceived = true;
  const incomingExpiry = liveExpiry(incoming, nowMs);
  if (incomingExpiry?.future) {
    const keepReason = !incoming.selected && incoming.selection_reason;
    showLiveHold(keepReason || "stale_observation", `만료: ${incomingExpiry.message}`, incoming);
    return;
  }

  let note = "";
  if (incoming.stream_id !== live.streamId) {
    const incomingTime = parseIsoTime(incoming.as_of);
    // 브라우저 시계가 뒤로 이동해 직전 수용 시각이 미래가 된 경우도 복구할 수 있다.
    const acceptedTime = live.accepted && !liveExpiry(live.accepted, nowMs)?.future
      ? parseIsoTime(live.accepted.as_of) : null;
    if (live.retiredStreamIds.has(incoming.stream_id) ||
        (acceptedTime !== null && incomingTime <= acceptedTime)) {
      note = "이전 실행 스트림 무시";
    } else {
      if (live.streamId !== null) {
        live.retiredStreamIds.add(live.streamId);
        note = "새 실행 스트림으로 전환";
      }
      live.streamId = incoming.stream_id;
      live.updateId = incoming.update_id;
      live.accepted = incoming;
    }
  } else if (incoming.update_id > live.updateId) {
    live.updateId = incoming.update_id;
    live.accepted = incoming;
  } else if (incoming.update_id < live.updateId) {
    note = `이전 갱신 #${incoming.update_id} 무시`;
  }
  // 같은 update_id는 내용을 바꾸지 않는다. 보류 화면이었다면 아래에서 그 내용으로 복구한다.

  const expired = liveExpiry(live.accepted, nowMs);
  if (expired) {
    const keepReason = !live.accepted.selected && live.accepted.selection_reason;
    showLiveHold(keepReason || "stale_observation", `만료: ${expired.message}`);
    return;
  }

  // 정상 응답이면 같은 내용이어도 다시 그린다. 보류 상태에서 복구하고 경과 시간을 갱신한다.
  live.note = note;
  renderLive(live.accepted, "ok");
}

function startLiveMode() {
  // 실시간 모드에서는 재생 조작을 막고 재생 영역을 숨긴다.
  for (const id of ["btn-play", "btn-prev", "btn-next", "btn-reset", "frame-slider", "speed-select",
    "btn-jump-full", "btn-jump-abstain", "btn-jump-unselected", "btn-jump-unknown-seat", "jsonl-file-input"]) {
    document.getElementById(id).disabled = true;
  }
  document.body.classList.add("is-live-mode");
  document.getElementById("replay-panel").hidden = true;

  const modeLink = document.getElementById("mode-link");
  modeLink.textContent = "시뮬레이션 모드로 전환";
  modeLink.href = window.location.pathname;

  showLiveHold("live_waiting", "첫 조회 중");
  pollLive();
}

if (isLiveMode()) {
  startLiveMode();
} else {
  tryAutoLoadReplay();
}
