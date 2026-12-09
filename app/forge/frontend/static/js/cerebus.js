/* ========================================================================
   CEREBUS — Intelligence Terminal (BA-52 / BA-53)
   Browser frontend connected to the governed Ask CEREBUS and market
   intelligence endpoints. Same-origin FastAPI-served static script. No
   build step, no framework.

   Security (BA-53 reconciliation):
   * Credentials live in page memory only (never sessionStorage / localStorage
     / URLs). A reload clears the token and the operator signs in again.
   * Session validity is revalidated against the authenticated
     /forge/v1/ask/session/verify endpoint on restore and on each poll.
   * Logout aborts pending requests so they cannot repopulate state.
   ======================================================================== */

"use strict";

/* ----- configuration ----- */
const CONFIG = {
  base: window.location.origin,
  askPath: "/forge/v1/ask",
  verifyPath: "/forge/v1/ask/session/verify",
  readinessPath: "/forge/v1/ask/readiness",
  marketsPath: "/forge/v1/markets",
  marketPath: (instrument) => `/forge/v1/markets/${instrument}`,
  barsPath: (instrument) => `/forge/v1/markets/${instrument}/bars`,
  modelsPath: "/forge/v1/models",
  researchPath: "/forge/v1/research",
  statisticsPath: "/forge/v1/research/statistics",
  devNote:
    "Development-only: bearer token from the local FastAPI process startup log.",
  admission: {
    timeframes: ["M5", "H1"],
    maxBars: 500,
  },
};

/* ----- state ----- */
const state = {
  token: null,                // memory-only; never persisted to disk
  depth: "OPERATOR",
  history: [],                // array of {id, query, response, ts}
  currentId: null,
  isAsking: false,
  sessionActive: false,       // false after logout; gates state repopulation
  markets: {},                // instrument_id -> MarketView
  marketLoading: new Set(),
  models: null,               // governed model inventory from /forge/v1/models
  research: null,             // governed research inventory
  statistics: null,           // source-backed statistic registry
  modelsError: null,
  researchError: null,
  abortController: null,      // bounds the current ask request
};

/* ----- DOM refs ----- */
const els = {
  loginScreen: document.getElementById("login-screen"),
  appShell: document.getElementById("app-shell"),
  tokenInput: document.getElementById("token-input"),
  loginBtn: document.getElementById("login-btn"),
  loginStatus: document.getElementById("login-status"),
  logoutBtn: document.getElementById("logout-btn"),
  userLabel: document.getElementById("user-label"),
  navItems: document.querySelectorAll(".nav-item"),
  screens: document.querySelectorAll(".screen"),
  screenAsk: document.getElementById("screen-ask"),
  screenIntel: document.getElementById("screen-intel"),
  screenModels: document.getElementById("screen-models"),
  screenResearch: document.getElementById("screen-research"),
  screenSystem: document.getElementById("screen-system"),
  screenMarkets: document.getElementById("screen-markets"),
  questionInput: document.getElementById("question-input"),
  askBtn: document.getElementById("ask-btn"),
  askSpinner: document.getElementById("ask-spinner"),
  askStatus: document.getElementById("ask-status"),
  answerArea: document.getElementById("answer-area"),
  answerBody: document.getElementById("answer-body"),
  historyList: document.getElementById("history-list"),
  readinessBody: document.getElementById("readiness-body"),
  marketBody: document.getElementById("market-body"),
  modelsBody: document.getElementById("models-body"),
  researchBody: document.getElementById("research-body"),
  toast: document.getElementById("toast"),
  toastMessage: document.getElementById("toast-message"),
};

/* ----- initialization ----- */
function bindMobileMenu() {
  const toggle = document.getElementById("menu-toggle");
  const app = document.getElementById("app-shell");
  const sidebar = document.querySelector("aside.sidebar");
  if (!toggle || !app || !sidebar) return;
  toggle.addEventListener("click", () => {
    const open = !app.classList.contains("sidebar-open");
    app.classList.toggle("sidebar-open", open);
    sidebar.classList.toggle("open", open);
    toggle.setAttribute("aria-expanded", String(open));
  });
}

function init() {
  // Memory-only credentials: nothing is restored from storage. The operator
  // must sign in each time the page is (re)loaded.
  state.token = null;
  state.sessionActive = true;
  bindNavigation();
  bindAsk();
  bindLogout();
  bindMobileMenu();
  showScreen("login-screen");
  pollSession();
  pollReadiness();
  setInterval(() => { pollSession(); pollReadiness(); }, 30000);

  // Close the mobile sidebar when navigating away from it.
  const originalShow = showScreen;
  showScreen = function (id) {
    originalShow(id);
    const app = document.getElementById("app-shell");
    if (app) app.classList.remove("sidebar-open");
    const sidebar = document.querySelector("aside.sidebar");
    if (sidebar) sidebar.classList.remove("open");
  };
}

/* ----- authentication (session-local, memory-only, development only) ----- */

function clearToken() {
  state.token = null;
}

