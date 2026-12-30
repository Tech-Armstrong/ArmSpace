"use client";
import { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";

import AddMore, { buildEodFeedback } from "./AddMore";
import EditableEmail from "./EditableEmail";
import Icon from "./Icon";
import { api } from "@/lib/api";
import { LOOKS_LIKE_HTML, markdownToHtml, sanitizeEmailHtml } from "@/lib/utils";

const APPS = {
  GMAIL: "Gmail", GOOGLEDRIVE: "Google Drive", GOOGLECALENDAR: "Google Calendar", GOOGLESHEETS: "Google Sheets",
  GOOGLEDOCS: "Google Docs", SLACK: "Slack", NOTION: "Notion", OUTLOOK: "Outlook",
};
const LABELS = {
  recipient_email: "To", to: "To", recipient: "To", cc: "Cc", bcc: "Bcc", extra_recipients: "Also to",
  subject: "Subject", work_report: "Work report", file_name: "File", folder_id: "Folder", title: "Title", saved: "What", rows: "Which", days_included: "Days",
};
const BODY_KEYS = new Set(["body", "message_body", "message", "text", "content", "summary", "notes"]);
const HIDDEN_KEYS = new Set(["is_html", "user_id", "include_signature", "thread_id", "mime_type", "work_report_file"]);

function actionTitle(slug) {
  const [app, ...rest] = slug.split("_");
  const words = rest.join(" ").toLowerCase();
  return {
    verb: words ? words.charAt(0).toUpperCase() + words.slice(1) : slug,
    app: APPS[app] ?? app.charAt(0) + app.slice(1).toLowerCase(),
  };
}

function show(v) {
  if (v === null || v === undefined || v === "") return "—";
  if (Array.isArray(v)) return v.map(show).join(", ");
  if (typeof v === "object") return JSON.stringify(v, null, 2);
  return String(v);
}

/** Email body as the recipient will see it: HTML is rendered (sanitized), plain text keeps its line breaks. */
function Body({ body, isHtml, isMarkdown }) {
  const html = useMemo(
    () => (isMarkdown ? markdownToHtml(body) : isHtml || LOOKS_LIKE_HTML.test(body) ? sanitizeEmailHtml(body) : null),
    [body, isHtml, isMarkdown],
  );
  if (html !== null) return <div className="preview-body is-html" dangerouslySetInnerHTML={{ __html: html }} />;
  return <div className="preview-body">{body}</div>;
}

const TABLE_NAMES = {
  daily_summaries: "Daily summary",
  monthly_summaries: "Monthly summary",
  notes: "Note",
};

/** update_records -> a readable "what will change" card instead of raw JSON. */
function dbPreviewAction(action) {
  const { table, filters = {}, values = {} } = action.arguments || {};
  const which = Object.entries(filters)
    .map(([k, v]) => `${k.replace(/__(gte|gt)$/, " from").replace(/__(lte|lt)$/, " until").replace(/__contains$/, " contains").replace(/_/g, " ")}: ${show(v)}`)
    .join(", ");
  return {
    tool: "EOD_UPDATE_SAVED_DATA",
    arguments: { saved: TABLE_NAMES[table] || table, rows: which || "—", ...values },
  };
}

const hasTable = (html) => /<table\b/i.test(html || "");

/** When the user edited the EOD in the card, the assistant must start from that version for any rewrite. */
function withEdits(feedback, editedBody, editedRows = null) {
  let out = feedback;
  if (editedBody) {
    out += `

I edited the report in the review card. Start from this edited version and keep all my edits ` +
      `(times, clients, statuses, wording):
${editedBody}`;
  }
  if (editedRows) {
    out += `

I set these start/end times, statuses and next plans for the Daily Work Report. Keep them exactly in ` +
      `work_rows, and use the same next plans in the report's Next Plan of Action:
` +
      editedRows.map((r) => `- ${r.activity}: ${r.start || "?"} to ${r.end || "?"}, ${r.status}` +
        `${r.next_plan && r.next_plan !== "-" ? `; next plan: ${r.next_plan}` : ""}`).join("\n");
  }
  return out;
}

/** An EOD written as paragraphs (no table): the text itself can be edited in place. Uncontrolled while typing;
 * each change is handed up when the text loses focus. */
function EditableText({ html, locked, onChange }) {
  const ref = useRef(null);
  const start = useMemo(() => sanitizeEmailHtml(html), []); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (ref.current) ref.current.innerHTML = start; }, [start]);
  return (
    <>
      {!locked && <p className="eod-edit-hint"><Icon name="pencil" /><span>Click anywhere in the email to change the text.</span></p>}
      <div
        ref={ref}
        className={`preview-body is-html${locked ? "" : " is-editable"}`}
        contentEditable={!locked}
        suppressContentEditableWarning
        onBlur={() => { const now = ref.current?.innerHTML; if (now !== undefined && now !== start) onChange(now); }}
      />
    </>
  );
}

