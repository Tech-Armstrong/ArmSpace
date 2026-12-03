"use client";
import { useEffect, useMemo, useRef, useState } from "react";

import Icon from "./Icon";
import { autoGrow, sanitizeEmailHtml } from "@/lib/utils";

/** '9:30', '09.30', '930' -> '09:30'; anything else -> null. (Same rules as role_formats.clock on the server.) */
export function clock(value) {
  const m = /^\s*(\d{1,2})[:.]?(\d{2})\s*$/.exec(value || "");
  if (!m || Number(m[1]) > 23 || Number(m[2]) > 59) return null;
  return `${m[1].padStart(2, "0")}:${m[2]}`;
}

/** '1:45' or '01:45' -> '1:45'; anything else -> null. */
function hours(value) {
  const m = /^\s*(\d{1,2}):(\d{2})\s*$/.exec(value || "");
  return m && Number(m[2]) < 60 ? `${Number(m[1])}:${m[2]}` : null;
}

function duration(start, end) {
  const [sh, sm] = start.split(":").map(Number);
  const [eh, em] = end.split(":").map(Number);
  let minutes = eh * 60 + em - (sh * 60 + sm);
  if (minutes < 0) minutes += 24 * 60; // ran past midnight
  return `${Math.floor(minutes / 60)}:${String(minutes % 60).padStart(2, "0")}`;
}

/** Split the email into: HTML before the table, the table (headers + cell texts), HTML after it. */
function parse(html) {
  const doc = new DOMParser().parseFromString(html, "text/html");
  const table = doc.querySelector("table");
  if (!table) return null;
  const trs = [...table.querySelectorAll("tr")];
  if (trs.length < 2) return null;
  let top = table;
  while (top.parentElement && top.parentElement !== doc.body) top = top.parentElement;
  const siblings = [...doc.body.childNodes];
  const at = siblings.indexOf(top);
  const outer = (nodes) => nodes.map((n) => (n.nodeType === 1 ? n.outerHTML : n.textContent)).join("");
  return {
    before: outer(siblings.slice(0, at)),
    after: outer(siblings.slice(at + 1)),
    headers: [...trs[0].querySelectorAll("th, td")].map((c) => c.textContent.trim()),
    rows: trs.slice(1).map((tr) => [...tr.querySelectorAll("td")].map((c) => c.textContent.trim())),
  };
}

/** The same email with one cell changed (and Time taken recalculated when Start or End changed). */
function withCell(html, rowIndex, colIndex, value, headers) {
  const doc = new DOMParser().parseFromString(html, "text/html");
  const tr = doc.querySelectorAll("table tr")[rowIndex + 1];
  const cells = tr ? tr.querySelectorAll("td") : [];
  if (!cells[colIndex]) return html;
  cells[colIndex].textContent = value;
  const [si, ei, ti] = ["Start", "End", "Time taken"].map((h) => headers.indexOf(h));
  if (si >= 0 && ei >= 0 && ti >= 0 && (colIndex === si || colIndex === ei) && cells[ti]) {
    const s = clock(cells[si].textContent) || "00:00";
    const e = clock(cells[ei].textContent) || "00:00";
    if (!(s === "00:00" && e === "00:00")) cells[ti].textContent = duration(s, e);
  }
  return doc.body.innerHTML;
}

function Cell({ value, kind, locked, onCommit }) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(value);
  const ref = useRef(null);

  useEffect(() => {
    if (!editing || !ref.current) return;
    ref.current.focus();
    ref.current.select?.();
    if (ref.current.tagName === "TEXTAREA") autoGrow(ref.current, 400);
  }, [editing]);

  const parsed = kind === "time" ? clock(draft) : kind === "duration" ? hours(draft) : draft.trim();
  const invalid = (kind === "time" || kind === "duration") && !parsed;

  function start() {
    if (locked || kind === "computed") return;
    setDraft(value);
    setEditing(true);
  }
  function commit() {
    if (invalid) { setEditing(false); return; } // not a valid time: keep the old value
    setEditing(false);
    if (parsed !== value) onCommit(parsed);
  }
  function onKeyDown(e) {
    if (e.key === "Escape") { e.preventDefault(); setEditing(false); }
    else if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); commit(); }
  }

  if (editing) {
    const shared = {
      ref, value: draft, onBlur: commit, onKeyDown, "aria-invalid": invalid || undefined,
      onChange: (e) => { setDraft(e.target.value); if (e.target.tagName === "TEXTAREA") autoGrow(e.target, 400); },
    };
    return (
      <td className={`cell is-editing${invalid ? " is-invalid" : ""}`}>
        {kind === "time" || kind === "duration"
          ? <input {...shared} inputMode="numeric" maxLength={5} placeholder={kind === "time" ? "HH:MM" : "H:MM"} />
          : <textarea {...shared} rows={1} />}
      </td>
    );
  }
  const editable = !locked && kind !== "computed";
  return (
    <td
      className={`cell${editable ? " is-editable" : ""}${kind === "computed" ? " is-computed" : ""}`}
      title={kind === "computed" ? "Calculated from Start and End" : editable ? "Click to edit" : undefined}
      tabIndex={editable ? 0 : undefined}
      onClick={start}
      onKeyDown={(e) => { if (editable && (e.key === "Enter" || e.key === "F2")) { e.preventDefault(); start(); } }}
    >
      <span className="cell-text">{value || "—"}</span>
      {editable && <span className="cell-edit" aria-hidden="true"><Icon name="pencil" /></span>}
    </td>
  );
}

/**
 * The EOD email with its task table editable cell by cell (hover shows a pencil; click, type, Enter).
 * Start/End accept HH:MM; Time taken is calculated from them (editable only when both are 00:00).
 * Each change calls onChange(newHtml); the parent asks the server for the final version (summary recounted).
 */
export default function EditableEmail({ html, locked, onChange }) {
  const parsed = useMemo(() => parse(html), [html]);
  if (!parsed) return <div className="preview-body is-html" dangerouslySetInnerHTML={{ __html: sanitizeEmailHtml(html) }} />;
  const { before, after, headers, rows } = parsed;
  const [si, ei, ti] = ["Start", "End", "Time taken"].map((h) => headers.indexOf(h));

  function kindOf(row, c) {
    if (c === si || c === ei) return "time";
    if (c === ti) {
      const noTimes = (clock(row[si]) || "00:00") === "00:00" && (clock(row[ei]) || "00:00") === "00:00";
      return noTimes ? "duration" : "computed";
    }
    return "text";
  }

  return (
    <div className="preview-body is-html eod-editable">
      {before && <div dangerouslySetInnerHTML={{ __html: sanitizeEmailHtml(before) }} />}
      {!locked && (
        <p className="eod-edit-hint">
          <Icon name="pencil" />
          <span>Click any cell to edit it. Time taken is worked out from Start and End.</span>
        </p>
      )}
      <table>
        <thead>
          <tr>{headers.map((h) => <th key={h}>{h}</th>)}</tr>
        </thead>
        <tbody>
          {rows.map((row, r) => (
            <tr key={r}>
              {row.map((value, c) => (
                <Cell
                  key={`${r}:${c}:${value}`}
                  value={value}
                  kind={kindOf(row, c)}
                  locked={locked}
                  onCommit={(v) => onChange(withCell(html, r, c, v, headers))}
                />
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      {after && <div dangerouslySetInnerHTML={{ __html: sanitizeEmailHtml(after) }} />}
    </div>
  );
}
