"use strict";

const STORAGE_KEY = "agent-gateway.activeJob";
const TERMINAL_STATUSES = new Set([
  "completed", "completed_with_unstructured_result", "failed", "cancelled",
]);

const el = {
  agentStatus: document.getElementById("agent-status"),
  logoutBtn: document.getElementById("logout-btn"),
  loginScreen: document.getElementById("login-screen"),
  loginPassword: document.getElementById("login-password"),
  loginBtn: document.getElementById("login-btn"),
  loginError: document.getElementById("login-error"),
  appMain: document.getElementById("app-main"),
  workspaceSelect: document.getElementById("workspace-select"),
  profileSelect: document.getElementById("profile-select"),
  questionInput: document.getElementById("question-input"),
  submitBtn: document.getElementById("submit-btn"),
  cancelBtn: document.getElementById("cancel-btn"),
  runState: document.getElementById("run-state"),
  jobStatus: document.getElementById("job-status"),
  queuePosition: document.getElementById("queue-position"),
  timeline: document.getElementById("timeline"),
  finalResult: document.getElementById("final-result"),
  finalMarkdown: document.getElementById("final-markdown"),
  evidenceBlock: document.getElementById("evidence-block"),
  evidenceList: document.getElementById("evidence-list"),
  uncertaintiesBlock: document.getElementById("uncertainties-block"),
  uncertaintiesList: document.getElementById("uncertainties-list"),
  errorResult: document.getElementById("error-result"),
};

let currentJobId = null;
let eventSource = null;

// GOAL 9: double-submit CSRF cookie (see app/main.py require_csrf). The cookie
// is intentionally not HttpOnly so this can read it and echo it as a header.
function getCsrfToken() {
  const match = document.cookie.match(/(?:^|; )csrf_token=([^;]*)/);
  return match ? decodeURIComponent(match[1]) : "";
}

function showLoginScreen(message) {
  if (eventSource) {
    eventSource.close();
    eventSource = null;
  }
  el.loginScreen.hidden = false;
  el.appMain.hidden = true;
  el.logoutBtn.hidden = true;
  el.loginError.textContent = message || "";
}

async function showAppMain() {
  el.loginScreen.hidden = true;
  el.appMain.hidden = false;
  el.logoutBtn.hidden = false;
  await loadWorkspaces();
  await recoverActiveJob();
}

async function checkSession() {
  const resp = await fetch("/api/v1/auth/session");
  const data = await resp.json();
  if (data.auth_enabled && !data.authenticated) {
    showLoginScreen();
    return;
  }
  await showAppMain();
}

async function submitLogin() {
  const password = el.loginPassword.value;
  if (!password) return;
  el.loginBtn.disabled = true;
  el.loginError.textContent = "";
  try {
    const resp = await fetch("/api/v1/auth/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ password }),
    });
    if (!resp.ok) {
      el.loginError.textContent = "비밀번호가 올바르지 않습니다.";
      return;
    }
    el.loginPassword.value = "";
    await showAppMain();
  } finally {
    el.loginBtn.disabled = false;
  }
}

async function logout() {
  await fetch("/api/v1/auth/logout", {
    method: "POST",
    headers: { "X-CSRF-Token": getCsrfToken() },
  });
  clearActiveJob();
  showLoginScreen();
}

