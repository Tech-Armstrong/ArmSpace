import { rememberMe } from "./utils";

// Client for server.py.
//
// Turn:      { status: "done", reply, todos } | { status: "needs_approval", approvals }
// Approval:  { interrupt_id, index, tool, description, actions: [{ tool, arguments }] }
// Decision:  { interrupt_id, index, approve, feedback }
// Notes:     { title, summary, action_items: [{ text, done }], notes }

/** fetch that gives up after `ms` (a cold server or a dropped connection must never leave the page waiting forever). */
function fetchWithin(path, opts, ms) {
  if (!ms) return fetch(path, opts);
  const ctl = new AbortController();
  const timer = setTimeout(() => ctl.abort(), ms);
  return fetch(path, { ...opts, signal: ctl.signal }).finally(() => clearTimeout(timer));
}

async function post(path, body, ms, method = "POST") {
  let res;
  try {
    res = await fetchWithin(path, {
      method,
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }, ms);
  } catch (e) {
    if (e?.name === "AbortError") throw Object.assign(new Error("The server is taking too long to answer."), { timeout: true });
    throw new Error("Can't reach the server. Check your connection and try again.");
  }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    if (typeof data.detail === "string") throw new Error(data.detail);
    // a 5xx without a message: the server was restarting (a deploy) or hit a passing database error; worth retrying
    if (res.status >= 500) throw Object.assign(new Error(`The server had a problem (${res.status}). Please try again in a moment.`), { serverDown: true });
    throw new Error(`Something went wrong (${res.status}).`);
  }
  return data;
}

async function get(path, ms) {
  const res = await fetchWithin(path, { cache: "no-store" }, ms).catch(() => null);
  if (!res || !res.ok) throw new Error("Can't reach the server. Check your connection and try again.");
  return res.json();
}

/** GET that reports the server's own message (e.g. "Granola isn't connected") instead of a generic one. */
async function getStrict(path, ms) {
  let res;
  try {
    res = await fetchWithin(path, { cache: "no-store" }, ms);
  } catch (e) {
    if (e?.name === "AbortError") throw Object.assign(new Error("The server is taking too long to answer."), { timeout: true });
    throw new Error("Can't reach the server. Check your connection and try again.");
  }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : `Something went wrong (${res.status}).`);
  return data;
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

/** Try `call` up to `times` times when it times out, can't reach the server, or the server failed without saying why
 * (restarting after a deploy); not when the server says no. */
async function retry(call, times) {
  for (let i = 1; ; i++) {
    try {
      return await call();
    } catch (e) {
      const retryable = e.timeout || e.serverDown || /reach the server/.test(e.message);
      if (!retryable || i >= times) throw e;
      await sleep(1000 * i);
    }
  }
}

/** Like retry, but keeps trying for up to `ms` (default 3 minutes): long enough for the server to come back after a
 * deploy restarts it, so a remembered sign-in isn't sent to the sign-in screen just because the server was down. */
async function retryFor(call, ms = 180000) {
  const until = Date.now() + ms;
  for (let i = 1; ; i++) {
    try {
      return await call();
    } catch (e) {
      const retryable = e.timeout || e.serverDown || /reach the server/.test(e.message);
      if (!retryable || Date.now() >= until) throw e;
      await sleep(Math.min(1000 * i, 5000));
    }
  }
}

/** `start` is {status: "working", job_id}: ask the server every 2 s until the Turn is ready (max 20 minutes). */
async function waitForTurn(sessionId, start) {
  if (start.status !== "working") return start; // already a Turn
  const url = `/api/job/${start.job_id}?session_id=${encodeURIComponent(sessionId)}`;
  let networkErrors = 0;
  for (const deadline = Date.now() + 20 * 60 * 1000; Date.now() < deadline;) {
    await sleep(2000);
    let res;
    try {
      res = await fetch(url, { cache: "no-store" });
    } catch {
      if (++networkErrors >= 15) throw new Error("Lost the connection to the server while it was working.");
      continue; // a blip (e.g. tunnel reconnecting): keep waiting
    }
    networkErrors = 0;
    const data = await res.json().catch(() => null);
    if (!data) {
      if (res.status >= 500 || res.status === 0) continue; // proxy hiccup, try again
      throw new Error(`Something went wrong (${res.status}).`);
    }
    if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : `Something went wrong (${res.status}).`);
    if (data.status !== "working") return data;
  }
  throw new Error("This is taking longer than 20 minutes. Try again, or ask for a shorter period.");
}

function managerBody(m) {
  if (!m || m.has_manager === null || m.has_manager === undefined) return {};
  return { has_manager: m.has_manager, manager_email: m.has_manager ? m.manager_email || "" : null };
}