async function handleLogin() {
  if (!state.sessionActive) return;
  const raw = els.tokenInput.value.trim();
  // BA-55: the login screen shows its own outcome.  A transient toast is not
  // feedback on the credential form.
  if (els.loginStatus) els.loginStatus.textContent = "";
  if (!raw) {
    showLoginStatus("Paste the operator bearer token before entering the terminal.");
    return;
  }
  const token = raw.startsWith("Bearer ") ? raw.slice(7).trim() : raw;
  setLoginBusy(true);
  try {
    // Revalidate through the authenticated session-verify endpoint, not the
    // unauthenticated readiness probe. An arbitrary nonempty token is refused.
    const res = await fetch(`${CONFIG.base}${CONFIG.verifyPath}`, {
      headers: { Authorization: `Bearer ${token}`, "Cache-Control": "no-store" },
    });
    if (!state.sessionActive) return;
    if (res.ok) {
      const body = await res.json().catch(() => ({}));
      if (body.outcome === "SESSION_VALID") {
        state.token = token;
        enterApp();
        return;
      }
    }
    if (res.status === 401) {
      showLoginStatus(
        "Credential rejected by the server: it is missing, invalid, expired or revoked."
      );
    } else {
      showLoginStatus(`Server returned ${res.status}. Is the application running?`);
    }
  } catch (err) {
    showLoginStatus(`Unable to reach the local endpoint: ${err.message || err}`);
  } finally {
    setLoginBusy(false);
  }
}

function showLoginStatus(message) {
  if (els.loginStatus) els.loginStatus.textContent = message || "";
  if (message) showStatus(message, "error");
}

function setLoginBusy(busy) {
  els.loginBtn.disabled = busy;
  els.loginBtn.textContent = busy ? "Verifying…" : "Enter terminal";
  els.tokenInput.disabled = busy;
}

function enterApp() {
  if (!state.sessionActive) return;
  els.loginScreen.style.display = "none";
  els.appShell.style.display = "grid";
  els.userLabel.textContent = "local operator";
  showScreen("screen-ask");
  refreshHistory();
  pollSession();
  pollReadiness();
  pollMarkets();
  pollModels();
  pollResearch();
}

function bindLogout() {
  els.logoutBtn.addEventListener("click", handleLogout);
}

function handleLogout() {
  // Mark the session inactive first so any in-flight request cannot
  // repopulate state once it resolves.
  state.sessionActive = false;
  state.token = null;
  if (state.abortController) {
    try { state.abortController.abort(); } catch (_) {}
    state.abortController = null;
  }
  els.appShell.style.display = "none";
  els.loginScreen.style.display = "flex";
  els.tokenInput.value = "";
  els.loginStatus.textContent = "";
  state.history = [];
  state.currentId = null;
  state.markets = {};
  // BA-54: clearing the session also clears every governed inventory so no
  // model or research view survives a logout.
  state.models = null;
  state.research = null;
  state.statistics = null;
  state.modelsError = null;
  state.researchError = null;
  refreshHistory();
  renderAnswer(null);
  renderMarketDashboard();
  renderModels();
  renderResearch();
}

/* ----- session revalidation (authenticated) ----- */

async function pollSession() {
  if (!state.sessionActive || !state.token) return;
  try {
    const res = await fetch(`${CONFIG.base}${CONFIG.verifyPath}`, {
      headers: { Authorization: `Bearer ${state.token}`, "Cache-Control": "no-store" },
    });
    if (res.status === 401 || res.status === 403) {
      // Session expired or revoked: clear memory-only credential and return
      // to the login screen. No state is persisted.
      handleLogout();
      return;
    }
    if (!res.ok) {
      handleLogout();
      return;
    }
  } catch (_) {
    // Network failure: keep the current token but do not silently upgrade
    // state; the next poll will revalidate.
  }
}

/* ----- navigation ----- */
function bindNavigation() {
  els.navItems.forEach((item) => {
    item.addEventListener("click", () => {
      const target = item.dataset.screen;
      if (!target) return;
      els.navItems.forEach((i) => i.classList.remove("active"));
      item.classList.add("active");
      showScreen(target);
      if (target === "screen-system") { renderSystem(); pollReadiness(); }
      if (target === "screen-markets") { renderMarketDashboard(); pollMarkets(); }
      if (target === "screen-models") { renderModels(); pollModels(); }
      if (target === "screen-research") { renderResearch(); pollResearch(); }
      if (target === "screen-ask") refreshHistory();
    });
  });
}

function showScreen(id) {
  els.screens.forEach((s) => {
    s.classList.toggle("active", s.id === id);
  });
}

/* ----- ask flow ----- */
function bindAsk() {
  els.askBtn.addEventListener("click", () => askQuestion());
  els.questionInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      askQuestion();
    }
  });
}

async function askQuestion() {
  const query = els.questionInput.value.trim();
  if (!query || state.isAsking) return;
  if (!state.token || !state.sessionActive) {
    showStatus("No session credential. Sign in first.", "error");
    return;
  }

  // Abort any previous ask so it cannot repopulate state.
  if (state.abortController) {
    try { state.abortController.abort(); } catch (_) {}
  }
  state.abortController = new AbortController();

  setAsking(true);
  els.questionInput.disabled = true;
  renderAnswer(null);
  const id = Date.now().toString();
  state.currentId = id;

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
    const entry = { id, query, status: res.status, body, ts: new Date().toISOString() };
    if (state.sessionActive) {
      state.history.unshift(entry);
      if (state.history.length > 50) state.history.pop();
      refreshHistory();
    }

    if (!res.ok) {
      renderHttpError(res.status, body);
      return;
    }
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
      data: { outcome: "CONNECTION_FAILED", detail: err.message || String(err), plan_id: "", package_id: "", route_id: "" },
    });
  } finally {
    state.abortController = null;
    setAsking(false);
    els.questionInput.disabled = false;
    els.questionInput.focus();
  }
}

