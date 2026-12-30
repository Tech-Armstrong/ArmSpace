"use client";
import { useCallback, useEffect, useMemo, useState } from "react";
import Icon from "./Icon";
import Loader from "./Loader";
import { CrewAdmin, Learning, MyDetails, OrgChart, Policies, Separation } from "./CrewPeople";
import { api } from "@/lib/api";
import { todayIso } from "@/lib/utils";
import { useLive } from "@/lib/useLive";

/** Crew's sidebar: sections, and Employee details' sub-sections. `show(info)` decides who sees one; info is
 * /api/crew/summary or /api/crew/me. A sub-section lists the profile sections (crew.py SECTIONS) it shows. */
export const CREW_NAV = [
  { id: "details", label: "Employee details", icon: "id", children: [
    { id: "company", label: "Company details", icon: "buildings", sections: ["job", "official"] },
    { id: "personal", label: "Personal details", icon: "user", sections: ["personal", "contact", "family", "identity", "emergency", "bank"] },
    { id: "education", label: "Education", icon: "graduation", sections: ["ug", "pg", "certs"] },
    { id: "assets", label: "Assets", icon: "laptop", sections: [] },
    { id: "previous", label: "Previous employment", icon: "briefcase", sections: [] },
    { id: "benefits", label: "Benefits", icon: "gift", sections: ["pf", "insurance"] },
  ] },
  { id: "leave", label: "Leave", icon: "plane" },
  { id: "learning", label: "Learning & development", icon: "book" },
  { id: "policies", label: "Policies", icon: "scroll" },
  { id: "hierarchy", label: "Org chart", icon: "flow" },
  { id: "exit", label: "Exit & separation", icon: "door", show: (i) => i?.is_hr },
  { id: "team", label: "Approvals", icon: "inbox", show: (i) => i?.is_manager || i?.is_hr },
  { id: "admin", label: "Admin", icon: "sliders", show: (i) => i?.is_hr },
];
// older links: "overview" was the Leave view, "details" the whole profile, "directory" its own page
const ALIASES = { overview: "leave", details: "personal", directory: "hierarchy" };
export const crewNav = (info) => CREW_NAV.filter((t) => !t.show || t.show(info));
/** The page a tab id opens, and its section when it is a sub-section: { page, group }. */
export function crewPage(tab, info) {
  const id = ALIASES[tab] || tab;
  for (const t of crewNav(info)) {
    if (t.id === id) return { page: t.children ? t.children[0] : t, group: t };
    const child = t.children?.find((c) => c.id === id);
    if (child) return { page: child, group: t };
  }
  return { page: CREW_NAV.find((t) => t.id === "leave"), group: CREW_NAV.find((t) => t.id === "leave") };
}

// ---------- dates ----------
const D = (iso) => new Date(`${iso}T12:00:00`);
export const day = (iso, opts = { weekday: "short", day: "numeric", month: "short" }) =>
  iso ? D(iso).toLocaleDateString("en-IN", opts) : "";
export function span(r) {
  if (r.start === r.end) return `${day(r.start)}${r.half_day ? ` · ${r.half_day} half` : ""}`;
  return `${day(r.start)} – ${day(r.end)}`;
}
const addDays = (iso, n) => { const d = D(iso); d.setDate(d.getDate() + n); return d.toISOString().slice(0, 10); };
const days = (n) => `${Number(n).toLocaleString("en-IN")} ${n === 1 ? "day" : "days"}`;
/** A request's approvers as "A, B or C" (any one of them can decide). */
export function approverNames(me, r, word = "or") {
  const names = (r?.approvers?.length ? r.approvers : [r?.approver]).filter(Boolean).map((id) => me.names?.[id] || id);
  if (!names.length) return "HR";
  return names.length === 1 ? names[0] : `${names.slice(0, -1).join(", ")} ${word} ${names[names.length - 1]}`;
}
export const initials = (name) => (name || "?").split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]).join("").toUpperCase();

const STATUS = { pending: "Waiting", approved: "Approved", rejected: "Declined", cancelled: "Cancelled" };
export function StatusPill({ status }) {
  return <span className={`crew-pill is-${status}`}>{STATUS[status] || status}</span>;
}

