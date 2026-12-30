"use client";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Icon from "./Icon";
import Loader from "./Loader";
import { Balances, StatusPill, approverNames, day, initials, span, typeName } from "./Crew";
import { api } from "@/lib/api";
import { todayIso } from "@/lib/utils";
import { useLive } from "@/lib/useLive";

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
        {(section.id === "job" || section.id === "official") && !fields.some(canEdit) && <span className="crew-lock"><Icon name="lock" />Kept by HR</span>}
        {(section.id === "bank" || section.id === "identity") && <span className="crew-lock"><Icon name="lock" />Only you and HR see this</span>}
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

function ProfileSections({ meta, profile, canEdit, onSave, only }) {
  return meta.sections.filter((s) => !only || only.includes(s.id)).map((s) => (
    <Section key={s.id} section={s} fields={meta.fields.filter((f) => f.section === s.id)} profile={profile}
      canEdit={canEdit} onSave={onSave} />
  ));
}

// ---------- photo ----------
/** Someone's round avatar: their photo when they have one (photo = its version), else their initials. */
export function Face({ id, name, photo, size, children }) {
  const src = api.crewPhotoUrl(id, photo);
  return (
    <span className={`crew-avatar${size ? ` is-${size}` : ""}${src ? " has-photo" : ""}`}>
      {src ? <img src={src} alt="" loading="lazy" /> : initials(name)}
      {children}
    </span>
  );
}

const PHOTO_PX = 400;
/** A picked image as a centred square JPEG, PHOTO_PX wide, as a data: URL (small enough to store). */
function squarePhoto(file) {
  return new Promise((resolve, reject) => {
    if (!/^image\/(jpeg|png|webp|heic|heif|gif|bmp)$/i.test(file.type || "")) { reject(new Error("Choose a picture: JPEG, PNG or WebP.")); return; }
    if (file.size > 15 * 1024 * 1024) { reject(new Error("That picture is over 15 MB: choose a smaller one.")); return; }
    const url = URL.createObjectURL(file);
    const img = new Image();
    img.onload = () => {
      const side = Math.min(img.naturalWidth, img.naturalHeight);
      const out = Math.min(PHOTO_PX, side);
      const canvas = document.createElement("canvas");
      canvas.width = canvas.height = out;
      const ctx = canvas.getContext("2d");
      ctx.fillStyle = "#fff"; // a transparent PNG gets a white background, not black
      ctx.fillRect(0, 0, out, out);
      ctx.drawImage(img, (img.naturalWidth - side) / 2, (img.naturalHeight - side) / 2, side, side, 0, 0, out, out);
      URL.revokeObjectURL(url);
      resolve(canvas.toDataURL("image/jpeg", 0.86));
    };
    img.onerror = () => { URL.revokeObjectURL(url); reject(new Error("That picture could not be opened.")); };
    img.src = url;
  });
}

/** The big avatar on an ID card, with a camera button to upload (or change) the photo, and Remove. */
function PhotoEdit({ id, name, photo, upload, remove, onChanged, toast }) {
  const input = useRef(null);
  const [busy, setBusy] = useState(false);
  async function pick(e) {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    setBusy(true);
    try {
      await upload(await squarePhoto(file));
      await onChanged?.();
      toast?.("Photo updated.");
    } catch (err) {
      toast?.(err.message);
    } finally {
      setBusy(false);
    }
  }
  async function drop() {
    setBusy(true);
    try { await remove(); await onChanged?.(); toast?.("Photo removed."); } catch (err) { toast?.(err.message); } finally { setBusy(false); }
  }
  return (
    <div className="crew-photo">
      <button type="button" className="crew-photo-btn" onClick={() => input.current?.click()} disabled={busy}
        title={photo ? "Change photo" : "Upload a photo"} aria-label={photo ? "Change photo" : "Upload a photo"}>
        <Face id={id} name={name} photo={photo} size="lg" />
        <span className="crew-photo-cam">{busy ? <span className="crew-photo-spin" /> : <Icon name="camera" />}</span>
      </button>
      <input ref={input} type="file" accept="image/*" hidden onChange={pick} />
      {photo && remove && <button type="button" className="link crew-photo-remove" onClick={drop} disabled={busy}>Remove</button>}
      {!photo && <span className="crew-photo-hint">Add photo</span>}
    </div>
  );
}

// ---------- lists in a profile: assets (kept by HR), previous jobs and dependents (the person's own) ----------
const fmtDay = (iso) => (iso ? day(iso, { day: "numeric", month: "short", year: "numeric" }) : "");

/** One field of a list row in the form. f: { key, label, kind: text|date|email|phone|long|select, options, placeholder } */
function RowInput({ f, value, onChange }) {
  if (f.kind === "select") {
    return (
      <select value={value} onChange={(e) => onChange(e.target.value)}>
        <option value="">Choose</option>
        {f.options.map((o) => <option key={o}>{o}</option>)}
      </select>
    );
  }
  if (f.kind === "long") return <textarea rows={2} value={value} maxLength={500} placeholder={f.placeholder} onChange={(e) => onChange(e.target.value)} />;
  const type = { date: "date", email: "email", phone: "tel" }[f.kind] || "text";
  return <input type={type} value={value} maxLength={160} placeholder={f.placeholder} onChange={(e) => onChange(e.target.value)} />;
}

/** A section that is a list (assets, jobs, dependents): view as a table or as cards, edit as a stack of rows.
 * groups: [[heading or "", [field...]]...] lays a row's fields out in the form; view(items) draws the read view. */