function setAsking(asking) {
  state.isAsking = asking;
  els.askBtn.disabled = asking;
  els.askSpinner.style.display = asking ? "inline-block" : "none";
  els.askBtn.textContent = asking ? "Governing…" : "Ask CEREBUS";
  els.askStatus.textContent = asking ? "governing query…" : "";
}

function renderHttpError(status, body) {
  const map = {
    401: { outcome: "AUTHENTICATION_REQUIRED", detail: "Session credential is missing, invalid, expired or revoked. Sign in again.", code: "AUTHENTICATION_REQUIRED" },
    403: { outcome: "CAPABILITY_REQUIRED", detail: "Authenticated, but this session lacks the corpus.read.member capability.", code: (body && body.required_capability) || "CAPABILITY_REQUIRED" },
    422: { outcome: "MALFORMED_REQUEST", detail: "The request could not be validated. Check the query and try again.", code: "MALFORMED_REQUEST" },
    502: { outcome: "PROVIDER_REFUSAL", detail: "The governed gateway refused before an answer existed. No partial answer is issued.", code: (body && body.code) || "PROVIDER_REFUSAL" },
    500: { outcome: "INTERNAL_ERROR", detail: "An internal failure occurred. Note the request_id and retry.", code: "INTERNAL_ERROR" },
  };
  const m = map[status] || { outcome: "REQUEST_FAILED", detail: `HTTP ${status}`, code: "REQUEST_FAILED" };
  renderAnswer({
    contract: "FORGE_ASK_CEREBUS_HTTP_V1",
    request_id: body && body.request_id,
    outcome: m.outcome,
    stage: "http",
    code: m.code,
    http_status: status,
    data: {
      outcome: m.outcome,
      code: m.code,
      detail: m.detail,
      plan_id: "",
      package_id: "",
      route_id: "",
      depth: "OPERATOR",
      sections: [],
      claims: [],
      citations: [],
      numbers: [],
      limitations: [],
      findings: [],
    },
  });
}

/* ----- rendering ----- */
function renderAnswer(envelope) {
  const container = els.answerBody;
  container.innerHTML = "";

  if (!envelope) {
    container.appendChild(emptyState("Ask a governed question to see the answer here."));
    return;
  }

  const data = envelope.data || {};
  const isRefusal = envelope.outcome === "REFUSAL" || data.outcome === "GOVERNED_REFUSAL" || envelope.outcome === "PROVIDER_REFUSAL" || envelope.outcome === "AUTHENTICATION_REQUIRED" || envelope.outcome === "CAPABILITY_REQUIRED" || envelope.outcome === "MALFORMED_REQUEST" || envelope.outcome === "INTERNAL_ERROR" || envelope.outcome === "RETRIEVAL_REFUSAL" || envelope.outcome === "SESSION_INVALID";
  const depth = data.depth || "OPERATOR";

  const strip = document.createElement("div");
  strip.className = "answer-strip";
  strip.style.cssText = "display:flex;align-items:center;gap:0.75rem;margin-bottom:0.75rem;padding-bottom:0.5rem;border-bottom:1px solid var(--border);flex-wrap:wrap;";
  const outcomeLabel = document.createElement("span");
  outcomeLabel.className = "outcome-label";
  outcomeLabel.style.cssText = "font-size:0.7rem;text-transform:uppercase;letter-spacing:0.08em;font-weight:700;color:" + (isRefusal ? "var(--red)" : "var(--green)") + ";";
  outcomeLabel.textContent = isRefusal ? "GOVERNED REFUSAL / ERROR" : "VALIDATED ANSWER";
  strip.appendChild(outcomeLabel);
  const badge = document.createElement("span");
  badge.className = `depth-badge ${depth.toLowerCase()}`;
  badge.textContent = `Depth: ${depth}`;
  strip.appendChild(badge);
  if (envelope.request_id) {
    const rid = document.createElement("span");
    rid.style.cssText = "font-size:0.7rem;color:var(--text-dim);margin-left:auto;";
    rid.textContent = `request_id: ${envelope.request_id}`;
    strip.appendChild(rid);
  }
  container.appendChild(strip);

  if (isRefusal) {
    renderRefusal(container, envelope, data);
    return;
  }

  const answerId = document.createElement("div");
  answerId.style.cssText = "font-size:0.7rem;color:var(--text-dim);margin-bottom:0.75rem;";
  answerId.textContent = `answer_id: ${data.answer_id || "—"}`;
  container.appendChild(answerId);

  if (data.sections && data.sections.length) {
    const sectionsEl = document.createElement("div");
    sectionsEl.className = "sections";
    sectionsEl.innerHTML = renderAnswerSections(data.sections);
    container.appendChild(sectionsEl);
  }

  if (data.claims && data.claims.length) {
    const claimsEl = document.createElement("div");
    claimsEl.className = "claims";
    claimsEl.innerHTML = data.claims.map(renderClaim).join("");
    container.appendChild(claimsEl);
  }

  if (data.citations && data.citations.length) {
    const citationsEl = document.createElement("div");
    citationsEl.className = "citations";
    citationsEl.innerHTML = renderCitations(data.citations, depth);
    container.appendChild(citationsEl);
  }

  if (data.numbers && data.numbers.length) {
    const numbersEl = document.createElement("div");
    numbersEl.className = "numbers";
    numbersEl.innerHTML = data.numbers.map(renderNumber).join("");
    container.appendChild(numbersEl);
  }

  if (data.limitations && data.limitations.length) {
    const limitationsEl = document.createElement("div");
    limitationsEl.className = "limitations";
    limitationsEl.innerHTML = "<strong>Inherited limitations:</strong><ul>" + data.limitations.map((l) => `<li>${escapeHtml(l)}</li>`).join("") + "</ul>";
    container.appendChild(limitationsEl);
  }

  if (data.as_of) {
    const asOf = document.createElement("div");
    asOf.style.cssText = "font-size:0.7rem;color:var(--text-dim);margin-top:1rem;border-top:1px solid var(--border);padding-top:0.5rem;";
    asOf.textContent = `As of: ${escapeHtml(data.as_of)}`;
    container.appendChild(asOf);
  }
}

