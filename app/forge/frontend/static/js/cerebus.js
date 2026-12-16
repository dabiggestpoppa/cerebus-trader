/* ========================================================================
   CEREBUS — Intelligence Terminal (BA-58)
   Operator-facing workstation over the governed FORGE surfaces.
   Same-origin static script. No build step, no framework, no CDN.

   Security:
   * credentials live in page memory only (never storage, never a URL);
   * session validity is revalidated against /forge/v1/ask/session/verify;
   * logout aborts in-flight requests so they cannot repopulate state;
   * every rendered string is escaped.
   ======================================================================== */

"use strict";

const CONFIG = {
  base: window.location.origin,
  askPath: "/forge/v1/ask",
  verifyPath: "/forge/v1/ask/session/verify",
  readinessPath: "/forge/v1/ask/readiness",
  appReadinessPath: "/forge/v1/application/readiness",
  marketsPath: "/forge/v1/markets",
  marketPath: (i) => `/forge/v1/markets/${encodeURIComponent(i)}`,
  barsPath: (i, tf) => `/forge/v1/markets/${encodeURIComponent(i)}/bars?timeframe=${encodeURIComponent(tf)}&limit=500`,
  structurePath: (i) => `/forge/v1/markets/${encodeURIComponent(i)}/structure`,
  modelsPath: "/forge/v1/models",
  modelPath: (id) => `/forge/v1/models/${encodeURIComponent(id)}`,
  snapshotPath: (id) => `/forge/v1/models/${encodeURIComponent(id)}/snapshot`,
  researchPath: "/forge/v1/research",
  researchDetailPath: (id) => `/forge/v1/research/${encodeURIComponent(id)}`,
  statisticsPath: "/forge/v1/research/statistics",
};

const state = {
  token: null,
  sessionActive: true,
  history: [],
  isAsking: false,
  abortController: null,
  markets: {},
  models: null,
  modelsError: null,
  research: null,
  researchError: null,
  statistics: null,
  selectedModel: null,
  modelDetail: null,
  modelSnapshot: null,
  selectedEvidence: null,
  marketIndex: null,
  intel: { instrument: "XAUUSD", model: null, market: null, snapshot: null, error: null },
  chart: { instrument: "XAUUSD", timeframe: "H1", bars: [], offset: 0, span: 60, hover: null, error: null, market: null, snapshot: null, structure: null, layers: { L1: true, L2: true, L3: true } },
  readiness: null,
};

const els = {};
document.addEventListener("DOMContentLoaded", () => {
  [
    "login-screen","app-shell","token-input","login-btn","login-status","logout-btn","user-label",
    "menu-toggle","question-form","question-input","ask-btn","ask-spinner","ask-status","answer-body",
    "history-list","current-depth","ask-mode","provider-badge","corpus-foot","toast","toast-message",
    "intel-instrument","intel-model","intel-asof","intel-load","intel-body",
    "chart-instrument","chart-timeframe","chart-canvas","chart-tip","chart-status","chart-inspect",
    "chart-overlays","chart-replay-back","chart-reset","chart-reload","chart-gold",
    "chart-layer-l1","chart-layer-l2","chart-layer-l3",
    "model-search","model-instrument","model-layer","models-reload","models-list","model-detail",
    "research-search","research-instrument","research-reload","research-list","research-detail",
    "readiness-body","system-body","system-reload",
  ].forEach((id) => {
    const node = document.getElementById(id);
    els[id] = node;          // hyphenated ids are the keys used throughout
    els[camel(id)] = node;   // camel aliases kept for readability
  });
  init();
});

function camel(id) {
  return id.replace(/-([a-z])/g, (_, c) => c.toUpperCase());
}

/* ---------------------------------------------------------------- helpers */

function escapeHtml(text) {
  if (text == null) return "";
  return String(text)
    .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;").replace(/'/g, "&#x27;");
}

function api(path, options = {}) {
  const headers = Object.assign(
    { "Cache-Control": "no-store" },
    state.token ? { Authorization: `Bearer ${state.token}` } : {},
    options.headers || {}
  );
  return fetch(`${CONFIG.base}${path}`, Object.assign({}, options, { headers }));
}

function setHtml(target, html) {
  const node = typeof target === "string" ? document.getElementById(target) : target;
  if (node) node.innerHTML = html;
}

function chip(label, kind) {
  return `<span class="chip ${kind || "chip-muted"}">${escapeHtml(label)}</span>`;
}

function showStatus(message, kind) {
  if (!els.toast) return;
  els.toastMessage.textContent = message;
  els.toast.className = "toast show" + (kind === "error" ? " error" : "");
  setTimeout(() => { els.toast.className = "toast"; }, 5000);
}

function emptyState(text, kind) {
  return `<div class="empty-state ${kind || ""}">${escapeHtml(text)}</div>`;
}

function fmtTime(iso) {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return String(iso);
  return d.toISOString().replace("T", " ").replace(".000Z", "Z").replace("Z", " UTC");
}

/* ------------------------------------------------------------ bootstrap */

function init() {
  state.token = null;
  els.loginBtn.addEventListener("click", handleLogin);
  els["token-input"].addEventListener("keydown", (e) => { if (e.key === "Enter") handleLogin(); });
  els["logout-btn"].addEventListener("click", handleLogout);
  els["question-form"].addEventListener("submit", handleAskSubmit);
  els["menu-toggle"].addEventListener("click", toggleSidebar);
  document.querySelectorAll(".nav-item").forEach((item) => {
    item.addEventListener("click", () => selectScreen(item.dataset.screen, item));
  });
  els["intel-load"].addEventListener("click", loadIntelligence);
  els["intel-instrument"].addEventListener("change", loadIntelligence);
  els["intel-model"].addEventListener("change", loadIntelligence);
  els["chart-reload"].addEventListener("click", () => loadChart(true));
  els["chart-instrument"].addEventListener("change", () => { state.chart.offset = 0; loadChart(true); });
  els["chart-timeframe"].addEventListener("change", () => { state.chart.offset = 0; loadChart(true); });
  els["chart-reset"].addEventListener("click", () => { state.chart.offset = 0; state.chart.span = 60; drawChart(); });
  els["chart-replay-back"].addEventListener("click", replayBack);
  ["l1", "l2", "l3"].forEach((layer) => {
    const box = els[`chart-layer-${layer}`];
    if (!box) return;
    box.addEventListener("change", () => {
      state.chart.layers[layer.toUpperCase()] = box.checked;
      drawChart();
    });
  });
  els["model-search"].addEventListener("input", renderModels);
  els["model-instrument"].addEventListener("change", renderModels);
  els["model-layer"].addEventListener("change", renderModels);
  els["models-reload"].addEventListener("click", () => loadModels(true));
  els["research-search"].addEventListener("input", renderResearch);
  els["research-instrument"].addEventListener("change", renderResearch);
  els["research-reload"].addEventListener("click", () => loadResearch(true));
  els["system-reload"].addEventListener("click", () => { loadReadiness(); renderSystem(); });
  bindChartInteraction();
  showScreen("login-screen");
  pollReadiness();
  setInterval(() => { pollSession(); pollReadiness(); }, 30000);
}

/* --------------------------------------------------------- authentication */

function showLoginStatus(message) {
  if (els["login-status"]) els["login-status"].textContent = message || "";
}

function setLoginBusy(busy) {
  els["login-btn"].disabled = busy;
  els["login-btn"].textContent = busy ? "Verifying…" : "Enter terminal";
  els["token-input"].disabled = busy;
}

async function handleLogin() {
  const raw = (els["token-input"].value || "").trim();
  showLoginStatus("");
  if (!raw) { showLoginStatus("Paste the operator bearer token before entering the terminal."); return; }
  const token = raw.toLowerCase().startsWith("bearer ") ? raw.slice(7).trim() : raw;
  setLoginBusy(true);
  try {
    const res = await fetch(`${CONFIG.base}${CONFIG.verifyPath}`, {
      headers: { Authorization: `Bearer ${token}`, "Cache-Control": "no-store" },
    });
    if (res.ok) {
      const body = await res.json().catch(() => ({}));
      if (body.outcome === "SESSION_VALID") {
        state.token = token;
        state.sessionActive = true;
        els["token-input"].value = "";
        enterApp();
        return;
      }
    }
    showLoginStatus(res.status === 401
      ? "Credential rejected by the server: it is missing, invalid, expired or revoked."
      : `Server returned ${res.status}. Is the application running?`);
  } catch (err) {
    showLoginStatus(`Unable to reach the local endpoint: ${err.message || err}`);
  } finally {
    setLoginBusy(false);
  }
}

function enterApp() {
  els["login-screen"].style.display = "none";
  els["app-shell"].style.display = "grid";
  els["user-label"].textContent = "local operator";
  showScreen("screen-ask");
  renderAnswer(null);
  renderHistory();
  pollReadiness();
  loadModels();
  loadResearch();
  loadChart(true);
  loadIntelligence();
}

function handleLogout() {
  state.sessionActive = false;
  state.token = null;
  if (state.abortController) { try { state.abortController.abort(); } catch (_) {} state.abortController = null; }
  state.history = [];
  state.models = null;
  state.research = null;
  state.statistics = null;
  state.selectedModel = null;
  state.modelDetail = null;
  state.modelSnapshot = null;
  state.selectedEvidence = null;
  state.markets = {};
  state.marketIndex = null;
  state.chart.bars = [];
  state.chart.market = null;
  state.chart.snapshot = null;
  state.intel.market = null;
  state.intel.snapshot = null;
  els["app-shell"].style.display = "none";
  els["login-screen"].style.display = "flex";
  els["token-input"].value = "";
  showLoginStatus("");
  renderAnswer(null);
  renderHistory();
  renderModels();
  renderResearch();
  drawChart();
  setHtml("intel-body", emptyState("Sign in to load instrument intelligence."));
}

