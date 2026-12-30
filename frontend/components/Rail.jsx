"use client";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { Brand, ThemeToggle } from "./Brand";
import Icon from "./Icon";
import { crewNav, crewPage } from "./Crew";
import { sectionsFor } from "./Home";
import { ManagerPicker, managerReady } from "./SignIn";
import { api } from "@/lib/api";
import { clockTime, formatDate, fromIso, isoDate, istWall, todayIso } from "@/lib/utils";

const HR_ROLE = "Human Resources";
const RM_ROLE = "Relationship Manager"; // only RMs get the Client Tracker
const TECH_ROLE = "Tech & Automation"; // only they get Claude Code sessions in the EOD
// Roles whose EODs carry their Daily Work Report sheet: keep in step with ROLE_TEMPLATES in backend/work_report.py
const WORK_REPORT_ROLES = [TECH_ROLE, "Intern", RM_ROLE, "Back Office", "Research & Analytics"];
const short = (iso) => formatDate(fromIso(iso), { day: "numeric", month: "short" });

/**
 * Left rail: the Meetings / EOD workspace switch; new conversation. Meetings: the last 7 days (summarize that day's
 * Granola meetings), another date, connected apps. EOD: the last 7 days (click one to write that day's EOD; leave approved
 * in Crew shows as "On leave"); another date (write its EOD); upcoming company holidays (HR uploads the list in Crew); who gets the EOD
 * (change manager); account. Leave days and holidays are skipped: no EOD can be started for them from here.
 */
const RAIL_KEY = "rail-collapsed";