function Preview({ action: raw, editedBody, onEdit, locked, editKey }) {
  const action = raw.tool === "update_records" ? dbPreviewAction(raw) : raw;
  const { verb, app } = action.tool === "EOD_UPDATE_SAVED_DATA"
    ? { verb: "Update saved data", app: "EOD database" }
    : actionTitle(action.tool);
  const args = action.arguments || {};
  let body = "";
  const fields = [];
  for (const [k, v] of Object.entries(args)) {
    if (BODY_KEYS.has(k) && typeof v === "string") { body = v; continue; }
    if (HIDDEN_KEYS.has(k) || typeof v === "boolean") continue; // technical flags mean nothing to the reader
    fields.push([LABELS[k] ?? k.replace(/_/g, " "), show(v)]);
  }
  return (
    <div className="preview">
      <div className="preview-head">
        <Icon name={action.tool.startsWith("GMAIL") ? "mail" : "note"} />
        <span className="preview-verb">{verb}</span>
        <span className="preview-app">{app}</span>
      </div>
      {fields.length > 0 && (
        <dl className="preview-fields">
          {fields.map(([label, value]) => (
            <div key={label} style={{ display: "contents" }}>
              <dt>{label}</dt>
              <dd>{value}</dd>
            </div>
          ))}
        </dl>
      )}
      {body && raw.kind === "eod" && hasTable(body)
        ? <EditableEmail html={editedBody ?? body} locked={locked} onChange={onEdit} />
        : body && raw.kind === "eod"
          ? <EditableText key={editKey} html={body} locked={locked} onChange={onEdit} />
          : body && <Body body={body} isHtml={args.is_html === true} isMarkdown={raw.tool === "update_records"} />}
    </div>
  );
}

function formatSize(bytes) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

/** '09:30', '12:00' -> '2:30'; "" if a time is missing or End isn't after Start. (The server works it out again.) */
function executionTime(start, end) {
  const m = (t) => { const x = /^(\d{1,2}):(\d{2})$/.exec(t || ""); return x ? Number(x[1]) * 60 + Number(x[2]) : null; };
  const a = m(start), b = m(end);
  if (a === null || b === null || b <= a) return "";
  return `${Math.floor((b - a) / 60)}:${String((b - a) % 60).padStart(2, "0")}`;
}

/** The Daily Work Report rows before sending. Interns can change each row's Start and End time, status and next plan;
 * Relationship Managers (times_only) only Start and End, the rest is shown as the report worked it out. The execution
 * time always follows from Start and End. */
function ReportRowsEditor({ file, rows, locked, onChange }) {
  const set = (i, patch) => onChange(rows.map((r, k) => (k === i ? { ...r, ...patch } : r)));
  const statuses = file.editable.statuses;
  const timesOnly = Boolean(file.editable.times_only);
  return (
    <div className="attach-generated">
      <div className="attach-file">
        <Icon name="clip" />
        <span className="attach-name">{file.name}</span>
        <span className="attach-size">Daily Work Report · {rows.length} row{rows.length === 1 ? "" : "s"} for {file.day}</span>
      </div>
      <div className="wr-edit-wrap">
      <table className="wr-edit">
        <thead>
          <tr><th>Task</th><th>Start</th><th>End</th><th>Execution time</th><th>Status</th><th>Next plan of action</th></tr>
        </thead>
        <tbody>
          {rows.map((r, i) => {
            const time = executionTime(r.start, r.end);
            const bad = !time;
            return (
              <tr key={i} className={bad ? "is-bad" : ""}>
                <td className="wr-task">{r.activity}</td>
                <td><input type="time" value={r.start || ""} disabled={locked} aria-label={`Start time for ${r.activity}`}
                  onChange={(e) => set(i, { start: e.target.value })} /></td>
                <td><input type="time" value={r.end || ""} disabled={locked} aria-label={`End time for ${r.activity}`}
                  onChange={(e) => set(i, { end: e.target.value })} /></td>
                <td className="wr-time">{time || (r.start && r.end ? "End is before start" : "–")}</td>
                {timesOnly ? (
                  <>
                    <td className="wr-fixed">{r.status || "–"}</td>
                    <td className="wr-next wr-fixed">{r.next_plan && r.next_plan !== "-" ? r.next_plan : "–"}</td>
                  </>
                ) : (
                  <>
                    <td>
                      <select value={r.status} disabled={locked} aria-label={`Status of ${r.activity}`}
                        onChange={(e) => set(i, { status: e.target.value })}>
                        {[...new Set([...statuses, r.status].filter(Boolean))].map((s) => <option key={s} value={s}>{s}</option>)}
                      </select>
                    </td>
                    <td className="wr-next">
                      <textarea rows={2} value={r.next_plan === "-" ? "" : r.next_plan || ""} disabled={locked} maxLength={1000}
                        placeholder="What's next for this task" aria-label={`Next plan of action for ${r.activity}`}
                        onChange={(e) => set(i, { next_plan: e.target.value })} />
                    </td>
                  </>
                )}
              </tr>
            );
          })}
        </tbody>
      </table>
      </div>
    </div>
  );
}