async function pollSession() {
  if (!state.sessionActive || !state.token) return;
  try {
    const res = await api(CONFIG.verifyPath);
    if (res.status === 401 || res.status === 403 || !res.ok) { handleLogout(); }
  } catch (_) { /* network failure: revalidate on the next poll */ }
}

/* ------------------------------------------------------------- navigation */

function showScreen(id) {
  document.querySelectorAll(".screen").forEach((s) => s.classList.toggle("active", s.id === id));
}

function selectScreen(id, item) {
  if (!id) return;
  document.querySelectorAll(".nav-item").forEach((i) => i.classList.toggle("active", i === item));
  showScreen(id);
  if (id === "screen-system") { loadReadiness(); renderSystem(); }
  if (id === "screen-models") { renderModels(); if (state.selectedModel) openModel(state.selectedModel); }
  if (id === "screen-research") renderResearch();
  if (id === "screen-intel") loadIntelligence();
  if (id === "screen-chart") loadChart(false);
  if (id === "screen-ask") renderHistory();
  closeSidebar();
}

function toggleSidebar() {
  const open = !els["app-shell"].classList.contains("sidebar-open");
  els["app-shell"].classList.toggle("sidebar-open", open);
  const sidebar = document.querySelector("aside.sidebar");
  if (sidebar) sidebar.classList.toggle("open", open);
  els["menu-toggle"].setAttribute("aria-expanded", String(open));
}

function closeSidebar() {
  els["app-shell"].classList.remove("sidebar-open");
  const sidebar = document.querySelector("aside.sidebar");
  if (sidebar) sidebar.classList.remove("open");
  els["menu-toggle"].setAttribute("aria-expanded", "false");
}

/* ------------------------------------------------------------- ask flow */

function handleAskSubmit(event) {
  event.preventDefault();
  askQuestion();
}

async function askQuestion() {
  const query = (els["question-input"].value || "").trim();
  if (!query || state.isAsking) return;
  if (!state.token) { showStatus("No session credential. Sign in first.", "error"); return; }

  if (state.abortController) { try { state.abortController.abort(); } catch (_) {} }
  state.abortController = new AbortController();

  setAsking(true);
  renderAnswer(null, "Governing the question…");
  const id = String(Date.now());

  try {
    const res = await fetch(`${CONFIG.base}${CONFIG.askPath}`, {
      method: "POST",
      headers: {
        Authorization: `Bearer ${state.token}`,
        "Content-Type": "application/json",
        "X-Request-Id": `fg-ui-${id}`,
        "Cache-Control": "no-store",
      },
      body: JSON.stringify({ query, detail: null }),
      signal: state.abortController.signal,
    });
    const body = await res.json().catch(() => ({}));
    if (!state.sessionActive) return;
    state.history.unshift({ id, query, status: res.status, body, ts: new Date().toISOString() });
    if (state.history.length > 50) state.history.pop();
    renderHistory();
    if (!res.ok) { renderHttpError(res.status, body); return; }
    renderAnswer(body);
  } catch (err) {
    if (err.name === "AbortError") return;
    if (!state.sessionActive) return;
    renderAnswer({
      contract: "FORGE_ASK_CEREBUS_HTTP_V1",
      request_id: id,
      outcome: "INTERNAL_ERROR",
      stage: "client",
      code: "NETWORK_ERROR",
      data: { detail: err.message || String(err), claims: [], citations: [], numbers: [], sections: [], limitations: [] },
    });
  } finally {
    state.abortController = null;
    setAsking(false);
  }
}

function setAsking(asking) {
  state.isAsking = asking;
  els["ask-btn"].disabled = asking;
  els["ask-btn"].textContent = asking ? "Governing…" : "Ask";
  els["ask-spinner"].style.display = asking ? "inline-block" : "none";
  els["ask-status"].textContent = asking ? "governing query…" : "";
  els["question-input"].disabled = asking;
  if (!asking) els["question-input"].focus();
}

function renderHttpError(status, body) {
  const map = {
    401: ["AUTHENTICATION_REQUIRED", "Session credential is missing, invalid, expired or revoked. Sign in again."],
    403: ["CAPABILITY_REQUIRED", "Authenticated, but this session lacks the corpus.read.member capability."],
    422: ["MALFORMED_REQUEST", "The request could not be validated. Check the query and try again."],
    502: ["PROVIDER_REFUSAL", "The governed gateway refused before an answer existed. No partial answer is issued."],
    500: ["INTERNAL_ERROR", "An internal failure occurred. Note the request_id and retry."],
  };
  const [code, detail] = map[status] || ["REQUEST_FAILED", `HTTP ${status}`];
  renderAnswer({
    contract: "FORGE_ASK_CEREBUS_HTTP_V1",
    request_id: body && body.request_id,
    outcome: code,
    code,
    stage: "http",
    http_status: status,
    data: { detail, claims: [], citations: [], numbers: [], sections: [], limitations: [] },
  });
}

function renderAnswer(envelope, placeholder) {
  const container = els["answer-body"];
  if (!container) return;
  container.innerHTML = "";
  if (!envelope) {
    container.innerHTML = emptyState(placeholder || "Ask a governed question. Answers cite the authorized corpus; unsupported questions return a governed refusal.");
    return;
  }
  const data = envelope.data || {};
  const outcome = envelope.outcome || data.outcome || "";
  const answered = outcome === "ANSWER" || data.outcome_service === "ANSWER";
  const mode = data.inference_mode || envelope.inference_mode || "";

  const strip = document.createElement("div");
  strip.className = "answer-strip";
  strip.innerHTML = `
    <span class="outcome-label ${answered ? "ok" : "bad"}">${answered ? "VALIDATED SOURCE-BACKED ANSWER" : "GOVERNED REFUSAL / ERROR"}</span>
    ${mode ? chip(`inference: ${mode}`, "chip-gold") : ""}
    ${data.plan_id ? chip(`plan: ${String(data.plan_id).slice(0, 18)}…`) : ""}
    ${envelope.request_id ? `<span class="req-id">request_id: ${escapeHtml(envelope.request_id)}</span>` : ""}
  `;
  container.appendChild(strip);

  if (!answered) {
    const card = document.createElement("div");
    card.className = "refusal";
    card.innerHTML = `
      <div class="refusal-code">${escapeHtml(data.code || envelope.code || "REFUSAL")}</div>
      <div class="refusal-detail">${escapeHtml(data.detail || "No answer was issued.")}</div>
      ${(data.findings || []).length ? `<ul class="bullets">${data.findings.map((f) => `<li>${escapeHtml(f)}</li>`).join("")}</ul>` : ""}
      ${(data.limitations || []).length ? `<div class="sub-head">Inherited limitations</div><ul class="bullets">${data.limitations.map((l) => `<li>${escapeHtml(l)}</li>`).join("")}</ul>` : ""}
    `;
    container.appendChild(card);
    return;
  }

  // The presentation compiler emits a fixed placeholder for a field the
  // authorized package does not carry. Showing those as answer content adds
  // no information, so they are removed here; a section that only held
  // placeholders is dropped rather than rendered empty. No text is invented.
  const PLACEHOLDER = /not encoded in the authorized context/i;
  const sections = (data.sections || [])
    .map((s) => Object.assign({}, s, {
      bullets: (s.bullets || []).filter((b) => !PLACEHOLDER.test(String(b))),
    }))
    .filter((s) => s.bullets.length);

  if (sections.length) {
    const box = document.createElement("div");
    box.className = "answer-sections";
    box.innerHTML = sections.map((s) => `
      <div class="answer-section">
        <div class="section-head">${escapeHtml(s.heading || "")}</div>
        <ul class="bullets">${(s.bullets || []).map((b) => `<li>${escapeHtml(b)}</li>`).join("")}</ul>
      </div>`).join("");
    container.appendChild(box);
  }

  if ((data.claims || []).length) {
    const box = document.createElement("div");
    box.className = "claims";
    box.innerHTML = `<div class="sub-head">Claims</div>` + data.claims.map((c) => `
      <div class="claim">
        <div class="claim-head">
          <span class="claim-label">${escapeHtml(c.epistemic_label || "")}</span>
          ${c.layer ? chip(`L:${c.layer}`) : ""}
          ${(c.source_refs || []).map((r) => chip(r, "chip-gold")).join("")}
        </div>
        <div class="claim-text">${escapeHtml(c.text || "")}</div>
      </div>`).join("");
    container.appendChild(box);
  }

  if ((data.numbers || []).length) {
    const box = document.createElement("div");
    box.className = "numbers";
    box.innerHTML = `<div class="sub-head">Numbers (verbatim from source)</div>` + data.numbers.map((n) => `
      <div class="number"><strong>${escapeHtml(n.value_text || "")}</strong>
      ${n.unit ? `<span class="muted">${escapeHtml(n.unit)}</span>` : ""}
      <span class="muted-small">${escapeHtml(n.source_ref_id || "")}</span></div>`).join("");
    container.appendChild(box);
  }

  if ((data.citations || []).length) {
    const box = document.createElement("div");
    box.className = "citations";
    box.innerHTML = `<div class="sub-head">Citations</div>` + data.citations.map((c) => `
      <div class="citation">
        <span class="citation-id">${escapeHtml(c.source_ref_id || "")}</span>
        ${c.source_ref_type ? chip(c.source_ref_type) : ""}
        ${c.source_status ? chip(c.source_status) : ""}
        ${c.generation ? `<span class="muted-small">${escapeHtml(c.generation)}</span>` : ""}
      </div>`).join("");
    container.appendChild(box);
  }

  if ((data.limitations || []).length) {
    const box = document.createElement("div");
    box.className = "limitations";
    box.innerHTML = `<div class="sub-head">Inherited limitations</div><ul class="bullets">${data.limitations.map((l) => `<li>${escapeHtml(l)}</li>`).join("")}</ul>`;
    container.appendChild(box);
  }

  if (data.as_of) {
    const foot = document.createElement("div");
    foot.className = "answer-foot";
    foot.textContent = `as of ${fmtTime(data.as_of)}`;
    container.appendChild(foot);
  }
}