function renderRefusal(container, envelope, data) {
  const card = document.createElement("div");
  card.className = "refusal";
  card.innerHTML = `
    <div class="refusal-code">${escapeHtml(data.code || envelope.code || "REFUSAL")}</div>
    <div class="refusal-detail">${escapeHtml(data.detail || envelope.detail || "No answer was issued.")}</div>
    ${data.findings && data.findings.length ? `<div class="refusal-findings"><ul>${data.findings.map((f) => `<li>${escapeHtml(f)}</li>`).join("")}</ul></div>` : ""}
    <div class="refusal-limitations"><ul>
      ${(data.limitations && data.limitations.length ? data.limitations : ["(no inherited limitations)"]).map((l) => `<li>${escapeHtml(l)}</li>`).join("")}
    </ul></div>
  `;
  container.appendChild(card);
}

function renderAnswerSections(sections) {
  return sections.map((s) => `
    <div class="answer-section">
      <h3>${escapeHtml(s.heading)}</h3>
      <ul>${(s.bullets || []).map((b) => `<li>${escapeHtml(b)}</li>`).join("")}</ul>
    </div>
  `).join("");
}

function renderClaim(c) {
  return `
    <div class="claim">
      <div style="display:flex;gap:0.5rem;align-items:flex-start;">
        <span class="claim-epistemic-label">${escapeHtml(c.epistemic_label || "")}</span>
        <span class="claim-layer">L:${escapeHtml(c.layer || "")}</span>
        <span class="claim-generation">${escapeHtml(c.generation || "")}</span>
      </div>
      <div class="claim-text">${escapeHtml(c.text || "")}</div>
    </div>
  `;
}

function renderCitations(citations, depth) {
  return citations.map((c) => {
    const lines = [
      `<span class="citation-ref-id">${escapeHtml(c.source_ref_id || "")}</span>`,
    ];
    if (depth === "OPERATOR" || depth === "RESEARCHER") {
      lines.push(`<span class="citation-type">${escapeHtml(c.source_ref_type || "")}</span>`);
      lines.push(`<span class="citation-status">${escapeHtml(c.source_status || "")}</span>`);
    }
    lines.push(`<span class="citation-generation">${escapeHtml(c.generation || "")}</span>`);
    if (depth === "RESEARCHER") {
      if (c.provenance_refs && c.provenance_refs.length) {
        lines.push(`<span class="citation-provenance-refs">${c.provenance_refs.map((r) => `<span class="provenance-ref">${escapeHtml(r)}</span>`).join("")}</span>`);
      }
      if (c.evidence_refs && c.evidence_refs.length) {
        lines.push(`<span class="citation-evidence-refs">${c.evidence_refs.map((r) => `<span class="evidence-ref">${escapeHtml(r)}</span>`).join("")}</span>`);
      }
      if (c.supporting_evidence_refs && c.supporting_evidence_refs.length) {
        lines.push(`<span class="citation-supporting-evidence">${c.supporting_evidence_refs.map((r) => `<span class="supporting-evidence-ref">${escapeHtml(r)}</span>`).join("")}</span>`);
      }
      if (c.provenance_status) {
        const cls = c.provenance_status === "COMPLETE" ? "citation-provenance-complete" : c.provenance_status === "UNAVAILABLE" ? "citation-provenance-unavailable" : "citation-provenance-incomplete";
        const label = c.provenance_status === "COMPLETE" ? "expanded provenance verified" : c.provenance_status === "UNAVAILABLE" ? "no expanded provenance available" : "expanded provenance incomplete";
        lines.push(`<span class="${cls}">${label}</span>`);
      }
    }
    return `<div class="citation citation-depth-${(depth || "beginner").toLowerCase()}">${lines.join("")}</div>`;
  }).join("");
}

function renderNumber(n) {
  return `
    <div class="number">
      <span class="number-value">${escapeHtml(n.value_text || "")}</span>
      ${n.unit ? `<span class="number-unit">${escapeHtml(n.unit)}</span>` : ""}
      <span class="number-source">${escapeHtml(n.source_ref_id || "")}</span>
    </div>
  `;
}

