// =========================================================================
// 1. 서비스 기준서 코드 매핑 (보류 사유, 위치 유형, 출처 구분)
// =========================================================================
const REASON_LABELS = {
  no_approaching_vehicle: "접근 중인 안내 대상 차량이 없습니다.",
  ambiguous_next_vehicle: "다음 도착 차량을 하나로 특정할 수 없습니다.",
  trip_unconfirmed: "동일 운행 여부가 확인되지 않았습니다.",
  api_unavailable: "버스 정보 API 응답을 받지 못했습니다.",
  stale_observation: "마지막 관측 시각이 오래되어 예측을 보류했습니다.",
  unknown_current_seats: "현재 잔여 좌석 정보가 미상이라 예측을 보류했습니다.",
  outside_training_support: "학습 데이터 범위를 벗어난 조건이라 예측을 보류했습니다.",
  insufficient_history: "과거 시간대 이력이 부족하여 예측을 보류했습니다.",
  model_not_trained: "예측 모델이 아직 학습되지 않았습니다.",
  position_unknown: "차량 위치가 확인되지 않아 예측을 보류했습니다.",
  model_uncertain: "모델 예측의 불확실성이 커서 예측을 보류했습니다."
};

const POSITION_LABELS = {
  at_stop: "정류장 정차 중 (at_stop)",
  between_stops: "정류장 이동 중 (between_stops)",
  unknown: "위치 상태 미상 (unknown)"
};

const SOURCE_LABELS = {
  observed_replay: "실측 재생",
  synthetic: "가상 테스트",
  live: "실시간",
  realtime: "실시간"
};

const METHODS = ["current_seat", "historical_rate", "logistic_regression"];

// 남은 정차 지점 수 표시용 (서비스 기준서: 예솔초 순번 13, 2번은 미정차 경유 지점)
const DEFAULT_TARGET_STATION_SEQ = 13;
const NON_STOP_STATION_SEQS = [2];

// 기본 자동 탐색 경로 (저장소 루트 기준 ./docs/b2-results/replay_a.jsonl 우선)
const AUTO_REPLAY_PATHS = [
  "./docs/b2-results/replay_a.jsonl",
  "../docs/b2-results/replay_a.jsonl",
  "./replay_a.jsonl"
];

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
function formatReason(code) {
  if (!code) return "상세 사유 코드 없음";
  const desc = REASON_LABELS[code];
  return desc ? `${desc} (${code})` : `보류 사유: ${code}`;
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
// =========================================================================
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
  if (state.isLoadedFile) {
    sourceBadge.textContent = sourceLabel;
    sourceBadge.className = "badge badge-source is-replay";
  } else {
    sourceBadge.textContent = `${sourceLabel} (샘플)`;
    sourceBadge.className = "badge badge-source is-sample";
  }

  document.getElementById("as-of-time").textContent = formatTimeText(record.as_of);
  document.getElementById("last-received-time").textContent = formatTimeText(record.last_received_at);

  const vehicleDetails = document.getElementById("vehicle-details");
  const vehicleUnselected = document.getElementById("vehicle-unselected");
  const vehicleTag = document.getElementById("vehicle-status-tag");

  if (!record.selected) {
    vehicleDetails.hidden = true;
    vehicleUnselected.hidden = false;
    vehicleTag.textContent = "차량 미선택";
    vehicleTag.className = "tag amber";
    document.getElementById("selection-reason-text").textContent = formatReason(record.selection_reason);
  } else {
    vehicleDetails.hidden = false;
    vehicleUnselected.hidden = true;
    vehicleTag.textContent = "안내 차량 선택됨";
    vehicleTag.className = "tag blue";

    const sel = record.selected;
    const seatBox = document.getElementById("seat-box");
    const seatEl = document.getElementById("remaining-seats");
    const seatNote = document.getElementById("seat-sub-note");

    if (sel.remaining_seats === null || sel.remaining_seats === undefined) {
      seatBox.className = "info-box seat-box is-unknown";
      seatEl.textContent = "좌석 미상";
      seatNote.textContent = "좌석 값 누락 (0석과 별도 처리)";
    } else if (sel.remaining_seats === 0) {
      seatBox.className = "info-box seat-box is-zero";
      seatEl.textContent = "0석";
      seatNote.textContent = "현재 관측 기준 만석 (0석)";
    } else {
      seatBox.className = "info-box seat-box";
      seatEl.textContent = `${sel.remaining_seats}석`;
      seatNote.textContent = "유효 관측 잔여 좌석";
    }

    document.getElementById("vehicle-id").textContent = sel.vehicle_id || "식별 불가";
    document.getElementById("vehicle-received-at").textContent = `수신: ${formatTimeText(sel.received_at)}`;
    document.getElementById("position-kind").textContent =
      POSITION_LABELS[sel.position_kind] || sel.position_kind || "미상";

    const curSeq = sel.station_seq ?? "-";
    const nextSeq = sel.next_station_seq ?? "-";
    const stopsLeft = countStopsLeft(sel, record.target_station_seq);
    const stopsText = stopsLeft === null ? "예솔초까지 남은 정차: 미상" : `예솔초까지 남은 정차: ${stopsLeft}곳`;
    document.getElementById("station-seq-info").textContent = `현재 순번: ${curSeq} → 다음: ${nextSeq} · ${stopsText}`;
    document.getElementById("eta-seconds").textContent = formatEta(sel.eta_seconds);
    document.getElementById("selection-note").textContent =
      record.selection_reason ? formatReason(record.selection_reason) : "접근 차량 선택 정상";
  }

  for (const method of METHODS) {
    renderMethodCard(method, record.results?.[method] || null);
  }

  document.getElementById("json-preview").textContent = JSON.stringify(record, null, 2);
}

