"use client";
import { useCallback, useEffect, useMemo, useState } from "react";
import Icon from "./Icon";
import Loader from "./Loader";
import { Balances, StatusPill, approverNames, day, initials, span, typeName } from "./Crew";
import { api } from "@/lib/api";
import { todayIso } from "@/lib/utils";

const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]; // index = Python weekday()

function shown(field, value, reveal) {
  if (!value) return null;
  if (field.kind === "date") return day(value, { day: "numeric", month: "long", year: "numeric" });
  if (field.kind === "secret" && !reveal) return `•••• ${String(value).replace(/\s/g, "").slice(-4)}`;
  return value;
}

function Input({ field, value, onChange, disabled }) {
  const common = { id: `f-${field.key}`, value: value || "", disabled, onChange: (e) => onChange(e.target.value) };
  if (field.kind.startsWith("select:")) {
    return (
      <select {...common}>
        <option value="">Not set</option>
        {field.kind.slice(7).split("|").map((o) => <option key={o} value={o}>{o}</option>)}
      </select>
    );
  }
  if (field.kind === "long") return <textarea rows={2} {...common} maxLength={500} />;
  const type = { date: "date", email: "email", phone: "tel" }[field.kind] || "text";
  return <input type={type} {...common} maxLength={field.kind === "date" ? undefined : 200}
    autoComplete={field.kind === "secret" ? "off" : undefined} spellCheck={field.kind === "secret" ? false : undefined} />;
}

/** One section of a profile: read view, and an inline form when editing. canEdit(field) says which fields open. */
function Section({ section, fields, profile, canEdit, onSave }) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState({});
  const [reveal, setReveal] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const editable = fields.some(canEdit);

  function start() {
    setDraft(Object.fromEntries(fields.map((f) => [f.key, profile[f.key] || ""])));
    setErr("");
    setEditing(true);
  }
  async function save(e) {
    e.preventDefault();
    const changes = Object.fromEntries(fields.filter(canEdit).filter((f) => (draft[f.key] || "") !== (profile[f.key] || ""))
      .map((f) => [f.key, draft[f.key]]));
    if (!Object.keys(changes).length) { setEditing(false); return; }
    setBusy(true);
    setErr("");
    try {
      await onSave(changes);
      setEditing(false);
    } catch (e2) {
      setErr(e2.message);
    } finally {
      setBusy(false);
    }
  }

  const secret = fields.some((f) => f.kind === "secret" && profile[f.key]);
  return (
    <section className="crew-card crew-section">
      <header className="crew-section-head">
        <h3>{section.label}</h3>
        {section.id === "job" && !fields.some(canEdit) && <span className="crew-lock"><Icon name="lock" />Kept by HR</span>}
        {section.id === "bank" && <span className="crew-lock"><Icon name="lock" />Only you and HR see this</span>}
        <span className="crew-gap" />
        {!editing && secret && (
          <button type="button" className="link crew-reveal" onClick={() => setReveal((r) => !r)}>
            <Icon name="eye" />{reveal ? "Hide" : "Show"}
          </button>
        )}
        {!editing && editable && (
          <button type="button" className="btn btn-quiet btn-sm" onClick={start}><Icon name="pencil" /><span>Edit</span></button>
        )}
      </header>
      {editing ? (
        <form className="crew-form" onSubmit={save}>
          <div className="crew-form-grid">
            {fields.map((f) => (
              <label key={f.key} className={`crew-field${f.kind === "long" ? " is-wide" : ""}`} htmlFor={`f-${f.key}`}>
                <span>{f.label}{!canEdit(f) && <em> (HR)</em>}</span>
                <Input field={f} value={draft[f.key]} disabled={!canEdit(f)} onChange={(v) => setDraft((d) => ({ ...d, [f.key]: v }))} />
              </label>
            ))}
          </div>
          {err && <p className="crew-form-error" role="alert">{err}</p>}
          <div className="crew-form-foot">
            <button type="button" className="btn btn-quiet btn-sm" onClick={() => setEditing(false)} disabled={busy}>Cancel</button>
            <button type="submit" className="btn btn-primary btn-sm" disabled={busy}>{busy ? "Saving…" : "Save"}</button>
          </div>
        </form>
      ) : (
        <dl className="crew-dl">
          {fields.map((f) => {
            const v = shown(f, profile[f.key], reveal);
            return (
              <div key={f.key} className={f.kind === "long" ? "is-wide" : ""}>
                <dt>{f.label}</dt>
                <dd className={v ? "" : "is-empty"}>{v || "Not added"}</dd>
              </div>
            );
          })}
        </dl>
      )}
    </section>
  );
}