function emptyState(text) {
  const el = document.createElement("div");
  el.className = "empty-state";
  el.textContent = text;
  return el;
}

function escapeHtml(text) {
  if (text == null) return "";
  return String(text)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#x27;");
}

/* ----- conversation history ----- */
function refreshHistory() {
  els.historyList.innerHTML = "";
  state.history.slice(0, 20).forEach((entry) => {
    const item = document.createElement("div");
    item.className = "history-item";
    item.onclick = () => renderAnswer(entry.body);
    item.innerHTML = `
      <div class="history-q">${escapeHtml(entry.query)}</div>
      <div class="history-meta">${entry.status} • ${new Date(entry.ts).toLocaleTimeString()}</div>
    `;
    els.historyList.appendChild(item);
  });
}

/* ----- readiness dashboard (observed backend dependency state) ----- */
async function pollReadiness() {
  if (!state.sessionActive) return;
  try {
    const headers = state.token ? { Authorization: `Bearer ${state.token}`, "Cache-Control": "no-store" } : { "Cache-Control": "no-store" };
    const res = await fetch(`${CONFIG.base}${CONFIG.readinessPath}`, { headers });
    if (!res.ok) {
      els.readinessBody.innerHTML = `<div class="empty-state">Readiness unavailable (${res.status}).</div>`;
      return;
    }
    const body = await res.json();
    if (!state.sessionActive) return;
    renderReadiness(body);
  } catch (err) {
    if (!state.sessionActive) return;
    els.readinessBody.innerHTML = `<div class="empty-state">Unable to reach readiness endpoint.</div>`;
  }
}

function renderReadiness(body) {
  const deps = body.dependencies || {};
  const rows = [
    { key: "corpus_index", label: "Corpus index", sub: `generation ${deps.corpus_index ? deps.corpus_index.generation : "—"}` },
    { key: "retrieval", label: "Retrieval", sub: deps.retrieval ? deps.retrieval.service : "—" },
    { key: "context", label: "Context assembly", sub: deps.context ? deps.context.service : "—" },
    { key: "gateway", label: "Gateway / provider", sub: deps.gateway ? deps.gateway.provider_mode : "—" },
    { key: "validator", label: "IV.5 validator", sub: deps.validator ? deps.validator.contract : "—" },
    { key: "presentation", label: "Book V presentation", sub: deps.presentation ? deps.presentation.service : "—" },
    { key: "authentication", label: "Authentication", sub: "" },
    { key: "market_data", label: "Market data", sub: deps.market_data ? deps.market_data.status : "not connected" },
  ];
  let html = "";
  for (const row of rows) {
    const dep = deps[row.key] || {};
    const status = dep.status || "unavailable";
    const dotClass = status === "ready" ? "ready" : status === "degraded" ? "degraded" : "unavailable";
    html += `
      <div class="readiness-card">
        <h3>${escapeHtml(row.label)}</h3>
        <div class="readiness-status">
          <span class="status-dot ${dotClass}"></span>
          <span>${escapeHtml(status)}</span>
        </div>
        ${row.sub ? `<div class="readiness-detail">${escapeHtml(row.sub)}</div>` : ""}
      </div>
    `;
  }
  const top = `<div style="font-size:0.8rem;color:var(--text-muted);margin-bottom:0.75rem;">Status: <strong>${escapeHtml(body.status || "—")}</strong> · Mode: ${escapeHtml(body.inference_mode || "—")}</div>`;
  els.readinessBody.innerHTML = top + html;
}

/* ----- system screen ----- */
function renderSystem() {
  const panel = document.getElementById("system-body");
  if (!panel) return;
  panel.innerHTML = `
    <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:1rem;">
      <div class="readiness-card"><h3>Application</h3><div class="readiness-status"><span class="status-dot ready"></span><span>available</span></div><div class="readiness-detail">CEREBUS Signal Guard + FORGE Ask endpoint</div></div>
      <div class="readiness-card"><h3>Canonical intelligence</h3><div class="readiness-status"><span class="status-dot ready"></span><span>deterministic-offline</span></div><div class="readiness-detail">Offline provider, synthetic corpus only</div></div>
      <div class="readiness-card"><h3>Market data feed</h3><div class="readiness-status"><span class="status-dot unavailable"></span><span>NOT_CONFIGURED</span></div><div class="readiness-detail">XAUUSD / SPX / ETHUSD unavailable until an operator provisions a licensed feed</div></div>
      <div class="readiness-card"><h3>Live provider</h3><div class="readiness-status"><span class="status-dot unavailable"></span><span>disabled by default</span></div><div class="readiness-detail">Requires explicit operator authorization</div></div>
      <div class="readiness-card"><h3>Production deployment</h3><div class="readiness-status"><span class="status-dot unavailable"></span><span>not authorized</span></div><div class="readiness-detail">Local development only; no public deployment</div></div>
    </div>
  `;
}

/* ----- models and research (BA-54: backend-driven, no static cards) ----- */