function renderHistory() {
  const list = els["history-list"];
  if (!list) return;
  if (!state.history.length) { list.innerHTML = emptyState("No questions this session."); return; }
  list.innerHTML = state.history.map((entry, index) => `
    <button class="history-item" data-index="${index}">
      <span class="history-q">${escapeHtml(entry.query)}</span>
      <span class="history-meta">${entry.status} · ${new Date(entry.ts).toLocaleTimeString()}</span>
    </button>`).join("");
  list.querySelectorAll(".history-item").forEach((node) => {
    node.addEventListener("click", () => {
      const entry = state.history[Number(node.dataset.index)];
      if (entry) renderAnswer(entry.body);
    });
  });
}

/* -------------------------------------------------------- readiness/badges */

async function pollReadiness() {
  try {
    const res = await api(CONFIG.readinessPath);
    if (!res.ok) return;
    const body = await res.json();
    if (!state.sessionActive) return;
    state.readiness = body;
    renderBadges(body);
  } catch (_) { /* leave the last known badge */ }
}

function renderBadges(body) {
  const provider = body.provider || {};
  const mode = body.inference_mode || "—";
  const selected = provider.selected || "offline";
  const available = provider.available === true;
  const label = `inference: ${mode} · ${selected}${available ? "" : " (not configured)"}`;
  if (els["provider-badge"]) {
    els["provider-badge"].textContent = label;
    els["provider-badge"].className = `chip ${available ? "chip-ok" : "chip-warn"}`;
    els["provider-badge"].title = (provider.missing_requirements || []).length
      ? `Missing: ${provider.missing_requirements.join(", ")}`
      : `provider ${selected}`;
  }
  if (els["ask-mode"]) els["ask-mode"].textContent = `mode: ${mode}`;
  if (els["corpus-foot"]) {
    const status = body.corpus_status || "—";
    els["corpus-foot"].textContent = `corpus: ${body.corpus_mode || "—"} · ${status}`;
  }
}

async function loadReadiness() {
  const target = els["readiness-body"];
  if (!target) return;
  target.innerHTML = emptyState("Loading readiness…");
  try {
    const res = await api(CONFIG.appReadinessPath);
    const body = await res.json().catch(() => ({}));
    const deps = body.dependencies || {};
    const rows = Object.entries(deps).map(([key, dep]) => {
      const status = (dep && dep.status) || "unavailable";
      const kind = status === "READY" || status === "ready" ? "ready"
        : status === "DEGRADED" || status === "degraded" || status === "CONFIGURED_NOT_QUALIFIED" ? "degraded" : "unavailable";
      const detail = dep && dep.note ? dep.note : (dep && dep.source ? dep.source : "");
      return `<div class="card">
        <div class="card-head">${escapeHtml(key)}</div>
        <div class="status-row"><span class="status-dot ${kind}"></span>${escapeHtml(status)}</div>
        ${detail ? `<div class="card-note">${escapeHtml(detail)}</div>` : ""}
      </div>`;
    }).join("");
    target.innerHTML = `<div class="card">
        <div class="card-head">application</div>
        <div class="status-row"><span class="status-dot ${body.status === "READY" ? "ready" : "degraded"}"></span>${escapeHtml(body.status || "—")}</div>
        <div class="card-note">profile ${escapeHtml(body.profile || "—")}</div>
      </div>` + rows;
  } catch (err) {
    target.innerHTML = emptyState(`Readiness unavailable: ${err.message || err}`, "error");
  }
  renderSystem();
}

function renderSystem() {
  const panel = els["system-body"];
  if (!panel) return;
  const body = state.readiness || {};
  const provider = body.provider || {};
  const missing = provider.missing_requirements || [];
  panel.innerHTML = `
    <div class="card">
      <div class="card-head">inference provider</div>
      <div class="card-note">selected: ${escapeHtml(provider.selected || "offline")}<br>
        model: ${escapeHtml(provider.model || "deterministic-offline-v1")}<br>
        live: ${provider.live ? "yes" : "no"} · available: ${provider.available ? "yes" : "no"}</div>
      ${missing.length ? `<div class="dep-list">missing: ${missing.map((m) => chip(m, "chip-warn")).join("")}</div>` : ""}
    </div>
    <div class="card">
      <div class="card-head">governed boundaries</div>
      <div class="card-note">deterministic answers only unless a provider is activated · no trade execution ·
        statistics unratified (EV-GATE-09) · live market data unqualified</div>
    </div>`;
}

/* ---------------------------------------------------------------- models */

async function loadModels(force) {
  if (!state.token) return;
  if (state.models && !force) { renderModels(); return; }
  setHtml("models-list", emptyState("Loading model registry…"));
  try {
    const res = await api(CONFIG.modelsPath);
    const body = await res.json().catch(() => ({}));
    if (!res.ok || body.outcome !== "OK") {
      state.models = null;
      state.modelsError = body.detail || body.code || `models returned HTTP ${res.status}`;
      renderModels();
      return;
    }
    state.models = body.models || [];
    state.modelsError = null;
    indexModelFilters();
    renderModels();
    populateIntelModels();
  } catch (err) {
    state.models = null;
    state.modelsError = `unable to reach models endpoint: ${err.message || err}`;
    renderModels();
  }
}

function indexModelFilters() {
  const models = state.models || [];
  const instruments = new Set();
  const layers = new Set();
  models.forEach((m) => {
    (m.market_scope || []).forEach((s) => instruments.add(s));
    if (m.layer) layers.add(m.layer);
    if (m.registry_layer) layers.add(m.registry_layer);
  });
  const instSelect = els["model-instrument"];
  if (instSelect) {
    const current = instSelect.value;
    instSelect.innerHTML = `<option value="">all</option>` +
      [...instruments].sort().map((i) => `<option value="${escapeHtml(i)}">${escapeHtml(i)}</option>`).join("");
    instSelect.value = current;
  }
  const layerSelect = els["model-layer"];
  if (layerSelect) {
    const current = layerSelect.value;
    layerSelect.innerHTML = `<option value="">all</option>` +
      [...layers].sort().map((l) => `<option value="${escapeHtml(l)}">${escapeHtml(l)}</option>`).join("");
    layerSelect.value = current;
  }
}

function filteredModels() {
  const term = (els["model-search"].value || "").trim().toLowerCase();
  const instrument = els["model-instrument"].value;
  const layer = els["model-layer"].value;
  return (state.models || []).filter((m) => {
    if (term && !(`${m.model_id} ${m.title || ""}`.toLowerCase().includes(term))) return false;
    if (instrument && !(m.market_scope || []).includes(instrument)) return false;
    if (layer && m.layer !== layer && m.registry_layer !== layer) return false;
    return true;
  });
}

function renderModels() {
  const list = els["models-list"];
  if (!list) return;
  if (state.modelsError) { list.innerHTML = emptyState(state.modelsError, "error"); return; }
  if (!state.models) { list.innerHTML = emptyState("Sign in to load the registered model inventory."); return; }
  const rows = filteredModels();
  if (!rows.length) { list.innerHTML = emptyState("No model matches the current filters."); return; }
  list.innerHTML = rows.map((m) => {
    const active = state.selectedModel === m.model_id ? " active" : "";
    return `<button class="list-row${active}" data-model="${escapeHtml(m.model_id)}">
      <span class="row-main">${escapeHtml(m.model_id)}</span>
      <span class="row-sub">${escapeHtml(m.title || "no card attached")}</span>
      <span class="row-meta">${chip(m.layer || m.registry_layer || "layer —", "chip-gold")}
        ${chip((m.market_scope || []).join(", ") || "cross-asset")}
        ${m.materializable ? chip("materializable", "chip-ok") : chip("no runtime", "chip-warn")}</span>
    </button>`;
  }).join("");
  list.querySelectorAll(".list-row").forEach((node) => {
    node.addEventListener("click", () => openModel(node.dataset.model));
  });
}

async function openModel(modelId) {
  state.selectedModel = modelId;
  renderModels();
  const detail = els["model-detail"];
  detail.innerHTML = emptyState("Loading model workspace…");
  try {
    const [detailRes, snapRes] = await Promise.all([
      api(CONFIG.modelPath(modelId)),
      api(`${CONFIG.snapshotPath(modelId)}?instrument_id=${encodeURIComponent(currentInstrumentFor(modelId))}`),
    ]);
    const model = await detailRes.json().catch(() => ({}));
    const snap = await snapRes.json().catch(() => ({}));
    if (!state.sessionActive) return;
    renderModelDetail(modelId, model, snap, detailRes.status, snapRes.status);
  } catch (err) {
    detail.innerHTML = emptyState(`Model workspace unavailable: ${err.message || err}`, "error");
  }
}

function currentInstrumentFor(modelId) {
  const card = (state.models || []).find((m) => m.model_id === modelId);
  const scope = (card && card.market_scope) || [];
  return scope[0] || state.intel.instrument || "XAUUSD";
}

