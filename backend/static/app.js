"use strict";

const API = "/api/v1";
const TOKEN_KEY = "relog.access";
const REFRESH_KEY = "relog.refresh";
const USER_KEY = "relog.user";

const $ = (id) => document.getElementById(id);
const show = (el) => el.classList.remove("hidden");
const hide = (el) => el.classList.add("hidden");

let googleClientId = "";

function setError(el, msg) {
  if (!msg) { hide(el); return; }
  el.textContent = msg;
  show(el);
}

function readTokens() {
  return {
    access: localStorage.getItem(TOKEN_KEY),
    refresh: localStorage.getItem(REFRESH_KEY),
  };
}

function saveTokens(payload) {
  localStorage.setItem(TOKEN_KEY, payload.access_token);
  localStorage.setItem(REFRESH_KEY, payload.refresh_token);
  if (payload.user) localStorage.setItem(USER_KEY, JSON.stringify(payload.user));
}

function clearTokens() {
  localStorage.removeItem(TOKEN_KEY);
  localStorage.removeItem(REFRESH_KEY);
  localStorage.removeItem(USER_KEY);
}

async function api(path, { method = "GET", body = null, auth = true } = {}) {
  const tokens = readTokens();
  const headers = {};
  if (body) headers["Content-Type"] = "application/json";
  if (auth && tokens.access) headers["Authorization"] = `Bearer ${tokens.access}`;

  let resp = await fetch(path, { method, headers, body: body ? JSON.stringify(body) : undefined });

  if (resp.status === 401 && tokens.refresh && path !== "/api/v1/auth/refresh") {
    const refreshed = await refreshAccessToken();
    if (refreshed) {
      headers["Authorization"] = `Bearer ${readTokens().access}`;
      resp = await fetch(path, { method, headers, body: body ? JSON.stringify(body) : undefined });
    }
  }

  if (!resp.ok) {
    let detail = resp.statusText;
    try { detail = (await resp.json()).detail || detail; } catch (_) {}
    throw new Error(detail);
  }
  return resp.json();
}

async function refreshAccessToken() {
  const tokens = readTokens();
  if (!tokens.refresh) return false;
  try {
    const payload = await api("/api/v1/auth/refresh", {
      method: "POST",
      body: { refresh_token: tokens.refresh },
      auth: false,
    });
    saveTokens(payload);
    return true;
  } catch (_) {
    return false;
  }
}

// ---------- views ----------

function showAuthed() {
  const user = JSON.parse(localStorage.getItem(USER_KEY) || "null");
  if (user) {
    $("user-name").textContent = user.name || user.email;
    if (user.avatar_url) $("avatar").src = user.avatar_url;
  }
  show($("user-chip"));
  hide($("step-auth"));
  show($("step-work"));
  loadHistory();
}

function showSignedOut() {
  hide($("user-chip"));
  hide($("step-work"));
  hide($("step-results"));
  hide($("step-history"));
  show($("step-auth"));
}

// ---------- Google ----------

function initGoogle() {
  window.onGoogleLibraryLoad = () => {
    googleClientId = window.__RELOG_CLIENT_ID || "";
    if (!googleClientId) {
      setError($("auth-error"), "Google Sign-In is not configured (GOOGLE_CLIENT_ID missing).");
      return;
    }
    google.accounts.id.initialize({
      client_id: googleClientId,
      callback: handleCredentialResponse,
      auto_select: false,
    });
    google.accounts.id.renderButton($("google-button"), {
      theme: "filled_black",
      text: "signin_with",
      shape: "rectangular",
    });
  };
}

function handleCredentialResponse(response) {
  setError($("auth-error"), "");
  loginWithGoogle(response.credential).catch((err) => {
    setError($("auth-error"), `Google login failed: ${err.message}`);
  });
}

async function loginWithGoogle(idToken) {
  // The id_token from Google is passed as an access token to our backend.
  const query = encodeURIComponent(idToken);
  const resp = await api(`/api/v1/auth/google?access_token=${query}`, { method: "POST", auth: false });
  saveTokens(resp);
  showAuthed();
}