function escapeHtml(text) {
  return text
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

// Minimal, safe markdown-ish rendering: escape first, then apply a small
// allowlist of transforms. Never injects raw model output as HTML.
function renderMarkdownSafe(text) {
  let safe = escapeHtml(text || "");
  safe = safe.replace(/`([^`]+)`/g, "<code>$1</code>");
  safe = safe.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  return safe;
}

function setBadge(node, status) {
  node.textContent = status;
  node.className = "badge badge-" + status;
}

function setComposerDisabled(disabled) {
  el.workspaceSelect.disabled = disabled;
  el.profileSelect.disabled = disabled;
  el.questionInput.disabled = disabled;
  el.submitBtn.disabled = disabled;
  el.cancelBtn.hidden = !disabled;
}

function addTimelineEntry(text, kind) {
  const li = document.createElement("li");
  li.textContent = text;
  li.className = "event-" + kind;
  el.timeline.appendChild(li);
  el.timeline.scrollTop = el.timeline.scrollHeight;
}

function saveActiveJob(jobId, workspaceId) {
  localStorage.setItem(STORAGE_KEY, JSON.stringify({ jobId, workspaceId }));
}

function clearActiveJob() {
  localStorage.removeItem(STORAGE_KEY);
}

function loadActiveJob() {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
}

async function loadWorkspaces() {
  const resp = await fetch("/api/v1/workspaces");
  const data = await resp.json();
  el.workspaceSelect.innerHTML = "";
  for (const item of data.items) {
    const option = document.createElement("option");
    option.value = item.id;
    option.textContent = item.name;
    el.workspaceSelect.appendChild(option);
  }
  setBadge(el.agentStatus, data.items.length ? "unknown" : "unknown");
  el.agentStatus.textContent = "연결됨";
  el.agentStatus.className = "badge badge-completed";
}

function resetRunUI() {
  el.timeline.innerHTML = "";
  el.finalResult.hidden = true;
  el.errorResult.hidden = true;
  el.evidenceBlock.hidden = true;
  el.uncertaintiesBlock.hidden = true;
  el.queuePosition.textContent = "";
  el.runState.hidden = false;
}

function renderFinalJob(job) {
  setBadge(el.jobStatus, job.status);
  el.queuePosition.textContent = "";
  setComposerDisabled(false);

  if (job.status === "failed") {
    el.errorResult.hidden = false;
    el.errorResult.textContent =
      (job.error && (job.error.code + ": " + (job.error.detail || ""))) || "알 수 없는 오류";
    return;
  }
  if (job.status === "cancelled") {
    el.errorResult.hidden = false;
    el.errorResult.textContent = "사용자가 작업을 취소했습니다.";
    return;
  }

  const result = job.result || {};
  el.finalResult.hidden = false;
  el.finalMarkdown.innerHTML = renderMarkdownSafe(result.answer_markdown || "");

  if (Array.isArray(result.evidence) && result.evidence.length) {
    el.evidenceBlock.hidden = false;
    el.evidenceList.innerHTML = "";
    for (const item of result.evidence) {
      const li = document.createElement("li");
      const lines = item.line_start
        ? ":" + item.line_start + (item.line_end && item.line_end !== item.line_start ? "-" + item.line_end : "")
        : "";
      li.textContent = item.path + lines + " — " + item.reason;
      el.evidenceList.appendChild(li);
    }
  }
  if (Array.isArray(result.uncertainties) && result.uncertainties.length) {
    el.uncertaintiesBlock.hidden = false;
    el.uncertaintiesList.innerHTML = "";
    for (const item of result.uncertainties) {
      const li = document.createElement("li");
      li.textContent = item;
      el.uncertaintiesList.appendChild(li);
    }
  }
}

async function fetchAndRenderFinalJob(jobId) {
  const resp = await fetch(`/api/v1/jobs/${jobId}`);
  if (resp.status === 401) {
    showLoginScreen("세션이 만료되었습니다. 다시 로그인해주세요.");
    return;
  }
  if (!resp.ok) return;
  const job = await resp.json();
  renderFinalJob(job);
  if (TERMINAL_STATUSES.has(job.status)) {
    setComposerDisabled(false);
  }
}

function attachEventSource(jobId, eventsUrl) {
  if (eventSource) {
    eventSource.close();
  }
  eventSource = new EventSource(eventsUrl);

  eventSource.addEventListener("job.queued", () => {
    setBadge(el.jobStatus, "queued");
    addTimelineEntry("대기열에 등록되었습니다.", "info");
  });
  eventSource.addEventListener("job.started", () => {
    setBadge(el.jobStatus, "running");
    addTimelineEntry("실행을 시작했습니다.", "info");
  });
  eventSource.addEventListener("assistant.message", (evt) => {
    const data = JSON.parse(evt.data);
    addTimelineEntry("Claude: " + (data.markdown || "").slice(0, 200), "assistant");
  });
  eventSource.addEventListener("tool.started", (evt) => {
    const data = JSON.parse(evt.data);
    addTimelineEntry("도구 실행: " + data.tool + (data.summary ? " (" + data.summary + ")" : ""), "tool");
  });
  eventSource.addEventListener("tool.finished", (evt) => {
    const data = JSON.parse(evt.data);
    addTimelineEntry("도구 완료: " + data.tool + (data.is_error ? " (오류)" : ""), "tool");
  });
  eventSource.addEventListener("job.warning", (evt) => {
    const data = JSON.parse(evt.data);
    addTimelineEntry("경고: " + (data.message || data.code || ""), "warning");
  });
  eventSource.addEventListener("job.completed", () => {
    addTimelineEntry("작업이 완료되었습니다.", "info");
    eventSource.close();
    fetchAndRenderFinalJob(jobId);
  });
  eventSource.addEventListener("job.failed", (evt) => {
    const data = JSON.parse(evt.data);
    addTimelineEntry("실패: " + (data.message || data.code || ""), "warning");
    eventSource.close();
    fetchAndRenderFinalJob(jobId);
  });
  eventSource.addEventListener("job.cancelled", () => {
    addTimelineEntry("작업이 취소되었습니다.", "warning");
    eventSource.close();
    fetchAndRenderFinalJob(jobId);
  });
  eventSource.onerror = () => {
    // EventSource retries automatically; nothing to do here.
  };
}

async function submitQuestion() {
  const workspaceId = el.workspaceSelect.value;
  const profile = el.profileSelect.value;
  const question = el.questionInput.value.trim();
  if (!workspaceId || !question) return;

  setComposerDisabled(true);
  resetRunUI();

  const resp = await fetch("/api/v1/jobs", {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-CSRF-Token": getCsrfToken() },
    body: JSON.stringify({ workspace_id: workspaceId, question, profile }),
  });

  if (resp.status === 401) {
    showLoginScreen("세션이 만료되었습니다. 다시 로그인해주세요.");
    return;
  }
  if (!resp.ok) {
    const body = await resp.json().catch(() => ({}));
    setComposerDisabled(false);
    el.errorResult.hidden = false;
    el.errorResult.textContent = "제출 실패: " + (body.detail || resp.status);
    if (body.detail === "AGENT_NOT_READY") {
      el.agentStatus.textContent = "Claude CLI 준비 안 됨";
      el.agentStatus.className = "badge badge-failed";
    }
    return;
  }

  const body = await resp.json();
  currentJobId = body.job_id;
  saveActiveJob(body.job_id, workspaceId);
  setBadge(el.jobStatus, body.status);
  el.queuePosition.textContent = body.queue_position ? `대기 순번: ${body.queue_position}` : "";
  attachEventSource(body.job_id, body.events_url);
}

async function cancelCurrentJob() {
  if (!currentJobId) return;
  await fetch(`/api/v1/jobs/${currentJobId}/cancel`, {
    method: "POST",
    headers: { "X-CSRF-Token": getCsrfToken() },
  });
}

async function recoverActiveJob() {
  const stored = loadActiveJob();
  if (!stored) return;
  currentJobId = stored.jobId;
  const resp = await fetch(`/api/v1/jobs/${stored.jobId}`);
  if (resp.status === 401) {
    showLoginScreen("세션이 만료되었습니다. 다시 로그인해주세요.");
    return;
  }
  if (!resp.ok) {
    clearActiveJob();
    return;
  }
  const job = await resp.json();
  resetRunUI();
  el.workspaceSelect.value = job.workspace_id;

  if (TERMINAL_STATUSES.has(job.status)) {
    renderFinalJob(job);
    return;
  }
  setComposerDisabled(true);
  setBadge(el.jobStatus, job.status);
  attachEventSource(stored.jobId, `/api/v1/jobs/${stored.jobId}/events`);
}

el.submitBtn.addEventListener("click", submitQuestion);
el.cancelBtn.addEventListener("click", cancelCurrentJob);
el.loginBtn.addEventListener("click", submitLogin);
el.loginPassword.addEventListener("keydown", (evt) => {
  if (evt.key === "Enter") submitLogin();
});
el.logoutBtn.addEventListener("click", logout);

checkSession();