function renderModelDetail(modelId, body, snapshotBody, status, snapStatus) {
  const detail = els["model-detail"];
  if (status !== 200 || body.outcome !== "OK") {
    detail.innerHTML = emptyState(body.detail || body.code || `model returned HTTP ${status}`, "error");
    return;
  }
  const model = body.model || {};
  const snapshot = (snapStatus === 200 && snapshotBody.snapshot) ? snapshotBody.snapshot : null;
  state.modelDetail = body;
  state.modelSnapshot = snapshot;
  const levels = (snapshot && snapshot.structural_levels) || [];
  const subStates = (snapshot && snapshot.sub_states) || [];
  detail.innerHTML = `
    <div class="detail-head">
      <div>
        <div class="detail-title">${escapeHtml(model.model_id)}</div>
        <div class="detail-sub">${escapeHtml(model.title || "no title on card")}</div>
      </div>
      <div class="detail-chips">
        ${chip(model.layer || "layer —", "chip-gold")}
        ${chip(`version ${model.model_version || "—"}`)}
        ${chip(`scope ${(model.market_scope || []).join(", ") || "cross-asset"}`)}
        ${model.registry_resolved ? chip("registry resolved", "chip-ok") : chip("unregistered", "chip-warn")}
        ${model.materializable ? chip("materializable", "chip-ok") : chip("not materializable", "chip-warn")}
      </div>
    </div>

    <div class="detail-block">
      <div class="sub-head">Definition</div>
      <div class="kv">
        <span>lifecycle</span><span>${escapeHtml(model.lifecycle || "not stated")}</span>
        <span>reported status</span><span>${escapeHtml(model.reported_status || "not stated")}</span>
        <span>registry layer</span><span>${escapeHtml(model.registry_layer || "—")}</span>
        <span>source path</span><span class="mono">${escapeHtml(model.source_path || "not stated")}</span>
      </div>
    </div>

    <div class="detail-block">
      <div class="sub-head">Model state ${snapshot ? `<span class="muted-small">snapshot ${escapeHtml(String(snapshot.snapshot_id).slice(0, 24))}</span>` : ""}</div>
      ${snapshot ? `
        <div class="kv">
          <span>state</span><span>${escapeHtml(snapshot.model_state || "—")}</span>
          <span>quality</span><span>${escapeHtml(snapshot.quality || "—")}</span>
          <span>as of</span><span>${escapeHtml(fmtTime(snapshot.as_of))}</span>
          <span>data cutoff</span><span>${escapeHtml(fmtTime(snapshot.data_cutoff))}</span>
          <span>input bars</span><span>${escapeHtml(String(snapshot.input_bar_count))}</span>
          <span>layer</span><span>${escapeHtml(snapshot.layer || "—")}</span>
        </div>
        <div class="sub-head">Substates</div>
        ${subStates.length ? `<ul class="bullets">${subStates.map((s) => `<li>${escapeHtml(s.label || s.name || "substate")} = <strong>${escapeHtml(s.state || "")}</strong></li>`).join("")}</ul>`
          : `<div class="card-note">No substates were produced for this snapshot. The runtime emitted ${escapeHtml(snapshot.model_state || "a partial state")} with zero substate records.</div>`}
        <div class="sub-head">Structural levels</div>
        ${levels.length ? `<ul class="bullets">${levels.map((l) => `<li>${escapeHtml(l.level_id || l.id || JSON.stringify(l))}</li>`).join("")}</ul>`
          : `<div class="card-note">No structural level was produced. Dependency: the model snapshot carries an empty level set (coordinate projection not applied at this cutoff).</div>`}
        <div class="sub-head">Setup eligibility</div>
        <div class="card-note">${escapeHtml(JSON.stringify(snapshot.setup_eligibility || {}))}</div>
        ${(snapshot.limitations || []).length ? `<div class="sub-head">Limitations</div><ul class="bullets">${snapshot.limitations.map((l) => `<li>${escapeHtml(l)}</li>`).join("")}</ul>` : ""}
      ` : `<div class="card-note">No governed snapshot matches this model for instrument ${escapeHtml(currentInstrumentFor(modelId))}.
        ${snapStatus === 404 ? `Resolution code: <span class="mono">${escapeHtml(snapshotBody.code || snapshotBody.resolution || "SNAPSHOT_UNAVAILABLE")}</span>.` : ""}</div>`}
    </div>

    <div class="detail-block">
      <div class="sub-head">Historical snapshot</div>
      <div class="inline-form">
        <label class="field"><span>as of (ISO-8601)</span><input type="text" id="snapshot-asof" placeholder="2026-12-08T18:00:00Z"></label>
        <label class="field"><span>instrument</span><input type="text" id="snapshot-instrument" value="${escapeHtml(currentInstrumentFor(modelId))}" size="10"></label>
        <button class="btn" id="snapshot-load">Resolve as of</button>
      </div>
      <div id="snapshot-result" class="card-note">Pick a cutoff to resolve the snapshot that governed that instant. There is no silent fallback to the latest snapshot.</div>
    </div>

    <div class="detail-block">
      <div class="sub-head">Linked research</div>
      ${(body.claims || []).length ? `<ul class="bullets">${body.claims.map((c) => `<li><span class="mono">${escapeHtml(c.claim_id || "")}</span> ${escapeHtml(c.claim_text || c.text || "")}</li>`).join("")}</ul>`
        : `<div class="card-note">No claim is linked to this model in the active corpus.</div>`}
      ${(body.evidence || []).length ? `<div class="sub-head">Evidence</div><ul class="bullets">${body.evidence.map((e) => `<li><button class="link-btn" data-evidence="${escapeHtml(e.evidence_id || "")}">${escapeHtml(e.evidence_id || "")}</button> ${escapeHtml(e.title || "")}</li>`).join("")}</ul>`
        : `<div class="card-note">No evidence card is linked to this model.</div>`}
    </div>
  `;
  const loader = detail.querySelector("#snapshot-load");
  if (loader) loader.addEventListener("click", () => resolveSnapshot(modelId));
  detail.querySelectorAll("[data-evidence]").forEach((node) => {
    node.addEventListener("click", () => {
      selectScreen("screen-research", document.querySelector('.nav-item[data-screen="screen-research"]'));
      openEvidence(node.dataset.evidence);
    });
  });
}

async function resolveSnapshot(modelId) {
  const asOf = (document.getElementById("snapshot-asof").value || "").trim();
  const instrument = (document.getElementById("snapshot-instrument").value || "").trim();
  const out = document.getElementById("snapshot-result");
  if (!asOf) { out.textContent = "Enter an ISO-8601 cutoff first."; return; }
  out.textContent = "resolving…";
  try {
    const res = await api(`${CONFIG.snapshotPath(modelId)}?instrument_id=${encodeURIComponent(instrument)}&as_of=${encodeURIComponent(asOf)}`);
    const body = await res.json().catch(() => ({}));
    if (res.ok && body.snapshot) {
      const s = body.snapshot;
      out.innerHTML = `resolution <span class="mono">${escapeHtml(body.resolution || "")}</span> · state <strong>${escapeHtml(s.model_state)}</strong> ·
        as of ${escapeHtml(fmtTime(s.as_of))} · cutoff ${escapeHtml(fmtTime(s.data_cutoff))} · digest
        <span class="mono">${escapeHtml(String(s.snapshot_digest || "").slice(0, 20))}</span>`;
    } else {
      out.innerHTML = `<span class="bad-text">${escapeHtml(body.detail || "no snapshot")}</span> · resolution code <span class="mono">${escapeHtml(body.code || "UNKNOWN")}</span>. No fallback snapshot was substituted.`;
    }
  } catch (err) {
    out.textContent = `unable to resolve: ${err.message || err}`;
  }
}

function populateIntelModels() {
  const select = els["intel-model"];
  if (!select) return;
  const models = (state.models || []).filter((m) => (m.market_scope || []).includes(els["intel-instrument"].value) || !(m.market_scope || []).length);
  const current = select.value;
  select.innerHTML = `<option value="">— no model —</option>` + models.map((m) =>
    `<option value="${escapeHtml(m.model_id)}">${escapeHtml(m.model_id)}</option>`).join("");
  if (models.some((m) => m.model_id === current)) select.value = current;
  else if (models.some((m) => m.model_id.endsWith("XAU.GAME.L1_L2_L3.V1"))) select.value = models.find((m) => m.model_id.endsWith("XAU.GAME.L1_L2_L3.V1")).model_id;
}

/* ------------------------------------------------------------ intelligence */

async function ensureMarketIndex() {
  // The governed instrument list is the authority: an instrument it does not
  // list is not requested, so the app never manufactures a 404 on purpose.
  if (state.marketIndex) return state.marketIndex;
  try {
    const res = await api(CONFIG.marketsPath);
    const body = await res.json().catch(() => ({}));
    const map = {};
    (body.instruments || []).forEach((row) => { map[row.instrument_id] = row; });
    state.marketIndex = map;
  } catch (_) {
    state.marketIndex = {};
  }
  return state.marketIndex;
}

async function loadIntelligence() {
  const body = els["intel-body"];
  if (!body) return;
  const instrument = els["intel-instrument"].value;
  const index = await ensureMarketIndex();
  if (!state.sessionActive) return;
  if (!Object.prototype.hasOwnProperty.call(index, instrument)) {
    state.intel.market = null;
    state.intel.snapshot = null;
    const served = Object.keys(index).sort().join(", ") || "none";
    body.innerHTML = emptyState(
      `${instrument} is not served by the governed market feed. Instruments in the governed registry: ${served}. ` +
      `Dependency: an instrument registry entry and a licensed feed for ${instrument}. No level, bias or range is invented.`,
      "error"
    );
    return;
  }
  populateIntelModels();
  const modelId = els["intel-model"].value;
  const asOf = (els["intel-asof"].value || "").trim();
  state.intel.instrument = instrument;
  body.innerHTML = emptyState("Loading governed intelligence…");
  try {
    const marketRes = await api(CONFIG.marketPath(instrument));
    const marketBody = await marketRes.json().catch(() => ({}));
    const market = marketBody.market || null;
    let snapshot = null;
    let snapshotCode = "";
    if (modelId) {
      const query = `instrument_id=${encodeURIComponent(instrument)}${asOf ? `&as_of=${encodeURIComponent(asOf)}` : ""}`;
      const snapRes = await api(`${CONFIG.snapshotPath(modelId)}?${query}`);
      const snapBody = await snapRes.json().catch(() => ({}));
      snapshot = snapBody.snapshot || null;
      snapshotCode = snapBody.code || snapBody.resolution || "";
    }
    if (!state.sessionActive) return;
    state.intel.market = market;
    state.intel.snapshot = snapshot;
    state.intel.model = modelId || null;
    state.intel.error = marketRes.ok ? null : (marketBody.detail || `market returned HTTP ${marketRes.status}`);
    renderIntelligence(market, snapshot, snapshotCode, marketRes.status, instrument, modelId);
  } catch (err) {
    body.innerHTML = emptyState(`Intelligence unavailable: ${err.message || err}`, "error");
  }
}