async function logout() {
  const tokens = readTokens();
  try {
    if (tokens.refresh) {
      await api("/api/v1/auth/logout", {
        method: "POST",
        body: { refresh_token: tokens.refresh },
        auth: false,
      });
    }
  } catch (_) {}
  clearTokens();
  showSignedOut();
}

// ---------- run agent ----------

async function runAgent() {
  setError($("work-error"), "");
  const btn = $("run-btn");
  btn.disabled = true;
  btn.innerHTML = '<span class="spinner"></span>Analyzing…';

  try {
    const body = {
      path: $("log-path").value.trim(),
      tail_lines: parseInt($("tail-lines").value, 10) || 200,
      source: $("log-path").value.trim().split("/").pop() || "log",
    };
    const groq = $("groq-key").value.trim();
    if (groq) body.groq_api_key = groq;

    const result = await api("/api/v1/logs/analyze", { method: "POST", body });

    hide($("step-history"));
    show($("step-results"));
    renderResults($("results"), result.reports, result.errors_found, result.total_lines);

    // Create + show the agent API key once (the "connect the user" step).
    if (!$("key-box").classList.contains("shown")) {
      try {
        const keyResp = await api("/api/v1/keys", { method: "POST", body: { name: "web agent" } });
        $("api-key").textContent = keyResp.api_key;
        const box = $("key-box");
        box.classList.add("shown");
        show(box);
      } catch (_) { /* key creation is best-effort for the demo */ }
    }
    loadHistory();
  } catch (err) {
    setError($("work-error"), err.message);
  } finally {
    btn.disabled = false;
    btn.textContent = "Run the agent";
  }
}

function renderResults(el, reports, errorsFound, totalLines) {
  el.innerHTML = "";
  if (!reports || reports.length === 0) {
    el.innerHTML = `<div class="empty">No errors found in the last ${totalLines} lines ✨</div>`;
    return;
  }
  for (const r of reports) {
    const div = document.createElement("div");
    div.className = "report";
    div.innerHTML = `
      <div>
        <span class="badge">${escapeHtml(r.level || "error")}</span>
        <span class="line-no">line ${r.line_no}</span>
      </div>
      <div class="error-line">${escapeHtml(r.error)}</div>
      <div class="summary"></div>`;
    // Format the LLM explanation: Meaning / Likely cause / Next step.
    const summary = div.querySelector(".summary");
    const parts = String(r.summary || "").split(/\n+/).filter(Boolean);
    if (parts.length === 1) {
      summary.textContent = parts[0];
    } else {
      for (const part of parts) {
        const p = document.createElement("p");
        p.textContent = part;
        summary.appendChild(p);
      }
    }
    el.appendChild(div);
  }
}

async function loadHistory() {
  try {
    const reports = await api("/api/v1/keys/reports?limit=10");
    const hist = $("history");
    hist.innerHTML = "";
    if (!reports || reports.length === 0) {
      hist.innerHTML = `<div class="empty">No analyses yet.</div>`;
    } else {
      for (const r of reports) {
        const div = document.createElement("div");
        div.className = "report";
        div.innerHTML = `
          <div>
            <span class="badge">${escapeHtml(r.level || "error")}</span>
            <span class="line-no">${escapeHtml(r.source || "log")} · line ${r.line_no}</span>
          </div>
          <div class="error-line">${escapeHtml(r.error_line)}</div>
          <div class="summary">${escapeHtml(r.summary)}</div>`;
        hist.appendChild(div);
      }
    }
    show($("step-history"));
  } catch (_) {}
}

function escapeHtml(str) {
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

// ---------- boot ----------

async function boot() {
  try {
    const cfg = await api("/api/v1/auth/config", { auth: false });
    window.__RELOG_CLIENT_ID = cfg.google_client_id || "";
  } catch (_) {}

  $("run-btn").addEventListener("click", runAgent);
  $("logout-btn").addEventListener("click", logout);

  if (readTokens().access) {
    showAuthed();
  } else {
    showSignedOut();
  }

  initGoogle();
}

boot();