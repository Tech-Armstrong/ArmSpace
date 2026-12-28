"use client";
import { useCallback, useEffect, useMemo, useState } from "react";
import Icon from "./Icon";
import { CrewAdmin, CrewDirectory, MyDetails } from "./CrewPeople";
import { api } from "@/lib/api";
import { todayIso } from "@/lib/utils";

/** Crew's sections. `show(info)` decides who sees one; info is /api/crew/summary or /api/crew/me. */
export const CREW_TABS = [
  { id: "leave", label: "Leave", icon: "plane" },
  { id: "calendar", label: "Calendar", icon: "calendar" },
  { id: "directory", label: "Directory", icon: "users" },
  { id: "team", label: "Approvals", icon: "inbox", show: (i) => i?.is_manager || i?.is_hr },
  { id: "admin", label: "Admin", icon: "sliders", show: (i) => i?.is_hr },
  { id: "details", label: "My details", icon: "user" },
];
export const crewTabs = (info) => CREW_TABS.filter((t) => !t.show || t.show(info));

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
export default function Crew({ tab, onTab, standalone = false, onBack, onMenu, onChanged, onUploadHolidays, toast }) {
  const [me, setMe] = useState(null);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try {
      setMe(await api.crewMe());
      setError("");
    } catch (e) {
      setError(e.message);
    }
  }, []);
  useEffect(() => { load(); }, [load]);

  const changed = useCallback(async () => { await load(); onChanged?.(); }, [load, onChanged]);
  const tabs = crewTabs(me);
  // "overview" (older links) is the Leave view now: balances, applying and who's around are all on it
  const current = tabs.find((t) => t.id === (tab === "overview" ? "leave" : tab)) || tabs[0];
  const first = me?.name ? me.name.split(" ")[0] : "";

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
          <span className="stage-sub">{current.label}</span>
        </div>
      </header>

      <div className="crew-body">
        <div className="crew-top">
          <div className="crew-hello">
            <h1>{first ? `Hi ${first}` : "Crew"}</h1>
            <p>Your leave, the team calendar and everyone at Armstrong, on one page.</p>
          </div>
          <nav className="crew-views" aria-label="Crew views">
            {tabs.map((t) => (
              <button key={t.id} type="button" className={`crew-view${t.id === current.id ? " is-active" : ""}`}
                aria-current={t.id === current.id ? "page" : undefined} onClick={() => onTab(t.id)}>
                <Icon name={t.icon} /><span>{t.label}</span>
                {t.id === "team" && me?.pending_for_me > 0 && <span className="crew-badge">{me.pending_for_me}</span>}
              </button>
            ))}
          </nav>
        </div>
        <div className="crew-inner" key={current.id}>
          {error && !me && (
            <div className="crew-error" role="alert">
              <p>{error}</p>
              <button className="btn btn-quiet btn-sm" type="button" onClick={load}>Try again</button>
            </div>
          )}
          {!me && !error && <p className="crew-loading">Loading Crew…</p>}
          {me && current.id === "leave" && <LeaveView me={me} onTab={onTab} onChanged={changed} toast={toast} />}
          {me && current.id === "calendar" && <Calendar me={me} />}
          {me && current.id === "details" && <MyDetails me={me} onSaved={changed} toast={toast} />}
          {me && current.id === "directory" && <CrewDirectory me={me} />}
          {me && current.id === "team" && <Approvals me={me} onChanged={changed} toast={toast} />}
          {me && current.id === "admin" && <CrewAdmin me={me} onChanged={changed} toast={toast} onUploadHolidays={onUploadHolidays} />}
        </div>
      </div>
    </div>
  );
}