async function pollModels() {
  if (!state.sessionActive || !state.token) { renderModels(); return; }
  try {
    const res = await fetch(`${CONFIG.base}${CONFIG.modelsPath}`, {
      headers: { Authorization: `Bearer ${state.token}`, "Cache-Control": "no-store" },
    });
    if (!state.sessionActive) return;
    if (!res.ok) {
      state.modelsError = `models returned HTTP ${res.status}`;
      state.models = null;
      renderModels();
      return;
    }
    const body = await res.json();
    if (!state.sessionActive) return;
    if (body.outcome === "OK") {
      state.models = body.models || [];
      state.modelsError = null;
    } else {
      state.models = null;
      state.modelsError = body.detail || body.code || "models unavailable";
    }
    renderModels();
  } catch (err) {
    if (!state.sessionActive) return;
    state.models = null;
    state.modelsError = `unable to reach models endpoint: ${err.message || err}`;
    renderModels();
  }
}

async function pollResearch() {
  if (!state.sessionActive || !state.token) { renderResearch(); return; }
  try {
    const [listRes, statRes] = await Promise.all([
      fetch(`${CONFIG.base}${CONFIG.researchPath}`, {
        headers: { Authorization: `Bearer ${state.token}`, "Cache-Control": "no-store" },
      }),
      fetch(`${CONFIG.base}${CONFIG.statisticsPath}`, {
        headers: { Authorization: `Bearer ${state.token}`, "Cache-Control": "no-store" },
      }),
    ]);
    if (!state.sessionActive) return;
    if (!listRes.ok) {
      state.researchError = `research returned HTTP ${listRes.status}`;
      state.research = null;
      state.statistics = null;
      renderResearch();
      return;
    }
    const list = await listRes.json();
    if (!state.sessionActive) return;
    state.research = list.outcome === "OK" ? (list.evidence || []) : null;
    state.researchError =
      list.outcome === "OK" ? null : list.note || list.status || "research unavailable";
    // A statistics refusal is not a research failure; report it separately.
    if (statRes.ok) {
      const stats = await statRes.json();
      state.statistics = stats.outcome === "OK" ? stats : null;
    } else {
      state.statistics = null;
    }
    renderResearch();
  } catch (err) {
    if (!state.sessionActive) return;
    state.research = null;
    state.researchError = `unable to reach research endpoint: ${err.message || err}`;
    renderResearch();
  }
}

function renderModels() {
  const container = els.modelsBody;
  if (!container) return;
  if (state.modelsError) {
    container.innerHTML = `<div class="empty-state">${escapeHtml(state.modelsError)}</div>`;
    return;
  }
  if (!state.models) {
    container.innerHTML = `<div class="empty-state">Sign in to load the registered model inventory.</div>`;
    return;
  }
  if (state.models.length === 0) {
    container.innerHTML = `<div class="empty-state">No canonical model is registered.</div>`;
    return;
  }
  const snapshots = {};
  Object.values(state.markets).forEach((entry) => {
    const view = entry && entry.data ? entry.data : entry;
    if (view && view.model_snapshot) snapshots[view.model_snapshot.model_id] = view.model_snapshot;
  });
  container.innerHTML = state.models
    .map((m) => {
      const key = `${m.model_id}@${m.model_version || "UNVERSIONED"}`;
      const snapshot = snapshots[m.model_id];
      const runtime = m.runtime_available ? "runtime available" : "no authorized runtime";
      const materialized = snapshot
        ? `materialized: ${escapeHtml(snapshot.model_state)} · as of ${escapeHtml(snapshot.as_of)} · hash ${escapeHtml(snapshot.output_hash.slice(0, 12))}`
        : m.materializable
        ? "materializable: no snapshot ingested yet"
        : "not materializable in this build";
      const subs = snapshot
        ? snapshot.sub_states.map((s) => `${escapeHtml(s.label)}=${escapeHtml(s.state)}`).join(" · ")
        : "";
      return `
        <div class="readiness-card">
          <h3>${escapeHtml(key)}</h3>
          <div class="readiness-status">
            <span class="status-dot ${m.registry_resolved ? "ready" : "unavailable"}"></span>
            <span>${escapeHtml(m.title || m.model_id)}</span>
          </div>
          <div class="readiness-detail">
            layer: ${escapeHtml(m.registry_layer || m.layer || "—")} · scope: ${escapeHtml((m.market_scope || []).join(", ") || "cross-asset")}<br>
            lifecycle: ${escapeHtml(m.lifecycle || "not stated")} · ${escapeHtml(runtime)}<br>
            ${materialized}${subs ? `<br>${subs}` : ""}
          </div>
        </div>`;
    })
    .join("");
}