export const api = {
  // Sign-in calls are retried when a cold server is slow, so the page never sits on "Checking your sign-in…".
  me: () => retryFor(() => get("/api/me", 15000)),
  // -> { status: "sign_in" | "connect", user_id, steps } | { status: "choose_role", roles } | { status: "choose_manager" }
  //    | { status: "ready", session_id, user_id, role, has_manager, manager_email, eod_to }
  // manager: { has_manager, manager_email } from "Do you have a reporting manager?" (Cc on EOD reports)
  // person: their name, on a shared team login (e.g. techops@…): the server gives them their own account on it
  // patient: resuming a remembered sign-in on page load, so wait out a server restart instead of failing
  startSession: (userId, role, manager, person, patient = false) => {
    const call = () => post("/api/session", {
      user_id: userId, role: role || null, ...managerBody(manager), ...(person ? { person } : {}),
    }, 45000);
    return patient ? retryFor(call) : retry(call, 4);
  },
  connect: (userId, toolkit, role, manager) =>
    post("/api/connect", { user_id: userId, toolkit, role: role || null, ...managerBody(manager), remember: rememberMe() }),
  setManager: (manager) => post("/api/manager", managerBody(manager)),
  logout: () => post("/api/logout", {}),
  // leave days (YYYY-MM-DD)
  leaveList: (start, end) => get(`/api/leave?start=${start}&end=${end}`),
  setLeave: (date, on, end) => post("/api/leave", { date, on, end: end || null }),
  holidays: (start, end) => get(`/api/holidays?start=${start}&end=${end}`),
  // HR only. -> { count, years, file, holidays: [{ date, name }] }
  // ---------- Crew (people: details, leave, approvals, directory) ----------
  crewMe: () => getStrict("/api/crew/me", 30000),
  crewSummary: () => getStrict("/api/crew/summary", 30000),
  crewNotices: () => getStrict("/api/crew/notices", 30000),
  crewSaveProfile: (changes) => post("/api/crew/me/profile", { changes }, 30000, "PUT"),
  crewSavePhoto: (data) => post("/api/crew/me/photo", { data }, 30000, "PUT"),
  crewDeletePhoto: () => post("/api/crew/me/photo", {}, 30000, "DELETE"),
  crewAdminPhoto: (person, data) => post(`/api/crew/admin/people/${encodeURIComponent(person)}/photo`, { data }, 30000, "PUT"),
  /** Someone's photo, when they have one (version from /api/crew/me, summary, directory or admin people). */
  crewPhotoUrl: (person, version) => (version ? `/api/crew/photo/${encodeURIComponent(person)}?v=${version}` : null),
  crewLeaveCount: (start, end, halfDay) =>
    getStrict(`/api/crew/leave/count?start=${start}${end ? `&end=${end}` : ""}${halfDay ? `&half_day=${halfDay}` : ""}`, 20000),
  crewApply: (req) => post("/api/crew/leave", req, 30000),
  crewCancel: (id) => post(`/api/crew/leave/${encodeURIComponent(id)}/cancel`, {}, 30000),
  crewDecide: (id, approve, note) => post(`/api/crew/leave/${encodeURIComponent(id)}/decide`, { approve, note }, 30000),
  crewTeam: () => getStrict("/api/crew/team", 30000),
  crewCalendar: (start, end) => getStrict(`/api/crew/calendar?start=${start}&end=${end}`, 30000),
  crewDirectory: () => getStrict("/api/crew/directory", 30000),
  crewAdminPeople: () => getStrict("/api/crew/admin/people", 30000),
  crewAdminSave: (person, changes) => post(`/api/crew/admin/people/${encodeURIComponent(person)}`, { changes }, 30000, "PUT"),
  crewAdminRequests: (start, end, status) =>
    getStrict(`/api/crew/admin/requests?${new URLSearchParams(Object.entries({ start, end, status }).filter(([, v]) => v))}`, 30000),
  crewSaveSettings: (settings) => post("/api/crew/settings", settings, 30000, "PUT"),
  crewReportUrl: (on) => `/api/crew/admin/report.csv${on ? `?on=${on}` : ""}`,
  // check: only read it (nothing saved) -> what was found, for HR to confirm; then the same file again to save
  uploadHolidays: async (file, check = false) => {
    const form = new FormData();
    form.append("file", file);
    const res = await fetch(`/api/holidays/upload${check ? "?check=true" : ""}`, { method: "POST", body: form }).catch(() => null);
    if (!res) throw new Error("Can't reach the server. Check your connection and try again.");
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : `Upload failed (${res.status}).`);
    return data;
  },
  // their own Daily Work Report (.xlsx): replaces their copy; EODs add rows to it from then on -> work report status
  uploadWorkReport: async (file) => {
    const form = new FormData();
    form.append("file", file);
    const res = await fetch("/api/work-report/upload", { method: "POST", body: form }).catch(() => null);
    if (!res) throw new Error("Can't reach the server. Check your connection and try again.");
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : `Upload failed (${res.status}).`);
    return data;
  },
  // an insurance policy (PDF / picture) read for its details -> { fields: {key: value}, dependents: [...] }; not kept
  crewReadPolicy: async (file) => {
    const form = new FormData();
    form.append("file", file);
    const res = await fetchWithin("/api/crew/me/policy", { method: "POST", body: form }, 120000).catch(() => null);
    if (!res) throw new Error("Can't reach the server, or reading took too long. Try again.");
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : `Upload failed (${res.status}).`);
    return data;
  },
  crewPulse: () => getStrict("/api/crew/pulse", 10000),
  crewAnnouncements: () => getStrict("/api/crew/announcements", 30000),
  crewPostAnnouncement: async (meta, file) => {
    const form = new FormData();
    for (const [k, v] of Object.entries(meta)) form.append(k, typeof v === "boolean" ? String(v) : v || "");
    if (file) form.append("file", file);
    const res = await fetchWithin("/api/crew/announcements", { method: "POST", body: form }, 120000).catch(() => null);
    if (!res) throw new Error("Can't reach the server. Check your connection and try again.");
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : `Posting failed (${res.status}).`);
    return data;
  },
  crewDeleteAnnouncement: (id) => post(`/api/crew/announcements/${encodeURIComponent(id)}`, {}, 30000, "DELETE"),
  crewAnnouncementFileUrl: (id) => `/api/crew/announcements/${encodeURIComponent(id)}/file`,
  crewPolicies: () => getStrict("/api/crew/policies", 30000),
  crewAddPolicy: async (file, meta) => {
    const form = new FormData();
    form.append("file", file);
    for (const [k, v] of Object.entries(meta)) form.append(k, v || "");
    const res = await fetchWithin("/api/crew/policies", { method: "POST", body: form }, 120000).catch(() => null);
    if (!res) throw new Error("Can't reach the server. Check your connection and try again.");
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : `Upload failed (${res.status}).`);
    return data;
  },
  crewDeletePolicy: (id) => post(`/api/crew/policies/${encodeURIComponent(id)}`, {}, 30000, "DELETE"),
  crewMarkPolicyRead: (id) => post(`/api/crew/policies/${encodeURIComponent(id)}/read`, {}, 30000),
  crewPolicyUrl: (id, download = false) => `/api/crew/policies/${encodeURIComponent(id)}/file${download ? "?download=true" : ""}`,
  resetWorkReport: () => post("/api/work-report", {}, 0, "DELETE"),
  // Long turns (an EOD takes minutes) run in the background on the server; we poll until the Turn is ready.
  // Files for the next EOD email: -> { attachments: [{ id, name, size }] }
  attachments: () => get("/api/attachments"),
  addAttachment: async (file) => {
    const form = new FormData();
    form.append("file", file);
    const res = await fetch("/api/attachments", { method: "POST", body: form }).catch(() => null);
    if (!res) throw new Error("Can't reach the server. Check that the backend is running.");
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : `Upload failed (${res.status}).`);
    return data;
  },
  removeAttachment: async (id) => {
    const res = await fetch(`/api/attachments/${encodeURIComponent(id)}`, { method: "DELETE" }).catch(() => null);
    if (!res || !res.ok) throw new Error("Couldn't remove that file.");
    return res.json();
  },
  // -> { apps: [{ slug, name, logo, connected, optional }] }
  apps: () => get("/api/apps"),
  // Next two weeks from Gmail invites + Granola:
  // -> { meetings: [{ title, start, end, all_day, organizer, link, recurring, sources: ["invite"|"email"|"granola"], granola_id }],
  //      sources: { invite, email: "ok" | "error: …", granola: "ok" | "not_connected" | "error: …" }, days, fetched_at }
  // RM only. Their part of the client list (imported monthly in the backend) + meetings sorted into folders:
  // -> { loaded, file, count, total, rm_names, existing, prospects, sources,
  //      folders: { existing: [{ name, status, in_list, email, aum, family_id, meetings: [...] }], prospects: [...] } }
  clients: (refresh) => get(`/api/clients${refresh ? "?refresh=1" : ""}`),
  // Meetings tab. A day's Granola meetings -> { date, meetings: [{ granola_id, title, start, end, people }] }
  meetingsOfDay: (iso) => getStrict(`/api/meetings/day?date=${iso}`, 60000),
  // One meeting's notes (saved ones at once, new ones in 30-90 s) -> { meeting, template, markdown, entities, topics,
  //   sentiment, duration_seconds, saved, generated_at } or { meeting, error: "no_transcript", message }
  // classify (optional): { client_meeting: true, client_name } or { client_meeting: false }: the user's own say,
  // remembered by the server, after which the notes are written again with that template
  meetingNotes: (m, refresh = false, classify = null) => post("/api/meetings/notes", {
    granola_id: m.granola_id, title: m.title, start: m.start, end: m.end || null, people: m.people || [], refresh,
    ...(classify || {}),
  }, 300000),
  // -> { segments: [{ seconds, ts, speaker, text }], complete }
  meetingClientNames: () => get("/api/meetings/client-names"),
  meetingTranscript: (id) => getStrict(`/api/meetings/transcript?id=${encodeURIComponent(id)}`, 120000),
  // Tech & Automation only: Claude Code sessions in the EOD.
  // -> { connected, computers: [{ machine, connected_at, last_used_at }], last_upload_at, sessions_today }
  claudeCode: () => get("/api/claude-code"),
  // -> { server, token, commands: { windows, unix } } (the key is shown only once)
  claudeCodeConnect: () => post("/api/claude-code/connect", {}),
  claudeCodeDisconnect: () => post("/api/claude-code/disconnect", {}),
  // The user's Daily Work Report (from the fixed template; filled in and attached to every EOD):
  // -> { loaded, filename, rows, last_date, employee, new, updated_at } | { loaded: false, error }
  workReport: () => get("/api/work-report"),
  // Workbench (Tech & Automation): Claude Code projects.
  // -> { statuses, projects: [{ key, name, folder, start_date, start_date_set, last_active, sessions, status, recent }],
  //      claude_code: { connected, ... } }
  // the CEO's dashboard: the Tech & Automation team (projects, deliverables, EODs, leave, Claude Code)
  dashboard: () => get("/api/dashboard"),
  workbench: () => get("/api/workbench"),
  // Sync GitHub: commits no webhook delivered, then who made each recent commit -> { imported, checked, changed, unread }
  syncGithub: () => post("/api/workbench/github-sync", {}, 180000),
  // add a project by hand: { name, description?, start_date?, status? } -> the new project
  addWorkbenchProject: (body) => post("/api/workbench/projects", body),
  // -> { deleted, removed } (removed: added by hand and gone; otherwise hidden until someone works on it again)
  deleteWorkbenchProject: (key) => post(`/api/workbench/projects/${encodeURIComponent(key)}`, {}, 0, "DELETE"),
  // profiles on a shared team login (e.g. techops@…) -> { login, profiles: [{ id, name, you }] }
  profiles: () => get("/api/profiles"),
  deleteProfile: (id) => post(`/api/profiles/${encodeURIComponent(id)}`, {}, 0, "DELETE"),
  // changes: { status?, start_date? (YYYY-MM-DD, or null for the first activity), name? } -> the updated project
  updateWorkbenchProject: (key, changes) =>
    post(`/api/workbench/projects/${encodeURIComponent(key)}`, changes, 0, "PATCH"),
  // the AI draws a project's architecture diagram from the team's Claude Code work, or changes `current` as
  // `instruction` says: { instruction?, current? } -> { summary, nodes, edges, flows, sessions_read } (not saved)
  draftArchitecture: (key, body) => post(`/api/workbench/architecture/${encodeURIComponent(key)}`, body, 240000),
  upcoming: (refresh) => get(`/api/meetings/upcoming${refresh ? "?refresh=1" : ""}`),
  // EOD edited in the approval card -> the body exactly as it will be sent (times and summary worked out)
  normalizeEod: (bodyHtml) => post("/api/eod/normalize", { body_html: bodyHtml }),
  /** The Daily Work Report as it would be attached to a pending EOD (with the card's edits): a table to show. */
  eodWorkReport: (req) => post("/api/eod/work-report/preview", req, 60_000),
  /** The same workbook as an .xlsx file: { blob, name }. */
  eodWorkReportFile: async (req) => {
    const res = await fetch("/api/eod/work-report/preview", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ...req, download: true }),
    }).catch(() => null);
    if (!res) throw new Error("Can't reach the server. Check your connection and try again.");
    if (!res.ok) {
      const data = await res.json().catch(() => ({}));
      throw new Error(typeof data.detail === "string" ? data.detail : `Something went wrong (${res.status}).`);
    }
    const name = /filename\*=UTF-8''([^;]+)/.exec(res.headers.get("Content-Disposition") || "")?.[1];
    return { blob: await res.blob(), name: name ? decodeURIComponent(name) : "Daily_Work_Report.xlsx" };
  },
  chat: async (sessionId, message) =>
    waitForTurn(sessionId, await post("/api/chat", { session_id: sessionId, message })),
  approve: async (sessionId, decisions) =>
    waitForTurn(sessionId, await post("/api/approve", { session_id: sessionId, decisions })),
};