function ProfileSections({ meta, profile, canEdit, onSave }) {
  return meta.sections.map((s) => (
    <Section key={s.id} section={s} fields={meta.fields.filter((f) => f.section === s.id)} profile={profile}
      canEdit={canEdit} onSave={onSave} />
  ));
}

// ---------- My details ----------
export function MyDetails({ me, onSaved, toast }) {
  const filled = me.fields.filter((f) => !f.hr_only && me.profile[f.key]).length;
  const total = me.fields.filter((f) => !f.hr_only).length;
  const p = me.profile;
  async function save(changes) {
    await api.crewSaveProfile(changes);
    toast?.("Saved.");
    await onSaved();
  }
  return (
    <div className="crew-details">
      <section className="crew-card crew-id">
        <span className="crew-avatar is-lg">{initials(me.name)}</span>
        <div className="crew-id-text">
          <h2>{me.name}</h2>
          <p>{[p.designation, me.role, p.department].filter(Boolean).join(" · ")}</p>
          <p className="crew-muted">{me.user_id}{me.manager_name ? ` · reports to ${me.manager_name}` : ""}{p.employee_id ? ` · ${p.employee_id}` : ""}</p>
        </div>
        <div className="crew-progress" title={`${filled} of ${total} filled in`}>
          <span className="crew-progress-num">{Math.round((filled / total) * 100)}%</span>
          <span className="crew-progress-label">complete</span>
          <span className="crew-meter"><span className="crew-meter-used" style={{ width: `${(filled / total) * 100}%` }} /></span>
        </div>
      </section>
      <p className="crew-note"><Icon name="lock" />Your details are seen only by you and HR. Everyone else sees your name, role, designation and department in the directory.</p>
      <ProfileSections meta={me} profile={p} canEdit={(f) => !f.hr_only || me.is_hr} onSave={save} />
    </div>
  );
}

// ---------- Directory ----------
export function CrewDirectory({ me }) {
  const [people, setPeople] = useState(null);
  const [err, setErr] = useState("");
  const [q, setQ] = useState("");
  const [role, setRole] = useState("");
  useEffect(() => { api.crewDirectory().then((d) => setPeople(d.people)).catch((e) => setErr(e.message)); }, []);
  const roles = useMemo(() => [...new Set((people || []).map((p) => p.role))].sort(), [people]);
  const list = (people || []).filter((p) => (!role || p.role === role) &&
    (!q || [p.name, p.id, p.designation, p.department, p.role].some((v) => v && v.toLowerCase().includes(q.toLowerCase()))));

  if (err) return <p className="crew-form-error">{err}</p>;
  return (
    <div className="crew-directory">
      <div className="crew-toolbar">
        <label className="crew-search">
          <Icon name="search" />
          <input type="search" placeholder="Search by name, role or department" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search people" />
        </label>
        <select value={role} onChange={(e) => setRole(e.target.value)} aria-label="Role">
          <option value="">Everyone</option>
          {roles.map((r) => <option key={r} value={r}>{r}</option>)}
        </select>
        <span className="crew-muted">{people ? `${list.length} ${list.length === 1 ? "person" : "people"}` : ""}</span>
      </div>
      {!people ? <Loader label="Loading the team…" /> : (
        <div className="crew-people">
          {list.map((p) => (
            <article key={p.id} className={`crew-card crew-person${p.id === me.user_id ? " is-me" : ""}`}>
              <span className="crew-avatar">{initials(p.name)}{p.away && <i className="crew-away-dot" title="On leave today" />}</span>
              <div className="crew-person-text">
                <strong>{p.name}{p.id === me.user_id && <span className="crew-muted"> (you)</span>}</strong>
                <span>{p.designation || p.role}</span>
                <span className="crew-muted">{[p.designation ? p.role : null, p.department, p.work_location].filter(Boolean).join(" · ")}</span>
                <a href={`mailto:${p.id}`} className="crew-mail">{p.id}</a>
                {p.manager_name && <span className="crew-muted">Reports to {p.manager_name}</span>}
              </div>
              {p.away && <span className="crew-pill is-approved crew-person-away">{p.away_half ? `Away ${p.away_half} half` : "On leave today"}</span>}
            </article>
          ))}
          {list.length === 0 && <p className="crew-empty">Nobody matches that.</p>}
        </div>
      )}
    </div>
  );
}