function ListSection({ title, noun, items, groups, max, canEdit, lock, empty, note, onSave, view }) {
  const list = items || [];
  const blank = () => Object.fromEntries(groups.flatMap(([, fs]) => fs).map((f) => [f.key, ""]));
  const [rows, setRows] = useState(null);
  const [err, setErr] = useState("");
  const [saving, setSaving] = useState(false);
  const set = (i, k, v) => setRows((r) => r.map((x, j) => (j === i ? { ...x, [k]: v } : x)));

  async function save(e) {
    e.preventDefault();
    setErr("");
    setSaving(true);
    try {
      await onSave(rows.filter((r) => Object.entries(r).some(([k, v]) => k !== "id" && v)));
      setRows(null);
    } catch (e2) {
      setErr(e2.message);
    } finally {
      setSaving(false);
    }
  }

  return (
    <section className="crew-card crew-section">
      <header className="crew-section-head">
        <h3>{title}</h3>
        {lock && <span className="crew-lock"><Icon name="lock" />{lock}</span>}
        <span className="crew-gap" />
        {canEdit && !rows && (
          <button type="button" className="btn btn-quiet btn-sm" onClick={() => { setErr(""); setRows(list.length ? list.map((a) => ({ ...blank(), ...a })) : [blank()]); }}>
            <Icon name="pencil" /><span>{list.length ? "Edit" : `Add ${noun}`}</span>
          </button>
        )}
      </header>
      {note && <p className="crew-muted crew-list-note">{note}</p>}
      {rows ? (
        <form className="crew-form" onSubmit={save}>
          <div className="crew-list-edit">
            {rows.map((a, i) => (
              <fieldset key={a.id || i} className="crew-list-row">
                <legend>{noun[0].toUpperCase() + noun.slice(1)} {i + 1}</legend>
                <button type="button" className="icon-btn crew-list-del" aria-label={`Remove ${noun} ${i + 1}`} title="Remove"
                  onClick={() => setRows((r) => r.filter((_, j) => j !== i))}><Icon name="trash" /></button>
                {groups.map(([head, fs]) => (
                  <div key={head || "main"} className="crew-list-group">
                    {head && <h4>{head}</h4>}
                    <div className="crew-form-grid">
                      {fs.map((f) => (
                        <label key={f.key} className={`crew-field${f.kind === "long" ? " is-wide" : ""}`}>
                          <span>{f.label}{f.optional && <em> (optional)</em>}</span>
                          <RowInput f={f} value={a[f.key] || ""} onChange={(v) => set(i, f.key, v)} />
                        </label>
                      ))}
                    </div>
                  </div>
                ))}
              </fieldset>
            ))}
          </div>
          {rows.length < max && (
            <button type="button" className="btn btn-quiet btn-sm crew-asset-add" onClick={() => setRows((r) => [...r, blank()])}>
              <Icon name="plus" /><span>Add another</span>
            </button>
          )}
          {err && <p className="crew-form-error" role="alert">{err}</p>}
          <div className="crew-form-foot">
            <button type="button" className="btn btn-quiet btn-sm" onClick={() => setRows(null)} disabled={saving}>Cancel</button>
            <button type="submit" className="btn btn-primary btn-sm" disabled={saving}>{saving ? "Saving…" : "Save"}</button>
          </div>
        </form>
      ) : list.length === 0 ? <p className="crew-empty">{empty}</p> : view(list)}
    </section>
  );
}

