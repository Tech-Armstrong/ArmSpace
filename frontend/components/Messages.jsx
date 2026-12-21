"use client";
import { useEffect, useMemo, useState } from "react";

import AddMore, { looksLikeDraft } from "./AddMore";
import Icon from "./Icon";
import { formatDate, istWall, markdownToHtml } from "@/lib/utils";

const STARTERS = [
  ["Today’s emails", "A brief of everything that arrived today", "Summarize the emails I received today."],
  ["Yesterday", "Catch up on what you missed", "Summarize the emails I received yesterday."],
  ["Needs a reply", "Emails from the last 3 days waiting on you",
    "Which emails from the last 3 days need a reply from me? Summarize each one, date-wise."],
  ["Attachments this week", "Files people have sent you",
    "Summarize the emails with attachments I received in the last 7 days, date-wise, and say what each file is."],
];

export function Welcome({ busy, onPick, onEod }) {
  return (
    <div className="welcome">
      <p className="welcome-date">{formatDate(istWall(), { weekday: "long", day: "numeric", month: "long" })}</p>
      <h2 className="welcome-title">What should we go through?</h2>
      <button type="button" className="eod-card" disabled={busy} onClick={onEod}>
        <span className="eod-card-icon"><Icon name="mail" /></span>
        <span className="starter-text">
          <span className="starter-label">Write today’s EOD</span>
          <span className="starter-hint">A detailed report from today’s emails and meetings. You review it, add points, then send.</span>
        </span>
        <Icon name="arrow" />
      </button>
      <div className="starters">
        {STARTERS.map(([label, hint, prompt]) => (
          <button key={label} type="button" className="starter" disabled={busy} onClick={() => onPick(prompt)}>
            <span className="starter-text">
              <span className="starter-label">{label}</span>
              <span className="starter-hint">{hint}</span>
            </span>
            <Icon name="arrow" />
          </button>
        ))}
      </div>
    </div>
  );
}

const MEETING_STARTERS = [
  ["Today’s meetings", "Summary, decisions and action items",
    "Summarize all my Granola meetings from today. For each meeting give the title, time (IST), attendees, a short " +
    "summary, the decisions made and the action items with owners."],
  ["Yesterday’s meetings", "Catch up on what was discussed",
    "Summarize all my Granola meetings from yesterday. For each meeting give the title, time (IST), attendees, a " +
    "short summary, the decisions made and the action items with owners."],
  ["Action items this week", "Everything you or others committed to",
    "List the action items from my Granola meetings in the last 7 days, grouped by meeting (date-wise), with the " +
    "owner and any due date mentioned."],
  ["Recent meetings", "The last 7 days, with titles and attendees",
    "List my Granola meetings from the last 7 days, date-wise, with the title, time (IST) and attendees of each."],
  ["Latest transcript", "The full raw transcript of your last meeting",
    "Give me the full raw transcript of my most recent Granola meeting, with speaker labels and times."],
];

/** Meetings workspace: Granola starters, or a connect card while Granola isn't connected. */
export function MeetingsWelcome({ busy, connected, connecting, onPick, onConnect }) {
  return (
    <div className="welcome">
      <p className="welcome-date">{formatDate(istWall(), { weekday: "long", day: "numeric", month: "long" })}</p>
      <h2 className="welcome-title">Which meetings should we go through?</h2>
      {!connected ? (
        <button type="button" className="eod-card" disabled={connecting} onClick={onConnect}>
          <span className="eod-card-icon"><Icon name="calendar" /></span>
          <span className="starter-text">
            <span className="starter-label">{connecting ? "Opening Granola…" : "Connect Granola"}</span>
            <span className="starter-hint">
              Sign in with your Granola account once. After that, ask about any meeting: summaries, action items or the
              full transcript.
            </span>
          </span>
          <Icon name="arrow" />
        </button>
      ) : (
        <div className="starters">
          {MEETING_STARTERS.map(([label, hint, prompt]) => (
            <button key={label} type="button" className="starter" disabled={busy} onClick={() => onPick(prompt)}>
              <span className="starter-text">
                <span className="starter-label">{label}</span>
                <span className="starter-hint">{hint}</span>
              </span>
              <Icon name="arrow" />
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

export function Ask({ text }) {
  return (
    <div className="ask">
      <div className="ask-text">{text}</div>
    </div>
  );
}

export function Reply({ reply, todos, time, busy, onAddToNotes, onCopy, onAddMore }) {
  const html = useMemo(() => markdownToHtml(reply), [reply]);
  const isDraft = useMemo(() => looksLikeDraft(reply), [reply]);
  return (
    <article className="reply">
      <div className="reply-meta">
        <span className="reply-who">Assistant</span>
        <span>{time}</span>
      </div>
      <div className="prose" dangerouslySetInnerHTML={{ __html: html }} />
      {todos?.length > 0 && (
        <details className="steps">
          <summary>{`${todos.length} step${todos.length > 1 ? "s" : ""} taken`}</summary>
          <ol>
            {todos.map((t, i) => (
              <li key={i} className={t.status === "completed" ? "is-done" : ""}>{t.content}</li>
            ))}
          </ol>
        </details>
      )}
      <div className="reply-tools">
        <button type="button" className="tool" onClick={onAddToNotes}>
          <Icon name="note" />
          <span>Add to notes</span>
        </button>
        <button type="button" className="tool" onClick={onCopy}>
          <Icon name="copy" />
          <span>Copy</span>
        </button>
      </div>
      {isDraft && onAddMore && <AddMore busy={busy} onSubmit={onAddMore} />}
    </article>
  );
}

export function Notice({ message }) {
  return (
    <div className="notice">
      <strong>That didn’t work. </strong>
      <span>{message}</span>
    </div>
  );
}

export function Working() {
  const [secs, setSecs] = useState(0);
  useEffect(() => {
    const start = Date.now();
    const t = setInterval(() => setSecs(Math.round((Date.now() - start) / 1000)), 1000);
    return () => clearInterval(t);
  }, []);
  return (
    <div className="working">
      <span className="working-bar" />
      <span>Working</span>
      <span className="working-secs">{secs >= 3 ? `${secs}s` : ""}</span>
    </div>
  );
}
