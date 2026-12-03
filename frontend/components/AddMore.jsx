"use client";
import { useEffect, useRef, useState } from "react";

import Icon from "./Icon";
import { autoGrow } from "@/lib/utils";

/** Replies that read like an email or report draft get the "More to say?" option. */
export function looksLikeDraft(text) {
  const head = text.trim().split("\n").slice(0, 3).join("\n");
  const greeting = /^\s*(\*\*)?(hi|hello|hey|dear|good (morning|afternoon|evening))\b/im.test(head);
  const signoff = /\n\s*(thanks|thank you|regards|best|best regards|warm regards|kind regards|cheers|sincerely)\b[^\n]{0,40}(\n|$)/i
    .test(text);
  const subject = /^\s*(\*\*)?subject\s*:/im.test(head);
  return subject || (greeting && signoff);
}

const POINT_RULES =
  "- A point may be a whole paragraph describing several tasks. Split it into its separate tasks and handle each " +
  "one on its own; don't drop any task or detail from it.\n" +
  "- Put each task into the numbered section it belongs to, or start a new numbered section with a bold heading if " +
  "it is a different topic. Do NOT collect them in a separate \"Additional tasks\" or \"Other updates\" section.\n" +
  "- Every section needs at least 3-4 full lines of detail (one specific sentence per line), for the existing " +
  "sections and the new ones.\n" +
  "- No colleagues' names, email addresses or times in the body. Client names, schemes, folios and amounts stay " +
  "wherever my EOD format lists clients.\n" +
  "- If I mention times or durations (e.g. 10:00–15:30, 30 min), keep them exactly as I wrote them.\n" +
  "- Use only facts from the draft and my points; don't invent numbers, names or outcomes.\n";

function listPoints(points) {
  return points.map((p, i) => `${i + 1}. ${p.trim().replace(/\s*\n\s*/g, " ")}`).join("\n");
}

/** Decline message for the EOD approval card: the assistant rewrites the report with these points and asks again. */
export function buildEodFeedback(points) {
  return (
    "Not yet: add these points to the EOD report before sending. Rewrite the whole report.\n" + POINT_RULES +
    "- Keep the same subject, greeting and sign-off. Then call send_eod_report again with the updated report.\n\n" +
    "My points:\n" + listPoints(points)
  );
}

/** Builds the request that turns the user's points into a detailed, updated email. */
export function buildUpdateRequest(points) {
  return (
    "Rewrite the email you just drafted as one complete, updated EOD that includes the points below.\n" + POINT_RULES +
    "- Keep the same subject, greeting and sign-off. Reply with only the full updated email.\n\nMy points:\n" +
    listPoints(points)
  );
}

/**
 * "More to say?" under a draft: one or more boxes where you write freely (a few words or a whole paragraph with
 * several tasks), + adds another box, then the assistant rewrites the email with all of it in detail.
 */
export default function AddMore({
  busy, onSubmit, label = "More to say? Add tasks or points", submitLabel = "Update email", startOpen = false,
  onCancel,
}) {
  const [open, setOpen] = useState(startOpen);
  const [points, setPoints] = useState([""]);
  const [focusIndex, setFocusIndex] = useState(startOpen ? 0 : null);
  const rows = useRef([]);

  useEffect(() => {
    if (focusIndex !== null) {
      rows.current[focusIndex]?.focus();
      setFocusIndex(null);
    }
  }, [focusIndex, points]);

  useEffect(() => {
    rows.current.forEach((el) => el && autoGrow(el, 320));
  }, [points, open]);

  const filled = points.map((p) => p.trim()).filter(Boolean);

  function addRow(after = points.length - 1) {
    setPoints((all) => [...all.slice(0, after + 1), "", ...all.slice(after + 1)]);
    setFocusIndex(after + 1);
  }

  function removeRow(i) {
    setPoints((all) => (all.length === 1 ? [""] : all.filter((_, j) => j !== i)));
    setFocusIndex(Math.max(0, i - 1));
  }

  function submit() {
    if (!filled.length || busy) return;
    onSubmit(filled);
    setOpen(false);
    setPoints([""]);
  }

  if (!open) {
    return (
      <button
        type="button"
        className="more-trigger"
        disabled={busy}
        onClick={() => { setOpen(true); setFocusIndex(0); }}
      >
        <Icon name="plus" />
        <span>{label}</span>
      </button>
    );
  }

  return (
    <section className="more" aria-label="Add more to this email">
      <header className="more-head">
        <h3>More to say?</h3>
        <p>
          Write what else you did, in your own words: a few words, or a whole paragraph with several tasks. I’ll
          split it into tasks, put each one in the right section and write it up in detail.
        </p>
      </header>

      <ol className="more-list">
        {points.map((p, i) => (
          <li key={i} className="more-row">
            <span className="more-num" aria-hidden="true">{i + 1}</span>
            <textarea
              ref={(el) => (rows.current[i] = el)}
              rows={2}
              value={p}
              placeholder={
                i === 0
                  ? "e.g. Fixed the AMC downloader timeout and re-ran the November batch. Also reviewed the Q2 factsheet with the RM team and sent them the corrected allocation numbers."
                  : "Another point or paragraph"
              }
              aria-label={`Point ${i + 1}`}
              onChange={(e) => setPoints((all) => all.map((x, j) => (j === i ? e.target.value : x)))}
              onKeyDown={(e) => {
                if (e.key === "Enter" && (e.ctrlKey || e.metaKey) && !e.nativeEvent.isComposing) {
                  e.preventDefault();
                  submit();
                } else if (e.key === "Backspace" && !p && points.length > 1) {
                  e.preventDefault();
                  removeRow(i);
                }
              }}
            />
            {points.length > 1 && (
              <button type="button" className="more-del" aria-label={`Remove point ${i + 1}`} onClick={() => removeRow(i)}>
                <Icon name="x" />
              </button>
            )}
          </li>
        ))}
      </ol>

      <button type="button" className="more-add" onClick={() => addRow()}>
        <span className="more-add-icon"><Icon name="plus" /></span>
        <span>Add another point</span>
      </button>

      <div className="more-actions">
        <button type="button" className="btn btn-primary" disabled={!filled.length || busy} onClick={submit}>
          {filled.length > 1 ? `${submitLabel} with ${filled.length} points` : submitLabel}
        </button>
        <button type="button" className="btn btn-quiet" onClick={() => { setOpen(false); onCancel?.(); }}>Cancel</button>
        <span className="more-hint"><kbd>Enter</kbd> new line · <kbd>Ctrl</kbd>+<kbd>Enter</kbd> update</span>
      </div>
    </section>
  );
}