export function typeName(me, id) {
  return me?.settings?.leave_types?.find((t) => t.id === id)?.name || id;
}

/** The Crew space: its own pages in the main area; the sidebar (or, for the CEO, a bar on top) picks the page. */
export default function Crew({ tab, onTab, standalone = false, onBack, onMenu, onChanged, onUploadHolidays, toast, rev = 0 }) {
  const [me, error, load] = useLive("crew:me", api.crewMe, rev);

  const changed = useCallback(async () => { await load(); onChanged?.(); }, [load, onChanged]);
  const { page, group } = crewPage(tab, me);
  const first = me?.name ? me.name.split(" ")[0] : "";
  const inDetails = group.id === "details";

  return (
    <div className={`crew${standalone ? " is-standalone" : ""}`}>
      <header className="stage-head crew-head">
        {onMenu && (
          <button className="icon-btn only-narrow" type="button" aria-label="Open menu" onClick={onMenu}>
            <Icon name="menu" />
          </button>
        )}
        {standalone && (
          <button className="btn btn-quiet btn-sm" type="button" onClick={onBack}>
            <Icon name="back" /><span>Dashboard</span>
          </button>
        )}
        <div className="stage-title">
          <span id="stageTitle">Crew</span>
          <span className="stage-sub">{inDetails ? `${group.label} · ${page.label}` : page.label}</span>
        </div>
      </header>

      <div className="crew-body">
        <div className="crew-top">
          <div className="crew-hello">
            <h1>{page.label}</h1>
            <p>{BLURB[page.id] || (first ? `Hi ${first}` : "")}</p>
          </div>
          {standalone && ( // the CEO's Crew has no sidebar: the sections sit in a bar on top
            <nav className="crew-views" aria-label="Crew sections">
              {crewNav(me).map((t) => (
                <button key={t.id} type="button" className={`crew-view${t.id === group.id ? " is-active" : ""}`}
                  aria-current={t.id === group.id ? "page" : undefined} onClick={() => onTab(t.id)}>
                  <Icon name={t.icon} /><span>{t.label}</span>
                  {t.id === "team" && me?.pending_for_me > 0 && <span className="crew-badge">{me.pending_for_me}</span>}
                </button>
              ))}
            </nav>
          )}
        </div>
        <div className="crew-inner" key={page.id} data-rev={rev}>
          {standalone && inDetails && (
            <div className="crew-subtabs" role="tablist" aria-label={group.label}>
              {group.children.map((c) => (
                <button key={c.id} type="button" role="tab" aria-selected={c.id === page.id} className={c.id === page.id ? "is-on" : ""}
                  onClick={() => onTab(c.id)}>{c.label}</button>
              ))}
            </div>
          )}
          {error && !me && (
            <div className="crew-error" role="alert">
              <p>{error}</p>
              <button className="btn btn-quiet btn-sm" type="button" onClick={load}>Try again</button>
            </div>
          )}
          {!me && !error && <Loader label="Loading Crew…" />}
          {me && inDetails && <MyDetails me={me} page={page} onSaved={changed} toast={toast} />}
          {me && page.id === "leave" && <LeaveView me={me} onTab={onTab} onChanged={changed} toast={toast} />}
          {me && page.id === "hierarchy" && <OrgChart me={me} rev={rev} />}
          {me && page.id === "learning" && <Learning me={me} onSaved={changed} toast={toast} />}
          {me && page.id === "exit" && <Separation me={me} onChanged={changed} toast={toast} rev={rev} />}
          {me && page.id === "team" && <Approvals me={me} onChanged={changed} toast={toast} rev={rev} />}
          {me && page.id === "admin" && <CrewAdmin me={me} onChanged={changed} toast={toast} onUploadHolidays={onUploadHolidays} rev={rev} />}
          {me && page.id === "policies" && <Policies toast={toast} rev={rev} />}
        </div>
      </div>
    </div>
  );
}

