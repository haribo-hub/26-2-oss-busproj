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

tryAutoLoadReplay();