function renderIntelligence(market, snapshot, snapshotCode, status, instrument, modelId) {
  const body = els["intel-body"];
  if (!body) return;
  if (!market) {
    body.innerHTML = emptyState(`No governed market view for ${instrument} (HTTP ${status}). No level, bias or range is invented.`, "error");
    return;
  }
  const qualification = market.qualification || {};
  const bias = market.directional_bias || {};
  const levels = (snapshot && snapshot.structural_levels) || [];
  const quarterLevels = levels.filter((l) => /QUARTER/i.test(JSON.stringify(l)));
  const fibLevels = levels.filter((l) => /FIB|RETRACE|EXTEND/i.test(JSON.stringify(l)));
  const fixture = market.data_is_synthetic ? "SYNTHETIC FIXTURE — never evidence"
    : market.data_is_recorded_fixture ? "RECORDED HISTORY — not live evidence" : "";
  const stateKind = market.state === "READY" ? "ready" : market.state === "CONFIGURED_NOT_QUALIFIED" ? "degraded" : "unavailable";

  const missing = [];
  if (!qualification.data_available) missing.push(`no verified observation window (${market.state === "CONFIGURED_NOT_QUALIFIED" ? "feed_registered_no_verified_window" : market.state || "NOT_CONFIGURED"})`);
  if (!levels.length) missing.push("no structural level produced by the model at this cutoff");
  if (!(market.daily_structure && market.daily_structure.bars)) missing.push("no daily structure (daily_structure.bars = 0)");
  if (![ "READY" ].includes(market.state)) missing.push("live data subscription not qualified");

  body.innerHTML = `
    <div class="card card-wide">
      <div class="card-head">${escapeHtml(instrument)} · ${escapeHtml(market.asset_class || "")}
        <span class="status-dot ${stateKind}"></span> ${escapeHtml(market.state || "—")}</div>
      <div class="kv">
        <span>observation</span><span>${escapeHtml(fmtTime(market.as_of))}</span>
        <span>session basis</span><span>${escapeHtml(market.session_basis || "—")}</span>
        <span>feed</span><span>${escapeHtml(market.feed_type || "—")} · provider ${escapeHtml(market.provider || "—")}</span>
        <span>freshness</span><span>${escapeHtml(market.freshness || "—")}</span>
        <span>data source</span><span>${escapeHtml(market.data_source || "—")} ${fixture ? chip(fixture, "chip-warn") : ""}</span>
        <span>last price</span><span>${market.last_price == null ? "not available (no qualified observation)" : escapeHtml(String(market.last_price))}</span>
      </div>
    </div>

    <div class="card">
      <div class="card-head">Layered state</div>
      <div class="kv">
        <span>layer 1</span><span>${escapeHtml(substateOf(snapshot, /L1|LAYER 1/i) || "not produced")}</span>
        <span>layer 2</span><span>${escapeHtml(substateOf(snapshot, /L2|LAYER 2/i) || "not produced")}</span>
        <span>layer 3</span><span>${escapeHtml(substateOf(snapshot, /L3|LAYER 3/i) || "not produced")}</span>
        <span>model state</span><span>${snapshot ? escapeHtml(snapshot.model_state) : "no snapshot"}</span>
        <span>directional bias</span><span>${escapeHtml(bias.side || "none")} (${escapeHtml(bias.basis || bias.source || "NO_MODEL_OUTPUT")})</span>
      </div>
      <div class="card-note">${snapshot
        ? `snapshot ${escapeHtml(String(snapshot.snapshot_id).slice(0, 26))} · as of ${escapeHtml(fmtTime(snapshot.as_of))} · cutoff ${escapeHtml(fmtTime(snapshot.data_cutoff))}`
        : `Dependency: ${escapeHtml(modelId || "no model")} produced no governed snapshot for ${escapeHtml(instrument)}${snapshotCode ? ` (resolution ${escapeHtml(snapshotCode)})` : ""}.`}</div>
    </div>

    <div class="card">
      <div class="card-head">Structure</div>
      <div class="kv">
        <span>daily</span><span>${escapeHtml(structureText(market.daily_structure))}</span>
        <span>weekly</span><span>${escapeHtml(structureText(market.weekly_structure))}</span>
        <span>monthly</span><span>${escapeHtml(structureText(market.monthly_structure))}</span>
        <span>structural levels</span><span>${levels.length ? escapeHtml(levels.map((l) => l.level_id || l.id || "").join(", ")) : "none produced"}</span>
        <span>fib extensions / retracements</span><span>${fibLevels.length ? escapeHtml(fibLevels.map((l) => l.level_id || "").join(", ")) : "not produced by this model at this cutoff"}</span>
        <span>quarter handles</span><span>${quarterLevels.length ? escapeHtml(quarterLevels.map((l) => l.level_id || "").join(", ")) : "not produced (no quarter projection in this snapshot)"}</span>
        <span>setup eligibility</span><span>${snapshot ? escapeHtml(JSON.stringify(snapshot.setup_eligibility || {})) : "no model output"}</span>
        <span>invalidation</span><span>${snapshot && (snapshot.no_go || []).length ? escapeHtml(snapshot.no_go.map(String).join("; ")) : "no invalidation produced"}</span>
      </div>
    </div>

    <div class="card">
      <div class="card-head">Evidence and data quality</div>
      <div class="kv">
        <span>evidence available</span><span>${market.evidence_available ? "yes" : "no"}</span>
        <span>quality</span><span>${escapeHtml((qualification.quality) || "—")}</span>
        <span>coverage</span><span>${escapeHtml((qualification.coverage || []).join(", ") || "—")}</span>
        <span>qualified for current intelligence</span><span>${qualification.qualified_for_current_intelligence ? "yes" : "no"}</span>
      </div>
      ${missing.length ? `<div class="dep-list"><div class="sub-head">Exact missing dependencies</div><ul class="bullets">${missing.map((m) => `<li>${escapeHtml(m)}</li>`).join("")}</ul></div>` : ""}
    </div>
  `;
}

function substateOf(snapshot, pattern) {
  if (!snapshot || !snapshot.sub_states) return "";
  const hit = snapshot.sub_states.find((s) => pattern.test(String(s.label || s.name || s.layer || "")));
  return hit ? `${hit.state || hit.value || ""}` : "";
}

function structureText(structure) {
  if (!structure) return "not reported";
  const bars = structure.bars;
  if (bars === 0) return "NO_DATA (0 bars in the window)";
  const parts = Object.entries(structure).map(([k, v]) => `${k}=${typeof v === "object" ? JSON.stringify(v) : v}`);
  return parts.join(" · ");
}

/* ----------------------------------------------------------------- chart */

function bindChartInteraction() {
  const canvas = els["chart-canvas"];
  if (!canvas) return;
  let dragging = false;
  let dragX = 0;
  let dragOffset = 0;

  canvas.addEventListener("mousedown", (e) => {
    dragging = true; dragX = e.offsetX; dragOffset = state.chart.offset;
    canvas.classList.add("grabbing");
  });
  window.addEventListener("mouseup", () => { dragging = false; canvas.classList.remove("grabbing"); });
  canvas.addEventListener("mousemove", (e) => {
    if (dragging) {
      const candleWidth = canvas.clientWidth / Math.max(1, state.chart.span);
      const shift = Math.round((e.offsetX - dragX) / Math.max(1, candleWidth));
      state.chart.offset = Math.max(0, Math.min(maxOffset(), dragOffset + shift));
      drawChart();
      return;
    }
    updateCrosshair(e.offsetX, e.offsetY);
  });
  canvas.addEventListener("mouseleave", () => {
    state.chart.hover = null;
    if (els["chart-tip"]) els["chart-tip"].hidden = true;
    drawChart();
  });
  canvas.addEventListener("wheel", (e) => {
    if (!state.chart.bars.length) return;
    e.preventDefault();
    const next = state.chart.span + (e.deltaY > 0 ? 8 : -8);
    state.chart.span = Math.max(15, Math.min(state.chart.bars.length, next));
    drawChart();
  }, { passive: false });
}

function maxOffset() {
  return Math.max(0, state.chart.bars.length - state.chart.span);
}

async function loadChart(force) {
  // The selectors are the source of truth: a change must load that window.
  if (els["chart-instrument"]) state.chart.instrument = els["chart-instrument"].value;
  if (els["chart-timeframe"]) state.chart.timeframe = els["chart-timeframe"].value;
  const { instrument, timeframe } = state.chart;
  const status = els["chart-status"];
  const index = await ensureMarketIndex();
  // The chart resolves the same snapshot identity as the model panel, so the
  // registry must be present before the snapshot lookup is attempted.
  if (!state.models) await loadModels();
  if (!state.sessionActive) return;
  if (!Object.prototype.hasOwnProperty.call(index, instrument)) {
    state.chart.bars = [];
    state.chart.market = null;
    state.chart.snapshot = null;
    state.chart.error = `instrument ${instrument} is not served by the governed feed`;
    drawChart();
    renderChartOverlays();
    if (status) status.textContent = `no bars · ${instrument} ${timeframe} · instrument not served by the governed feed`;
    return;
  }
  if (status) status.textContent = `loading ${instrument} ${timeframe}…`;
  try {
    const structurePromise = instrument === "XAUUSD"
      ? api(CONFIG.structurePath(instrument))
      : Promise.resolve(null);
    const [barsRes, marketRes, structureRes] = await Promise.all([
      api(CONFIG.barsPath(instrument, timeframe)),
      api(CONFIG.marketPath(instrument)),
      structurePromise,
    ]);
    const barsBody = await barsRes.json().catch(() => ({}));
    const marketBody = await marketRes.json().catch(() => ({}));
    const structureBody = structureRes ? await structureRes.json().catch(() => ({})) : {};
    if (!state.sessionActive) return;
    state.chart.bars = Array.isArray(barsBody.bars) ? barsBody.bars.map(normalizeBar) : [];
    state.chart.market = marketBody.market || null;
    state.chart.structure = structureRes && structureRes.ok ? (structureBody.structure || null) : null;
    state.chart.error = barsRes.ok ? (barsBody.detail || null) : (barsBody.detail || barsBody.outcome || `HTTP ${barsRes.status}`);
    state.chart.offset = 0;
    if (state.chart.bars.length) state.chart.span = Math.min(60, state.chart.bars.length);
    const scoped = (state.models || []).filter((m) => (m.market_scope || []).includes(instrument));
    const preferred = scoped.find((m) => m.materializable) || scoped[0];
    const modelId = state.intel.model || (preferred || {}).model_id;
    state.chart.snapshot = null;
    if (modelId) {
      const snapRes = await api(`${CONFIG.snapshotPath(modelId)}?instrument_id=${encodeURIComponent(instrument)}`);
      const snapBody = await snapRes.json().catch(() => ({}));
      if (snapRes.ok) state.chart.snapshot = snapBody.snapshot || null;
    }
    drawChart();
    renderChartOverlays();
    renderGoldStructure();
  } catch (err) {
    if (status) status.textContent = `chart unavailable: ${err.message || err}`;
  }
}

