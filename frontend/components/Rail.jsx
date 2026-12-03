"use client";
import { useMemo, useRef, useState } from "react";

import { Brand, ThemeToggle } from "./Brand";
import Icon from "./Icon";
import { ManagerPicker, managerReady } from "./SignIn";
import { clockTime, formatDate, fromIso, isoDate } from "@/lib/utils";

const HR_ROLE = "Human Resources";
const RM_ROLE = "Relationship Manager"; // only RMs get the Client Tracker
const short = (iso) => formatDate(fromIso(iso), { day: "numeric", month: "short" });

/**
 * Left rail: the Meetings / EOD workspace switch; new conversation. Meetings: the last 7 days (summarize that day's
 * Granola meetings), another date, connected apps. EOD: the last 7 days (click one to write that day's EOD; each has a Leave toggle);
 * another date (write its EOD or mark leave); upcoming company holidays (HR can upload the list); who gets the EOD
 * (change manager); account. Leave days and holidays are skipped: no EOD can be started for them from here.
 */
export default function Rail({
  userId, role, activeDay, busy, leaveDays, holidays, onNewChat, onEod, onToggleLeave, onUploadHolidays,
  manager, eod, onSetManager, onSwitchUser, apps = [], onConnectApp, mode = "eod", onMode, onMeetings,
  upcomingMeetings, onRefreshUpcoming, onPrepMeeting, clientFolders,
}) {
  const [other, setOther] = useState("");

  const today = useMemo(() => isoDate(new Date()), []);
  const days = useMemo(() => {
    const now = new Date();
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

  return (
    <nav className="rail" aria-label="Days">
      <div className="rail-top">
        <Brand size="sm" />
        <div className={`mode-switch${role === RM_ROLE ? " has-3" : ""}`} role="tablist" aria-label="Workspace">
          {[["meetings", "Meetings", "calendar"], ["eod", "EOD", "mail"],
            ...(role === RM_ROLE ? [["tracker", "Tracker", "grid"]] : [])].map(([key, label, icon]) => (
            <button
              key={key}
              type="button"
              role="tab"
              aria-selected={mode === key}
              className={`mode-tab${mode === key ? " is-active" : ""}`}
              disabled={busy}
              onClick={() => mode !== key && onMode(key)}
            >
              <Icon name={icon} />
              <span>{label}</span>
            </button>
          ))}
        </div>
        {mode !== "tracker" && (
          <button className="rail-new" type="button" onClick={onNewChat} disabled={busy}>
            <Icon name="plus" />
            New conversation
          </button>
        )}
      </div>

      {mode === "tracker" ? (
        <div className="rail-section">
          <div className="rail-label">Client Tracker</div>
          <p className="rail-note">
            Follow-ups, quarterly reviews, reminders, meetings and references for your clients, with every
            conversation you log.
          </p>
          <p className="rail-note">
            Saved in your ArmSpace account and visible only to you. To bring in an existing export, use
            <strong> Restore backup</strong> in the tracker’s toolbar.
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
                  title={holiday ? `Holiday: ${holiday} (skipped)` : leave ? "Marked as leave: skipped" : `Write the EOD for ${d.short}`}
                  onClick={() => onEod(d.iso)}
                >
                  <span className="day-name">{d.name}</span>
                  <span className="day-date">{holiday || (leave ? "On leave" : d.short)}</span>
                </button>
                {!holiday && (
                  <button
                    type="button"
                    className="leave-toggle"
                    aria-pressed={leave}
                    aria-label={leave ? `Remove leave on ${d.short}` : `Mark ${d.short} as leave`}
                    title={leave ? "Not on leave" : "Mark as leave"}
                    onClick={() => onToggleLeave(d.iso, !leave)}
                  >
                    {leave ? <Icon name="x" /> : "Leave"}
                  </button>
                )}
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
                title={otherIsLeave ? "Marked as leave: skipped" : otherIsFuture ? "This day hasn't happened yet" : ""}
                onClick={() => onEod(other)}
              >
                Write EOD
              </button>
              <button type="button" className="btn btn-quiet btn-sm" onClick={() => onToggleLeave(other, !otherIsLeave)}>
                {otherIsLeave ? "Not on leave" : "Mark as leave"}
              </button>
            </div>
          )}
          {otherHoliday && <span className="other-note is-holiday">Holiday on {short(other)}: {otherHoliday}. Skipped.</span>}
          {otherIsLeave && !otherHoliday && <span className="other-note">On leave {short(other)}: skipped</span>}
        </div>

        <Holidays upcoming={upcoming} isHR={role === HR_ROLE} onUpload={onUploadHolidays} />
        <EodRecipients manager={manager} eod={eod} onSave={onSetManager} />
        <ConnectedApps apps={apps} onConnect={onConnectApp} />
      </div>
      )}

      <div className="rail-foot">
        <span className="avatar" aria-hidden="true">{userId.charAt(0).toUpperCase()}</span>
        <span className="rail-who">
          <span className="rail-user">{userId}</span>
          {role && <span className="rail-role">{role}</span>}
        </span>
        <ThemeToggle />
        <button className="link" type="button" onClick={onSwitchUser}>Switch</button>
      </div>
    </nav>
  );
}

