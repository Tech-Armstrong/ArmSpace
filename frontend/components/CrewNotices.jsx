"use client";
import { useCallback, useEffect, useRef, useState } from "react";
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
    const all = [...new Set([...seen(userId), ...keys])].slice(-400);
    localStorage.setItem(seenKey(userId), JSON.stringify(all));
  } catch { /* private mode: they may show again next time */ }
}

export const NOTICE_ICON = { away: "plane", asked: "note", wait: "inbox", approved: "check", rejected: "x", announce: "megaphone" };
export const NOTICE_TITLE = { away: "On leave", asked: "Applied for leave", wait: "Needs your approval", approved: "Approved",
  rejected: "Declined", announce: "Announcement" };

const EVERY = 5000; // how often an open, visible page asks "anything new?" (one tiny request)
const SHOW_FOR = { wait: 14000, announce: 12000 }; // how long a notification stays; others 8 s
const MAX_SHOWN = 4;

/** Live notifications in the top right corner: a leave request waiting for you, your own request decided, someone
 * in your team away, a new announcement. The page asks the server every few seconds whether anything changed
 * (/api/crew/pulse) and fetches the notices only when it did. onChange runs then too, so badges and open pages
 * refresh without a reload. Each notice shows once per device. */
export default function CrewNotices({ userId, onOpen, onChange }) {
  const [shown, setShown] = useState([]);
  const stamp = useRef(null);
  const timers = useRef(new Map());
  const changeRef = useRef(onChange);
  changeRef.current = onChange;

  const dismiss = useCallback((key) => {
    clearTimeout(timers.current.get(key));
    timers.current.delete(key);
    setShown((s) => s.filter((n) => n.key !== key));
  }, []);

  const fetchNotices = useCallback(async () => {
    const d = await api.crewNotices().catch(() => null);
    if (!d) return;
    const done = seen(userId);
    const fresh = (d.notices || []).filter((n) => !done.has(n.key));
    if (!fresh.length) return;
    remember(userId, fresh.map((n) => n.key)); // shown now: never again
    setShown((s) => [...fresh.filter((n) => !s.some((x) => x.key === n.key)), ...s].slice(0, MAX_SHOWN + 4));
    for (const n of fresh) {
      timers.current.set(n.key, setTimeout(() => dismiss(n.key), SHOW_FOR[n.kind] || 8000));
    }
  }, [userId, dismiss]);

  useEffect(() => {
    if (!userId) return undefined;
    let live = true;
    let busy = false;
    async function check() {
      if (busy || document.visibilityState !== "visible") return;
      busy = true;
      try {
        const r = await api.crewPulse().catch(() => null);
        if (!live || !r) return;
        if (stamp.current === null) { stamp.current = r.stamp; return; } // first look: the notices are fetched below
        if (r.stamp !== stamp.current) {
          stamp.current = r.stamp;
          await fetchNotices();
          changeRef.current?.();
        }
      } finally {
        busy = false;
      }
    }
    const first = setTimeout(() => { fetchNotices(); check(); }, 900); // after the first paint
    const every = setInterval(check, EVERY);
    const back = () => { if (document.visibilityState === "visible") check(); };
    document.addEventListener("visibilitychange", back);
    window.addEventListener("focus", back);
    const all = timers.current;
    return () => {
      live = false;
      clearTimeout(first);
      clearInterval(every);
      document.removeEventListener("visibilitychange", back);
      window.removeEventListener("focus", back);
      for (const t of all.values()) clearTimeout(t);
      all.clear();
    };
  }, [userId, fetchNotices]);

  if (!shown.length || typeof document === "undefined") return null;

  return createPortal(
    <div className="toasts" role="region" aria-label="Notifications" aria-live="polite">
      {shown.slice(0, MAX_SHOWN).map((n) => (
        <div key={n.key} className={`toast-card is-${n.kind}`}
          onMouseEnter={() => clearTimeout(timers.current.get(n.key))}
          onMouseLeave={() => timers.current.set(n.key, setTimeout(() => dismiss(n.key), 4000))}>
          {n.kind === "away" || n.kind === "asked" || n.kind === "wait"
            ? <span className="crew-avatar is-sm">{initials(n.name)}</span>
            : <span className="toast-icon"><Icon name={NOTICE_ICON[n.kind] || "note"} /></span>}
          <div className="toast-text">
            <span className="toast-tag">{NOTICE_TITLE[n.kind] || "Note"}{n.kind === "announce" && n.name ? ` · ${n.name}` : ""}</span>
            <p>{n.text}</p>
            {n.tab !== "home" && (
              <button type="button" className="link toast-go" onClick={() => { dismiss(n.key); onOpen?.(n.tab === "calendar" ? "leave" : n.tab); }}>
                {n.kind === "wait" ? "Review now" : "Open in Crew"}
              </button>
            )}
          </div>
          <button type="button" className="icon-btn toast-x" aria-label="Dismiss" onClick={() => dismiss(n.key)}><Icon name="x" /></button>
        </div>
      ))}
      {shown.length > MAX_SHOWN && <div className="toast-more">+{shown.length - MAX_SHOWN} more</div>}
    </div>,
    document.body,
  );
}