export default function Rail({
  userId, role, activeDay, busy, leaveDays, holidays, onNewChat, onEod,
  manager, eod, onSetManager, onSwitchUser, apps = [], onConnectApp, mode = "eod", onMode, onTeam = false, onMeetings,
  upcomingMeetings, onRefreshUpcoming, onPrepMeeting, clientFolders, crewTab, crewInfo, onOpenCrew, onDashboard,
}) {
  const [other, setOther] = useState("");
  const [collapsed, setCollapsed] = useState(false); // the rail folded to a strip of icons (remembered on this device)
  useEffect(() => {
    try { setCollapsed(localStorage.getItem(RAIL_KEY) === "1"); } catch { /* private mode: starts open */ }
  }, []);
  useEffect(() => {
    document.body.classList.toggle("rail-collapsed", collapsed);
    return () => document.body.classList.remove("rail-collapsed");
  }, [collapsed]);
  const toggleRail = () => setCollapsed((c) => {
    try { localStorage.setItem(RAIL_KEY, c ? "0" : "1"); } catch { /* still folds for this visit */ }
    return !c;
  });

  const today = useMemo(() => todayIso(), []);
  const days = useMemo(() => {
    const now = istWall();
    return Array.from({ length: 7 }, (_, i) => {
      const d = new Date(now.getFullYear(), now.getMonth(), now.getDate() - i);
      return {
        iso: isoDate(d),
        name: i === 0 ? "Today" : i === 1 ? "Yesterday" : formatDate(d, { weekday: "long" }),
        short: formatDate(d, { day: "numeric", month: "short" }),
      };
    });
  }, []);

  const otherHoliday = other ? holidays.get(other) : null;
  const otherIsLeave = Boolean(other) && leaveDays.has(other);
  const otherIsFuture = Boolean(other) && other > today;
  const upcoming = useMemo(
    () => [...holidays.entries()].filter(([d]) => d >= today).sort(([a], [b]) => a.localeCompare(b)).slice(0, 4),
    [holidays, today],
  );

  const sections = sectionsFor({ showTracker: role === RM_ROLE, showWorkbench: onTeam });
  const here = sections.find((x) => x.id === mode);
  const goTo = (id) => { if (id === mode) return; if (id === "crew") onOpenCrew?.("overview"); else onMode(id); };

  return (
    <nav className="rail" aria-label="Days">
      <div className="rail-top">
        <div className="rail-brand">
          <button type="button" className="rail-logo" onClick={onDashboard} disabled={busy}
            title="Dashboard" aria-label="ArmSpace: open the dashboard">
            <Brand size="sm" />
          </button>
          <button type="button" className="rail-collapse" onClick={toggleRail} aria-expanded={!collapsed}
            aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"} title={collapsed ? "Expand sidebar" : "Collapse sidebar"}>
            <Icon name="sidebar" />
          </button>
        </div>
        <div className="rail-switch" role="tablist" aria-label="Sections">
          {sections.map((x) => (
            <button key={x.id} type="button" role="tab" aria-selected={mode === x.id} aria-label={x.label} title={x.label}
              className={`rail-switch-btn${mode === x.id ? " is-active" : ""}`} disabled={busy && mode !== x.id} onClick={() => goTo(x.id)}>
              <Icon name={x.icon} />
            </button>
          ))}
        </div>
        {here && <div className="rail-here">{here.label}</div>}
        {mode !== "tracker" && mode !== "workbench" && mode !== "crew" && (
          <button className="rail-new" type="button" onClick={onNewChat} disabled={busy}>
            <Icon name="plus" />
            New conversation
          </button>
        )}
      </div>

      {mode === "crew" ? (
        <div className="rail-section rail-crew">
          <CrewNav tab={crewTab} info={crewInfo} onOpen={onOpenCrew} />
        </div>
      ) : mode === "workbench" ? (
        <div className="rail-section">
          <div className="rail-label">Workbench</div>
          <p className="rail-note">
            Every project the team works on in Claude Code, with its <strong>start date</strong> and status. On the{" "}
            <strong>Map</strong>, click a project for its description and team, then a person for their agenda,{" "}
            deliverables and anything overdue. On the <strong>Board</strong>, drag projects between columns.
          </p>
          <ClaudeCode />
          <SharedProfiles />
        </div>
      ) : mode === "tracker" ? (
        <div className="rail-section">
          <div className="rail-label">Client Tracker</div>
          <p className="rail-note">
            Follow-ups, quarterly reviews, reminders, meetings and references for your clients, with every
            conversation you log.
          </p>
         
        </div>
      ) : mode === "meetings" ? (
        <div className="rail-section">
          <UpcomingMeetings upcoming={upcomingMeetings} busy={busy} onRefresh={onRefreshUpcoming} onPick={onPrepMeeting} />
          {clientFolders && <ClientFolders {...clientFolders} busy={busy} />}
          <MeetingDays
            days={days} today={today} activeDay={activeDay} busy={busy} holidays={holidays}
            connected={apps.find((a) => a.slug.includes("granola"))?.connected} onPick={onMeetings}
          />
          <ConnectedApps apps={apps} onConnect={onConnectApp} />
        </div>
      ) : (
      <div className="rail-section">
        <div className="rail-label">EOD for a day</div>
        <ul className="days">
          {days.map((d) => {
            const holiday = holidays.get(d.iso);
            const leave = !holiday && leaveDays.has(d.iso);
            const off = Boolean(holiday) || leave;
            return (
              <li key={d.iso} className={`day-row${leave ? " is-leave" : ""}${holiday ? " is-holiday" : ""}`}>
                <button
                  type="button"
                  className={`day${activeDay === d.iso ? " is-active" : ""}`}
                  disabled={busy || off}
                  title={holiday ? `Holiday: ${holiday} (skipped)` : leave ? "On leave (from Crew): skipped" : `Write the EOD for ${d.short}`}
                  onClick={() => onEod(d.iso)}
                >
                  <span className="day-name">{d.name}</span>
                  <span className="day-date">{holiday || (leave ? "On leave" : d.short)}</span>
                </button>
              </li>
            );
          })}
        </ul>

        <div className="rail-field">
          <label htmlFor="otherDate">Another date</label>
          <input id="otherDate" type="date" value={other} onChange={(e) => setOther(e.target.value)} />
          {other && !otherHoliday && (
            <div className="other-actions">
              <button
                type="button"
                className="btn btn-primary btn-sm"
                disabled={busy || otherIsLeave || otherIsFuture}
                title={otherIsLeave ? "On leave (from Crew): skipped" : otherIsFuture ? "This day hasn't happened yet" : ""}
                onClick={() => onEod(other)}
              >
                Write EOD
              </button>
            </div>
          )}
          {otherHoliday && <span className="other-note is-holiday">Holiday on {short(other)}: {otherHoliday}. Skipped.</span>}
          {otherIsLeave && !otherHoliday && <span className="other-note">On leave {short(other)}: skipped</span>}
        </div>

        {role === TECH_ROLE && <ClaudeCode />}
        {WORK_REPORT_ROLES.includes(role) && <WorkReport />}
        {role === TECH_ROLE && <SharedProfiles />}
        <Holidays upcoming={upcoming} isHR={role === HR_ROLE} />
        <EodRecipients manager={manager} eod={eod} onSave={onSetManager} />
        <ConnectedApps apps={apps} onConnect={onConnectApp} />
      </div>
      )}

      <div className="rail-foot">
        <button type="button" className={`rail-me${mode === "crew" && crewPage(crewTab, crewInfo).group.id === "details" ? " is-active" : ""}`}
          onClick={() => onOpenCrew?.("personal")} title="Your details (Crew)">
          <span className={`avatar${crewInfo?.photo ? " has-photo" : ""}`} aria-hidden="true">
            {crewInfo?.photo ? <img src={api.crewPhotoUrl(userId, crewInfo.photo)} alt="" /> : (crewInfo?.name || userId).charAt(0).toUpperCase()}
            {crewInfo?.pending_for_me > 0 && <i className="rail-me-dot" />}
          </span>
          <span className="rail-who">
            <span className="rail-user">{crewInfo?.name && !/@/.test(crewInfo.name) ? crewInfo.name : userId}</span>
            {role && <span className="rail-role">{crewInfo?.on_leave_today ? "On leave today" : role}</span>}
          </span>
        </button>
        <ThemeToggle />
        <button className="link" type="button" onClick={onSwitchUser}>Switch</button>
      </div>
    </nav>
  );
}