function renderMethodCard(methodKey, res) {
  const card = document.getElementById(`card-${methodKey}`);
  const pill = document.getElementById(`pill-${methodKey}`);
  const verdict = document.getElementById(`verdict-${methodKey}`);
  const reason = document.getElementById(`reason-${methodKey}`);
  const scoreEl = document.getElementById(`score-${methodKey}`);

  if (!res || res.prediction_status !== "ready" || typeof res.predicted_full !== "boolean") {
    card.className = "panel method-card state-abstained";
    pill.textContent = "보류";
    pill.className = "status-pill abstained";
    verdict.textContent = "보류";
    verdict.className = "verdict-text abstained";
    reason.textContent = formatReason(res?.abstain_reason);
  } else if (res.predicted_full) {
    card.className = "panel method-card state-full";
    pill.textContent = "판정 완료";
    pill.className = "status-pill full";
    verdict.textContent = "만석 위험";
    verdict.className = "verdict-text full";
    reason.textContent = "목표 정류장 도착 시 만석(0석) 위험으로 판정했습니다.";
  } else {
    card.className = "panel method-card state-safe";
    pill.textContent = "판정 완료";
    pill.className = "status-pill safe";
    verdict.textContent = "여유";
    verdict.className = "verdict-text safe";
    reason.textContent = "목표 정류장 도착 시 잔여 좌석 여유로 판정했습니다.";
  }

  if (typeof res?.score === "number" && !Number.isNaN(res.score)) {
    scoreEl.textContent = res.score.toFixed(4);
  } else {
    scoreEl.textContent = "-";
  }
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
          `실측 재생 파일 자동 로드 완료 (${path} · 총 ${parsed.length}건)`,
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
    "가상 테스트 샘플 4건(실측 아님)을 표시 중입니다. 상단의 'replay_a.jsonl 파일 열기' 버튼으로 384건 실측 재생 파일을 불러오세요.",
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
    (r) => r.selected && (r.selected.remaining_seats === null || r.selected.remaining_seats === undefined),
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

Object.assign(REASON_LABELS, {
  live_waiting: "실시간 결과 파일(latest.json)이 아직 없습니다. 백엔드의 첫 발행을 기다리는 중입니다.",
  live_fetch_failed: "실시간 결과 파일(latest.json)을 불러오지 못해 이전 차량 정보와 판정을 지웠습니다.",
  live_invalid_response: "실시간 결과 형식이 올바르지 않아 이전 차량 정보와 판정을 지웠습니다."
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
  badge.className = kind === "live" ? "badge badge-source is-live" : "badge badge-source is-sample";
  document.getElementById("frame-counter").textContent =
    displayRecord.update_id ? `갱신 #${displayRecord.update_id}` : "갱신 없음";

  const nowMs = Date.now();
  const pollText = live.lastPollAt
    ? `마지막 조회 ${new Date(live.lastPollAt).toLocaleTimeString("ko-KR", { hour12: false })} ${live.lastPollOk ? "성공" : "실패"}`
    : "조회 전";
  const freshness = live.accepted
    ? ` · 판단 ${secondsAgo(live.accepted.as_of, nowMs)} · 위치 수신 ${secondsAgo(live.accepted.last_received_at, nowMs)}`
    : "";
  const statusEl = document.getElementById("load-status");
  statusEl.textContent = `실시간 조회 중 (${LIVE_POLL_MS / 1000}초 간격, ${LIVE_URL}) · ${pollText}${freshness}${live.note ? ` · ${live.note}` : ""}`;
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
  // 실시간 모드에서는 재생 조작을 막는다.
  for (const id of ["btn-play", "btn-prev", "btn-next", "btn-reset", "frame-slider", "speed-select",
    "btn-jump-full", "btn-jump-abstain", "btn-jump-unselected", "btn-jump-unknown-seat", "jsonl-file-input"]) {
    document.getElementById(id).disabled = true;
  }
  document.querySelector(".replay-panel").classList.add("is-disabled");
  document.querySelector("label[for='jsonl-file-input']").classList.add("is-disabled");
  const statsGrid = document.querySelector(".stats-grid");
  if (statsGrid) statsGrid.hidden = true;
  const summaryTitle = document.querySelector(".summary-top h2");
  if (summaryTitle) summaryTitle.textContent = "실시간 조회 결과";

  const modeLink = document.getElementById("mode-link");
  modeLink.textContent = "실측 재생으로 돌아가기";
  modeLink.href = window.location.pathname;

  showLiveHold("live_waiting", "첫 조회 중");
  pollLive();
}

if (isLiveMode()) {
  startLiveMode();
} else {
  tryAutoLoadReplay();
}