const BLURB = {
  company: "Your job at Armstrong and your official contact details, as HR keeps them.",
  personal: "About you, your family, how to reach you, and your ID and bank details.",
  education: "Your graduation, post-graduation and certifications. Leave PG empty if you haven't done one.",
  assets: "What the company has given you to work with. HR keeps this list.",
  previous: "Your last three companies before Armstrong, newest first.",
  benefits: "Your provident fund, insurance and the family members it covers.",
  leave: "Your balances, applying for leave and who is away.",
  learning: "Courses, workshops and certifications you have done.",
  policies: "Company policies, all in one place. Open each one and mark it as read.",
  hierarchy: "Who reports to whom, and everyone at Armstrong.",
  exit: "Resignations, notice periods, exit interviews and full & final settlements.",
  team: "Leave requests waiting for you.",
  admin: "People, leave policy, holidays and reports.",
};

// ---------- Leave (what needs you, balances, apply + your requests, a small holiday calendar) ----------
function LeaveView({ me, onTab, onChanged, toast }) {
  const missing = ["phone", "emergency_name", "emergency_phone", "date_of_birth", "current_address"].filter((k) => !me.profile[k]);

  return (
    <div className="crew-overview">

      {me.pending_for_me > 0 && (
        <button type="button" className="crew-callout is-action" onClick={() => onTab("team")}>
          <Icon name="inbox" />
          <span><strong>{me.pending_for_me} leave {me.pending_for_me === 1 ? "request is" : "requests are"} waiting for you.</strong> Review now</span>
          <Icon name="arrow" />
        </button>
      )}
      {missing.length > 0 && (
        <button type="button" className="crew-callout" onClick={() => onTab("details")}>
          <Icon name="user" />
          <span><strong>Complete your details.</strong> {missing.length} {missing.length === 1 ? "thing is" : "things are"} missing, like your emergency contact.</span>
          <Icon name="arrow" />
        </button>
      )}

      <h2 className="crew-h2">Leave balance <span className="crew-h2-sub">{day(me.year[0], { day: "numeric", month: "short", year: "numeric" })} – {day(me.year[1], { day: "numeric", month: "short", year: "numeric" })}</span></h2>
      <Leave me={me} onChanged={onChanged} toast={toast} />

      <HolidayCalendar me={me} />
    </div>
  );
}

export function Balances({ balances, compact = false }) {
  return (
    <div className={`crew-balances${compact ? " is-compact" : ""}`}>
      {balances.map((b) => {
        const pct = b.quota ? Math.max(0, Math.min(100, ((b.used + b.pending) / b.quota) * 100)) : 0;
        return (
          <div key={b.id} className="crew-balance">
            <span className="crew-balance-name">{b.name}</span>
            <span className="crew-balance-left">
              {b.quota === null ? <><b>No limit</b></> : <><b>{b.left.toLocaleString("en-IN")}</b><span> of {b.quota} left</span></>}
            </span>
            {b.quota !== null && (
              <span className="crew-meter" aria-hidden="true">
                <span className="crew-meter-used" style={{ width: `${b.quota ? (b.used / b.quota) * 100 : 0}%` }} />
                <span className="crew-meter-pending" style={{ width: `${Math.max(0, pct - (b.quota ? (b.used / b.quota) * 100 : 0))}%` }} />
              </span>
            )}
            <span className="crew-balance-sub">{b.used ? `${b.used} used` : "None used"}{b.pending ? ` · ${b.pending} waiting` : ""}</span>
          </div>
        );
      })}
    </div>
  );
}