const SOURCE_LABELS = { invite: "Invite", email: "Email", granola: "Granola" };
const SOURCE_HINTS = {
  invite: "From a calendar invite in Gmail",
  email: "Arranged in an email (no calendar invite)",
  granola: "From Granola",
};

/** Next two weeks of meetings (Gmail invites, meeting emails, Granola), grouped by day. Click one for a prep brief. */
function UpcomingMeetings({ upcoming, busy, onRefresh, onPick }) {
  const { loading, meetings, sources = {}, error } = upcoming || {};
  const groups = useMemo(() => {
    const now = new Date();
    const tomorrow = new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1);
    const out = [];
    for (const m of meetings || []) {
      const start = new Date(m.start);
      const key = isoDate(start);
      let g = out[out.length - 1];
      if (!g || g.key !== key) {
        const label = key === isoDate(now) ? "Today" : key === isoDate(tomorrow) ? "Tomorrow"
          : formatDate(start, { weekday: "short", day: "numeric", month: "short" });
        g = { key, label, items: [] };
        out.push(g);
      }
      g.items.push({ ...m, startDate: start, live: !m.all_day && start <= now && (!m.end || new Date(m.end) > now) });
    }
    return out;
  }, [meetings]);

  const problems = [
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
            title={`${data.file} · updated ${data.uploaded_at?.replace("T", " ")} · ${data.total} clients in the list`}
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
                                    {formatDate(new Date(m.start), { day: "numeric", month: "short" })}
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

function Holidays({ upcoming, isHR, onUpload }) {
  const fileRef = useRef(null);
  const [uploading, setUploading] = useState(false);
  const [status, setStatus] = useState({ ok: true, text: "" });

  async function pick(e) {
    const file = e.target.files?.[0];
    e.target.value = ""; // allow picking the same file again
    if (!file) return;
    setUploading(true);
    setStatus({ ok: true, text: "" });
    try {
      const res = await onUpload(file);
      setStatus({ ok: true, text: `${res.count} holidays loaded for ${res.years.join(", ")}.` });
    } catch (err) {
      setStatus({ ok: false, text: err.message });
    } finally {
      setUploading(false);
    }
  }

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
      {isHR && (
        <div className="holiday-upload">
          <input ref={fileRef} type="file" accept=".pdf,.xlsx,.csv" hidden onChange={pick} />
          <button type="button" className="btn btn-quiet btn-sm" disabled={uploading} onClick={() => fileRef.current?.click()}>
            <Icon name="plus" />
            <span>{uploading ? "Reading the list…" : "Upload holiday list"}</span>
          </button>
          <p className="holiday-help">PDF, Excel or CSV. Replaces the holidays for the years in the file.</p>
          {status.text && <p className={`holiday-status${status.ok ? "" : " is-error"}`} role="status">{status.text}</p>}
        </div>
      )}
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