function normalizeBar(raw) {
  return {
    t: raw.open_time,
    o: Number(raw.open), h: Number(raw.high), l: Number(raw.low), c: Number(raw.close),
    v: raw.volume == null ? null : Number(raw.volume),
    provider: raw.provider, provenance: raw.provenance, finality: raw.finality,
  };
}

function drawChart() {
  const canvas = els["chart-canvas"];
  if (!canvas) return;
  const dpr = window.devicePixelRatio || 1;
  const width = canvas.clientWidth || 800;
  const height = 420;
  canvas.width = width * dpr;
  canvas.height = height * dpr;
  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, width, height);
  ctx.fillStyle = "#0a0a0a";
  ctx.fillRect(0, 0, width, height);

  const bars = state.chart.bars;
  const status = els["chart-status"];
  if (!bars.length) {
    ctx.fillStyle = "#8a8a8a";
    ctx.font = "13px ui-monospace, monospace";
    ctx.fillText(`${state.chart.instrument} ${state.chart.timeframe}: no canonical bars are served.`, 24, 40);
    ctx.fillStyle = "#5a5a5a";
    ctx.fillText("Dependency: an imported historical window or a verified ingest. No candle", 24, 62);
    ctx.fillText("is drawn and no price is fabricated when the feed serves no bar.", 24, 82);
    if (status) status.textContent = `no bars · ${state.chart.instrument} ${state.chart.timeframe} · ${state.chart.error || "feed_registered_no_verified_window"}`;
    return;
  }

  const visible = bars.slice(state.chart.offset, state.chart.offset + state.chart.span);
  const padL = 64, padR = 16, padT = 16, padB = 34;
  const plotW = width - padL - padR;
  const plotH = height - padT - padB;
  let min = Infinity, max = -Infinity;
  visible.forEach((b) => { min = Math.min(min, b.l); max = Math.max(max, b.h); });
  const span = max - min || 1;
  const y = (price) => padT + plotH - ((price - min) / span) * plotH;
  const candleW = plotW / visible.length;

  ctx.strokeStyle = "#2a2a2a";
  ctx.fillStyle = "#8a8a8a";
  ctx.font = "11px ui-monospace, monospace";
  for (let i = 0; i <= 4; i++) {
    const price = min + (span * i) / 4;
    const py = y(price);
    ctx.beginPath(); ctx.moveTo(padL, py); ctx.lineTo(width - padR, py); ctx.stroke();
    ctx.fillText(price.toFixed(instrumentPrecision()), 6, py + 3);
  }

  visible.forEach((b, i) => {
    const cx = padL + i * candleW + candleW / 2;
    const up = b.c >= b.o;
    ctx.strokeStyle = up ? "#10b981" : "#b91c1c";
    ctx.fillStyle = up ? "#10b981" : "#b91c1c";
    ctx.beginPath();
    ctx.moveTo(cx, y(b.h)); ctx.lineTo(cx, y(b.l)); ctx.stroke();
    const bodyTop = y(Math.max(b.o, b.c));
    const bodyH = Math.max(1, Math.abs(y(b.o) - y(b.c)));
    ctx.fillRect(cx - Math.max(1, candleW * 0.3), bodyTop, Math.max(2, candleW * 0.6), bodyH);
  });

  drawLevelLines(ctx, min, max, y, width, padL, padR);

  if (state.chart.hover != null && visible[state.chart.hover]) {
    const i = state.chart.hover;
    const b = visible[i];
    const cx = padL + i * candleW + candleW / 2;
    ctx.strokeStyle = "rgba(212,175,55,0.45)";
    ctx.beginPath(); ctx.moveTo(cx, padT); ctx.lineTo(cx, padT + plotH); ctx.stroke();
    showTip(b, cx, y(b.c));
  }

  ctx.fillStyle = "#8a8a8a";
  ctx.fillText(fmtTime(visible[0].t), padL, height - 12);
  ctx.fillText(fmtTime(visible[visible.length - 1].t), width - padR - 150, height - 12);
  if (status) {
    status.textContent = `${visible.length} candles · ${state.chart.instrument} ${state.chart.timeframe} · ${visible[0].provenance || "authorized"} · provider ${visible[0].provider || "—"} · window ${state.chart.offset + 1}–${state.chart.offset + visible.length} of ${bars.length}`;
  }
}

function instrumentPrecision() {
  const inst = state.chart.instrument;
  if (inst.endsWith("JPY")) return 3;
  if (inst === "XAUUSD") return 2;
  return 5;
}

function drawLevelLines(ctx, min, max, y, width, padL, padR) {
  const levels = (state.chart.snapshot && state.chart.snapshot.structural_levels) || [];
  const market = state.chart.market || {};
  const structure = state.chart.structure;
  const layers = state.chart.layers || { L1: true, L2: true, L3: true };
  const list = [];
  levels.forEach((l) => {
    const price = Number(l.price || l.value || l.level);
    if (Number.isFinite(price)) list.push({ price, label: l.level_id || "level", kind: "model" });
  });
  if (structure && Array.isArray(structure.levels)) {
    structure.levels.forEach((l) => {
      if (layers[l.layer] === false) return;
      const price = Number(l.price);
      if (Number.isFinite(price)) list.push({ price, label: `${l.layer} · ${l.label}`, kind: l.layer.toLowerCase() });
    });
  }
  if (market.daily_structure && Number.isFinite(Number(market.daily_structure.high))) {
    list.push({ price: Number(market.daily_structure.high), label: "day high", kind: "session" });
  }
  if (market.daily_structure && Number.isFinite(Number(market.daily_structure.low))) {
    list.push({ price: Number(market.daily_structure.low), label: "day low", kind: "session" });
  }
  const styles = {
    session: { stroke: "rgba(160,160,160,0.5)", fill: "#8a8a8a", dash: [4, 4] },
    model: { stroke: "rgba(212,175,55,0.7)", fill: "#d4af37", dash: [6, 3] },
    l1: { stroke: "rgba(124,199,216,0.55)", fill: "#7cc7d8", dash: [4, 3] },
    l2: { stroke: "rgba(212,175,55,0.65)", fill: "#d4af37", dash: [6, 3] },
    l3: { stroke: "rgba(232,197,82,0.55)", fill: "#e8c552", dash: [2, 3] },
  };
  list.forEach((level) => {
    if (level.price < min || level.price > max) return;
    const style = styles[level.kind] || styles.model;
    ctx.strokeStyle = style.stroke;
    ctx.setLineDash(style.dash);
    ctx.beginPath(); ctx.moveTo(padL, y(level.price)); ctx.lineTo(width - padR, y(level.price)); ctx.stroke();
    ctx.setLineDash([]);
    ctx.fillStyle = style.fill;
    ctx.font = "10px ui-monospace, monospace";
    ctx.fillText(level.label, padL + 4, y(level.price) - 3);
  });
  ctx.font = "11px ui-monospace, monospace";
}

function updateCrosshair(x, y) {
  const canvas = els["chart-canvas"];
  const bars = state.chart.bars;
  if (!canvas || !bars.length) return;
  const padL = 64, padR = 16;
  const plotW = canvas.clientWidth - padL - padR;
  if (x < padL || x > padL + plotW) { state.chart.hover = null; drawChart(); return; }
  const index = Math.floor(((x - padL) / plotW) * state.chart.span);
  state.chart.hover = Math.max(0, Math.min(state.chart.span - 1, index));
  drawChart();
}

function showTip(bar, x, y) {
  const tip = els["chart-tip"];
  const inspect = els["chart-inspect"];
  const text = `${fmtTime(bar.t)} · O ${bar.o} H ${bar.h} L ${bar.l} C ${bar.c}${bar.v == null ? "" : ` V ${bar.v}`}`;
  if (inspect) inspect.textContent = text;
  if (tip) {
    tip.hidden = false;
    tip.textContent = text;
    tip.style.left = `${Math.min(x + 12, 520)}px`;
    tip.style.top = `${Math.max(8, y - 34)}px`;
  }
}

function replayBack() {
  if (!state.chart.bars.length) { showStatus("Replay needs canonical bars. The feed serves none for this window.", "error"); return; }
  state.chart.offset = Math.min(maxOffset(), state.chart.offset + Math.max(1, Math.floor(state.chart.span / 4)));
  drawChart();
}