// ---------- Leave (the main view: what needs you, balances, apply + your requests, who's out, holidays) ----------
function LeaveView({ me, onTab, onChanged, toast }) {
  const [cal, setCal] = useState(null);
  useEffect(() => {
    const t = todayIso();
    api.crewCalendar(t, addDays(t, 60)).then(setCal).catch(() => setCal({ out: [], holidays: [] }));
  }, []);
  const t = todayIso();
  const outToday = (cal?.out || []).filter((o) => o.status === "approved" && o.start <= t && o.end >= t && o.user_id !== me.user_id);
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

      <div className="crew-cols is-pair">
        <section className="crew-card">
          <h3>Out today</h3>
          {!cal ? <p className="crew-empty">Checking…</p> : outToday.length === 0 ? <p className="crew-empty">Everyone’s in.</p> : (
            <ul className="crew-list">
              {outToday.map((o) => (
                <li key={o.id}><span className="crew-avatar is-sm">{initials(o.name)}</span>
                  <span className="crew-list-main">{o.name}</span>
                  <span className="crew-list-sub">{o.half_day ? `${o.half_day} half` : o.start === o.end ? "today" : `until ${day(o.end)}`}</span></li>
              ))}
            </ul>
          )}
        </section>
        <section className="crew-card">
          <h3>Holidays ahead</h3>
          {!cal ? <p className="crew-empty">Checking…</p> : cal.holidays.length === 0 ? <p className="crew-empty">None in the next two months.</p> : (
            <ul className="crew-list">
              {cal.holidays.slice(0, 4).map((h) => (
                <li key={h.date}><span className="crew-date"><b>{D(h.date).getDate()}</b>{day(h.date, { month: "short" })}</span>
                  <span className="crew-list-main">{h.name}</span><span className="crew-list-sub">{day(h.date, { weekday: "long" })}</span></li>
              ))}
            </ul>
          )}
        </section>
      </div>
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

// ---------- Calendar ----------
function monthStart(iso) { return `${iso.slice(0, 8)}01`; }
function monthEnd(iso) { const d = D(monthStart(iso)); d.setMonth(d.getMonth() + 1); d.setDate(0); return d.toISOString().slice(0, 10); }

function Calendar({ me }) {
  const [month, setMonth] = useState(monthStart(todayIso()));
  const [data, setData] = useState(null);
  const [err, setErr] = useState("");
  useEffect(() => {
    let live = true;
    setData(null);
    api.crewCalendar(month, monthEnd(month)).then((d) => live && setData(d)).catch((e) => live && setErr(e.message));
    return () => { live = false; };
  }, [month]);

  const cells = useMemo(() => {
    const first = D(month);
    const lead = (first.getDay() + 6) % 7; // Monday first
    const end = monthEnd(month);
    const out = [];
    for (let i = 0; i < lead; i++) out.push(null);
    for (let iso = month; iso <= end; iso = addDays(iso, 1)) out.push(iso);
    while (out.length % 7) out.push(null);
    return out;
  }, [month]);
  const t = todayIso();
  const shift = (n) => { const d = D(month); d.setMonth(d.getMonth() + n); setMonth(monthStart(d.toISOString().slice(0, 10))); };
  const holidays = Object.fromEntries((data?.holidays || []).map((h) => [h.date, h.name]));
  const offs = new Set((data?.weekly_off || me.settings.weekly_off).map((d) => (d + 1) % 7)); // weekday() -> getDay()
  const outOn = (iso) => (data?.out || []).filter((o) => o.start <= iso && o.end >= iso);

  return (
    <div className="crew-calendar">
      <div className="crew-cal-bar">
        <button className="icon-btn" type="button" aria-label="Previous month" onClick={() => shift(-1)}><Icon name="back" /></button>
        <h2>{D(month).toLocaleDateString("en-IN", { month: "long", year: "numeric" })}</h2>
        <button className="icon-btn crew-flip" type="button" aria-label="Next month" onClick={() => shift(1)}><Icon name="back" /></button>
        <button className="btn btn-quiet btn-sm" type="button" onClick={() => setMonth(monthStart(t))}>Today</button>
        <span className="crew-cal-legend">
          <span><i className="is-approved" />On leave</span><span><i className="is-pending" />Waiting</span><span><i className="is-holiday" />Holiday</span>
        </span>
      </div>
      {err && <p className="crew-form-error">{err}</p>}
      <div className="crew-cal" role="grid" aria-label="Who's out">
        {["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"].map((w) => <div key={w} className="crew-cal-dow" role="columnheader">{w}</div>)}
        {cells.map((iso, i) => {
          if (!iso) return <div key={`x${i}`} className="crew-cal-cell is-blank" />;
          const off = offs.has(D(iso).getDay());
          const people = outOn(iso);
          return (
            <div key={iso} role="gridcell" className={`crew-cal-cell${off ? " is-off" : ""}${iso === t ? " is-today" : ""}${holidays[iso] ? " is-holiday" : ""}`}>
              <span className="crew-cal-num">{D(iso).getDate()}</span>
              {holidays[iso] && <span className="crew-cal-hol">{holidays[iso]}</span>}
              {!off && !holidays[iso] && people.slice(0, 3).map((o) => (
                <span key={o.id} className={`crew-cal-who is-${o.status}${o.user_id === me.user_id ? " is-me" : ""}`}
                  title={`${o.name}${o.type ? ` · ${typeName(me, o.type)}` : ""}${o.half_day ? ` · ${o.half_day} half` : ""}${o.status === "pending" ? " · waiting" : ""}`}>
                  {o.user_id === me.user_id ? "You" : o.name.split(" ")[0]}{o.half_day ? " ½" : ""}
                </span>
              ))}
              {!off && !holidays[iso] && people.length > 3 && <span className="crew-cal-more">+{people.length - 3} more</span>}
            </div>
          );
        })}
      </div>
      {data && (
        <section className="crew-card crew-cal-list">
          <h3>This month</h3>
          {data.out.length === 0 ? <p className="crew-empty">Nobody is on leave this month.</p> : (
            <ul className="crew-list">
              {data.out.map((o) => (
                <li key={o.id}><span className="crew-avatar is-sm">{initials(o.name)}</span>
                  <span className="crew-list-main">{o.user_id === me.user_id ? "You" : o.name}</span>
                  <span className="crew-list-sub">{span(o)}{o.type ? ` · ${typeName(me, o.type)}` : ""}</span>
                  {o.status === "pending" && <StatusPill status="pending" />}</li>
              ))}
            </ul>
          )}
        </section>
      )}
    </div>
  );
}

// ---------- Approvals (HR) / My team (managers: notified, don't decide) ----------
function Approvals({ me, onChanged, toast }) {
  const [data, setData] = useState(null);
  const [err, setErr] = useState("");
  const [notes, setNotes] = useState({});
  const [busy, setBusy] = useState("");
  const load = useCallback(() => api.crewTeam().then(setData).catch((e) => setErr(e.message)), []);
  useEffect(() => { load(); }, [load]);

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
  if (!data) return <p className="crew-loading">Loading requests…</p>;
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