function renderResearch() {
  const container = els.researchBody;
  if (!container) return;
  if (state.researchError) {
    container.innerHTML = `<div class="empty-state">${escapeHtml(state.researchError)}</div>`;
    return;
  }
  if (!state.research) {
    container.innerHTML = `<div class="empty-state">Sign in to load the authorized research inventory.</div>`;
    return;
  }
  const stats = {};
  if (state.statistics && state.statistics.statistics) {
    state.statistics.statistics.forEach((s) => { stats[s.evidence_id] = s; });
  }
  const cards = state.research
    .map((r) => {
      const stat = stats[r.evidence_id];
      const identity = stat ? stat.statistic : null;
      const measurement = identity
        ? `${escapeHtml(stat.reported_value)} · n=${escapeHtml(String(identity.sample_size))} · population ${escapeHtml(identity.population)} · ${escapeHtml(identity.measure)} (${escapeHtml(identity.units)})<br>
           condition: ${escapeHtml(identity.conditioning_event)}<br>
           target: ${escapeHtml(identity.target_definition)}<br>
           ratification: ${escapeHtml(stat.ratification)} (${escapeHtml(stat.gate)})`
        : "no source-backed statistic registered for this card (values not stated by the source)";
      const gaps = r.statistic_complete
        ? ""
        : `<br>missing identity fields: ${escapeHtml((r.unavailable_fields || []).join(", "))}`;
      return `
        <div class="readiness-card">
          <h3>${escapeHtml(r.evidence_id)}</h3>
          <div class="readiness-status">
            <span class="status-dot ${r.statistic_complete ? "ready" : "delayed"}"></span>
            <span>${escapeHtml(r.title)}</span>
          </div>
          <div class="readiness-detail">
            instrument: ${escapeHtml(r.instrument || "—")} · lifecycle: ${escapeHtml(r.lifecycle || "not stated")}<br>
            oos: ${escapeHtml(r.oos_status)} · generation: ${escapeHtml(r.research_generation || "not stated")}<br>
            ${measurement}${gaps}
          </div>
        </div>`;
    })
    .join("");
  const gate = state.statistics
    ? `<div class="empty-state">statistic registry: ${escapeHtml(state.statistics.status)} · ${escapeHtml(String(state.statistics.count))} source-backed statistic(s) · ${escapeHtml(state.statistics.gate)}</div>`
    : "";
  container.innerHTML = gate + cards;
}

/* ----- market dashboard (connected to the governed market service) ----- */
async function pollMarkets() {
  if (!state.sessionActive) return;
  try {
    const res = await fetch(`${CONFIG.base}${CONFIG.marketsPath}`, {
      headers: { Authorization: `Bearer ${state.token}`, "Cache-Control": "no-store" },
    });
    if (!state.sessionActive) return;
    if (!res.ok) {
      renderMarketError(`markets list returned ${res.status}`);
      return;
    }
    const body = await res.json();
    if (!state.sessionActive) return;
    const instruments = (body.instruments || []).map((i) => i.instrument_id);
    // Load the priority instruments in parallel.
    await Promise.all(instruments.map((id) => loadMarketView(id)));
    renderMarketDashboard();
  } catch (err) {
    if (!state.sessionActive) return;
    renderMarketError(`unable to reach markets endpoint: ${err.message || err}`);
  }
}

async function loadMarketView(instrumentId) {
  if (!state.sessionActive) return;
  state.marketLoading.add(instrumentId);
  try {
    const res = await fetch(`${CONFIG.base}${CONFIG.marketPath(instrumentId)}`, {
      headers: { Authorization: `Bearer ${state.token}`, "Cache-Control": "no-store" },
    });
    if (!state.sessionActive) return;
    if (res.ok) {
      state.markets[instrumentId] = await res.json();
    } else {
      state.markets[instrumentId] = { instrument_id: instrumentId, state: "UNAVAILABLE", data: { outcome: "REQUEST_FAILED", detail: `HTTP ${res.status}` } };
    }
  } catch (err) {
    if (!state.sessionActive) return;
    state.markets[instrumentId] = { instrument_id: instrumentId, state: "UNAVAILABLE", data: { outcome: "REQUEST_FAILED", detail: err.message || String(err) } };
  } finally {
    state.marketLoading.delete(instrumentId);
  }
}

function renderMarketError(message) {
  const container = els.marketBody;
  if (!container) return;
  container.innerHTML = `<div class="market-card"><div class="market-header"><div class="market-symbol">Markets</div><div class="market-status unavailable">error</div></div><div class="market-value">—</div><div class="market-note">${escapeHtml(message)}</div></div>`;
}

function renderMarketDashboard() {
  const container = els.marketBody;
  if (!container) return;
  const symbols = ["XAUUSD", "SPX", "ETHUSD"];
  let html = "";
  for (const sym of symbols) {
    const entry = state.markets[sym];
    if (!entry || entry.state === "UNAVAILABLE") {
      html += renderMarketCard(sym, null);
      continue;
    }
    const body = entry.data || entry;
    if (body.outcome && body.outcome !== "OK") {
      html += renderMarketCard(sym, null, `provider failure: ${escapeHtml(body.detail || "")}`);
      continue;
    }
    html += renderMarketCard(sym, body);
  }
  container.innerHTML = html;
  // Render charts for instruments that have bar data.
  symbols.forEach((sym) => {
    const canvas = document.getElementById(`chart-${sym}`);
    if (canvas) drawChart(canvas, sym);
  });
}