function renderChartOverlays() {
  const box = els["chart-overlays"];
  if (!box) return;
  const market = state.chart.market || {};
  const snapshot = state.chart.snapshot;
  const provenance = market.data_source || "—";
  const fixture = market.data_is_synthetic ? "SYNTHETIC FIXTURE" : market.data_is_recorded_fixture ? "RECORDED HISTORY" : "";
  const structure = state.chart.structure || null;
  const evalBar = structure && structure.evaluation_bar ? structure.evaluation_bar : null;
  const layers = (structure && structure.layers) || {};
  const l1Tier = (layers.L1 || {}).tier;
  const l2Tier = (layers.L2 || {}).tier;
  const l3Seed = ((layers.L3 || {}).seed || {}).status;
  const structureIdentity = structure && structure.status === "AVAILABLE";
  const identity = structureIdentity
    ? {
        model: ((structure.model_card || {}).model_id) || "XAU.GAME.L1_L2_L3.V1",
        state: `AVAILABLE · L1 ${l1Tier || "—"} · L2 ${l2Tier || "—"} · L3 seed ${l3Seed || "—"}`,
        as_of: evalBar ? evalBar.open_time : null,
        cutoff: evalBar ? evalBar.open_time : null,
        bars: evalBar ? evalBar.bars_in_window : null,
        provider: structure.provider,
      }
    : {
        model: snapshot ? snapshot.model_id : "no governed snapshot for recorded history",
        state: snapshot ? snapshot.model_state : "—",
        as_of: snapshot ? snapshot.as_of : null,
        cutoff: snapshot ? snapshot.data_cutoff : null,
        bars: snapshot ? snapshot.input_bar_count : null,
        provider: market.provider,
      };
  box.innerHTML = `
    <div class="card">
      <div class="card-head">Historical provenance</div>
      <div class="kv">
        <span>instrument</span><span>${escapeHtml(state.chart.instrument)}</span>
        <span>timeframe</span><span>${escapeHtml(state.chart.timeframe)}</span>
        <span>bars served</span><span>${escapeHtml(String(state.chart.bars.length))}</span>
        <span>provider</span><span>${escapeHtml(market.provider || (structure && structure.provider) || "—")}</span>
        <span>data source</span><span>${escapeHtml(provenance)} ${fixture ? chip(fixture, "chip-warn") : ""}</span>
        <span>feed coverage</span><span>${escapeHtml(market.feed_type || "—")}</span>
        <span>last observation</span><span>${escapeHtml(market.last_observation ? fmtTime(market.last_observation) : "—")}</span>
        <span>last price</span><span>${escapeHtml(market.last_price || "—")}</span>
        <span>structure bar</span><span>${escapeHtml(evalBar ? fmtTime(evalBar.open_time) : "—")}</span>
        <span>bars in L3 window</span><span>${escapeHtml(evalBar ? String(evalBar.bars_in_window) : "—")}</span>
      </div>
      <div class="card-note">Recorded Dukascopy bars (BID) are SOURCE_SLICE provenance served as RECORDED_REPLAY. They are historical, not live observations.</div>
    </div>
    <div class="card">
      <div class="card-head">Shared snapshot identity</div>
      <div class="kv">
        <span>model</span><span>${escapeHtml(identity.model)}</span>
        <span>state</span><span>${escapeHtml(identity.state)}</span>
        <span>as of</span><span>${escapeHtml(identity.as_of ? fmtTime(identity.as_of) : "—")}</span>
        <span>cutoff</span><span>${escapeHtml(identity.cutoff ? fmtTime(identity.cutoff) : "—")}</span>
        <span>evaluation bars</span><span>${escapeHtml(identity.bars != null ? String(identity.bars) : "—")}</span>
        <span>provider</span><span>${escapeHtml(identity.provider || "—")}</span>
      </div>
      <div class="card-note">${structureIdentity
        ? "The chart, this identity and the Gold structure panel evaluate the same recorded instrument and evaluation bar."
        : "The chart, the snapshot panel and the Gold structure panel evaluate the same instrument and the same recorded bars."}</div>
    </div>`;
}

function renderGoldStructure() {
  const box = els["chart-gold"];
  if (!box) return;
  const s = state.chart.structure;
  if (!s) {
    box.innerHTML = `<div class="card"><div class="card-head">Gold structure L1 / L2 / L3</div>
      <div class="card-note">No structural calculation is attached for this instrument. Unsupported calculations stay explicitly unavailable.</div></div>`;
    return;
  }
  if (s.status !== "AVAILABLE") {
    box.innerHTML = `<div class="card"><div class="card-head">Gold structure L1 / L2 / L3</div>
      <div class="kv"><span>status</span><span>${chip("UNAVAILABLE", "chip-warn")}</span>
      <span>reason</span><span>${escapeHtml(s.reason || "NO_RECORDED_H1_BARS")}</span></div>
      <div class="card-note">Calculations stay unavailable until recorded H1 observations exist.</div></div>`;
    return;
  }
  const esc = (v) => escapeHtml(v == null || v === "" ? "—" : String(v));
  const l1 = (s.layers || {}).L1 || {};
  const l2 = (s.layers || {}).L2 || {};
  const l3 = (s.layers || {}).L3 || {};
  const ar = l1.asian_range || {};
  const mr = l2.monday_range || {};
  const tp = l2.tuesday_path || {};
  const seed = l3.seed || {};
  const prior = l3.quarter_prior || {};
  const m1 = l3.m1 || {};
  const q = l3.quarter || {};
  const acc = l3.acceptance || {};
  const counts = acc.counts || {};
  const states = acc.states || {};
  const activeStates = Object.keys(states).filter((k) => states[k] && states[k].active);
  const m1Levels = m1.levels || {};
  const levelRows = (s.levels || []).map((l) => `<tr><td>${esc(l.layer)}</td><td>${esc(l.label)}</td><td class="num">${esc(l.price)}</td><td>${esc(l.kind)}</td></tr>`).join("");
  const activeLabel = (name, info) => info && info.active ? chip(`${name} ACTIVE`, "chip-gold") : "";
  box.innerHTML = `
    <div class="card">
      <div class="card-head">L1 · Daily execution context <span class="card-chip">${esc(l1.tier)}</span></div>
      ${l1.status === "AVAILABLE" ? `<div class="kv">
        <span>session</span><span>${esc(l1.session_date)}</span>
        <span>Asian range</span><span>${esc(ar.low)} – ${esc(ar.high)} (size ${esc(ar.size)})</span>
        <span>Asian mid</span><span>${esc(ar.mid)}</span>
        <span>relative state</span><span>${esc(l1.relative_state)} ${l1.relative_ratio ? `(${esc(l1.relative_ratio)}x median of ${esc(l1.relative_lookback_sessions)} sessions)` : ""}</span>
        <span>+32% / -32%</span><span>${esc((l1.extensions || {}).up_32)} / ${esc((l1.extensions || {}).down_32)}</span>
        <span>setup</span><span>${esc(l1.setup)}</span>
        <span>action</span><span>${esc(l1.action)}</span>
        <span>target</span><span>${esc(l1.target)}</span>
        <span>invalidation</span><span>${esc(l1.invalidation)}</span>
      </div><div class="card-note">${esc(l1.research_status)}</div>` : `<div class="card-note">UNAVAILABLE — ${esc(l1.reason)}</div>`}
    </div>
    <div class="card">
      <div class="card-head">L2 · Weekly path context <span class="card-chip">${esc(l2.tier)}</span></div>
      ${l2.status === "AVAILABLE" ? `<div class="kv">
        <span>week start</span><span>${esc(l2.week_start)}</span>
        <span>Monday range</span><span>${esc(mr.low)} – ${esc(mr.high)} (size ${esc(mr.size)}) ${mr.locked ? "locked" : "forming"}</span>
        <span>weekly pace</span><span>${esc(l2.weekly_pace)} · consumption ${esc(l2.weekly_consumption)}x normal median ${esc(l2.normal_week_median)}</span>
        <span>week location</span><span>${esc(l2.week_location_state)} (${esc(l2.week_location)})</span>
        <span>legacy state</span><span>${esc(l2.legacy_weekly_state)}</span>
        <span>Tuesday path</span><span>${tp.locked ? `locked ${esc(tp.pace_at_lock)} / ${esc(tp.location_at_lock)} → ${esc(tp.direction)}` : "not locked"}</span>
        <span>delivery context</span><span>${esc(l2.delivery_context)}</span>
        <span>setup</span><span>${esc(l2.setup)}</span>
        <span>target</span><span>${esc(l2.target)}</span>
        <span>action</span><span>${esc(l2.action)}</span>
      </div><div class="card-note">${esc(l2.research_status)}</div>` : `<div class="card-note">UNAVAILABLE — no Monday range in the current window.</div>`}
    </div>
    <div class="card">
      <div class="card-head">L3 · Quarter / month destination <span class="card-chip">${esc(l3.setup)}</span></div>
      <div class="kv">
        <span>quarter</span><span>Q${esc(q.quarter)} ${esc(q.year)} · ${esc(q.phase)} (month ${esc(q.month_position)})</span>
        <span>D1-D3 seed</span><span>${esc(seed.status)} · ${esc(seed.direction)} · edge ${esc(seed.directional_edge)} · range ${esc(seed.range)}</span>
        <span>seed 25/50/68</span><span>${esc(seed.rekey_25)} / ${esc(seed.rekey_50)} / ${esc(seed.rekey_68)}</span>
        <span>seed break / reload</span><span>${seed.break_triggered ? "triggered" : "no"} / ${seed.reload_triggered ? "triggered" : seed.reload_visited ? "visited" : "no"}</span>
        <span>D2-D11 prior</span><span>${esc(prior.status)} · ${esc(prior.direction)} · ${esc(prior.sample)}</span>
        <span>full M1</span><span>${esc(m1.status)} · ${esc(m1.direction)} · range ${esc(m1.range)} · edge ${esc(m1.directional_edge)}</span>
        <span>M1 25/50/68/80/100</span><span>${esc(m1Levels["25"])} / ${esc(m1Levels["50"])} / ${esc(m1Levels["68"])} / ${esc(m1Levels["80"])} / ${esc(m1Levels["100"])}</span>
        <span>M1 120/132/168</span><span>${esc(m1Levels["120"])} / ${esc(m1Levels["132"])} / ${esc(m1Levels["168"])}</span>
        <span>M1 -25/-50/-85</span><span>${esc(m1Levels["-25"])} / ${esc(m1Levels["-50"])} / ${esc(m1Levels["-85"])}</span>
        <span>H1 acceptance counts</span><span>68:${esc(counts["68"])} 80:${esc(counts["80"])} 100:${esc(counts["100"])} 120:${esc(counts["120"])} 132:${esc(counts["132"])}</span>
        <span>promoted states</span><span>${activeStates.length ? activeStates.map((k) => chip(k, "chip-gold")).join(" ") : "none active"}</span>
        <span>setup / status</span><span>${esc(l3.setup)} · ${esc(l3.status_label)}</span>
        <span>entry</span><span>${esc(l3.entry)}</span>
        <span>invalidation / target</span><span>${esc(l3.invalidation)} / ${esc(l3.target)}</span>
        <span>benchmark</span><span>${esc(l3.benchmark)}</span>
      </div>
      <div class="card-note">${esc(l3.entry_rule)}</div>
      <div class="card-note">${esc(l3.research_status)}</div>
      ${activeLabel("68+8h→80", states["68+8h->80"])} ${activeLabel("80+8h→100", states["80+8h->100"])} ${activeLabel("80+24h→100", states["80+24h->100"])} ${activeLabel("120+8h→132", states["120+8h->132"])} ${activeLabel("132 decision · no automatic 168", states["132_decision"])}
    </div>
    <div class="card">
      <div class="card-head">Calculated structural levels</div>
      <table class="level-table">
        <thead><tr><th>Layer</th><th>Level</th><th class="num">Price</th><th>Kind</th></tr></thead>
        <tbody>${levelRows || `<tr><td colspan="4">No calculated level is available.</td></tr>`}</tbody>
      </table>
      <div class="card-note">Clock: ${esc(s.clock)}. ${esc(s.source_note)}</div>
    </div>
    <div class="card">
      <div class="card-head">Sources and limitations</div>
      <div class="card-note">${esc(s.model_card && s.model_card.doctrine)}</div>
      <ul class="bullets">${(s.sources || []).map((src) => `<li class="mono">${esc(src)}</li>`).join("")}</ul>
      <div class="sub-head">Limitations</div>
      <ul class="bullets">${(s.limitations || []).map((item) => `<li>${esc(item)}</li>`).join("")}</ul>
      <div class="card-note">Research reach context (not a probability): ${Object.entries(((l3.reach_statistics || {}).levels) || {}).map(([k, v]) => `${esc(k)} ${esc(v)}`).join(" · ")}</div>
    </div>`;
}