/** "View Excel" / "Download": the Daily Work Report exactly as it will be attached, with the card's edits. */
function ExcelPreview({ request }) {
  const [open, setOpen] = useState(false);
  const [state, setState] = useState({ loading: false, grid: null, error: "" });
  const [saving, setSaving] = useState(false);
  const key = JSON.stringify(request);

  useEffect(() => {
    if (!open) return undefined;
    let live = true;
    setState((s) => ({ ...s, loading: true, error: "" }));
    const t = setTimeout(async () => { // edits made while it's open: fetch again once typing stops
      try {
        const grid = await api.eodWorkReport(await request.resolve());
        if (live) setState({ loading: false, grid, error: "" });
      } catch (e) {
        if (live) setState((s) => ({ ...s, loading: false, error: e.message }));
      }
    }, 400);
    return () => { live = false; clearTimeout(t); };
  }, [open, key]); // eslint-disable-line react-hooks/exhaustive-deps

  async function download() {
    setSaving(true);
    try {
      const { blob, name } = await api.eodWorkReportFile(await request.resolve());
      const url = URL.createObjectURL(blob);
      const a = Object.assign(document.createElement("a"), { href: url, download: name });
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (e) {
      setState((s) => ({ ...s, error: e.message }));
    } finally {
      setSaving(false);
    }
  }

  // Esc closes the pop-up
  useEffect(() => {
    if (!open) return undefined;
    const onKey = (e) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open]);

  const g = state.grid;
  const today = g ? g.rows.filter((r) => r.new) : []; // only the rows this EOD adds; earlier days are in the workbook
  const popup = open && (
    <div className="xl-overlay" onMouseDown={(e) => { if (e.target === e.currentTarget) setOpen(false); }}>
      <div className="xl-card" role="dialog" aria-modal="true" aria-label="Daily Work Report preview">
        <header className="xl-card-head">
          <Icon name="note" />
          <div className="xl-card-title">
            <strong>Daily Work Report{g ? ` · ${g.day}` : ""}</strong>
            <span>{g ? `${today.length} row${today.length === 1 ? "" : "s"} this EOD adds${g.sheet ? ` · sheet ${g.sheet}` : ""}` : "Loading…"}</span>
          </div>
          {state.loading && g && <span className="xl-note">Updating…</span>}
          <button type="button" className="icon-btn xl-close" aria-label="Close the Excel preview" title="Close (Esc)"
            onClick={() => setOpen(false)}>
            <Icon name="x" />
          </button>
        </header>
        {state.error && <p className="attach-error" role="alert">{state.error}</p>}
        {!g && !state.error && <p className="xl-note xl-card-wait">Preparing the preview…</p>}
        {g && (
          <div className="xl-sheet">
            {g.top.length > 0 && (
              <dl className="xl-top">
                {g.top.map((cells, i) => <div key={i}>{cells.map((c, k) => <span key={k}>{c}</span>)}</div>)}
              </dl>
            )}
            <div className="xl-scroll">
              <table>
                <thead><tr>{g.headers.map((h, i) => <th key={i}>{h}</th>)}</tr></thead>
                <tbody>
                  {today.map((r, i) => <tr key={i}>{r.cells.map((c, k) => <td key={k}>{c}</td>)}</tr>)}
                  {!today.length && (
                    <tr><td colSpan={g.headers.length} className="xl-empty">No rows for {g.day} yet.</td></tr>
                  )}
                </tbody>
              </table>
            </div>
            <p className="xl-note">Earlier days are already in your workbook; Download gives the whole file.</p>
          </div>
        )}
        <footer className="xl-card-foot">
          <button type="button" className="btn btn-quiet" disabled={saving} onClick={download}>
            <Icon name="clip" />
            <span>{saving ? "Preparing…" : "Download"}</span>
          </button>
          <button type="button" className="btn btn-primary" onClick={() => setOpen(false)}>Close</button>
        </footer>
      </div>
    </div>
  );
  return (
    <div className="xl-preview">
      <div className="xl-bar">
        <button type="button" className="btn btn-quiet" aria-haspopup="dialog" onClick={() => setOpen(true)}>
          <Icon name="note" />
          <span>View Excel</span>
        </button>
        <button type="button" className="btn btn-quiet" disabled={saving} onClick={download}>
          <Icon name="clip" />
          <span>{saving ? "Preparing…" : "Download"}</span>
        </button>
      </div>
      {!open && state.error && <p className="attach-error" role="alert">{state.error}</p>}
      {popup && createPortal(popup, document.body)}
    </div>
  );
}

/** The Daily Work Report the app fills in and attaches by itself (Tech & Automation): shown like an attached file,
 * with the rows it adds for the day. */
function GeneratedReport({ file }) {
  return (
    <div className="attach-generated">
      <div className="attach-file">
        <Icon name="clip" />
        <span className="attach-name">{file.name}</span>
        <span className="attach-size">Daily Work Report · {file.rows.length} row{file.rows.length === 1 ? "" : "s"} for {file.day}</span>
      </div>
      <ul className="attach-rows">
        {file.rows.map((r, i) => (
          <li key={i}>
            <span className="attach-row-name">{r.activity}</span>
            <span className="attach-row-meta">{r.time_taken || "–"} · {r.status || "–"}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** Files to send with the EOD. They're kept on the server until the email is sent, so they survive "Add tasks". */
function Attachments({ locked, onChange }) {
  const [files, setFiles] = useState([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const inputRef = useRef(null);

  useEffect(() => {
    api.attachments().then((r) => { setFiles(r.attachments); onChange?.(r.attachments); }).catch(() => {});
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const update = (list) => { setFiles(list); onChange?.(list); };

  async function add(e) {
    const picked = [...(e.target.files || [])];
    e.target.value = ""; // allow picking the same file again
    if (!picked.length) return;
    setBusy(true);
    setError("");
    try {
      for (const f of picked) update((await api.addAttachment(f)).attachments);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  async function remove(id) {
    setError("");
    try {
      update((await api.removeAttachment(id)).attachments);
    } catch (err) {
      setError(err.message);
    }
  }

  if (locked && !files.length) return null;
  return (
    <div className="attach">
      {files.length > 0 && (
        <ul className="attach-list" aria-label="Attachments">
          {files.map((f) => (
            <li key={f.id} className="attach-file">
              <Icon name="clip" />
              <span className="attach-name">{f.name}</span>
              <span className="attach-size">{formatSize(f.size)}</span>
              {!locked && (
                <button type="button" className="attach-del" aria-label={`Remove ${f.name}`} onClick={() => remove(f.id)}>
                  <Icon name="x" />
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
      {!locked && (
        <>
          <input ref={inputRef} type="file" multiple hidden onChange={add} />
          <button type="button" className="attach-add" disabled={busy} onClick={() => inputRef.current?.click()}>
            <Icon name="clip" />
            <span>{busy ? "Uploading…" : files.length ? "Attach more files" : "Attach files"}</span>
          </button>
          <span className="attach-hint">Up to 10 files, 20 MB in total</span>
        </>
      )}
      {error && <p className="attach-error" role="alert">{error}</p>}
    </div>
  );
}

/** "Should these go in your EOD?": one tick box per doubtful email or meeting; the ticked ones go in. */
function PickItems({ approval, decision, onDecide }) {
  const items = approval.actions?.find((a) => a.kind === "eod_pick")?.arguments?.items || [];
  const [ticked, setTicked] = useState(() => new Set());
  const locked = Boolean(decision);
  const toggle = (n) => setTicked((t) => { const next = new Set(t); next.has(n) ? next.delete(n) : next.add(n); return next; });
  const kept = decision ? decision.keep || [] : [...ticked];
  return (
    <div className="confirm-item">
      <ul className="pick-list">
        {items.map((it, n) => (
          <li key={n}>
            <label className={`pick-row${kept.includes(n) ? " is-on" : ""}${locked ? " is-locked" : ""}`}>
              <input type="checkbox" checked={kept.includes(n)} disabled={locked} onChange={() => toggle(n)} />
              <span className="pick-text">
                <strong>{it.title}</strong>
                {it.reason && <small>{it.reason}</small>}
              </span>
            </label>
          </li>
        ))}
      </ul>
      {decision ? (
        <p className="confirm-outcome is-ok">
          <Icon name="check" />
          <span>{kept.length ? `${kept.length} of ${items.length} going in your EOD` : "None of these will go in your EOD"}</span>
        </p>
      ) : (
        <div className="confirm-bar">
          <button type="button" className="btn btn-primary" onClick={() => onDecide(true, "", 0, null, null, [...ticked].sort((a, b) => a - b))}>
            <Icon name="check" />
            <span>{ticked.size ? `Add ${ticked.size} to EOD` : "Continue without these"}</span>
          </button>
          {items.length > 1 && (
            <button type="button" className="btn btn-quiet" onClick={() => setTicked(ticked.size === items.length ? new Set() : new Set(items.map((_, n) => n)))}>
              {ticked.size === items.length ? "Untick all" : "Tick all"}
            </button>
          )}
        </div>
      )}
    </div>
  );
}

function Item({ approval, decision, onDecide, getSession, role }) {
  if (approval.actions?.some((a) => a.kind === "eod_pick")) return <PickItems approval={approval} decision={decision} onDecide={onDecide} />;
  return <ApprovalItem approval={approval} decision={decision} onDecide={onDecide} getSession={getSession} role={role} />;
}

function ApprovalItem({ approval, decision, onDecide, getSession, role }) {
  const [declining, setDeclining] = useState(false);
  const [adding, setAdding] = useState(false);
  const isEod = approval.actions?.some((a) => a.kind === "eod");
  const generated = approval.actions?.find((a) => a.kind === "eod")?.arguments?.work_report_file; // Daily Work Report
  const [fileCount, setFileCount] = useState(0);
  const [reason, setReason] = useState("");
  const reasonRef = useRef(null);
  const [edited, setEdited] = useState(null); // EOD body after the user's cell edits (null = untouched)
  const [editKey, setEditKey] = useState(0); // bumped by "Undo all edits" so the editable text starts over
  const editable = generated?.editable; // Interns: start / end time and status per row
  const [rows, setRows] = useState(null); // those rows after the user's changes (null = untouched)
  const shownRows = rows || editable?.rows || [];
  const badRows = Boolean(editable) && shownRows.some((r) => !executionTime(r.start, r.end));
  const editSeq = useRef(0);

  async function edit(html) {
    setEdited(html); // show the change straight away
    const seq = ++editSeq.current;
    try {
      const res = await api.normalizeEod(html); // times + summary line exactly as they will be sent
      if (seq === editSeq.current) setEdited(res.body_html);
    } catch { /* keep the local version; the server recounts on send anyway */ }
  }

  useEffect(() => {
    if (declining) reasonRef.current?.focus();
  }, [declining]);

  return (
    <div className="confirm-item">
      {approval.actions?.length
        ? approval.actions.map((a, i) => (
          <Preview key={i} action={a} editedBody={edited} onEdit={edit} locked={Boolean(decision)} editKey={editKey} />
        ))
        : <pre className="preview-raw">{approval.description || approval.tool}</pre>}

      {isEod && generated && (editable
        ? <ReportRowsEditor file={generated} rows={shownRows} locked={Boolean(decision)} onChange={setRows} />
        : <GeneratedReport file={generated} />)}
      {isEod && generated && !decision && getSession && (
        <ExcelPreview request={{
          id: `${approval.interrupt_id}:${approval.index}`, edited, rows: badRows ? null : rows,
          resolve: async () => ({ session_id: await getSession(), interrupt_id: approval.interrupt_id, index: approval.index,
            edited_body: edited, edited_rows: badRows ? null : rows }),
        }} />
      )}
      {isEod && (edited || rows) && !decision && (
        <p className="eod-edited-note">
          <Icon name="pencil" />
          <span>Your edits will be sent.</span>
          <button type="button" className="link" onClick={() => { setEdited(null); setRows(null); setEditKey((k) => k + 1); }}>
            Undo all edits
          </button>
        </p>
      )}
      {isEod && badRows && !decision && (
        <p className="attach-error" role="alert">Every task needs a start and an end time, with the end after the start.</p>
      )}
      {isEod && <Attachments locked={Boolean(decision)} onChange={(list) => setFileCount(list.length)} />}

      {decision ? (
        <p className={`confirm-outcome ${decision.approve ? "is-ok" : decision.points ? "is-more" : "is-no"}`}>
          <Icon name={decision.approve ? "check" : decision.points ? "plus" : "x"} />
          <span>
            {decision.approve
              ? isEod
                ? `Approved – sending${fileCount + (generated ? 1 : 0)
                  ? ` with ${fileCount + (generated ? 1 : 0)} attachment${fileCount + (generated ? 1 : 0) > 1 ? "s" : ""}` : ""}`
                : "Approved"
              : decision.points ? `Sent back to add ${decision.points} task${decision.points > 1 ? "s" : ""}` : "Declined"}
          </span>
        </p>
      ) : adding ? (
        <AddMore
          startOpen
          role={role}
          submitLabel="Update EOD"
          onCancel={() => setAdding(false)}
          onSubmit={(points) => onDecide(false, withEdits(buildEodFeedback(points), edited, rows), points.length)}
        />
      ) : declining ? (
        <div className="confirm-why">
          <textarea
            ref={reasonRef}
            rows={2}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            placeholder="What should change? (optional) e.g. “make it shorter” or “cc Divyanshu”"
          />
          <div className="confirm-bar">
            <button type="button" className="btn btn-danger" onClick={() => onDecide(false, edited || rows ? withEdits(reason.trim() || "Please revise the report.", edited, rows) : reason.trim())}>Decline</button>
            <button type="button" className="btn btn-quiet" onClick={() => setDeclining(false)}>Back</button>
          </div>
        </div>
      ) : (
        <div className="confirm-bar">
          <button type="button" className="btn btn-primary" disabled={badRows} onClick={() => onDecide(true, "", 0, edited, rows)}>
            <Icon name="check" />
            <span>{isEod ? "Approve & send" : "Approve"}</span>
          </button>
          {isEod && (
            <button type="button" className="btn btn-quiet" onClick={() => setAdding(true)}>
              <Icon name="plus" />
              <span>Add tasks</span>
            </button>
          )}
          <button type="button" className="btn btn-quiet" onClick={() => setDeclining(true)}>Decline</button>
        </div>
      )}
    </div>
  );
}

/** "Needs your OK" block. Calls onSubmit once every action has a decision. */
export default function Confirm({ approvals, onSubmit, getSession, role }) {
  const [decisions, setDecisions] = useState({});
  const submitted = useRef(false);

  useEffect(() => {
    if (submitted.current || Object.keys(decisions).length !== approvals.length) return;
    submitted.current = true;
    onSubmit(approvals.map((_, i) => decisions[i]));
  }, [decisions, approvals, onSubmit]);

  const wide = approvals.some((a) => a.actions?.some((x) => x.kind === "eod" && hasTable(x.arguments?.body)));
  // an EOD: a wider card, the whole report shown at once (the page scrolls, not a box inside it), buttons in reach
  const eod = approvals.some((a) => a.actions?.some((x) => x.kind === "eod"));
  const pick = approvals.every((a) => a.actions?.some((x) => x.kind === "eod_pick"));
  return (
    <section className={`confirm${submitted.current ? " is-settled" : ""}${wide ? " is-wide" : ""}${eod ? " is-eod" : ""}`}>
      <header className="confirm-head">
        <Icon name="shield" />
        <span>{pick ? "Should these go in your EOD?" : approvals.length > 1 ? "These need your OK" : "This needs your OK"}</span>
      </header>
      <p className="confirm-sub">
        {pick
          ? "I wasn’t sure about these. Tick the ones that were your work today; the rest stay out."
          : approvals.some((a) => a.actions?.some((x) => x.kind === "eod"))
          ? "Your EOD is ready but not sent. Check it, add anything that’s missing, then approve to send."
          : "Nothing has been sent or changed. Review it, then decide."}
      </p>
      {approvals.map((a, i) => (
        <Item
          key={`${a.interrupt_id}:${a.index}`}
          approval={a}
          decision={decisions[i]}
          getSession={getSession}
          role={role}
          onDecide={(approve, feedback, points = 0, editedBody = null, editedRows = null, keep = null) =>
            setDecisions((d) => ({
              ...d,
              [i]: { interrupt_id: a.interrupt_id, index: a.index, approve, feedback, points, edited_body: editedBody,
                     edited_rows: editedRows, ...(keep ? { keep } : {}) },
            }))
          }
        />
      ))}
    </section>
  );
}