function renderMarketCard(sym, view, errorNote) {
  const unavailable = !view || errorNote;
  const stateLabel = view ? (view.state || "UNAVAILABLE") : "UNAVAILABLE";
  const stateClass = stateLabel === "READY" ? "ready" : stateLabel === "DELAYED" ? "delayed" : "unavailable";
  const price = view && view.last_price ? view.last_price : "—";
  const provider = view && view.provider ? view.provider : "—";
  const freshness = view && view.freshness ? view.freshness : "NO_OBSERVATION";
  const session = view && view.session_state ? view.session_state : "—";
  const model = view && view.active_model ? view.active_model : "not materialized";
  const bias = view && view.directional_bias ? view.directional_bias : { side: null, source: "NO_MODEL_OUTPUT" };
  const snapshot = view && view.model_snapshot ? view.model_snapshot : null;
  const qualification = view && view.qualification ? view.qualification : null;
  const synthetic = view && view.data_is_synthetic ? "SYNTHETIC FIXTURE" : (view && view.data_is_recorded_fixture ? "RECORDED FIXTURE" : "");
  const fixtureTag = synthetic ? `<div class="fixture-tag">${escapeHtml(synthetic)} — never evidence</div>` : "";
  // The model block renders only fields the runtime produced.
  const modelBlock = snapshot
    ? `<div class="market-note">model: ${escapeHtml(snapshot.model_id)}@${escapeHtml(snapshot.model_version)} · layer ${escapeHtml(snapshot.layer)} · state ${escapeHtml(snapshot.model_state)} · as of ${escapeHtml(snapshot.as_of)}<br>
        ${(snapshot.sub_states || []).map((s) => `${escapeHtml(s.label)}=${escapeHtml(s.state)}`).join(" · ")}<br>
        structural levels: ${(snapshot.structural_levels || []).length === 0 ? "none produced (coordinate projection not applied)" : snapshot.structural_levels.map((l) => escapeHtml(l.level_id)).join(", ")}<br>
        setup eligibility: ${escapeHtml(String(snapshot.setup_eligibility.status))} · limitations: ${escapeHtml((snapshot.limitations || []).join(", "))}</div>`
    : `<div class="market-note">model: no materialized model output</div>`;
  const qualBlock = qualification
    ? `<div class="market-note">qualified: ${qualification.provider_qualified ? "yes" : "no"} · live verified: ${qualification.live_observation_verified ? "yes" : "no"} · data available: ${qualification.data_available ? "yes" : "no"} · source: ${escapeHtml(view.data_source || "—")} · session basis: ${escapeHtml(view.session_basis || "—")}</div>`
    : "";
  const note = errorNote
    ? `<div class="market-note error">${escapeHtml(errorNote)}</div>`
    : `<div class="market-note">provider: ${escapeHtml(provider)} · freshness: ${escapeHtml(freshness)} · session: ${escapeHtml(session)} · model: ${escapeHtml(model)} · bias: ${escapeHtml(String(bias.side || "none"))} (${escapeHtml(bias.basis || bias.source)})</div>${fixtureTag}${qualBlock}${modelBlock}<canvas id="chart-${sym}" class="market-chart" width="260" height="90"></canvas>`;
  return `
    <div class="market-card">
      <div class="market-header">
        <div class="market-symbol">${escapeHtml(sym)}</div>
        <div class="market-status ${stateClass}">${escapeHtml(stateLabel)}</div>
      </div>
      <div class="market-value">${escapeHtml(price)}</div>
      ${note}
    </div>
  `;
}

function drawChart(canvas, symbol) {
  if (!state.token) return;
  const view = state.markets[symbol];
  const body = view && view.data ? view.data : view;
  // Bars are drawn when canonical bars exist.  The chart is not a
  // qualification signal: a fixture series is drawn and labelled as such.
  const hasData = Boolean(
    body && body.qualification && body.qualification.data_available
  );
  if (!body || !hasData) return;
  // Bars are fetched on demand per instrument; render what is available.
  fetchBars(symbol, "M5").then((bars) => {
    if (!state.sessionActive || !canvas.isConnected) return;
    if (!bars || bars.length === 0) return;
    const ctx = canvas.getContext("2d");
    const dpr = window.devicePixelRatio || 1;
    const rect = canvas.getBoundingClientRect();
    canvas.width = rect.width * dpr;
    canvas.height = rect.height * dpr;
    ctx.scale(dpr, dpr);
    ctx.clearRect(0, 0, rect.width, rect.height);
    const w = rect.width;
    const h = rect.height;
    const closes = bars.map((b) => parseFloat(b.close));
    const min = Math.min(...closes);
    const max = Math.max(...closes);
    const range = max - min || 1;
    const step = w / (closes.length - 1 || 1);
    ctx.beginPath();
    ctx.strokeStyle = "var(--gold)";
    ctx.lineWidth = 1.5;
    closes.forEach((c, i) => {
      const x = i * step;
      const y = h - ((c - min) / range) * h;
      if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
    });
    ctx.stroke();
  }).catch(() => {});
}

async function fetchBars(symbol, timeframe) {
  try {
    const res = await fetch(`${CONFIG.base}${CONFIG.barsPath(symbol)}?timeframe=${encodeURIComponent(timeframe)}`, {
      headers: { Authorization: `Bearer ${state.token}`, "Cache-Control": "no-store" },
    });
    if (!res.ok) return null;
    const body = await res.json();
    return body.bars || null;
  } catch (_) {
    return null;
  }
}

/* ----- toast ----- */
function showStatus(message, kind) {
  els.toastMessage.textContent = message;
  els.toast.className = "toast show" + (kind === "error" ? " error" : "");
  setTimeout(() => { els.toast.className = "toast"; }, 5000);
}

/* ----- boot ----- */
document.addEventListener("DOMContentLoaded", init);
els.loginBtn.addEventListener("click", handleLogin);