// ---------- Leave ----------
function Leave({ me, onChanged, toast }) {
  const types = me.settings.leave_types;
  const t = todayIso();
  const [form, setForm] = useState({ type: types[0]?.id || "", start: t, end: t, half: "", reason: "" });
  const [count, setCount] = useState(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const type = types.find((x) => x.id === form.type);
  const oneDay = form.start && form.start === form.end;
  const bal = me.balances.find((b) => b.id === form.type);

  useEffect(() => {
    if (!form.start || !form.end || form.end < form.start) { setCount(null); return; }
    let live = true;
    const h = setTimeout(() => {
      api.crewLeaveCount(form.start, form.end, oneDay && form.half ? form.half : "").then((c) => live && setCount(c)).catch(() => live && setCount(null));
    }, 200);
    return () => { live = false; clearTimeout(h); };
  }, [form.start, form.end, form.half, oneDay]);

  const set = (k) => (e) => {
    const v = e.target.value;
    setErr("");
    setForm((f) => {
      const next = { ...f, [k]: v };
      if (k === "start" && (!f.end || f.end < v || f.end === f.start)) next.end = v;
      if ((k === "start" || k === "end") && next.start !== next.end) next.half = "";
      return next;
    });
  };

  async function submit(e) {
    e.preventDefault();
    setBusy(true);
    setErr("");
    try {
      await api.crewApply({ type: form.type, start: form.start, end: form.end, half_day: oneDay && form.half ? form.half : null, reason: form.reason });
      toast?.(`Sent to ${me.approver_name || "HR"} for approval.`);
      setForm((f) => ({ ...f, reason: "", half: "" }));
      await onChanged();
    } catch (e2) {
      setErr(e2.message);
    } finally {
      setBusy(false);
    }
  }

  async function cancel(r) {
    if (!window.confirm(`Cancel your ${typeName(me, r.type).toLowerCase()} on ${span(r)}?`)) return;
    try {
      await api.crewCancel(r.id);
      toast?.("Cancelled.");
      await onChanged();
    } catch (e) {
      toast?.(e.message);
    }
  }

  const over = bal && bal.left !== null && count && count.days > bal.left;
  return (
    <div className="crew-leave">
      <Balances balances={me.balances} />
      <div className="crew-leave-grid">
        <form className="crew-card crew-apply" onSubmit={submit}>
          <h3>Apply for leave</h3>
          <label className="crew-field">
            <span>Type</span>
            <select value={form.type} onChange={set("type")}>
              {types.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}
            </select>
          </label>
          <div className="crew-field-row">
            <label className="crew-field"><span>From</span><input type="date" value={form.start} onChange={set("start")} required /></label>
            <label className="crew-field"><span>To</span><input type="date" value={form.end} min={form.start} onChange={set("end")} required /></label>
          </div>
          {oneDay && type?.half_day && (
            <div className="crew-seg" role="radiogroup" aria-label="Day">
              {[["", "Full day"], ["first", "First half"], ["second", "Second half"]].map(([v, label]) => (
                <button key={v} type="button" role="radio" aria-checked={form.half === v}
                  className={form.half === v ? "is-on" : ""} onClick={() => setForm((f) => ({ ...f, half: v }))}>{label}</button>
              ))}
            </div>
          )}
          <label className="crew-field">
            <span>Reason</span>
            <textarea rows={2} value={form.reason} onChange={set("reason")} placeholder="e.g. Family function" maxLength={1000} required />
          </label>
          <div className={`crew-count${over ? " is-over" : ""}`} aria-live="polite">
            {count ? (
              <>
                <strong>{count.days ? days(count.days) : "No working days"}</strong>
                {count.skipped.length > 0 && <span> · not counted: {count.skipped.map((s) => `${day(s.date, { day: "numeric", month: "short" })} (${s.why})`).join(", ")}</span>}
                {over && <span className="crew-count-warn"> · only {bal.left} left</span>}
              </>
            ) : <span>Pick the days</span>}
          </div>
          {err && <p className="crew-form-error" role="alert">{err}</p>}
          <div className="crew-apply-foot">
            <span className="crew-muted">Goes to <strong>{me.approver_name || "HR"}</strong>; any one of them can approve</span>
            <button className="btn btn-primary" type="submit" disabled={busy || !count?.days || over || !form.reason.trim()}>
              {busy ? "Sending…" : "Send request"}
            </button>
          </div>
        </form>

        <section className="crew-card crew-history">
          <h3>Your requests</h3>
          {me.requests.length === 0 ? <p className="crew-empty">No leave requests yet.</p> : (
            <ul className="crew-reqs">
              {me.requests.map((r) => {
                const canCancel = r.status === "pending" || (r.status === "approved" && r.start > t);
                return (
                  <li key={r.id} className="crew-req">
                    <div className="crew-req-top">
                      <span className="crew-req-when">{span(r)}</span>
                      <StatusPill status={r.status} />
                    </div>
                    <div className="crew-req-meta">
                      {typeName(me, r.type)} · {days(r.days)}{r.reason ? ` · ${r.reason}` : ""}
                    </div>
                    {r.status !== "pending" && r.decided_by && r.status !== "cancelled" && (
                      <div className="crew-req-note">
                        {STATUS[r.status]} by {me.names[r.decided_by] || r.decided_by}{r.note ? `: “${r.note}”` : ""}
                      </div>
                    )}
                    {r.status === "pending" && <div className="crew-req-note">Waiting for {approverNames(me, r)}</div>}
                    {canCancel && <button type="button" className="link crew-req-cancel" onClick={() => cancel(r)}>Cancel</button>}
                  </li>
                );
              })}
            </ul>
          )}
        </section>
      </div>
    </div>
  );
}

// ---------- Holidays: a small month calendar with the company holidays marked ----------
function monthStart(iso) { return `${iso.slice(0, 8)}01`; }
function monthEnd(iso) { const d = D(monthStart(iso)); d.setMonth(d.getMonth() + 1); d.setDate(0); return isoOf(d); }
function isoOf(d) { return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; }

function HolidayCalendar({ me }) {
  const t = todayIso();
  const [month, setMonth] = useState(monthStart(t));
  const [cal] = useLive(`crew:cal:${month}`, () => api.crewCalendar(month, monthEnd(month)).catch(() => ({ holidays: [] })));
  const data = cal;

  const cells = useMemo(() => {
    const lead = (D(month).getDay() + 6) % 7; // Monday first
    const end = monthEnd(month);
    const out = Array(lead).fill(null);
    for (let iso = month; iso <= end; iso = addDays(iso, 1)) out.push(iso);
    while (out.length % 7) out.push(null);
    return out;
  }, [month]);
  const shift = (n) => { const d = D(month); d.setDate(1); d.setMonth(d.getMonth() + n); setMonth(isoOf(d)); };
  const list = data?.holidays || [];
  const names = Object.fromEntries(list.map((h) => [h.date, h.name]));
  const offs = new Set((data?.weekly_off || me.settings.weekly_off).map((d) => (d + 1) % 7)); // weekday() -> getDay()

  return (
    <section className="crew-card crew-holidays">
      <div className="crew-mini">
        <div className="crew-mini-bar">
          <button className="icon-btn" type="button" aria-label="Previous month" onClick={() => shift(-1)}><Icon name="back" /></button>
          <h3>{D(month).toLocaleDateString("en-IN", { month: "long", year: "numeric" })}</h3>
          <button className="icon-btn crew-flip" type="button" aria-label="Next month" onClick={() => shift(1)}><Icon name="back" /></button>
        </div>
        <div className="crew-mini-grid" role="grid" aria-label="Holidays">
          {["M", "T", "W", "T", "F", "S", "S"].map((w, i) => <span key={i} className="crew-mini-dow" role="columnheader">{w}</span>)}
          {cells.map((iso, i) => iso ? (
            <span key={iso} role="gridcell" title={names[iso] || undefined}
              className={`crew-mini-day${offs.has(D(iso).getDay()) ? " is-off" : ""}${names[iso] ? " is-holiday" : ""}${iso === t ? " is-today" : ""}`}>
              {D(iso).getDate()}
            </span>
          ) : <span key={`x${i}`} />)}
        </div>
      </div>
      <div className="crew-mini-list">
        <h3>Holidays</h3>
        {!data ? <Loader inline label="Checking…" /> : list.length === 0 ? <p className="crew-empty">No holidays this month.</p> : (
          <ul className="crew-list">
            {list.map((h) => (
              <li key={h.date}><span className="crew-date"><b>{D(h.date).getDate()}</b>{day(h.date, { month: "short" })}</span>
                <span className="crew-list-main">{h.name}</span><span className="crew-list-sub">{day(h.date, { weekday: "long" })}</span></li>
            ))}
          </ul>
        )}
      </div>
    </section>
  );
}

// ---------- Approvals (HR) / My team (managers: notified, don't decide) ----------
function Approvals({ me, onChanged, toast, rev }) {
  const [data, err, load] = useLive("crew:team", api.crewTeam, rev);
  const [notes, setNotes] = useState({});
  const [busy, setBusy] = useState("");

  async function decide(r, approve) {
    setBusy(r.id);
    try {
      await api.crewDecide(r.id, approve, notes[r.id] || "");
      toast?.(`${approve ? "Approved" : "Declined"}: ${r.name}, ${span(r)}.`);
      await load();
      await onChanged();
    } catch (e) {
      toast?.(e.message);
    } finally {
      setBusy("");
    }
  }

  if (err) return <p className="crew-form-error">{err}</p>;
  if (!data) return <Loader label="Loading requests…" />;
  return (
    <div className="crew-approvals">
      {(data.is_hr || data.waiting.length > 0) && <>
      <h2 className="crew-h2">Waiting for you <span className="crew-h2-sub">{data.waiting.length || "none"}</span></h2>
      {data.waiting.length === 0 ? <p className="crew-empty crew-card">All caught up. New requests show up here.</p> : (
        <div className="crew-wait">
          {data.waiting.map((r) => (
            <article key={r.id} className="crew-card crew-wait-card">
              <header>
                <span className="crew-avatar">{initials(r.name)}</span>
                <div>
                  <strong>{r.name}</strong>
                  <span className="crew-muted">{typeName(me, r.type)} · {days(r.days)}</span>
                </div>
              </header>
              <p className="crew-wait-when">{span(r)}</p>
              {r.reason && <p className="crew-wait-reason">“{r.reason}”</p>}
              <p className="crew-muted crew-wait-via">Sent to {approverNames(me, r, "and")}; the first decision counts</p>
              <input type="text" placeholder="Add a note (optional)" value={notes[r.id] || ""} aria-label={`Note for ${r.name}`}
                onChange={(e) => setNotes((n) => ({ ...n, [r.id]: e.target.value }))} />
              <div className="crew-wait-actions">
                <button className="btn btn-quiet btn-sm" type="button" disabled={busy === r.id} onClick={() => decide(r, false)}>Decline</button>
                <button className="btn btn-primary btn-sm" type="button" disabled={busy === r.id} onClick={() => decide(r, true)}>
                  <Icon name="check" /><span>Approve</span>
                </button>
              </div>
            </article>
          ))}
        </div>
      )}
      </>}

      {(data.with_hr || []).length > 0 && (
        <>
          <h2 className="crew-h2">Your team’s requests <span className="crew-h2-sub">waiting for HR</span></h2>
          <section className="crew-card">
            <ul className="crew-list">
              {data.with_hr.map((r) => (
                <li key={r.id}><span className="crew-avatar is-sm">{initials(r.name)}</span>
                  <span className="crew-list-main">{r.name}</span>
                  <span className="crew-list-sub">{span(r)} · {typeName(me, r.type)} · {days(r.days)}</span><StatusPill status={r.status} /></li>
              ))}
            </ul>
          </section>
          <p className="crew-muted">HR approves leave; you’re kept in the loop.</p>
        </>
      )}
      {!data.is_hr && !data.waiting.length && !(data.with_hr || []).length && !data.members.length && (
        <p className="crew-empty crew-card">Nothing here yet.</p>
      )}

      {data.members.length > 0 && (
        <>
          <h2 className="crew-h2">Your team’s balance</h2>
          <div className="crew-card crew-table-wrap">
            <table className="crew-table">
              <thead><tr><th>Name</th>{me.settings.leave_types.map((t) => <th key={t.id}>{t.name}</th>)}</tr></thead>
              <tbody>
                {data.members.map((m) => (
                  <tr key={m.id}><td><strong>{m.name}</strong><span className="crew-muted">{m.role}</span></td>
                    {me.settings.leave_types.map((t) => {
                      const b = m.balances.find((x) => x.id === t.id);
                      return <td key={t.id}>{!b ? "–" : b.quota === null ? `${b.used} used` : `${b.left} left`}{b?.pending ? <span className="crew-muted"> · {b.pending} waiting</span> : null}</td>;
                    })}</tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}

      {data.recent.length > 0 && (
        <>
          <h2 className="crew-h2">Recently decided</h2>
          <section className="crew-card">
            <ul className="crew-list">
              {data.recent.map((r) => (
                <li key={r.id}><span className="crew-avatar is-sm">{initials(r.name)}</span>
                  <span className="crew-list-main">{r.name}</span>
                  <span className="crew-list-sub">{span(r)} · {typeName(me, r.type)}</span><StatusPill status={r.status} /></li>
              ))}
            </ul>
          </section>
        </>
      )}
    </div>
  );
}
