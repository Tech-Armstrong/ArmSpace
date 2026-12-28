"use client";
import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import Icon from "./Icon";
import { initials } from "./Crew";
import { api } from "@/lib/api";

// Notes already shown on this device, per person, so each one pops up once.
const seenKey = (userId) => `crew-seen:${userId}`;
function seen(userId) {
  try { return new Set(JSON.parse(localStorage.getItem(seenKey(userId)) || "[]")); } catch { return new Set(); }
}
function remember(userId, keys) {
  try {
    const all = [...seen(userId), ...keys].slice(-400);
    localStorage.setItem(seenKey(userId), JSON.stringify(all));
  } catch { /* private mode: they may show again next time */ }
}

const ICON = { away: "plane", asked: "note", wait: "inbox", approved: "check", rejected: "x" };
const TITLE = { away: "On leave", asked: "Applied for leave", wait: "Needs your approval", approved: "Approved", rejected: "Declined" };

/** A friendly pop-up when ArmSpace opens: who in your team is on leave, requests waiting for you, and what happened
 * to your own requests. Each note shows once on this device. */
export default function CrewNotices({ userId, onOpen }) {
  const [notes, setNotes] = useState([]);
  const button = useRef(null);

  useEffect(() => {
    if (!userId) return undefined;
    let live = true;
    const t = setTimeout(() => { // after the page has settled, so it doesn't fight the first paint
      api.crewNotices().then((d) => {
        if (!live) return;
        const done = seen(userId);
        setNotes((d.notices || []).filter((n) => !done.has(n.key)));
      }).catch(() => {});
    }, 1200);
    return () => { live = false; clearTimeout(t); };
  }, [userId]);

  useEffect(() => {
    if (!notes.length) return undefined;
    button.current?.focus();
    const onKey = (e) => { if (e.key === "Escape") close(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  if (!notes.length) return null;

  function close() {
    remember(userId, notes.map((n) => n.key));
    setNotes([]);
  }
  function open() {
    const tab = notes.some((n) => n.kind === "wait") ? "team" : notes[0].tab;
    close();
    onOpen?.(tab);
  }

  const away = notes.filter((n) => n.kind === "away" || n.kind === "asked");
  const title = away.length && away.length === notes.length
    ? (away.length === 1 ? "A heads-up about your team" : `${away.length} heads-ups about your team`)
    : notes.length === 1 ? "A quick heads-up" : `${notes.length} quick heads-ups`;

  return createPortal(
    <div className="crew-notice-overlay" onClick={(e) => e.target === e.currentTarget && close()}>
      <div className="crew-notice" role="dialog" aria-modal="true" aria-labelledby="crewNoticeTitle">
        <div className="crew-notice-head">
          <span className="crew-notice-mark"><Icon name="users" /></span>
          <div>
            <p className="crew-notice-kicker">Crew</p>
            <h2 id="crewNoticeTitle">{title}</h2>
          </div>
          <button type="button" className="icon-btn" aria-label="Close" onClick={close}><Icon name="x" /></button>
        </div>
        <ul className="crew-notice-list">
          {notes.slice(0, 6).map((n) => (
            <li key={n.key} className={`is-${n.kind}`}>
              {n.kind === "away" || n.kind === "asked" || n.kind === "wait"
                ? <span className="crew-avatar">{initials(n.name)}</span>
                : <span className="crew-notice-icon"><Icon name={ICON[n.kind] || "note"} /></span>}
              <div>
                <span className="crew-notice-tag"><Icon name={ICON[n.kind] || "note"} />{TITLE[n.kind] || "Note"}</span>
                <p>{n.text}</p>
              </div>
            </li>
          ))}
          {notes.length > 6 && <li className="crew-notice-more">and {notes.length - 6} more in Crew</li>}
        </ul>
        <div className="crew-notice-foot">
          <button type="button" className="btn btn-quiet" onClick={open}>
            {notes.some((n) => n.kind === "wait") ? "Review in Crew" : "Open Crew"}
          </button>
          <button type="button" className="btn btn-primary" ref={button} onClick={close}>Got it</button>
        </div>
      </div>
    </div>,
    document.body,
  );
}