function Assets({ items, meta, canEdit, onSave }) {
  return (
    <ListSection title="Assets issued" noun="asset" items={items} max={40} canEdit={canEdit} onSave={onSave}
      lock={canEdit ? null : "Kept by HR"} empty={canEdit ? "No assets recorded yet." : "No assets recorded yet. HR adds what the company gives you here."}
      groups={[["", [
        { key: "name", label: "Asset name", placeholder: "e.g. Dell Latitude 5440" },
        { key: "type", label: "Asset type", kind: "select", options: meta.asset_types },
        { key: "serial", label: "Serial number" },
        { key: "issued", label: "Date of issue", kind: "date" },
        { key: "condition", label: "Condition", kind: "select", options: meta.asset_conditions },
      ]]]}
      view={(list) => (
        <div className="crew-table-wrap">
          <table className="crew-table">
            <thead><tr><th>Asset</th><th>Type</th><th>Serial number</th><th>Issued</th><th>Condition</th></tr></thead>
            <tbody>
              {list.map((a, i) => (
                <tr key={i}>
                  <td><strong>{a.name}</strong></td><td>{a.type}</td><td>{a.serial || "—"}</td><td>{fmtDay(a.issued) || "—"}</td>
                  <td>{a.condition ? <span className={`crew-pill ${a.condition === "Brand new" ? "is-approved" : "is-pending"}`}>{a.condition}</span> : "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )} />
  );
}

function PreviousJobs({ items, canEdit, onSave }) {
  return (
    <ListSection title="Previous employment" noun="company" items={items} max={3} canEdit={canEdit} onSave={onSave}
      empty="Nothing added yet. Add up to your last three companies."
      note="Uploading documents (experience and relieving letters) comes once file storage is set up."
      groups={[
        ["", [
          { key: "company", label: "Company name" },
          { key: "designation", label: "Designation" },
          { key: "department", label: "Department" },
          { key: "from", label: "From", kind: "date" },
          { key: "to", label: "To", kind: "date" },
          { key: "ctc", label: "CTC in this company", optional: true, placeholder: "e.g. ₹6,00,000 a year" },
          { key: "reason", label: "Reason for leaving", kind: "long" },
        ]],
        ["Reference", [
          { key: "ref_name", label: "Name" },
          { key: "ref_designation", label: "Designation" },
          { key: "ref_email", label: "Email", kind: "email" },
          { key: "ref_phone", label: "Phone number", kind: "phone", optional: true },
        ]],
      ]}
      view={(list) => (
        <div className="crew-jobs">
          {list.map((j) => (
            <article key={j.id} className="crew-job">
              <header>
                <span className="crew-job-icon"><Icon name="briefcase" /></span>
                <div>
                  <strong>{j.company}</strong>
                  <span className="crew-muted">{[j.designation, j.department].filter(Boolean).join(" · ")}</span>
                </div>
                <span className="crew-job-dates">{[fmtDay(j.from), fmtDay(j.to)].filter(Boolean).join(" – ")}</span>
              </header>
              <dl className="crew-dl">
                {j.reason && <div className="is-wide"><dt>Reason for leaving</dt><dd>{j.reason}</dd></div>}
                {j.ctc && <div><dt>CTC</dt><dd>{j.ctc}</dd></div>}
                {(j.ref_name || j.ref_email || j.ref_phone) && (
                  <div className="is-wide"><dt>Reference</dt>
                    <dd>{[j.ref_name, j.ref_designation].filter(Boolean).join(", ")}
                      {j.ref_email && <> · <a href={`mailto:${j.ref_email}`}>{j.ref_email}</a></>}{j.ref_phone && ` · ${j.ref_phone}`}</dd>
                  </div>
                )}
              </dl>
            </article>
          ))}
        </div>
      )} />
  );
}

function Dependents({ items, meta, canEdit, onSave }) {
  return (
    <ListSection title="Dependents" noun="dependent" items={items} max={8} canEdit={canEdit} onSave={onSave}
      empty="No dependents added. Add the family members your insurance covers."
      groups={[["", [
        { key: "name", label: "Name" },
        { key: "relation", label: "Relationship", kind: "select", options: meta.relations },
        { key: "dob", label: "Date of birth", kind: "date" },
        { key: "gender", label: "Gender", kind: "select", options: ["Female", "Male", "Other"] },
      ]]]}
      view={(list) => (
        <div className="crew-table-wrap">
          <table className="crew-table">
            <thead><tr><th>Name</th><th>Relationship</th><th>Date of birth</th><th>Gender</th></tr></thead>
            <tbody>
              {list.map((d, i) => (
                <tr key={i}><td><strong>{d.name}</strong></td><td>{d.relation}</td><td>{fmtDay(d.dob) || "—"}</td><td>{d.gender || "—"}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
      )} />
  );
}

/** Upload the insurance policy: it is read for its details (not kept), and the person confirms what to save. */
function PolicyReader({ meta, profile, onSave, toast }) {
  const input = useRef(null);
  const [busy, setBusy] = useState(false);
  const [found, setFound] = useState(null); // { fields, dependents, file }
  const [err, setErr] = useState("");
  const label = (k) => meta.fields.find((f) => f.key === k)?.label || k;
  const shownVal = (k, v) => (meta.fields.find((f) => f.key === k)?.kind === "date" ? fmtDay(v) : v);

  async function pick(e) {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    setErr("");
    setFound(null);
    setBusy(true);
    try {
      const r = await api.crewReadPolicy(file);
      if (!Object.keys(r.fields).length && !r.dependents.length) setErr("Nothing could be read from that document. Fill the details in by hand.");
      else setFound({ ...r, file: file.name });
    } catch (e2) {
      setErr(e2.message);
    } finally {
      setBusy(false);
    }
  }
  async function use() {
    setBusy(true);
    try {
      const changes = { ...found.fields };
      if (found.dependents.length && !(profile.dependents || []).length) changes.dependents = found.dependents;
      await onSave(changes);
      toast?.("Insurance details saved.");
      setFound(null);
    } catch (e2) {
      setErr(e2.message);
    } finally {
      setBusy(false);
    }
  }
  const keepDeps = found && found.dependents.length && !(profile.dependents || []).length;
  return (
    <section className="crew-card crew-section crew-policy">
      <header className="crew-section-head">
        <h3>Fill in from your policy</h3>
        <span className="crew-gap" />
        <button type="button" className="btn btn-quiet btn-sm" onClick={() => input.current?.click()} disabled={busy}>
          <Icon name="clip" /><span>{busy && !found ? "Reading…" : "Upload policy"}</span>
        </button>
        <input ref={input} type="file" accept=".pdf,.jpg,.jpeg,.png,application/pdf,image/jpeg,image/png" hidden onChange={pick} />
      </header>
      <p className="crew-muted crew-list-note">Upload your policy schedule or e-card (PDF, JPG or PNG). ArmSpace reads the policy number, cover, dates,
        nominee and the people covered, and you check them before saving. The file itself isn't kept.</p>
      {busy && !found && <Loader label="Reading your policy…" />}
      {err && <p className="crew-form-error" role="alert">{err}</p>}
      {found && (
        <div className="crew-found">
          <p><strong>Found in {found.file}:</strong></p>
          <dl className="crew-dl">
            {Object.entries(found.fields).map(([k, v]) => (
              <div key={k}><dt>{label(k)}</dt><dd>{shownVal(k, v)}
                {profile[k] && profile[k] !== v && <span className="crew-muted"> (was {shownVal(k, profile[k])})</span>}</dd></div>
            ))}
            {found.dependents.length > 0 && (
              <div className="is-wide"><dt>People covered</dt>
                <dd>{found.dependents.map((d) => `${d.name} (${d.relation})`).join(", ")}
                  {!keepDeps && <span className="crew-muted"> (not saved: you already have dependents listed)</span>}</dd></div>
            )}
          </dl>
          <div className="crew-form-foot">
            <button type="button" className="btn btn-quiet btn-sm" onClick={() => setFound(null)} disabled={busy}>Discard</button>
            <button type="button" className="btn btn-primary btn-sm" onClick={use} disabled={busy}>{busy ? "Saving…" : "Save these details"}</button>
          </div>
        </div>
      )}
    </section>
  );
}

// ---------- Learning & development: trainings and courses (the person's own list) ----------
const PLATFORMS = ["Coursera", "Udemy", "LinkedIn Learning", "NISM", "NSE Academy", "edX", "YouTube", "In-house (Armstrong)"];
const NO_TRAINING = { name: "", platform: "", from: "", to: "", mode: "", fee: "", amount: "" };
const rupees = (n) => `₹${Number(n).toLocaleString("en-IN", { maximumFractionDigits: 2 })}`;

/** Days from `from` to `to`, both counted. */
function spanDays(from, to) {
  if (!from || !to || to < from) return 0;
  return Math.round((Date.parse(`${to}T12:00:00`) - Date.parse(`${from}T12:00:00`)) / 86400000) + 1;
}
/** How long a training ran, from its dates: "1 day", "3 weeks 2 days", "2 months 5 days". */
export function duration(from, to) {
  const n = spanDays(from, to);
  if (!n) return "";
  const plural = (k, w) => `${k} ${w}${k === 1 ? "" : "s"}`;
  if (n < 7) return plural(n, "day");
  if (n < 60) return [plural(Math.floor(n / 7), "week"), n % 7 ? plural(n % 7, "day") : ""].filter(Boolean).join(" ");
  const a = new Date(`${from}T12:00:00`), b = new Date(`${to}T12:00:00`);
  b.setDate(b.getDate() + 1); // the last day counts
  let months = (b.getFullYear() - a.getFullYear()) * 12 + b.getMonth() - a.getMonth();
  const anchor = new Date(a); anchor.setMonth(a.getMonth() + months);
  if (anchor > b) { months -= 1; anchor.setMonth(a.getMonth() + months); }
  const rest = Math.round((b - anchor) / 86400000);
  const years = Math.floor(months / 12), m = months % 12;
  return [years ? plural(years, "year") : "", m ? plural(m, "month") : "", rest ? plural(rest, "day") : ""].filter(Boolean).join(" ");
}

function TrainingForm({ start, meta, onCancel, onSave }) {
  const [t, setT] = useState({ ...NO_TRAINING, ...start });
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const set = (k, v) => setT((x) => ({ ...x, [k]: v, ...(k === "fee" && v !== "Paid" ? { amount: "" } : {}) }));
  const len = duration(t.from, t.to);
  async function submit(e) {
    e.preventDefault();
    if (!t.name.trim()) { setErr("Enter the training's name."); return; }
    if (t.from && t.to && t.to < t.from) { setErr("The end date is before the start date."); return; }
    if (t.fee === "Paid" && !String(t.amount).trim()) { setErr("Enter the amount paid."); return; }
    setErr("");
    setBusy(true);
    try { await onSave(t); } catch (e2) { setErr(e2.message); setBusy(false); }
  }
  return (
    <form className="crew-card crew-section crew-train-form" onSubmit={submit}>
      <header className="crew-section-head"><h3>{start?.id ? "Edit training" : "Add a training"}</h3></header>
      <div className="crew-form-grid">
        <label className="crew-field is-wide"><span>Training or course name</span>
          <input type="text" value={t.name} maxLength={160} autoFocus placeholder="e.g. NISM Series V-A: Mutual Fund Distributors" onChange={(e) => set("name", e.target.value)} /></label>
        <label className="crew-field"><span>Platform / institute</span>
          <input type="text" value={t.platform} maxLength={160} list="crew-platforms" placeholder="e.g. Coursera" onChange={(e) => set("platform", e.target.value)} />
          <datalist id="crew-platforms">{PLATFORMS.map((p) => <option key={p} value={p} />)}</datalist></label>
        <label className="crew-field"><span>Mode</span>
          <select value={t.mode} onChange={(e) => set("mode", e.target.value)}>
            <option value="">Choose</option>{meta.training_modes.map((m) => <option key={m}>{m}</option>)}
          </select></label>
        <label className="crew-field"><span>From</span>
          <input type="date" value={t.from} onChange={(e) => set("from", e.target.value)} /></label>
        <label className="crew-field"><span>To</span>
          <input type="date" value={t.to} min={t.from || undefined} onChange={(e) => set("to", e.target.value)} /></label>
        <div className="crew-field"><span>Duration</span>
          <output className={`crew-train-len${len ? "" : " is-empty"}`}>{len || "Worked out from the dates"}</output></div>
        <label className="crew-field"><span>Fee</span>
          <select value={t.fee} onChange={(e) => set("fee", e.target.value)}>
            <option value="">Choose</option>{meta.training_fees.map((m) => <option key={m}>{m}</option>)}
          </select></label>
        {t.fee === "Paid" && (
          <label className="crew-field"><span>Amount paid (₹)</span>
            <input type="text" inputMode="decimal" value={t.amount} maxLength={14} placeholder="e.g. 4999" onChange={(e) => set("amount", e.target.value)} /></label>
        )}
        <div className="crew-field is-wide"><span>Completion certificate <em>(optional)</em></span>
          <p className="crew-muted crew-train-cert">Uploading the certificate comes once file storage is set up.</p></div>
      </div>
      {err && <p className="crew-form-error" role="alert">{err}</p>}
      <div className="crew-form-foot">
        <button type="button" className="btn btn-quiet btn-sm" onClick={onCancel} disabled={busy}>Cancel</button>
        <button type="submit" className="btn btn-primary btn-sm" disabled={busy}>{busy ? "Saving…" : start?.id ? "Save" : "Add training"}</button>
      </div>
    </form>
  );
}

/** The Learning & development page: a + to add a training, then a card for each one, newest first. */
export function Learning({ me, onSaved, toast }) {
  const list = me.profile.trainings || [];
  const [editing, setEditing] = useState(null); // "new" | a training's id
  async function store(trainings, msg) {
    await api.crewSaveProfile({ trainings });
    await onSaved();
    toast?.(msg);
  }
  async function save(t) {
    const next = t.id ? list.map((x) => (x.id === t.id ? t : x)) : [t, ...list];
    await store(next, t.id ? "Training saved." : "Training added.");
    setEditing(null);
  }
  async function remove(t) {
    if (!window.confirm(`Remove "${t.name}"?`)) return;
    try { await store(list.filter((x) => x.id !== t.id), "Training removed."); } catch (e) { toast?.(e.message); }
  }
  const days = list.reduce((n, t) => n + spanDays(t.from, t.to), 0);
  const spent = list.reduce((n, t) => n + (t.fee === "Paid" ? Number(t.amount) || 0 : 0), 0);

  return (
    <div className="crew-learning">
      <div className="crew-train-bar">
        <div className="crew-train-stats">
          <span><strong>{list.length}</strong> {list.length === 1 ? "training" : "trainings"}</span>
          {days > 0 && <span><strong>{days}</strong> {days === 1 ? "day" : "days"} of learning</span>}
          {spent > 0 && <span><strong>{rupees(spent)}</strong> spent</span>}
        </div>
        {editing !== "new" && (
          <button type="button" className="btn btn-primary btn-sm crew-train-add" onClick={() => setEditing("new")}>
            <Icon name="plus" /><span>Add training</span>
          </button>
        )}
      </div>
      {editing === "new" && <TrainingForm meta={me} onCancel={() => setEditing(null)} onSave={save} />}
      {list.length === 0 && editing !== "new" && (
        <button type="button" className="crew-card crew-train-empty" onClick={() => setEditing("new")}>
          <span className="crew-soon-icon"><Icon name="book" weight="duotone" /></span>
          <strong>No trainings yet</strong>
          <span className="crew-muted">Press + to add a course, workshop or certification you have done.</span>
        </button>
      )}
      <div className="crew-trainings">
        {list.map((t) => (editing === t.id
          ? <TrainingForm key={t.id} start={t} meta={me} onCancel={() => setEditing(null)} onSave={save} />
          : (
            <article key={t.id} className="crew-card crew-train">
              <span className="crew-job-icon"><Icon name="book" /></span>
              <div className="crew-train-main">
                <strong>{t.name}</strong>
                <span className="crew-muted">{[t.platform, t.mode].filter(Boolean).join(" · ")}</span>
                <span className="crew-train-meta">
                  {(t.from || t.to) && <span>{[fmtDay(t.from), fmtDay(t.to)].filter(Boolean).join(" – ")}</span>}
                  {duration(t.from, t.to) && <span className="crew-pill is-approved">{duration(t.from, t.to)}</span>}
                  {t.fee && <span className={`crew-pill ${t.fee === "Paid" ? "is-pending" : "is-cancelled"}`}>{t.fee === "Paid" ? `Paid ${rupees(t.amount)}` : "Free"}</span>}
                </span>
              </div>
              <div className="crew-train-actions">
                <button type="button" className="icon-btn" aria-label={`Edit ${t.name}`} title="Edit" onClick={() => setEditing(t.id)}><Icon name="pencil" /></button>
                <button type="button" className="icon-btn" aria-label={`Remove ${t.name}`} title="Remove" onClick={() => remove(t)}><Icon name="trash" /></button>
              </div>
            </article>
          )))}
      </div>
    </div>
  );
}

// ---------- Exit & separation (HR only): who is leaving, and each one's dates ----------
const EXIT_KEYS = ["resignation_date", "exit_reason", "notice_period", "last_working_date", "exit_interview_date", "fnf_date"];
/** Where a separation stands, from its dates. */
function exitStage(p, today) {
  if (p.fnf_date && p.fnf_date <= today) return ["Settled", "is-cancelled"];
  if (p.last_working_date && p.last_working_date < today) return ["F&F pending", "is-rejected"];
  if (p.resignation_date || p.last_working_date) return ["Serving notice", "is-pending"];
  return ["Started", "is-pending"];
}

export function Separation({ me, toast, onChanged, rev }) {
  const [data, err, load] = useLive("crew:admin", api.crewAdminPeople, rev);
  const [open, setOpen] = useState(null); // a person's id
  const [pick, setPick] = useState("");

  if (err) return <p className="crew-form-error">{err}</p>;
  if (!data) return <Loader label="Loading people…" />;
  const today = todayIso();
  const leaving = data.people.filter((p) => EXIT_KEYS.some((k) => p.profile[k]))
    .sort((a, b) => (b.profile.last_working_date || b.profile.resignation_date || "").localeCompare(a.profile.last_working_date || a.profile.resignation_date || ""));
  const person = data.people.find((p) => p.id === open);

  async function save(changes) {
    await api.crewAdminSave(open, changes);
    toast?.("Saved.");
    await load();
    if (open === me.user_id) await onChanged?.();
  }

  if (person) {
    const p = person.profile;
    return (
      <div className="crew-admin-person">
        <button type="button" className="btn btn-quiet btn-sm" onClick={() => setOpen(null)}><Icon name="back" /><span>All separations</span></button>
        <section className="crew-card crew-id">
          <Face id={person.id} name={person.name} photo={person.photo} size="lg" />
          <div className="crew-id-text">
            <h2>{person.name}</h2>
            <p>{[p.designation, person.role, p.department].filter(Boolean).join(" · ")}</p>
            <p className="crew-muted">{person.id}{p.date_of_joining ? ` · joined ${fmtDay(p.date_of_joining)}` : ""}</p>
          </div>
          {EXIT_KEYS.some((k) => p[k]) && <span className={`crew-pill ${exitStage(p, today)[1]}`}>{exitStage(p, today)[0]}</span>}
        </section>
        <p className="crew-note"><Icon name="lock" />Only HR sees this. {person.name.split(" ")[0]} doesn't see these details in Crew.</p>
        <ProfileSections meta={data} profile={p} canEdit={() => true} onSave={save} only={["exit"]} />
      </div>
    );
  }

  return (
    <div className="crew-exit">
      <p className="crew-note"><Icon name="lock" />Only HR sees this page. People don't see their own separation details.</p>
      <div className="crew-toolbar">
        <select value={pick} onChange={(e) => setPick(e.target.value)} aria-label="Person">
          <option value="">Choose a person…</option>
          {data.people.filter((p) => !leaving.includes(p)).map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
        </select>
        <button type="button" className="btn btn-primary btn-sm" disabled={!pick} onClick={() => { setOpen(pick); setPick(""); }}>
          <Icon name="plus" /><span>Record a separation</span>
        </button>
      </div>
      {leaving.length === 0 ? <p className="crew-empty">No separations recorded.</p> : (
        <div className="crew-card crew-table-wrap">
          <table className="crew-table is-clickable">
            <thead><tr><th>Name</th><th>Resigned</th><th>Notice</th><th>Last working day</th><th>Exit interview</th><th>F&F settlement</th><th>Stage</th></tr></thead>
            <tbody>
              {leaving.map((x) => {
                const p = x.profile;
                const [stage, cls] = exitStage(p, today);
                return (
                  <tr key={x.id} tabIndex={0} onClick={() => setOpen(x.id)} onKeyDown={(e) => e.key === "Enter" && setOpen(x.id)}>
                    <td><strong>{x.name}</strong><br /><span className="crew-muted">{p.designation || x.role}</span></td>
                    <td>{fmtDay(p.resignation_date) || "—"}</td><td>{p.notice_period || "—"}</td>
                    <td>{fmtDay(p.last_working_date) || "—"}</td><td>{fmtDay(p.exit_interview_date) || "—"}</td>
                    <td>{fmtDay(p.fnf_date) || "—"}</td><td><span className={`crew-pill ${cls}`}>{stage}</span></td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

// ---------- Policies: HR uploads them (+), everyone opens them and says they have read them ----------
const fileSize = (n) => (n >= 1048576 ? `${(n / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`);
const NO_POLICY = { title: "", category: "", effective: "", note: "" };

function PolicyForm({ categories, onCancel, onAdded }) {
  const [meta, setMeta] = useState(NO_POLICY);
  const [file, setFile] = useState(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const set = (k, v) => setMeta((m) => ({ ...m, [k]: v }));
  function choose(f) {
    setFile(f || null);
    if (f && !meta.title) set("title", f.name.replace(/\.[^.]+$/, "").replace(/[_-]+/g, " ").trim());
  }
  async function submit(e) {
    e.preventDefault();
    if (!file) { setErr("Choose the policy file."); return; }
    if (!meta.title.trim()) { setErr("Give the policy a title."); return; }
    if (!meta.category) { setErr("Choose a category."); return; }
    setErr("");
    setBusy(true);
    try { await onAdded(await api.crewAddPolicy(file, meta)); } catch (e2) { setErr(e2.message); setBusy(false); }
  }
  return (
    <form className="crew-card crew-section crew-train-form" onSubmit={submit}>
      <header className="crew-section-head"><h3>Add a policy</h3></header>
      <label className={`crew-drop${file ? " has-file" : ""}`}>
        <input type="file" accept=".pdf,.doc,.docx,application/pdf" onChange={(e) => choose(e.target.files?.[0])} />
        <Icon name={file ? "check" : "clip"} />
        <span>{file ? <><strong>{file.name}</strong> · {fileSize(file.size)}</> : <>Choose the policy file <em>(PDF or Word, up to 4 MB)</em></>}</span>
      </label>
      <div className="crew-form-grid">
        <label className="crew-field is-wide"><span>Title</span>
          <input type="text" value={meta.title} maxLength={160} placeholder="e.g. Leave Policy 2027" onChange={(e) => set("title", e.target.value)} /></label>
        <label className="crew-field"><span>Category</span>
          <select value={meta.category} onChange={(e) => set("category", e.target.value)}>
            <option value="">Choose</option>{categories.map((c) => <option key={c}>{c}</option>)}
          </select></label>
        <label className="crew-field"><span>Effective from <em>(optional)</em></span>
          <input type="date" value={meta.effective} onChange={(e) => set("effective", e.target.value)} /></label>
        <label className="crew-field is-wide"><span>What it covers <em>(optional)</em></span>
          <input type="text" value={meta.note} maxLength={300} placeholder="One line for the list, e.g. Leave types, quotas and how to apply" onChange={(e) => set("note", e.target.value)} /></label>
      </div>
      {err && <p className="crew-form-error" role="alert">{err}</p>}
      <div className="crew-form-foot">
        <button type="button" className="btn btn-quiet btn-sm" onClick={onCancel} disabled={busy}>Cancel</button>
        <button type="submit" className="btn btn-primary btn-sm" disabled={busy}>{busy ? "Uploading…" : "Upload policy"}</button>
      </div>
    </form>
  );
}

export function Policies({ toast, rev }) {
  const [data, err, load] = useLive("crew:policies", api.crewPolicies, rev);
  const [adding, setAdding] = useState(false);
  const [cat, setCat] = useState("");
  const [q, setQ] = useState("");

  if (err) return <p className="crew-form-error">{err}</p>;
  if (!data) return <Loader label="Loading policies…" />;
  const hr = data.is_hr;
  const unread = data.policies.filter((p) => !p.read_on).length;
  const shown = data.policies.filter((p) => (!cat || p.category === cat) &&
    (!q || [p.title, p.note, p.category].some((v) => v && v.toLowerCase().includes(q.toLowerCase()))));
  const cats = data.categories.filter((c) => data.policies.some((p) => p.category === c));

  async function read(p) {
    try { await api.crewMarkPolicyRead(p.id); await load(); toast?.("Marked as read."); } catch (e) { toast?.(e.message); }
  }
  async function remove(p) {
    if (!window.confirm(`Remove "${p.title}"? Everyone loses access to it.`)) return;
    try { await api.crewDeletePolicy(p.id); await load(); toast?.("Policy removed."); } catch (e) { toast?.(e.message); }
  }

  return (
    <div className="crew-policies">
      <div className="crew-train-bar">
        <div className="crew-train-stats">
          <span><strong>{data.policies.length}</strong> {data.policies.length === 1 ? "policy" : "policies"}</span>
          {!hr && unread > 0 && <span><strong>{unread}</strong> still to read</span>}
        </div>
        {hr && !adding && (
          <button type="button" className="btn btn-primary btn-sm crew-train-add" onClick={() => setAdding(true)}>
            <Icon name="plus" /><span>Add policy</span>
          </button>
        )}
      </div>
      {adding && <PolicyForm categories={data.categories} onCancel={() => setAdding(false)}
        onAdded={async () => { setAdding(false); await load(); toast?.("Policy uploaded. Everyone can read it now."); }} />}

      {data.policies.length === 0 && !adding ? (
        hr ? (
          <button type="button" className="crew-card crew-train-empty" onClick={() => setAdding(true)}>
            <span className="crew-soon-icon"><Icon name="scroll" weight="duotone" /></span>
            <strong>No policies yet</strong>
            <span className="crew-muted">Press + to upload one. Everyone at Armstrong will be able to read it here.</span>
          </button>
        ) : <p className="crew-empty">No policies have been shared yet. HR will put them here.</p>
      ) : data.policies.length > 0 && (
        <>
          {data.policies.length > 4 && (
            <div className="crew-toolbar">
              <label className="crew-search"><Icon name="search" />
                <input type="search" placeholder="Search policies" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search policies" /></label>
              <select value={cat} onChange={(e) => setCat(e.target.value)} aria-label="Category">
                <option value="">All categories</option>{cats.map((c) => <option key={c}>{c}</option>)}
              </select>
            </div>
          )}
          <div className="crew-trainings">
            {shown.map((p) => (
              <article key={p.id} className={`crew-card crew-train crew-policy-item${!hr && !p.read_on ? " is-unread" : ""}`}>
                <span className="crew-job-icon"><Icon name="scroll" /></span>
                <div className="crew-train-main">
                  <a className="crew-policy-title" href={api.crewPolicyUrl(p.id)} target="_blank" rel="noopener noreferrer">{p.title}</a>
                  {p.note && <span className="crew-muted">{p.note}</span>}
                  <span className="crew-train-meta">
                    <span className="crew-pill is-cancelled">{p.category}</span>
                    {p.effective && <span>Effective {fmtDay(p.effective)}</span>}
                    <span>{p.filename.split(".").pop().toUpperCase()} · {fileSize(p.size)}</span>
                    {hr && <span title={p.readers.join(", ") || "Nobody yet"}>Read by {p.read_by} of {data.people}</span>}
                  </span>
                </div>
                <div className="crew-policy-actions">
                  {!hr && (p.read_on
                    ? <span className="crew-pill is-approved" title={`On ${fmtDay(p.read_on)}`}><Icon name="check" />Read</span>
                    : <button type="button" className="btn btn-quiet btn-sm" onClick={() => read(p)}>I've read this</button>)}
                  <a className="icon-btn" href={api.crewPolicyUrl(p.id, true)} aria-label={`Download ${p.title}`} title="Download"><Icon name="download" /></a>
                  {hr && <button type="button" className="icon-btn" aria-label={`Remove ${p.title}`} title="Remove" onClick={() => remove(p)}><Icon name="trash" /></button>}
                </div>
              </article>
            ))}
            {shown.length === 0 && <p className="crew-empty">No policy matches that.</p>}
          </div>
        </>
      )}
    </div>
  );
}

// ---------- My details ----------
/** One Employee details sub-section (page, from Crew's CREW_NAV): the ID card, then the profile sections it holds. */
export function MyDetails({ me, page, onSaved, toast }) {
  const counted = me.fields.filter((f) => !f.hr_only && f.section !== "pg"); // PG is only for those who did one
  const filled = counted.filter((f) => me.profile[f.key]).length;
  const total = counted.length;
  const p = { official_email: me.user_id, ...me.profile }; // the address they sign in with, until HR sets another
  async function save(changes) {
    await api.crewSaveProfile(changes);
    toast?.("Saved.");
    await onSaved();
  }
  return (
    <div className="crew-details">
      <section className="crew-card crew-id">
        <PhotoEdit id={me.user_id} name={me.name} photo={me.photo} toast={toast} onChanged={onSaved}
          upload={api.crewSavePhoto} remove={api.crewDeletePhoto} />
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
      {page?.id === "benefits" && <PolicyReader meta={me} profile={me.profile} toast={toast}
        onSave={async (changes) => { await api.crewSaveProfile(changes); await onSaved(); }} />}
      <ProfileSections meta={me} profile={p} canEdit={(f) => !f.hr_only || me.is_hr} onSave={save} only={page?.sections} />
      {page?.id === "assets" && <Assets items={me.profile.assets} meta={me} canEdit={me.is_hr} onSave={(assets) => save({ assets })} />}
      {page?.id === "previous" && <PreviousJobs items={me.profile.previous_jobs} canEdit onSave={(previous_jobs) => save({ previous_jobs })} />}
      {page?.id === "benefits" && <Dependents items={me.profile.dependents} meta={me} canEdit onSave={(dependents) => save({ dependents })} />}
    </div>
  );
}

// ---------- Org chart (who reports to whom) and the directory ----------
export function OrgChart({ me, rev }) {
  const [view, setView] = useState("chart");
  const [dir, err] = useLive("crew:directory", api.crewDirectory, rev);
  const people = dir ? dir.people : null;
  const tree = useMemo(() => {
    const ids = new Set((people || []).map((p) => p.id));
    const under = {};
    for (const p of people || []) {
      const boss = p.manager && p.manager !== p.id && ids.has(p.manager) ? p.manager : "";
      (under[boss] ||= []).push(p);
    }
    for (const list of Object.values(under)) list.sort((a, b) => (under[b.id]?.length || 0) - (under[a.id]?.length || 0) || a.name.localeCompare(b.name));
    return under;
  }, [people]);

  if (err) return <p className="crew-form-error">{err}</p>;
  if (!people) return <Loader label="Loading the team…" />;
  const top = tree[""] || [];
  const leads = top.filter((p) => tree[p.id]?.length);
  const loose = top.filter((p) => !tree[p.id]?.length); // nobody above them, nobody below
  return (
    <div className="crew-org">
      <div className="crew-subtabs" role="tablist" aria-label="View">
        {[["chart", "Reporting lines"], ["list", "Directory"]].map(([id, label]) => (
          <button key={id} type="button" role="tab" aria-selected={view === id} className={view === id ? "is-on" : ""} onClick={() => setView(id)}>{label}</button>
        ))}
      </div>
      {view === "list" ? <CrewDirectory me={me} people={people} /> : (
        <>
          <ul className="org-tree">
            {leads.map((p) => <OrgNode key={p.id} person={p} tree={tree} me={me} seen={new Set()} />)}
          </ul>
          {loose.length > 0 && (
            <section className="org-loose">
              <h3 className="crew-h2">No reporting line yet <span className="crew-h2-sub">HR sets managers in Admin, under People</span></h3>
              <div className="org-row">{loose.map((p) => <OrgCard key={p.id} person={p} me={me} />)}</div>
            </section>
          )}
        </>
      )}
    </div>
  );
}

function OrgCard({ person: p, me, count }) {
  return (
    <div className={`org-card${p.id === me.user_id ? " is-me" : ""}`}>
      <Face id={p.id} name={p.name} photo={p.photo}>{p.away && <i className="crew-away-dot" title="On leave today" />}</Face>
      <span className="org-card-text">
        <strong>{p.name}{p.id === me.user_id && <span className="crew-muted"> (you)</span>}</strong>
        <span className="crew-muted">{p.designation || p.role}</span>
      </span>
      {count > 0 && <span className="org-count" title={`${count} reporting`}>{count}</span>}
    </div>
  );
}

function OrgNode({ person, tree, me, seen }) {
  const kids = seen.has(person.id) ? [] : tree[person.id] || []; // a loop in the managers can't recurse forever
  const next = new Set(seen).add(person.id);
  return (
    <li>
      <OrgCard person={person} me={me} count={kids.length} />
      {kids.length > 0 && <ul>{kids.map((k) => <OrgNode key={k.id} person={k} tree={tree} me={me} seen={next} />)}</ul>}
    </li>
  );
}

// ---------- Directory ----------
export function CrewDirectory({ me, people: given }) {
  const [people, setPeople] = useState(given || null);
  const [err, setErr] = useState("");
  const [q, setQ] = useState("");
  const [role, setRole] = useState("");
  useEffect(() => { if (!given) api.crewDirectory().then((d) => setPeople(d.people)).catch((e) => setErr(e.message)); }, [given]);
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
              <Face id={p.id} name={p.name} photo={p.photo}>{p.away && <i className="crew-away-dot" title="On leave today" />}</Face>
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

export function CrewAdmin({ me, onChanged, toast, onUploadHolidays, rev }) {
  const [tab, setTab] = useState("people");
  return (
    <div className="crew-admin">
      <div className="crew-subtabs" role="tablist" aria-label="Admin">
        {ADMIN_TABS.map(([id, label]) => (
          <button key={id} type="button" role="tab" aria-selected={tab === id} className={tab === id ? "is-on" : ""} onClick={() => setTab(id)}>{label}</button>
        ))}
      </div>
      {tab === "people" && <AdminPeople me={me} toast={toast} onChanged={onChanged} rev={rev} />}
      {tab === "requests" && <AdminRequests me={me} toast={toast} onChanged={onChanged} rev={rev} />}
      {tab === "settings" && <AdminSettings me={me} toast={toast} onChanged={onChanged} />}
      {tab === "holidays" && <AdminHolidays toast={toast} onUploadHolidays={onUploadHolidays} />}
    </div>
  );
}

function AdminPeople({ me, toast, onChanged }) {
  const [data, err, load] = useLive("crew:admin", api.crewAdminPeople, rev);
  const [open, setOpen] = useState(null);
  const [q, setQ] = useState("");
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
          <PhotoEdit id={person.id} name={person.name} photo={person.photo} toast={toast}
            onChanged={async () => { await load(); if (open === me.user_id) await onChanged(); }}
            upload={(data) => api.crewAdminPhoto(person.id, data)} />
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
        <PreviousJobs items={person.profile.previous_jobs} canEdit onSave={(previous_jobs) => save({ previous_jobs })} />
        <Dependents items={person.profile.dependents} meta={data} canEdit onSave={(dependents) => save({ dependents })} />
        <Assets items={person.profile.assets} meta={data} canEdit onSave={(assets) => save({ assets })} />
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

function AdminRequests({ me, toast, onChanged, rev }) {
  const [status, setStatus] = useState("pending");
  const [got, err, load] = useLive(`crew:admin-requests:${status}`, () => api.crewAdminRequests(null, null, status), rev);
  const rows = got ? got.requests : null;
  const [busy, setBusy] = useState("");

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
