"use strict";

const el = {
  unauthorized: document.getElementById("admin-unauthorized"),
  panel: document.getElementById("admin-panel"),
  summary: document.getElementById("status-summary"),
  runningJobs: document.getElementById("running-jobs"),
  recentErrors: document.getElementById("recent-errors"),
  workspaceStatus: document.getElementById("workspace-status"),
  staleProcesses: document.getElementById("stale-processes"),
  backupBtn: document.getElementById("backup-btn"),
  backupResult: document.getElementById("backup-result"),
};

function getCsrfToken() {
  const match = document.cookie.match(/(?:^|; )csrf_token=([^;]*)/);
  return match ? decodeURIComponent(match[1]) : "";
}

function renderEmptyState(list, text) {
  const li = document.createElement("li");
  li.textContent = text;
  list.appendChild(li);
}

function renderSummary(status) {
  el.summary.innerHTML = "";
  const entries = [
    ["대기열 길이", status.queue_depth],
    ["실행 중 프로세스", status.processes_running],
    ["Claude CLI 준비됨", status.agent_ready ? "예" : `아니오 (${status.agent_ready_error || "unknown"})`],
    ["임시 디렉터리 사용량", `${(status.data_dir_usage_bytes / 1024 / 1024).toFixed(2)} MiB`],
  ];
  for (const [label, value] of entries) {
    const dt = document.createElement("dt");
    dt.textContent = label;
    const dd = document.createElement("dd");
    dd.textContent = value;
    el.summary.appendChild(dt);
    el.summary.appendChild(dd);
  }
}

function renderRunningJobs(jobs) {
  el.runningJobs.innerHTML = "";
  if (!jobs.length) return renderEmptyState(el.runningJobs, "없음");
  for (const job of jobs) {
    const li = document.createElement("li");
    const elapsed = job.elapsed_seconds != null ? `${job.elapsed_seconds.toFixed(1)}초` : "?";
    li.textContent = `${job.id} — ${job.workspace_id} — 경과 ${elapsed}`;
    el.runningJobs.appendChild(li);
  }
}

function renderRecentErrors(errors) {
  el.recentErrors.innerHTML = "";
  if (!errors.length) return renderEmptyState(el.recentErrors, "없음");
  for (const err of errors) {
    const li = document.createElement("li");
    li.textContent = `${err.finished_at} — ${err.error_code} (${err.id})`;
    el.recentErrors.appendChild(li);
  }
}

function renderWorkspaceStatus(items) {
  el.workspaceStatus.innerHTML = "";
  for (const item of items) {
    const li = document.createElement("li");
    li.textContent = item.valid ? `${item.id}: OK` : `${item.id}: ${item.error}`;
    li.className = item.valid ? "event-info" : "event-warning";
    el.workspaceStatus.appendChild(li);
  }
}

function renderStaleProcesses(ids) {
  el.staleProcesses.innerHTML = "";
  if (!ids.length) return renderEmptyState(el.staleProcesses, "없음");
  for (const id of ids) {
    const li = document.createElement("li");
    li.textContent = id;
    li.className = "event-warning";
    el.staleProcesses.appendChild(li);
  }
}

async function loadStatus() {
  const resp = await fetch("/api/v1/admin/status");
  if (resp.status === 401) {
    el.unauthorized.hidden = false;
    el.panel.hidden = true;
    return;
  }
  el.unauthorized.hidden = true;
  el.panel.hidden = false;
  const status = await resp.json();
  renderSummary(status);
  renderRunningJobs(status.running_jobs);
  renderRecentErrors(status.recent_errors);
  renderWorkspaceStatus(status.workspaces);
  renderStaleProcesses(status.stale_processes);
}

async function runBackup() {
  el.backupBtn.disabled = true;
  el.backupResult.textContent = "백업 중…";
  try {
    const resp = await fetch("/api/v1/admin/backup", {
      method: "POST",
      headers: { "X-CSRF-Token": getCsrfToken() },
    });
    if (!resp.ok) {
      el.backupResult.textContent = "백업 실패: " + resp.status;
      return;
    }
    const body = await resp.json();
    el.backupResult.textContent = `백업 완료: ${body.filename} (${(body.size_bytes / 1024).toFixed(1)} KiB)`;
  } finally {
    el.backupBtn.disabled = false;
  }
}

el.backupBtn.addEventListener("click", runBackup);

loadStatus();