const SOURCE_LABELS = { calendar: "Calendar", invite: "Invite", email: "Email", granola: "Granola" };
const SOURCE_HINTS = {
  calendar: "From your Google Calendar",
  invite: "From a calendar invite in Gmail",
  email: "Arranged in an email (no calendar invite)",
  granola: "From Granola",
};

/** Next two weeks of meetings (Gmail invites, meeting emails, Granola), grouped by day. Click one for a prep brief. */
function UpcomingMeetings({ upcoming, busy, onRefresh, onPick }) {
  const { loading, meetings, sources = {}, error } = upcoming || {};
  const groups = useMemo(() => {
    const now = istWall();
    const tomorrow = new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1);
    const out = [];
    for (const m of meetings || []) {
      const start = istWall(m.start);
      const key = isoDate(start);
      let g = out[out.length - 1];
      if (!g || g.key !== key) {
        const label = key === isoDate(now) ? "Today" : key === isoDate(tomorrow) ? "Tomorrow"
          : formatDate(start, { weekday: "short", day: "numeric", month: "short" });
        g = { key, label, items: [] };
        out.push(g);
      }
      g.items.push({ ...m, startDate: start, live: !m.all_day && start <= now && (!m.end || istWall(m.end) > now) });
    }
    return out;
  }, [meetings]);

  const problems = [
    sources.calendar?.startsWith("error") && "Couldn’t read Google Calendar.",
    sources.invite?.startsWith("error") && "Couldn’t read calendar invites in Gmail.",
    sources.email?.startsWith("error") && "Couldn’t read meeting emails.",
    sources.granola?.startsWith("error") && "Couldn’t reach Granola.",
  ].filter(Boolean);

  return (
    <section className="upcoming" aria-label="Upcoming meetings">
      <div className="rail-label upcoming-head">
        <span>Upcoming meetings</span>
        <button
          type="button"
          className={`upcoming-refresh${loading ? " is-spinning" : ""}`}
          aria-label="Refresh upcoming meetings"
          title="Refresh"
          disabled={loading}
          onClick={onRefresh}
        >
          <Icon name="refresh" />
        </button>
      </div>
      {meetings == null || (loading && !meetings.length) ? (
        <p className="upcoming-empty">{error || "Checking invites, emails and Granola…"}</p>
      ) : groups.length === 0 ? (
        <p className="upcoming-empty">No meetings in the next two weeks.</p>
      ) : (
        <div className="upcoming-list">
          {groups.map((g) => (
            <div key={g.key} className="upcoming-day">
              <div className="upcoming-date">{g.label}</div>
              <ul>
                {g.items.map((m, i) => (
                  <li key={`${m.start}-${i}`}>
                    <button
                      type="button"
                      className={`meeting${m.live ? " is-live" : ""}`}
                      disabled={busy}
                      title={`${m.title}${m.organizer ? ` · ${m.organizer}` : ""} (click for a prep brief)`}
                      onClick={() => onPick(m)}
                    >
                      <span className="meeting-time">
                        {m.live ? "Now" : m.all_day ? "All day" : clockTime(m.startDate)}
                      </span>
                      <span className="meeting-body">
                        <span className="meeting-title">{m.title}</span>
                        <span className="meeting-meta">
                          {m.sources.map((s) => (
                            <span key={s} className={`src src-${s}`} title={SOURCE_HINTS[s]}>{SOURCE_LABELS[s] || s}</span>
                          ))}
                          {m.recurring && <span className="meeting-note">Repeats</span>}
                        </span>
                      </span>
                    </button>
                    {m.link && (
                      <a className="meeting-join" href={m.link} target="_blank" rel="noopener noreferrer" title="Join the call">
                        Join
                      </a>
                    )}
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>
      )}
      {error && meetings != null && <p className="upcoming-warn">{error}</p>}
      {problems.length > 0 && <p className="upcoming-warn">{problems.join(" ")}</p>}
      {sources.granola === "not_connected" && meetings != null && (
        <p className="upcoming-hint">Showing meetings from Gmail only. Connect Granola below to add its meetings.</p>
      )}
    </section>
  );
}

const FOLDER_LABELS = { existing: "Existing", prospects: "Prospects" };
const normName = (n) => n.toLowerCase().replace(/^(mr|mrs|ms|dr|shri|smt)\.?\s+/, "").replace(/[^a-z0-9]+/g, " ").trim();
const cap = (s = "") => s.charAt(0).toUpperCase() + s.slice(1);
/** The RM's own name(s) for the sidebar: single names only ("Binto Sebastian"), not joint ones ("Manju - Binto"). */
function rmLabel(names, first) {
  const own = new Map();
  for (const n of names) {
    if (/[-–/&]/.test(n)) continue;
    const k = normName(n).replace(/ /g, "");
    if (!own.has(k) || /[a-z]/.test(n)) own.set(k, n);
  }
  return own.size ? [...own.values()].join(" & ") : cap(first);
}

/**
 * Relationship Managers: upload the client list (Excel / CSV / PDF), then see meetings sorted into
 * Existing / <client> and Prospects / <client>. Click a client for a summary of all meetings with them.
 */
function ClientFolders({ loading, data, error, busy, onRefresh, onClient, onMeeting }) {
  const [query, setQuery] = useState("");

  const q = query.trim().toLowerCase();
  const folders = data?.folders || { existing: [], prospects: [] };
  const filtered = (list) => (q ? list.filter((c) => c.name.toLowerCase().includes(q)) : list);

  return (
    <section className="clients" aria-label="Client folders">
      <div className="rail-label upcoming-head">
        <span>Clients</span>
        {data?.loaded && (
          <button
            type="button"
            className={`upcoming-refresh${loading ? " is-spinning" : ""}`}
            aria-label="Refresh client folders"
            title="Sort meetings again"
            disabled={loading}
            onClick={onRefresh}
          >
            <Icon name="refresh" />
          </button>
        )}
      </div>

      {!data?.loaded ? (
        <p className="upcoming-empty">
          {loading ? "Loading your clients…" : "The client list hasn’t been loaded yet. The admin updates it every month."}
        </p>
      ) : (
        <>
          <p
            className="clients-file"
            title={`${data.file} · updated ${data.uploaded_at?.slice(0, 16).replace("T", " ")} IST · ${data.total} clients in the list`}
          >
            {data.has_rm && data.rm_names?.length
              ? `${data.count} clients for ${rmLabel(data.rm_names, data.first_name)}`
              : `${data.count} clients · ${data.file}`}
          </p>
          {data.no_match && (
            <p className="holiday-status is-error" role="status">
              No clients under an RM named “{cap(data.first_name)}” in {data.file}. Your clients appear here once the
              list has your name in the RM Name column.
            </p>
          )}
          {data.has_rm && data.people > 1 && (
            <p className="upcoming-hint">
              More than one RM is called {cap(data.first_name)}, so all their clients are shown. Tell the assistant your
              full name (e.g. “my name is {cap(data.first_name)} Lal”) to show only yours.
            </p>
          )}
          {(folders.existing.length + folders.prospects.length) > 6 && (
            <input
              className="clients-search"
              type="search"
              placeholder="Find a client…"
              aria-label="Find a client"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
          )}
          {loading && !data.folders ? (
            <p className="upcoming-empty">Sorting your meetings…</p>
          ) : (
            ["existing", "prospects"].map((key) => (
              <details key={key} className="folder" open>
                <summary>
                  <Icon name="folder" />
                  <span className="folder-name">{FOLDER_LABELS[key]}</span>
                  <span className="folder-count">{folders[key].length}</span>
                </summary>
                {filtered(folders[key]).length === 0 ? (
                  <p className="folder-empty">
                    {q ? "No match." : key === "existing" ? "No meetings with listed clients yet." : "No prospects met yet."}
                  </p>
                ) : (
                  <ul className="folder-list">
                    {filtered(folders[key]).map((c) => (
                      <li key={c.name}>
                        <details className="client">
                          <summary title={c.in_list ? c.email || "On your client list" : "Not on your client list"}>
                            <Icon name="folder" />
                            <span className="client-name">{c.name}</span>
                            <span className="folder-count">{c.meetings.length}</span>
                          </summary>
                          <button type="button" className="client-all" disabled={busy} onClick={() => onClient(c)}>
                            Summarize all meetings
                          </button>
                          <ul className="client-meetings">
                            {c.meetings.map((m, i) => (
                              <li key={`${m.start}-${i}`}>
                                <button type="button" disabled={busy} onClick={() => onMeeting(c, m)}
                                  title={m.kind === "upcoming" ? "Upcoming: click for a prep brief" : "Click for the summary"}>
                                  <span className={`client-when${m.kind === "upcoming" ? " is-upcoming" : ""}`}>
                                    {formatDate(istWall(m.start), { day: "numeric", month: "short" })}
                                  </span>
                                  <span className="client-title">{m.title}</span>
                                </button>
                              </li>
                            ))}
                          </ul>
                        </details>
                      </li>
                    ))}
                  </ul>
                )}
              </details>
            ))
          )}
        </>
      )}
      {error && <p className="holiday-status is-error" role="alert">{error}</p>}
      {data?.sources?.granola === "not_connected" && data?.loaded && (
        <p className="upcoming-hint">Connect Granola to include your past meetings.</p>
      )}
    </section>
  );
}

/** Meetings workspace: the last 7 days (summarize that day's Granola meetings) and any other past date. */
function MeetingDays({ days, today, activeDay, busy, holidays, connected, onPick }) {
  const [other, setOther] = useState("");
  const off = busy || !connected;
  return (
    <>
      <div className="rail-label">Meetings for a day</div>
      <ul className="days">
        {days.map((d) => (
          <li key={d.iso} className="day-row">
            <button
              type="button"
              className={`day${activeDay === d.iso ? " is-active" : ""}`}
              disabled={off}
              title={connected ? `Summarize the meetings on ${d.short}` : "Connect Granola first"}
              onClick={() => onPick(d.iso)}
            >
              <span className="day-name">{d.name}</span>
              <span className="day-date">{holidays.get(d.iso) || d.short}</span>
            </button>
          </li>
        ))}
      </ul>
      <div className="rail-field">
        <label htmlFor="meetingDate">Another date</label>
        <input id="meetingDate" type="date" max={today} value={other} onChange={(e) => setOther(e.target.value)} />
        {other && (
          <div className="other-actions">
            <button
              type="button"
              className="btn btn-primary btn-sm"
              disabled={off || other > today}
              title={other > today ? "This day hasn't happened yet" : ""}
              onClick={() => onPick(other)}
            >
              Summarize meetings
            </button>
          </div>
        )}
      </div>
    </>
  );
}

function Holidays({ upcoming, isHR }) {
  return (
    <section className="holidays" aria-label="Company holidays">
      <div className="rail-label">Upcoming holidays</div>
      {upcoming.length ? (
        <ul className="holiday-list">
          {upcoming.map(([d, name]) => (
            <li key={d}>
              <span className="holiday-name">{name}</span>
              <span className="holiday-date">{short(d)}</span>
            </li>
          ))}
        </ul>
      ) : (
        <p className="holiday-empty">No upcoming holidays on the list.</p>
      )}
      {isHR && <p className="holiday-help">To change the list, upload it in Crew, under Admin.</p>}
    </section>
  );
}

/**
 * Tech & Automation: connect Claude Code so the day's coding sessions go into the EOD. Connect makes a personal
 * upload key and shows a one-line command to run once on the computer they use Claude Code on (it installs
 * backend/armspace_claude_sync.py, which saves the key to ~/.armspace/credentials.json and syncs after each session).
 */
function ClaudeCode() {
  const [info, setInfo] = useState(null);
  const [setup, setSetup] = useState(null); // { token, commands } right after Connect (the key is shown once)
  const [os, setOs] = useState(() => (typeof navigator !== "undefined" && /Win/i.test(navigator.platform) ? "windows" : "unix"));
  const [busy, setBusy] = useState(false);
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState("");

  const [checking, setChecking] = useState(false);
  const [checkedAt, setCheckedAt] = useState(null); // when Refresh last asked the server (shown, so a click visibly does something)

  const load = useCallback(async () => {
    setChecking(true);
    try {
      setInfo(await api.claudeCode());
      setError("");
      setCheckedAt(istWall());
    } catch (e) {
      setError(e.message);
    } finally {
      setChecking(false);
    }
  }, []);
  useEffect(() => { load(); }, [load]);
  // keep it current while it's on screen: new uploads arrive up to every 2 minutes while someone works
  useEffect(() => {
    const t = setInterval(() => { if (document.visibilityState === "visible") load(); }, 60_000);
    return () => clearInterval(t);
  }, [load]);

  async function run(call) {
    setBusy(true);
    setError("");
    try {
      await call();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }
  const connect = () => run(async () => { setSetup(await api.claudeCodeConnect()); setCopied(false); });
  const disconnect = () => run(async () => {
    if (!window.confirm("Disconnect Claude Code on every computer? Sessions already uploaded stay.")) return;
    setInfo(await api.claudeCodeDisconnect());
    setSetup(null);
  });
  async function copy() {
    try {
      await navigator.clipboard.writeText(setup.commands[os]);
      setCopied(true);
    } catch {
      setError("Couldn't copy: select the command and copy it yourself.");
    }
  }

  const last = info?.last_upload_at ? clockTime(istWall(info.last_upload_at)) : null;
  return (
    <section className="apps claude-code" aria-label="Claude Code">
      <div className="rail-label">Claude Code</div>
      {!info && !error && <p className="holiday-empty">Checking…</p>}
      {info && !setup && (
        info.connected ? (
          <div className="claude-state">
            <span className="apps-ok"><Icon name="check" /><span>Connected</span></span>
            <p className="holiday-help">
              {info.sessions_today ? `${info.sessions_today} session${info.sessions_today === 1 ? "" : "s"} today` : "No sessions today yet"}
              {last ? ` · last sync ${last}` : ""}. Your EOD includes them.
            </p>
            <p className="holiday-help claude-checked" aria-live="polite">
              {checking ? "Checking…" : checkedAt ? `Checked ${clockTime(checkedAt)}. ` : ""}
              {!checking && "New work arrives within about 2 minutes of each Claude Code reply."}
            </p>
            <div className="other-actions">
              <button type="button" className="btn btn-quiet btn-sm" disabled={busy || checking} onClick={load}>
                <span className={`claude-refresh-icon${checking ? " is-spinning" : ""}`}><Icon name="refresh" /></span>
                <span>{checking ? "Checking…" : "Refresh"}</span>
              </button>
              <button type="button" className="btn btn-quiet btn-sm" disabled={busy} onClick={connect}>Add a computer</button>
              <button type="button" className="link" disabled={busy} onClick={disconnect}>Disconnect</button>
            </div>
          </div>
        ) : (
          <div className="claude-state">
            {info.waiting ? (
              <p className="holiday-status is-error">
                Not connected yet: the command hasn’t reached ArmSpace from your computer. Get a new command and run it
                in PowerShell (Windows) or Terminal; it stops with the reason if something goes wrong.
              </p>
            ) : (
              <p className="holiday-help">Add the coding work you do with Claude Code to your EOD automatically.</p>
            )}
            <div className="other-actions">
              <button type="button" className="btn btn-quiet btn-sm" disabled={busy} onClick={connect}>
                <Icon name="plus" /><span>{busy ? "Preparing…" : info.waiting ? "Get a new command" : "Connect Claude Code"}</span>
              </button>
              {info.waiting && (
                <button type="button" className="btn btn-quiet btn-sm" disabled={busy} onClick={load}>
                  <Icon name="refresh" /><span>Check again</span>
                </button>
              )}
            </div>
          </div>
        )
      )}
      {setup && (
        <div className="claude-state">
          <p className="holiday-help">
            Run this once in a terminal on the computer where you use Claude Code (needs Python 3.8+). It contains your
            personal key and is shown only now.
          </p>
          <div className="mode-switch claude-os" role="tablist" aria-label="Your computer">
            {[["windows", "Windows"], ["unix", "macOS / Linux"]].map(([k, label]) => (
              <button key={k} type="button" role="tab" aria-selected={os === k}
                className={`mode-tab${os === k ? " is-active" : ""}`} onClick={() => { setOs(k); setCopied(false); }}>
                <span>{label}</span>
              </button>
            ))}
          </div>
          <pre className="claude-cmd">{setup.commands[os]}</pre>
          <div className="other-actions">
            <button type="button" className="btn btn-primary btn-sm" onClick={copy}>
              <Icon name={copied ? "check" : "copy"} /><span>{copied ? "Copied" : "Copy command"}</span>
            </button>
            <button type="button" className="btn btn-quiet btn-sm" onClick={() => { setSetup(null); load(); }}>Done</button>
          </div>
        </div>
      )}
      {error && <p className="holiday-status is-error" role="alert">{error}</p>}
    </section>
  );
}

/**
 * The user's Daily Work Report: their own copy of the company template (WORK_REPORT_TEMPLATE on the server), with
 * the day's rows added (one per heading) and attached to every EOD they send (backend/work_report.py). The roles in
 * WORK_REPORT_ROLES get it (their role's sheet, or their own upload). Nothing to
 * upload; Download gets the latest version.
 */
function WorkReport() {
  const [info, setInfo] = useState(null);
  const [error, setError] = useState("");
  const [done, setDone] = useState("");
  const [busy, setBusy] = useState(false);
  const [ask, setAsk] = useState(null); // { kind: "replace", file } | { kind: "reset" }: waiting for OK
  const fileRef = useRef(null);

  useEffect(() => {
    api.workReport().then(setInfo).catch((e) => setError(e.message));
  }, []);

  const own = info?.loaded && !info.new; // their own workbook (uploaded, or kept from their sent EODs)
  const hasRows = own && info.rows > 0;

  async function run(call, message) {
    setBusy(true);
    setError("");
    setDone("");
    setAsk(null);
    try {
      setInfo(await call());
      setDone(message);
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  const upload = (file) => run(() => api.uploadWorkReport(file), `Using ${file.name}. Your EODs add their rows to it.`);

  function pick(e) {
    const file = e.target.files?.[0];
    e.target.value = ""; // allow picking the same file again
    if (!file) return;
    if (hasRows) setAsk({ kind: "replace", file }); // don't lose their rows without asking
    else upload(file);
  }

  return (
    <section className="apps" aria-label="Daily work report">
      <div className="rail-label">Daily work report</div>
      <div className="claude-state">
        {info?.loaded && !info.error && (
          <p className="holiday-help">
            {info.new
              ? "Filled in and attached to every EOD you send, one row per heading. Starts from the company template, or upload your own."
              : <>
                  <strong className="wr-file" title={info.filename}>{info.filename}</strong>
                  {" · "}{info.rows} row{info.rows === 1 ? "" : "s"}{info.last_date ? `, last day ${short(info.last_date)}` : ""}.
                  {" "}Each EOD you send adds that day's rows to it and attaches it.
                </>}
          </p>
        )}

        {ask ? (
          <div className="wr-ask" role="alertdialog" aria-label="Confirm">
            <p>
              {ask.kind === "replace"
                ? <>Replace your workbook ({info.rows} row{info.rows === 1 ? "" : "s"}) with <strong>{ask.file.name}</strong>? Download yours first to keep a copy.</>
                : <>Go back to the company template? Your workbook ({info.rows} row{info.rows === 1 ? "" : "s"}) is dropped; download it first to keep a copy.</>}
            </p>
            <span>
              <button type="button" className="btn btn-quiet btn-sm" onClick={() => setAsk(null)}>Cancel</button>
              <button type="button" className="btn btn-primary btn-sm" autoFocus
                onClick={() => (ask.kind === "replace"
                  ? upload(ask.file)
                  : run(api.resetWorkReport, "Back to the company template."))}>
                {ask.kind === "replace" ? "Replace" : "Use template"}
              </button>
            </span>
          </div>
        ) : (
          <div className="wr-actions">
            <input ref={fileRef} type="file" accept=".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" hidden onChange={pick} />
            <button type="button" className="btn btn-quiet btn-sm" disabled={busy} onClick={() => fileRef.current?.click()}>
              <Icon name="plus" />
              <span>{busy ? "Reading…" : own ? "Upload a different Excel" : "Upload your Excel"}</span>
            </button>
            {info?.loaded && !info.error && (info.rows > 0 || own) && (
              <a className="link" href="/api/work-report/download">Download</a>
            )}
            {own && (
              <button type="button" className="link" disabled={busy}
                onClick={() => (hasRows ? setAsk({ kind: "reset" }) : run(api.resetWorkReport, "Back to the company template."))}>
                Use company template
              </button>
            )}
          </div>
        )}
        {done && !error && <p className="holiday-status" role="status">{done}</p>}
        {(error || info?.error) && <p className="holiday-status is-error" role="status">{error || info.error}</p>}
      </div>
    </section>
  );
}

/** On a shared team login (e.g. techops@…): everyone's profile, to delete one made by mistake. Hidden otherwise. */
function SharedProfiles() {
  const [info, setInfo] = useState(null);
  const [confirm, setConfirm] = useState(null); // profile id waiting for "Delete?"
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    api.profiles().then(setInfo).catch(() => setInfo(null));
  }, []);

  if (!info?.login) return null;

  async function remove(id) {
    setBusy(true);
    setError("");
    try {
      await api.deleteProfile(id);
      setInfo((i) => ({ ...i, profiles: i.profiles.filter((p) => p.id !== id) }));
      setConfirm(null);
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="apps" aria-label="Profiles on the shared login">
      <div className="rail-label">Profiles on {info.login.split("@")[0]}</div>
      <ul className="profile-list">
        {info.profiles.map((p) => (
          <li key={p.id} className={`profile-row${confirm === p.id ? " is-asking" : ""}`}>
            <span className="profile-name">
              <strong>{p.name}</strong>
              <small title={p.id}>{p.id}</small>
            </span>
            {p.you ? (
              <span className="profile-you">You</span>
            ) : p.dedicated ? null : confirm !== p.id && (
              <button type="button" className="icon-btn profile-del" aria-label={`Delete ${p.name}`} title="Delete profile"
                onClick={() => { setError(""); setConfirm(p.id); }}>
                <Icon name="trash" />
              </button>
            )}
            {confirm === p.id && (
              <div className="profile-ask" role="alertdialog" aria-label={`Delete ${p.name}?`}>
                <p>Delete <strong>{p.name}</strong>? Their EODs, chats, Claude Code work and Work Report go too.</p>
                <span>
                  <button type="button" className="btn btn-quiet btn-sm" disabled={busy} onClick={() => setConfirm(null)}>Cancel</button>
                  <button type="button" className="btn btn-danger btn-sm" disabled={busy} autoFocus onClick={() => remove(p.id)}>
                    {busy ? "Deleting…" : "Delete"}
                  </button>
                </span>
              </div>
            )}
          </li>
        ))}
      </ul>
      {error && <p className="holiday-status is-error" role="status">{error}</p>}
    </section>
  );
}

/** Who the EOD goes to: the fixed list in To, the reporting manager in Cc (changeable here). */
function EodRecipients({ manager, eod, onSave }) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(manager);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  async function save(e) {
    e.preventDefault();
    if (!managerReady(draft)) return;
    setSaving(true);
    setError("");
    try {
      await onSave(draft);
      setEditing(false);
    } catch (err) {
      setError(err.message);
    } finally {
      setSaving(false);
    }
  }

  return (
    <section className="eod-to" aria-label="Who gets your EOD">
      <div className="rail-label">Your EOD goes to</div>
      <ul className="eod-to-list">
        {manager.has_manager && manager.manager_email && (
          <li title="Your reporting manager"><span className="eod-to-kind">To</span><span>{manager.manager_email}</span></li>
        )}
        {eod.to.map((e) => <li key={e}><span className="eod-to-kind">To</span><span>{e}</span></li>)}
        {eod.cc.map((e) => <li key={e}><span className="eod-to-kind">Cc</span><span>{e}</span></li>)}
      </ul>
      {editing ? (
        <form className="eod-to-form" onSubmit={save}>
          <ManagerPicker value={draft} onChange={setDraft} eod={eod} idPrefix="rail-mgr" />
          <div className="other-actions">
            <button type="submit" className="btn btn-primary btn-sm" disabled={saving || !managerReady(draft)}>
              {saving ? "Saving…" : "Save"}
            </button>
            <button type="button" className="btn btn-quiet btn-sm" onClick={() => { setEditing(false); setError(""); }}>
              Cancel
            </button>
          </div>
          {error && <p className="holiday-status is-error" role="alert">{error}</p>}
        </form>
      ) : (
        <button type="button" className="link eod-to-change" onClick={() => { setDraft(manager); setEditing(true); }}>
          {manager.has_manager ? "Change reporting manager" : "Add a reporting manager"}
        </button>
      )}
    </section>
  );
}

/** Optional apps (e.g. Granola meetings): connect them here; required ones (Gmail) are shown as connected. */
function ConnectedApps({ apps, onConnect }) {
  const [opening, setOpening] = useState("");
  if (!apps.some((a) => a.optional)) return null;
  return (
    <section className="apps" aria-label="Connected apps">
      <div className="rail-label">Connected apps</div>
      <ul className="apps-list">
        {apps.map((a) => (
          <li key={a.slug} className="apps-row">
            <span className="apps-name">{a.name}</span>
            {a.connected ? (
              <span className="apps-ok"><Icon name="check" /><span>Connected</span></span>
            ) : (
              <button
                type="button"
                className="btn btn-quiet btn-sm"
                disabled={Boolean(opening)}
                onClick={() => { setOpening(a.slug); onConnect(a.slug); }}
              >
                {opening === a.slug ? "Opening…" : "Connect"}
              </button>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}

/** Crew's sections, with Employee details opening out into its sub-sections. */
function CrewNav({ tab, info, onOpen }) {
  const { page, group } = crewPage(tab, info);
  const [open, setOpen] = useState(true);
  return (
    <div className="crew-nav" role="navigation" aria-label="Crew sections">
      {crewNav(info).map((t) => {
        const here = t.id === group.id;
        if (!t.children) {
          return (
            <button key={t.id} type="button" className={`crew-nav-btn${here ? " is-active" : ""}`} title={t.label}
              aria-current={here ? "page" : undefined} onClick={() => onOpen?.(t.id)}>
              <Icon name={t.icon} /><span>{t.label}</span>
              {t.id === "team" && info?.pending_for_me > 0 && <span className="crew-badge">{info.pending_for_me}</span>}
            </button>
          );
        }
        const shown = open;
        return (
          <div key={t.id} className="crew-nav-group">
            <button type="button" className={`crew-nav-btn is-group${here ? " is-within" : ""}`} title={t.label} aria-expanded={shown}
              onClick={() => (here ? setOpen((o) => !o) : (setOpen(true), onOpen?.(t.children[0].id)))}>
              <Icon name={t.icon} /><span>{t.label}</span>
              <span className={`crew-nav-caret${shown ? " is-open" : ""}`}><Icon name="caret" /></span>
            </button>
            {shown && (
              <div className="crew-nav-sub">
                {t.children.map((c) => (
                  <button key={c.id} type="button" className={`crew-nav-btn is-sub${c.id === page.id ? " is-active" : ""}`} title={c.label}
                    aria-current={c.id === page.id ? "page" : undefined} onClick={() => onOpen?.(c.id)}>
                    <Icon name={c.icon} /><span>{c.label}</span>
                  </button>
                ))}
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}