/* --------------------------------------------------------------- research */

async function loadResearch(force) {
  if (!state.token) return;
  if (state.research && !force) { renderResearch(); return; }
  setHtml("research-list", emptyState("Loading research inventory…"));
  try {
    const [listRes, statRes] = await Promise.all([
      api(CONFIG.researchPath), api(CONFIG.statisticsPath),
    ]);
    const list = await listRes.json().catch(() => ({}));
    const stats = await statRes.json().catch(() => ({}));
    if (!state.sessionActive) return;
    state.research = list.outcome === "OK" ? (list.evidence || []) : null;
    state.researchError = list.outcome === "OK" ? null : (list.note || `HTTP ${listRes.status}`);
    state.statistics = stats.outcome === "OK" ? stats : null;
    indexResearchFilters();
    renderResearch();
  } catch (err) {
    state.research = null;
    state.researchError = `unable to reach research endpoint: ${err.message || err}`;
    renderResearch();
  }
}

function indexResearchFilters() {
  const select = els["research-instrument"];
  if (!select) return;
  const current = select.value;
  const instruments = [...new Set((state.research || []).map((r) => r.instrument).filter(Boolean))].sort();
  select.innerHTML = `<option value="">all</option>` + instruments.map((i) => `<option value="${escapeHtml(i)}">${escapeHtml(i)}</option>`).join("");
  select.value = current;
}

function renderResearch() {
  const list = els["research-list"];
  if (!list) return;
  if (state.researchError) { list.innerHTML = emptyState(state.researchError, "error"); return; }
  if (!state.research) { list.innerHTML = emptyState("Sign in to load the authorized research inventory."); return; }
  const term = (els["research-search"].value || "").trim().toLowerCase();
  const instrument = els["research-instrument"].value;
  const rows = state.research.filter((r) => {
    if (instrument && r.instrument !== instrument) return false;
    if (term && !(`${r.evidence_id} ${r.title}`.toLowerCase().includes(term))) return false;
    return true;
  });
  const gate = state.statistics
    ? `<div class="list-note">statistic registry: ${escapeHtml(state.statistics.status || "")} · ${escapeHtml(String(state.statistics.count))} source-backed · gate ${escapeHtml(state.statistics.gate || "")}</div>`
    : "";
  if (!rows.length) { list.innerHTML = gate + emptyState("No evidence card matches the filters."); return; }
  list.innerHTML = gate + rows.map((r) => `
    <button class="list-row" data-evidence="${escapeHtml(r.evidence_id)}">
      <span class="row-main">${escapeHtml(r.evidence_id)}</span>
      <span class="row-sub">${escapeHtml(r.title)}</span>
      <span class="row-meta">${chip(r.instrument || "—")}${chip(r.lifecycle || "lifecycle —")}
        ${r.statistic_complete ? chip("statistic complete", "chip-ok") : chip(`missing: ${(r.unavailable_fields || []).join(", ") || "fields"}`, "chip-warn")}</span>
    </button>`).join("");
  list.querySelectorAll("[data-evidence]").forEach((node) => {
    node.addEventListener("click", () => openEvidence(node.dataset.evidence));
  });
}

async function openEvidence(evidenceId) {
  state.selectedEvidence = evidenceId;
  const detail = els["research-detail"];
  detail.innerHTML = emptyState("Loading evidence card…");
  try {
    const res = await api(CONFIG.researchDetailPath(evidenceId));
    const body = await res.json().catch(() => ({}));
    if (!res.ok || body.outcome !== "OK") {
      detail.innerHTML = emptyState(body.detail || `evidence returned HTTP ${res.status}`, "error");
      return;
    }
    renderEvidence(body);
  } catch (err) {
    detail.innerHTML = emptyState(`Evidence unavailable: ${err.message || err}`, "error");
  }
}

function renderEvidence(body) {
  const detail = els["research-detail"];
  const statistic = body.statistic && body.statistic.statistic ? body.statistic : (body.statistic || null);
  const identity = statistic && statistic.statistic ? statistic.statistic : null;
  const missing = body.unavailable_fields || [];
  detail.innerHTML = `
    <div class="detail-head">
      <div>
        <div class="detail-title">${escapeHtml(body.evidence_id)}</div>
        <div class="detail-sub">${escapeHtml(body.title || "")}</div>
      </div>
      <div class="detail-chips">
        ${chip(body.instrument || "—")}
        ${chip(`lifecycle ${body.lifecycle || "—"}`)}
        ${chip(`status ${body.reported_status || "—"}`, "chip-gold")}
        ${chip(`oos ${body.oos_status || "—"}`, body.oos_status === "UNAVAILABLE" ? "chip-warn" : "chip-ok")}
      </div>
    </div>

    <div class="detail-block">
      <div class="sub-head">Study identity</div>
      <div class="kv">
        <span>claim</span><span class="mono">${escapeHtml(body.claim_id || "not linked")}</span>
        <span>research generation</span><span>${escapeHtml(body.research_generation || "not stated")}</span>
        <span>sample size</span><span>${body.sample_size == null ? "not stated by the source" : escapeHtml(String(body.sample_size))}</span>
        <span>population</span><span>${escapeHtml(identity ? identity.population : "not stated by the source")}</span>
        <span>conditioning event</span><span>${escapeHtml(identity ? identity.conditioning_event : "not stated by the source")}</span>
        <span>measure</span><span>${escapeHtml(identity ? `${identity.measure} (${identity.units || ""})` : "not stated by the source")}</span>
        <span>target definition</span><span>${escapeHtml(identity ? identity.target_definition : "not stated by the source")}</span>
        <span>reported rate</span><span>${body.reported_rate == null ? "not stated" : escapeHtml(String(body.reported_rate))}</span>
        <span>study period</span><span>${body.study_period || "not stated by the source"}</span>
        <span>source</span><span class="mono">${escapeHtml(body.source_path || "restricted")}</span>
      </div>
      ${missing.length ? `<div class="dep-list"><div class="sub-head">Missing fields (explained)</div>
        <ul class="bullets">${missing.map((f) => `<li>${escapeHtml(f)} — the source card does not state this field, so it is left unavailable rather than estimated.</li>`).join("")}</ul></div>` : ""}
    </div>

    ${(body.limitations || []).length ? `<div class="detail-block"><div class="sub-head">Stated limitations</div>
      <ul class="bullets">${body.limitations.map((l) => `<li>${escapeHtml(l)}</li>`).join("")}</ul></div>` : ""}

    <div class="detail-block">
      <div class="sub-head">Classifications preserved</div>
      <div class="card-note">A card shown here is not an approved statistic. Ratification stays with EV-GATE-09;
        the registry reports every entry as unratified until the owner approves it.</div>
    </div>

    <div class="detail-block">
      <div class="inline-form">
        <button class="btn btn-gold" id="ask-evidence">Ask CEREBUS about this evidence</button>
      </div>
    </div>
  `;
  const button = detail.querySelector("#ask-evidence");
  if (button) {
    button.addEventListener("click", () => {
      selectScreen("screen-ask", document.querySelector('.nav-item[data-screen="screen-ask"]'));
      els["question-input"].value = `What does ${body.evidence_id} report, and what are its limitations?`;
      els["question-form"].requestSubmit();
    });
  }
}

/* ------------------------------------------------------------------ boot */

window.addEventListener("resize", () => { if (state.chart.bars.length) drawChart(); });
