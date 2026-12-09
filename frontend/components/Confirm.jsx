"use client";
import { useEffect, useMemo, useRef, useState } from "react";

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
function withEdits(feedback, editedBody) {
  if (!editedBody) return feedback;
  return (
    `${feedback}

I edited the report in the review card. Start from this edited version and keep all my edits ` +
    `(times, clients, statuses, wording):
${editedBody}`
  );
}

function Preview({ action: raw, editedBody, onEdit, locked }) {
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
        : body && <Body body={body} isHtml={args.is_html === true} isMarkdown={raw.tool === "update_records"} />}
    </div>
  );
}

function formatSize(bytes) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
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

/** Files to send with the EOD. They're kept on the server until the email is sent, so they survive "Add points". */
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

function Item({ approval, decision, onDecide }) {
  const [declining, setDeclining] = useState(false);
  const [adding, setAdding] = useState(false);
  const isEod = approval.actions?.some((a) => a.kind === "eod");
  const generated = approval.actions?.find((a) => a.kind === "eod")?.arguments?.work_report_file; // Daily Work Report
  const [fileCount, setFileCount] = useState(0);
  const [reason, setReason] = useState("");
  const reasonRef = useRef(null);
  const [edited, setEdited] = useState(null); // EOD body after the user's cell edits (null = untouched)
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
          <Preview key={i} action={a} editedBody={edited} onEdit={edit} locked={Boolean(decision)} />
        ))
        : <pre className="preview-raw">{approval.description || approval.tool}</pre>}

      {isEod && edited && !decision && (
        <p className="eod-edited-note">
          <Icon name="pencil" />
          <span>Your edits will be sent.</span>
          <button type="button" className="link" onClick={() => setEdited(null)}>Undo all edits</button>
        </p>
      )}
      {isEod && generated && <GeneratedReport file={generated} />}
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
              : decision.points ? `Sent back to add ${decision.points} point${decision.points > 1 ? "s" : ""}` : "Declined"}
          </span>
        </p>
      ) : adding ? (
        <AddMore
          startOpen
          submitLabel="Update EOD"
          onCancel={() => setAdding(false)}
          onSubmit={(points) => onDecide(false, withEdits(buildEodFeedback(points), edited), points.length)}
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
            <button type="button" className="btn btn-danger" onClick={() => onDecide(false, edited ? withEdits(reason.trim() || "Please revise the report.", edited) : reason.trim())}>Decline</button>
            <button type="button" className="btn btn-quiet" onClick={() => setDeclining(false)}>Back</button>
          </div>
        </div>
      ) : (
        <div className="confirm-bar">
          <button type="button" className="btn btn-primary" onClick={() => onDecide(true, "", 0, edited)}>
            <Icon name="check" />
            <span>{isEod ? "Approve & send" : "Approve"}</span>
          </button>
          {isEod && (
            <button type="button" className="btn btn-quiet" onClick={() => setAdding(true)}>
              <Icon name="plus" />
              <span>Add points</span>
            </button>
          )}
          <button type="button" className="btn btn-quiet" onClick={() => setDeclining(true)}>Decline</button>
        </div>
      )}
    </div>
  );
}

/** "Needs your OK" block. Calls onSubmit once every action has a decision. */
export default function Confirm({ approvals, onSubmit }) {
  const [decisions, setDecisions] = useState({});
  const submitted = useRef(false);

  useEffect(() => {
    if (submitted.current || Object.keys(decisions).length !== approvals.length) return;
    submitted.current = true;
    onSubmit(approvals.map((_, i) => decisions[i]));
  }, [decisions, approvals, onSubmit]);

  const wide = approvals.some((a) => a.actions?.some((x) => x.kind === "eod" && hasTable(x.arguments?.body)));
  return (
    <section className={`confirm${submitted.current ? " is-settled" : ""}${wide ? " is-wide" : ""}`}>
      <header className="confirm-head">
        <Icon name="shield" />
        <span>{approvals.length > 1 ? "These need your OK" : "This needs your OK"}</span>
      </header>
      <p className="confirm-sub">
        {approvals.some((a) => a.actions?.some((x) => x.kind === "eod"))
          ? "Your EOD is ready but not sent. Check it, add anything that’s missing, then approve to send."
          : "Nothing has been sent or changed. Review it, then decide."}
      </p>
      {approvals.map((a, i) => (
        <Item
          key={`${a.interrupt_id}:${a.index}`}
          approval={a}
          decision={decisions[i]}
          onDecide={(approve, feedback, points = 0, editedBody = null) =>
            setDecisions((d) => ({
              ...d,
              [i]: { interrupt_id: a.interrupt_id, index: a.index, approve, feedback, points, edited_body: editedBody },
            }))
          }
        />
      ))}
    </section>
  );
}