// ---------- Admin (HR) ----------
const ADMIN_TABS = [["people", "People"], ["requests", "Leave requests"], ["settings", "Leave policy"], ["holidays", "Holidays & reports"]];

export function CrewAdmin({ me, onChanged, toast, onUploadHolidays }) {
  const [tab, setTab] = useState("people");
  return (
    <div className="crew-admin">
      <div className="crew-subtabs" role="tablist" aria-label="Admin">
        {ADMIN_TABS.map(([id, label]) => (
          <button key={id} type="button" role="tab" aria-selected={tab === id} className={tab === id ? "is-on" : ""} onClick={() => setTab(id)}>{label}</button>
        ))}
      </div>
      {tab === "people" && <AdminPeople me={me} toast={toast} onChanged={onChanged} />}
      {tab === "requests" && <AdminRequests me={me} toast={toast} onChanged={onChanged} />}
      {tab === "settings" && <AdminSettings me={me} toast={toast} onChanged={onChanged} />}
      {tab === "holidays" && <AdminHolidays toast={toast} onUploadHolidays={onUploadHolidays} />}
    </div>
  );
}

function AdminPeople({ me, toast, onChanged }) {
  const [data, setData] = useState(null);
  const [err, setErr] = useState("");
  const [open, setOpen] = useState(null);
  const [q, setQ] = useState("");
  const load = useCallback(() => api.crewAdminPeople().then(setData).catch((e) => setErr(e.message)), []);
  useEffect(() => { load(); }, [load]);
  if (err) return <p className="crew-form-error">{err}</p>;
  if (!data) return <Loader label="Loading people…" />;
  const person = data.people.find((p) => p.id === open);
  const list = data.people.filter((p) => !q || [p.name, p.id, p.role, p.profile.department, p.profile.employee_id]
    .some((v) => v && v.toLowerCase().includes(q.toLowerCase())));

  async function save(changes) {
    await api.crewAdminSave(open, changes);
    toast?.("Saved.");
    await load();
    if (open === me.user_id) await onChanged();
  }

  if (person) {
    return (
      <div className="crew-admin-person">
        <button type="button" className="btn btn-quiet btn-sm" onClick={() => setOpen(null)}><Icon name="back" /><span>All people</span></button>
        <section className="crew-card crew-id">
          <span className="crew-avatar is-lg">{initials(person.name)}</span>
          <div className="crew-id-text">
            <h2>{person.name}</h2>
            <p>{[person.profile.designation, person.role, person.profile.department].filter(Boolean).join(" · ")}</p>
            <p className="crew-muted">{person.id}{person.manager ? ` · reports to ${me.names[person.manager] || person.manager}` : ""}</p>
          </div>
        </section>
        <h2 className="crew-h2">Leave this year</h2>
        <Balances balances={person.balances} compact />
        <Quota person={person} types={data.settings.leave_types} onSave={save} />
        <ProfileSections meta={data} profile={person.profile} canEdit={() => true} onSave={save} />
      </div>
    );
  }
  return (
    <>
      <div className="crew-toolbar">
        <label className="crew-search">
          <Icon name="search" />
          <input type="search" placeholder="Search people" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search people" />
        </label>
        <span className="crew-muted">{list.length} of {data.people.length}</span>
      </div>
      <div className="crew-card crew-table-wrap">
        <table className="crew-table is-clickable">
          <thead><tr><th>Name</th><th>Employee ID</th><th>Designation</th><th>Department</th><th>Joined</th><th>Details</th></tr></thead>
          <tbody>
            {list.map((p) => {
              const own = data.fields.filter((f) => !f.hr_only);
              const done = own.filter((f) => p.profile[f.key]).length;
              return (
                <tr key={p.id} tabIndex={0} onClick={() => setOpen(p.id)} onKeyDown={(e) => e.key === "Enter" && setOpen(p.id)}>
                  <td><strong>{p.name}</strong><span className="crew-muted">{p.role}</span></td>
                  <td>{p.profile.employee_id || <span className="crew-muted">–</span>}</td>
                  <td>{p.profile.designation || <span className="crew-muted">–</span>}</td>
                  <td>{p.profile.department || <span className="crew-muted">–</span>}</td>
                  <td>{p.profile.date_of_joining ? day(p.profile.date_of_joining, { day: "numeric", month: "short", year: "numeric" }) : <span className="crew-muted">–</span>}</td>
                  <td><span className="crew-meter is-inline"><span className="crew-meter-used" style={{ width: `${(done / own.length) * 100}%` }} /></span>
                    <span className="crew-muted"> {done}/{own.length}</span></td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </>
  );
}

function Quota({ person, types, onSave }) {
  const own = person.profile.leave_quota || {};
  const [draft, setDraft] = useState(Object.fromEntries(types.map((t) => [t.id, own[t.id] ?? ""])));
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const dirty = types.some((t) => String(draft[t.id] ?? "") !== String(own[t.id] ?? ""));
  async function save() {
    setBusy(true);
    setErr("");
    try { await onSave({ leave_quota: draft }); } catch (e) { setErr(e.message); } finally { setBusy(false); }
  }
  return (
    <section className="crew-card crew-section">
      <header className="crew-section-head"><h3>Leave quota for {person.name.split(" ")[0]}</h3>
        <span className="crew-muted">Leave empty to use the company quota</span></header>
      <div className="crew-form-grid is-quota">
        {types.map((t) => (
          <label key={t.id} className="crew-field">
            <span>{t.name}</span>
            <input type="number" min="0" max="366" step="0.5" value={draft[t.id]} placeholder={t.quota === null ? "No limit" : `${t.quota} (company)`}
              onChange={(e) => setDraft((d) => ({ ...d, [t.id]: e.target.value }))} />
          </label>
        ))}
      </div>
      {err && <p className="crew-form-error">{err}</p>}
      {dirty && <div className="crew-form-foot"><button type="button" className="btn btn-primary btn-sm" disabled={busy} onClick={save}>{busy ? "Saving…" : "Save quota"}</button></div>}
    </section>
  );
}

function AdminRequests({ me, toast, onChanged }) {
  const [status, setStatus] = useState("pending");
  const [rows, setRows] = useState(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState("");
  const load = useCallback(() => {
    setRows(null);
    return api.crewAdminRequests(null, null, status).then((d) => setRows(d.requests)).catch((e) => setErr(e.message));
  }, [status]);
  useEffect(() => { load(); }, [load]);

  async function act(r, what) {
    if (what === "cancel" && !window.confirm(`Cancel ${r.name}’s approved leave on ${span(r)}? The days stop being leave.`)) return;
    setBusy(r.id);
    try {
      if (what === "cancel") await api.crewCancel(r.id);
      else await api.crewDecide(r.id, what === "approve", "");
      toast?.("Done.");
      await load();
      await onChanged();
    } catch (e) {
      toast?.(e.message);
    } finally {
      setBusy("");
    }
  }

  return (
    <>
      <div className="crew-toolbar">
        <div className="crew-seg" role="radiogroup" aria-label="Status">
          {[["pending", "Waiting"], ["approved", "Approved"], ["rejected", "Declined"], ["cancelled", "Cancelled"], ["", "All"]].map(([v, label]) => (
            <button key={v} type="button" role="radio" aria-checked={status === v} className={status === v ? "is-on" : ""} onClick={() => setStatus(v)}>{label}</button>
          ))}
        </div>
      </div>
      {err && <p className="crew-form-error">{err}</p>}
      {!rows ? <Loader /> : rows.length === 0 ? <p className="crew-empty crew-card">No requests here.</p> : (
        <div className="crew-card crew-table-wrap">
          <table className="crew-table">
            <thead><tr><th>Name</th><th>When</th><th>Type</th><th>Days</th><th>Reason</th><th>Status</th><th /></tr></thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.id}>
                  <td><strong>{r.name}</strong><span className="crew-muted">to {approverNames(me, r, "and")}</span></td>
                  <td>{span(r)}</td>
                  <td>{typeName(me, r.type)}</td>
                  <td>{r.days}</td>
                  <td className="crew-cell-wrap">{r.reason || <span className="crew-muted">–</span>}{r.note && <span className="crew-muted">Note: {r.note}</span>}</td>
                  <td><StatusPill status={r.status} /></td>
                  <td className="crew-cell-actions">
                    {r.status === "pending" && r.user_id !== me.user_id && (
                      <>
                        <button type="button" className="btn btn-quiet btn-sm" disabled={busy === r.id} onClick={() => act(r, "reject")}>Decline</button>
                        <button type="button" className="btn btn-primary btn-sm" disabled={busy === r.id} onClick={() => act(r, "approve")}>Approve</button>
                      </>
                    )}
                    {r.status === "approved" && <button type="button" className="btn btn-quiet btn-sm" disabled={busy === r.id} onClick={() => act(r, "cancel")}>Cancel</button>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}

function AdminSettings({ me, toast, onChanged }) {
  const s = me.settings;
  const [types, setTypes] = useState(s.leave_types.map((t) => ({ ...t, quota: t.quota ?? "" })));
  const [offs, setOffs] = useState(new Set(s.weekly_off));
  const [start, setStart] = useState(s.year_start_month);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const setType = (i, k, v) => setTypes((ts) => ts.map((t, j) => (j === i ? { ...t, [k]: v } : t)));

  async function save() {
    setBusy(true);
    setErr("");
    try {
      await api.crewSaveSettings({
        leave_types: types.map((t) => ({ id: t.id, name: t.name, quota: t.quota === "" ? null : t.quota, half_day: t.half_day })),
        weekly_off: [...offs], year_start_month: Number(start),
      });
      toast?.("Leave policy saved.");
      await onChanged();
    } catch (e) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="crew-settings">
      <section className="crew-card crew-section">
        <header className="crew-section-head"><h3>Leave types</h3><span className="crew-muted">Days per leave year, for everyone (change one person’s in People)</span></header>
        <div className="crew-types">
          <div className="crew-type is-head"><span>Name</span><span>Days a year</span><span>Half days</span><span /></div>
          {types.map((t, i) => (
            <div key={t.id || `new${i}`} className="crew-type">
              <input type="text" value={t.name} onChange={(e) => setType(i, "name", e.target.value)} aria-label="Leave type name" placeholder="e.g. Comp off" />
              <input type="number" min="0" max="366" step="0.5" value={t.quota} placeholder="No limit" onChange={(e) => setType(i, "quota", e.target.value)} aria-label={`Days a year for ${t.name}`} />
              <label className="crew-check"><input type="checkbox" checked={t.half_day} onChange={(e) => setType(i, "half_day", e.target.checked)} /><span>Allowed</span></label>
              <button type="button" className="icon-btn" aria-label={`Remove ${t.name}`} title="Remove" onClick={() => setTypes((ts) => ts.filter((_, j) => j !== i))}><Icon name="trash" /></button>
            </div>
          ))}
          <button type="button" className="btn btn-quiet btn-sm crew-add" onClick={() => setTypes((ts) => [...ts, { id: "", name: "", quota: "", half_day: true }])}>
            <Icon name="plus" /><span>Add a leave type</span>
          </button>
        </div>
        <p className="crew-muted crew-hint">Removing a type keeps the requests already made with it; they just stop counting against a balance.</p>
      </section>
      <section className="crew-card crew-section">
        <header className="crew-section-head"><h3>Working week</h3><span className="crew-muted">Weekly offs aren’t counted as leave days</span></header>
        <div className="crew-days">
          {WEEKDAYS.map((w, i) => (
            <label key={w} className={`crew-day${offs.has(i) ? " is-off" : ""}`}>
              <input type="checkbox" checked={offs.has(i)} onChange={(e) => setOffs((o) => { const n = new Set(o); if (e.target.checked) n.add(i); else n.delete(i); return n; })} />
              <span>{w}</span>
            </label>
          ))}
          <span className="crew-muted">Ticked days are weekly offs</span>
        </div>
      </section>
      <section className="crew-card crew-section">
        <header className="crew-section-head"><h3>Leave year</h3><span className="crew-muted">Balances start again every year from this month</span></header>
        <label className="crew-field is-inline">
          <span>Starts in</span>
          <select value={start} onChange={(e) => setStart(e.target.value)}>
            {MONTHS.map((m, i) => <option key={m} value={i + 1}>{m}</option>)}
          </select>
        </label>
      </section>
      {err && <p className="crew-form-error" role="alert">{err}</p>}
      <div className="crew-form-foot is-page">
        <button type="button" className="btn btn-primary" disabled={busy} onClick={save}>{busy ? "Saving…" : "Save leave policy"}</button>
      </div>
    </div>
  );
}

const plural = (n, w) => `${n} ${w}${n === 1 ? "" : "s"}`;

function AdminHolidays({ toast, onUploadHolidays }) {
  const [list, setList] = useState(null);
  const [busy, setBusy] = useState(""); // "" | "reading" | "saving"
  const [review, setReview] = useState(null); // { file, found }: read but not saved yet, waiting for Confirm
  const [done, setDone] = useState(null); // what the last confirmed upload saved
  const [error, setError] = useState("");
  const year = new Date().getFullYear();
  const load = useCallback(() => {
    api.holidays(`${year}-01-01`, `${year + 1}-12-31`).then((d) => setList(d.holidays)).catch(() => setList([]));
  }, [year]);
  useEffect(() => { load(); }, [load]);
  const t = todayIso();

  async function pick(e) { // read the file only; nothing is saved until Confirm
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file || !onUploadHolidays) return;
    setBusy("reading"); setError(""); setDone(null);
    try { setReview({ file, found: await onUploadHolidays(file, true) }); }
    catch (e2) { setError(e2.message); }
    finally { setBusy(""); }
  }

  async function confirm() {
    setBusy("saving"); setError("");
    try {
      const res = await onUploadHolidays(review.file);
      setDone({ name: review.file.name, count: res.count, years: res.years });
      setReview(null);
      load();
      toast?.("Holiday list uploaded successfully");
    } catch (e2) { setError(e2.message); }
    finally { setBusy(""); }
  }

  return (
    <div className="crew-cols is-2">
      <section className="crew-card crew-section">
        <header className="crew-section-head"><h3>Holiday list</h3></header>
        <p className="crew-muted">Upload the year’s holiday list (PDF, Excel or CSV). Holidays aren’t counted as leave days, and EODs skip them.</p>

        {review ? (
          <div className="hol-review" role="region" aria-label="Check the holiday list">
            <div className="hol-review-head">
              <Icon name="clip" />
              <div>
                <strong>{review.file.name}</strong>
                <span>{plural(review.found.count, "holiday")} found for {review.found.years.join(", ")}</span>
              </div>
            </div>
            <ul className="crew-list hol-review-list">
              {review.found.holidays.map((h) => (
                <li key={h.date}>
                  <span className="crew-list-main">{h.name}</span>
                  <span className="crew-list-sub">{day(h.date, { day: "numeric", month: "short", year: "numeric", weekday: "short" })}</span>
                </li>
              ))}
            </ul>
            <p className="crew-muted">Confirming replaces the holidays already saved for {review.found.years.join(", ")}.</p>
            <div className="hol-review-bar">
              <button type="button" className="btn btn-primary" disabled={Boolean(busy)} onClick={confirm}>
                <Icon name="check" /><span>{busy === "saving" ? "Saving…" : "Confirm & upload"}</span>
              </button>
              <button type="button" className="btn btn-quiet" disabled={Boolean(busy)} onClick={() => setReview(null)}>Cancel</button>
            </div>
          </div>
        ) : (
          <label className={`btn btn-quiet crew-upload${busy ? " is-busy" : ""}`}>
            <Icon name="clip" /><span>{busy === "reading" ? "Reading the file…" : done ? "Upload another list" : "Upload holiday list"}</span>
            <input type="file" accept=".pdf,.xlsx,.csv" onChange={pick} disabled={Boolean(busy) || !onUploadHolidays} hidden />
          </label>
        )}
        {done && !review && (
          <p className="hol-done" role="status">
            <Icon name="check" />
            <span><strong>File uploaded successfully.</strong> {plural(done.count, "holiday")} saved for {done.years.join(", ")} from {done.name}.</span>
          </p>
        )}
        {error && <p className="hol-error" role="alert">{error}</p>}

        {!review && <h4 className="hol-list-title">Saved holidays</h4>}
        {review ? null : !list ? <Loader /> : list.length === 0 ? <p className="crew-empty">No holidays loaded.</p> : (
          <ul className="crew-list crew-hol-list">
            {list.map((h) => (
              <li key={h.date} className={h.date < t ? "is-past" : ""}>
                <span className="crew-date"><b>{new Date(`${h.date}T12:00:00`).getDate()}</b>{day(h.date, { month: "short" })}</span>
                <span className="crew-list-main">{h.name}</span><span className="crew-list-sub">{day(h.date, { weekday: "long", year: "numeric" })}</span>
              </li>
            ))}
          </ul>
        )}
      </section>
      <section className="crew-card crew-section">
        <header className="crew-section-head"><h3>Leave report</h3></header>
        <p className="crew-muted">Everyone’s quota, used and waiting days for each leave type in the current leave year, as a spreadsheet (CSV).</p>
        <a className="btn btn-primary crew-download" href={api.crewReportUrl()} download><Icon name="download" /><span>Download leave report</span></a>
      </section>
    </div>
  );
}
