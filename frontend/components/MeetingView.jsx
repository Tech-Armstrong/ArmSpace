"use client";
/**
 * Meetings tab: a day's meetings and one meeting's notes, in the Meeting Transcriber's layout.
 *
 * DayMeetings:  the Granola meetings of one day (click a day in the rail), then its Google Meet calls -> pick one.
 * A Google Meet call (meeting.meet_id) opens here too: notes from its Meet transcript, files in Drive.
 * MeetingView:  Summary (mentioned people/places, time per topic, sentiment & tone, the template notes),
 *               Action items (a checklist kept in this browser), Transcript (read from Granola when opened),
 *               and an "Ask about this meeting" box that hands a question to the assistant.
 * The notes come from POST /api/meetings/notes: saved ones at once, new ones written in the background while this
 * page asks again every few seconds.
 */
import { useEffect, useMemo, useRef, useState } from "react";

import Icon from "./Icon";
import Loader from "./Loader";
import { MeetDay, MeetFiles } from "./MeetCalls";
import { api } from "@/lib/api";
import { clockTime, formatDate, istWall, markdownToHtml, storage } from "@/lib/utils";

// Validated categorical palette (from the Meeting Transcriber; passes adjacent CVD checks for up to 8 slices).
const TOPIC_COLORS = ["#2a78d6", "#008300", "#e87ba4", "#eda100", "#1baf7a", "#eb6834", "#4a3aa7", "#e34948"];
const TONES = ["positive", "neutral", "mixed", "tense", "negative"];
const POLL_MS = 4000;

const toneOf = (t) => (TONES.includes(t) ? t : "neutral");
const longDate = (d) => formatDate(d, { weekday: "short", day: "numeric", month: "short", year: "numeric" });

function minutes(seconds) {
  if (!seconds) return "";
  const m = Math.round(seconds / 60);
  return m >= 60 ? `${Math.floor(m / 60)} h ${m % 60} min` : `${m} min`;
}

function duration(seconds) {
  const m = Math.floor(seconds / 60), s = seconds % 60;
  return m ? `${m}m ${s}s` : `${s}s`;
}

/** "System audio (Ravi Shah)" -> "Ravi Shah"; "Microphone" -> "You". */
function speakerName(label) {
  const named = /\(([^)]+)\)\s*$/.exec(label || "");
  if (named) return named[1];
  if (/^microphone$/i.test(label || "")) return "You";
  if (/^system audio$/i.test(label || "")) return "Other side";
  return label || "";
}

// ---------- the notes Markdown: sections and action items ----------
const ACTION_HEADING = /^#{1,3}\s+.*(action items|commitments?)\b/i;
const HEADING = /^#{1,3}\s+/;

const DISCLOSURE_HEADING = /^#{1,3}\s+.*(disclosure|suitability)/i;
const ATTENDEES_HEADING = /^#{1,3}\s+attendees\b/i;  // already in the People card: not shown twice

/** Splits the notes for the tabs: the action / commitment sections (Action items), Disclosures & Suitability (its own
 * tab, client meetings only) and everything else (Summary) without the Attendees section. The download keeps it all. */
function splitNotes(md) {
  const lines = (md || "").replace(/\r\n/g, "\n").split("\n");
  const rest = [], actions = [], disclosures = [];
  for (let i = 0; i < lines.length;) {
    const t = lines[i].trim();
    const into = ACTION_HEADING.test(t) ? actions : DISCLOSURE_HEADING.test(t) ? disclosures
      : ATTENDEES_HEADING.test(t) ? null : undefined;
    if (into === undefined) { rest.push(lines[i++]); continue; }
    const section = [lines[i++]];
    while (i < lines.length && !HEADING.test(lines[i].trim())) section.push(lines[i++]);
    if (into) into.push(...section);
  }
  return { rest: rest.join("\n").trim(), actions: actions.join("\n").trim(), disclosures: disclosures.join("\n").trim() };
}

const cellsOf = (line) => line.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim().replace(/^\*\*|\*\*$/g, ""));
const isTableRow = (line) => /^\s*\|.*\|\s*$/.test(line);
const isTableRule = (line) => /^\s*\|[\s:|-]+\|\s*$/.test(line);
const NONE = /^_?none( identified)?\.?_?$|^no (client|advisor) commitments/i;

/** The action sections as groups of checklist items: [{ title, items: [{ task, owner, due, ts }] }]. */
function parseActions(md) {
  const groups = [];
  let group = null, header = null;
  for (const raw of (md || "").split("\n")) {
    const line = raw.trim();
    const h = /^#{1,3}\s+(.*)$/.exec(line);
    if (h) { group = { title: h[1].replace(/\*\*/g, ""), items: [] }; groups.push(group); header = null; continue; }
    if (!group || !line) continue;
    if (isTableRow(line)) {
      if (isTableRule(line)) continue;
      const cells = cellsOf(line);
      if (!header) { header = cells.map((c) => c.toLowerCase()); continue; }
      const col = (...names) => header.findIndex((h) => names.some((n) => h.includes(n)));
      const iTask = col("task", "commitment", "action", "item");
      const iOwner = col("owner", "advisor", "client", "who");
      const iDue = col("due", "date", "when");
      const iTs = col("timestamp", "time");
      const task = cells[iTask !== -1 ? iTask : cells.length > 1 ? 1 : 0] || "";
      if (!task || NONE.test(task)) continue;
      group.items.push({
        task,
        owner: iOwner !== -1 && iOwner !== iTask ? cells[iOwner] : "",
        due: iDue !== -1 && iDue !== iTask ? cells[iDue] : "",
        ts: iTs !== -1 && iTs !== iDue ? cells[iTs] : "",
      });
      continue;
    }
    const bullet = /^(?:[-*]|\d+\.)\s+(.*)$/.exec(line);
    if (bullet && !NONE.test(bullet[1])) {
      group.items.push({ task: bullet[1].replace(/\*\*/g, ""), owner: "", due: "", ts: "" });
    }
  }
  return groups.filter((g) => g.items.length);
}

/** "12:34", "[1:02:03]", "~ 12:34" -> seconds into the meeting, or null. */
function tsSeconds(text) {
  const m = /(\d{1,2}):(\d{2})(?::(\d{2}))?/.exec(text || "");
  if (!m) return null;
  return m[3] ? +m[1] * 3600 + +m[2] * 60 + +m[3] : +m[1] * 60 + +m[2];
}

// ---------- a day's meetings ----------
export function DayMeetings({ iso, onOpen, onOpenMeet }) {
  const [state, setState] = useState({ loading: true, error: "", meetings: [] });

  useEffect(() => {
    let live = true;
    setState({ loading: true, error: "", meetings: [] });
    api.meetingsOfDay(iso)
      .then((r) => live && setState({ loading: false, error: "", meetings: r.meetings || [] }))
      .catch((e) => live && setState({ loading: false, error: e.message, meetings: [] }));
    return () => { live = false; };
  }, [iso]);

  const day = new Date(`${iso}T12:00:00`);
  return (
    <div className="mtg-day">
      <p className="welcome-date">{longDate(day)}</p>
      <h1 className="mtg-day-title">Meetings</h1>
      {state.loading && <Loader label="Reading Granola…" />}
      {state.error && <div className="mtg-error">{state.error}</div>}
      {!state.loading && !state.error && !state.meetings.length && (
        <p className="mtg-empty">No Granola meetings on this day.</p>
      )}
      <ul className="mtg-list">
        {state.meetings.map((m) => {
          const start = istWall(m.start);
          const end = m.end ? istWall(m.end) : null;
          return (
            <li key={m.granola_id}>
              <button type="button" className="mtg-card" onClick={() => onOpen(m)}>
                <span className="mtg-card-time">{clockTime(start)}{end ? `–${clockTime(end)}` : ""}</span>
                <span className="mtg-card-title">{m.title}</span>
                {m.people?.length > 0 && <span className="mtg-card-people">{m.people.length} attendees</span>}
                <Icon name="arrow" />
              </button>
            </li>
          );
        })}
      </ul>
      {onOpenMeet && <MeetDay iso={iso} onOpen={onOpenMeet} />}
    </div>
  );
}

// ---------- summary tab parts ----------
// "Name <email>" / "email" / "Name" -> { name, email }
function attendee(s) {
  const email = (String(s).match(/[\w.+-]+@[\w-]+(?:\.[\w-]+)+/) || [""])[0];
  const name = String(s).split("<")[0].replace(/"/g, "").trim();
  return { name: name && name !== email ? name : email.split("@")[0], email };
}

const nameKey = (s) => String(s).toLowerCase().replace(/[^a-z ]/g, "").trim();

// Someone mentioned is the same person as an attendee when one name holds the other ("Manju" / "Manju Mastakar").
function sameName(a, b) {
  const x = nameKey(a), y = nameKey(b);
  if (!x || !y) return false;
  return x === y || ` ${x} `.includes(` ${y} `) || ` ${y} `.includes(` ${x} `);
}

// Is this attendee the meeting's client, shown under a Granola / email name like "Arjun K42" or "arjun.k42"?
// Every part of their name (digits dropped; else the email's local part) must be a part of the client's name or its
// initial, and at least one a whole part: "Arjun K" = Arjun Ravi Kumar, but "Meera Kumar" is not.
const parts = (s) => String(s || "").toLowerCase().replace(/[^a-z]+/g, " ").trim().split(" ").filter(Boolean);
function isClient(a, client) {
  const want = parts(client?.name).filter((t) => t.length > 1);
  if (!want.length) return false;
  const mine = parts(a.name).length ? parts(a.name) : parts(a.email.split("@")[0]);
  const fits = (t) => want.includes(t) || (t.length === 1 && want.some((w) => w[0] === t));
  return mine.length > 0 && mine.every(fits) && mine.some((t) => t.length > 1 && want.includes(t));
}

function Entities({ entities, attendees, client, source = "Granola" }) {
  const present = (attendees || []).map(attendee);
  const who = client ? present.findIndex((a) => isClient(a, client)) : -1;  // one attendee at most is the client
  if (who >= 0) present[who] = { ...present[who], shown: present[who].name, name: client.name, client: true };
  const mentioned = (Array.isArray(entities?.People) ? entities.People : [])
    .filter((p) => !present.some((a) => sameName(a.name, p)));
  return (
    <section className="mtg-card-box">
      <h3>People</h3>
      <div className="mtg-ent-group">
        <div className="mtg-ent-label">Attendees</div>
        {present.length ? (
          <div className="mtg-chips">
            {present.map((a) => (
              <span className="mtg-chip is-attendee" key={a.email || a.name}
                title={a.client ? `Client · in ${source} as ${a.shown}${a.email ? ` <${a.email}>` : ""}` : a.email}>{a.name}</span>
            ))}
          </div>
        ) : (
          <p className="mtg-empty">{source} has no list of attendees for this meeting.</p>
        )}
      </div>
      <div className="mtg-ent-group">
        <div className="mtg-ent-label">People mentioned</div>
        {mentioned.length ? (
          <div className="mtg-chips">{mentioned.map((v) => <span className="mtg-chip" key={v}>{v}</span>)}</div>
        ) : (
          <p className="mtg-empty">No one else was named.</p>
        )}
      </div>
    </section>
  );
}

function TopicsDonut({ topics }) {
  if (!topics || topics.length < 2) {
    return (
      <section className="mtg-card-box">
        <h3>Time spent per topic</h3>
        <p className="mtg-empty">Not enough topics to chart.</p>
      </section>
    );
  }
  const R = 70, r = 44, C = 90;
  const mid = (R + r) / 2, circ = 2 * Math.PI * mid, width = R - r;
  let offset = 0;
  const arcs = topics.map((t, i) => {
    const len = (t.percent / 100) * circ;
    const dash = Math.max(len - 2, 0); // 2px gap between slices
    const el = (
      <circle key={t.topic} cx={C} cy={C} r={mid} fill="none" stroke={TOPIC_COLORS[i % TOPIC_COLORS.length]}
        strokeWidth={width} strokeDasharray={`${dash} ${circ - dash}`} strokeDashoffset={-offset}
        transform={`rotate(-90 ${C} ${C})`}>
        <title>{`${t.topic} — ${t.percent}%`}</title>
      </circle>
    );
    offset += len;
    return el;
  });
  return (
    <section className="mtg-card-box">
      <h3>Time spent per topic</h3>
      <p className="mtg-approx">Approximate — estimated from the transcript, not exact timing.</p>
      <div className="mtg-donut">
        <svg width={C * 2} height={C * 2} viewBox={`0 0 ${C * 2} ${C * 2}`} role="img" aria-label="Time spent per topic">
          {arcs}
          <text x={C} y={C - 4} textAnchor="middle" className="mtg-donut-label">time by</text>
          <text x={C} y={C + 12} textAnchor="middle" className="mtg-donut-label">topic</text>
        </svg>
        <div className="mtg-legend">
          {topics.map((t, i) => (
            <div className="mtg-legend-row" key={t.topic}>
              <span className="mtg-swatch" style={{ background: TOPIC_COLORS[i % TOPIC_COLORS.length] }} />
              <span className="mtg-legend-topic">{t.topic}</span>
              <span className="mtg-legend-pct">{t.percent}%</span>
              <span className="mtg-legend-time">{duration(t.seconds)}</span>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}

function Sentiment({ sentiment }) {
  if (!sentiment?.overall) return null;
  return (
    <section className="mtg-card-box">
      <h3>Sentiment &amp; tone</h3>
      <p className="mtg-approx">Estimated from the discussion’s wording, not the subject matter.</p>
      <div className="mtg-tone-overall">
        <span className={`mtg-tone tone-${toneOf(sentiment.overall)}`}>{sentiment.overall}</span>
        {sentiment.note && <span className="mtg-tone-note">{sentiment.note}</span>}
      </div>
      {(sentiment.topics || []).map((t) => {
        const score = Math.max(-1, Math.min(1, Number(t.score) || 0));
        const half = Math.abs(score) * 50;
        return (
          <div className="mtg-sent-row" key={t.topic}>
            <span className="mtg-sent-topic">{t.topic}</span>
            <span className="mtg-sent-track">
              <span className="mtg-sent-mid" />
              <span className={`mtg-sent-fill fill-${toneOf(t.sentiment)}`}
                style={{ left: `${score >= 0 ? 50 : 50 - half}%`, width: `${half}%` }} />
            </span>
            <span className={`mtg-tone mtg-tone-sm tone-${toneOf(t.sentiment)}`}>{t.sentiment}</span>
          </div>
        );
      })}
    </section>
  );
}

// ---------- action items tab ----------
function ActionItems({ meetingId, markdown, onJump }) {
  const groups = useMemo(() => parseActions(markdown), [markdown]);
  const key = `mtg-done:${meetingId}`;
  const [done, setDone] = useState(() => {
    try { return JSON.parse(storage.get(key) || "{}"); } catch { return {}; }
  });
  const toggle = (id) => setDone((d) => {
    const next = { ...d, [id]: !d[id] };
    storage.set(key, JSON.stringify(next));
    return next;
  });
  if (!groups.length) return <p className="mtg-empty">No action items identified.</p>;
  return groups.map((g, gi) => (
    <section className="mtg-card-box" key={g.title}>
      <h3 className="mtg-accent-h">{g.title}</h3>
      <ul className="mtg-checklist">
        {g.items.map((it, ii) => {
          const id = `${gi}-${ii}`;
          const secs = tsSeconds(it.ts);
          return (
            <li key={id} className={done[id] ? "is-done" : ""}>
              <label>
                <input type="checkbox" checked={Boolean(done[id])} onChange={() => toggle(id)} />
                <span>{it.task}</span>
              </label>
              {(it.owner || it.due || it.ts) && (
                <div className="mtg-check-meta">
                  {it.owner && <span className="mtg-chip">{it.owner}</span>}
                  {it.due && <span className="mtg-due">Due: {it.due}</span>}
                  {secs !== null
                    ? <button type="button" className="mtg-ts" onClick={() => onJump(secs)}>⏱ {it.ts}</button>
                    : it.ts && <span className="mtg-due">{it.ts}</span>}
                </div>
              )}
            </li>
          );
        })}
      </ul>
    </section>
  ));
}

// ---------- transcript tab ----------
function Transcript({ meetingId, jumpTo, source = "Granola" }) {
  const [state, setState] = useState({ loading: true, error: "", segments: [], complete: true });
  const [query, setQuery] = useState("");
  const boxRef = useRef(null);

  useEffect(() => {
    let live = true;
    api.meetingTranscript(meetingId)
      .then((r) => live && setState({ loading: false, error: "", segments: r.segments || [], complete: r.complete }))
      .catch((e) => live && setState({ loading: false, error: e.message, segments: [], complete: true }));
    return () => { live = false; };
  }, [meetingId]);

  useEffect(() => { // scroll to the line nearest a timestamp clicked in Action items
    if (jumpTo === null || jumpTo === undefined || !state.segments.length || !boxRef.current) return;
    let best = null;
    state.segments.forEach((s, i) => { if (s.seconds !== null && s.seconds <= jumpTo.secs) best = i; });
    const el = boxRef.current.querySelector(`[data-seg="${best ?? 0}"]`);
    if (el) {
      el.scrollIntoView({ behavior: "smooth", block: "center" });
      el.classList.add("is-flash");
      setTimeout(() => el.classList.remove("is-flash"), 1600);
    }
  }, [jumpTo, state.segments]);

  if (state.loading) return <Loader label={`Reading the transcript from ${source}…`} />;
  if (state.error) return <div className="mtg-error">{state.error}</div>;
  const q = query.trim().toLowerCase();
  const shown = state.segments.map((s, i) => ({ ...s, i })).filter((s) => !q || s.text.toLowerCase().includes(q)
    || speakerName(s.speaker).toLowerCase().includes(q));
  return (
    <div className="mtg-transcript">
      <input className="mtg-search" type="search" placeholder="Search the transcript…" value={query}
        onChange={(e) => setQuery(e.target.value)} aria-label="Search the transcript" />
      {!state.complete && <p className="mtg-approx">This transcript is very long; {source} returned it in part.</p>}
      <div className="mtg-segs" ref={boxRef}>
        {shown.map((s) => (
          <p className="mtg-seg" key={s.i} data-seg={s.i}>
            {s.ts && <span className="mtg-seg-ts">{s.ts}</span>}
            {s.speaker && <span className="mtg-seg-spk">{speakerName(s.speaker)}</span>}
            <span>{s.text}</span>
          </p>
        ))}
        {!shown.length && <p className="mtg-empty">{q ? "No lines match." : "The transcript is empty."}</p>}
      </div>
    </div>
  );
}

// ---------- client meeting or not ----------
const HOW = {
  list: "Matched from your client list",
  tracker: "Matched from your Client Tracker",
  confirmed: "Checked against the transcript",
  user: "Set by you",
};

/** "Client meeting" switch: the user's own say beats the automatic matching. The notes are written again with
 *  the client (wealth) or standard template; for an RM the meeting goes into / out of the history and the tracker. */
function ClientSwitch({ client, how, onSet }) {
  const [open, setOpen] = useState(false);
  const [name, setName] = useState("");
  const [names, setNames] = useState([]);

  function start() {
    setName(client?.name || "");
    setOpen(true);
    if (!names.length) {  // suggestions for an RM: client list + Client Tracker, then meeting folders (others: none)
      Promise.all([api.meetingClientNames().catch(() => null), api.clients().catch(() => null)]).then(([n, r]) => {
        const f = r?.folders || {};
        const all = [...(n?.names || []).map((c) => c.name),
          ...[...(f.existing || []), ...(f.prospects || [])].map((g) => g.name)].filter(Boolean);
        const seen = new Set();
        setNames(all.filter((x) => { const k = x.trim().toLowerCase(); return !seen.has(k) && seen.add(k); }));
      });
    }
  }

  function save(e) {
    e.preventDefault();
    const n = name.trim();
    if (!n) return;
    setOpen(false);
    onSet({ client_meeting: true, client_name: n });
  }

  if (open) {
    return (
      <form className="mtg-switch" onSubmit={save}>
        <label htmlFor="mtg-client-name">Client meeting with</label>
        <input id="mtg-client-name" className="mtg-switch-input" list="mtg-client-names" value={name} autoFocus
          placeholder="Client or prospect name" onChange={(e) => setName(e.target.value)} />
        <datalist id="mtg-client-names">{names.map((n) => <option key={n} value={n} />)}</datalist>
        <button type="submit" className="btn btn-primary btn-sm" disabled={!name.trim()}>Save &amp; rewrite notes</button>
        <button type="button" className="btn btn-quiet btn-sm" onClick={() => setOpen(false)}>Cancel</button>
      </form>
    );
  }
  return (
    <div className="mtg-switch">
      {client ? (
        <>
          <span>{how === "user" ? "You marked this as a client meeting." : "Treated as a client meeting."}</span>
          <button type="button" className="btn btn-quiet btn-sm" onClick={start}>Change client</button>
          <button type="button" className="btn btn-quiet btn-sm" title="Rewrite with the standard template"
            onClick={() => onSet({ client_meeting: false })}>Not a client meeting</button>
        </>
      ) : (
        <>
          <span>{how === "user" ? "You marked this as not a client meeting." : "Not treated as a client meeting."}</span>
          <button type="button" className="btn btn-quiet btn-sm" title="Rewrite with the client meeting template"
            onClick={start}>Mark as client meeting</button>
        </>
      )}
    </div>
  );
}

// ---------- one meeting ----------
export default function MeetingView({ meeting, onAsk, busy }) {
  const [notes, setNotes] = useState(null);
  const [error, setError] = useState("");
  const [waited, setWaited] = useState(0);
  const [tab, setTab] = useState("summary");
  const [jump, setJump] = useState(null);
  const [question, setQuestion] = useState("");
  const [attempt, setAttempt] = useState({ n: 0, refresh: false, classify: null });

  useEffect(() => {
    let live = true, timer = null;
    setNotes(null); setError(""); setWaited(0); setTab("summary"); setJump(null);
    const ask = async (refresh, classify = null) => {
      try {
        const r = await api.meetingNotes(meeting, refresh, classify);
        if (!live) return;
        if (r.status === "working") {
          setWaited(r.seconds || 0);
          timer = setTimeout(() => ask(false), POLL_MS);
          return;
        }
        if (r.error) { setError(r.message || "Couldn't write the notes."); setNotes(r.meeting ? { meeting: r.meeting } : null); return; }
        setNotes(r);
      } catch (e) {
        if (live) setError(e.message);
      }
    };
    ask(attempt.refresh, attempt.classify);
    return () => { live = false; clearTimeout(timer); };
  }, [meeting.granola_id, attempt]); // eslint-disable-line react-hooks/exhaustive-deps

  const split = useMemo(() => splitNotes(notes?.markdown), [notes?.markdown]);
  const source = meeting.meet_id ? "Google Meet" : "Granola";
  const start = istWall(meeting.start);
  const info = notes?.meeting || {};
  const client = info.client;
  const people = info.people?.length ? info.people : meeting.people || [];
  // the client's name is shown once: on their attendee chip when they're an attendee, else on the pill at the top
  const clientAttends = Boolean(client) && people.map(attendee).some((a) => isClient(a, client));

  function download() {
    const lines = [`# ${meeting.title}`, "", `- Date: ${longDate(start)}, ${clockTime(start)} IST`];
    if (notes?.duration_seconds) lines.push(`- Length: ${minutes(notes.duration_seconds)}`);
    if (client) lines.push(`- Client: ${client.name} (${client.status})`);
    lines.push("", notes?.markdown || "");
    if (notes?.topics?.length) {
      lines.push("", "## Time Spent per Topic (approximate)", "");
      notes.topics.forEach((t) => lines.push(`- ${t.topic}: ${t.percent}% (${duration(t.seconds)})`));
    }
    if (notes?.sentiment?.overall) lines.push("", "## Sentiment", "", `${notes.sentiment.overall}: ${notes.sentiment.note || ""}`);
    const blob = new Blob([lines.join("\n")], { type: "text/markdown" });
    const a = Object.assign(document.createElement("a"), {
      href: URL.createObjectURL(blob),
      download: `${meeting.title.replace(/[^\w -]+/g, "").slice(0, 60) || "meeting"} - notes.md`,
    });
    a.click();
    URL.revokeObjectURL(a.href);
  }

  function submitQuestion(e) {
    e.preventDefault();
    const q = question.trim();
    if (!q || busy) return;
    onAsk(meeting, q);
    setQuestion("");
  }

  return (
    <div className="mtg-view">
      <header className="mtg-head">
        <p className="welcome-date">{longDate(start)} · {clockTime(start)}{notes?.duration_seconds ? ` · ${minutes(notes.duration_seconds)}` : ""}</p>
        <h1 className="mtg-title">{meeting.title}</h1>
        <div className="mtg-meta">
          {client && <span className={`mtg-pill ${client.status === "existing" ? "is-client" : "is-prospect"}`}
            title={HOW[info.classified_by] || ""}>
            {client.status === "existing" ? "Client" : "Prospect"}{clientAttends ? "" : ` · ${client.name}`}</span>}
          {notes?.template && <span className="mtg-pill">Template: {notes.template}</span>}
          {notes?.saved && <span className="mtg-pill is-saved" title="Kept in this client's meeting history">Saved to history</span>}
          <span className="mtg-head-actions">
            {notes?.markdown && (
              <>
                <button type="button" className="btn btn-quiet btn-sm" onClick={download}>Download notes</button>
                <button type="button" className="btn btn-quiet btn-sm" title="Write the notes again from the transcript"
                  onClick={() => setAttempt((a) => ({ n: a.n + 1, refresh: true, classify: null }))}>Regenerate</button>
              </>
            )}
          </span>
        </div>
        {notes?.markdown && (
          <ClientSwitch client={client} how={info.classified_by}
            onSet={(classify) => setAttempt((a) => ({ n: a.n + 1, refresh: true, classify }))} />
        )}
      </header>

      {!notes?.markdown && !error && (
        <div className="mtg-wait mtg-wait-big">
          <span className="mtg-spin" aria-hidden="true" />
          <div>
            <strong>Reading the transcript and writing the notes…</strong>
            <p>This takes about a minute for a new meeting{waited ? ` · ${waited}s` : ""}. Saved meetings open at once.</p>
          </div>
        </div>
      )}
      {error && (
        <div className="mtg-error">
          {error}{" "}
          <button type="button" className="btn btn-quiet btn-sm" onClick={() => setAttempt((a) => ({ n: a.n + 1, refresh: false, classify: null }))}>Try again</button>
        </div>
      )}

      {notes?.markdown && (
        <>
          <nav className="mtg-tabs" role="tablist">
            {[["summary", "Summary"], ["actions", "Action items"],
              ...(split.disclosures ? [["disclosures", "Disclosures & Suitability"]] : []),
              ["transcript", "Transcript"]].map(([id, label]) => (
              <button key={id} type="button" role="tab" aria-selected={tab === id}
                className={`mtg-tab${tab === id ? " is-active" : ""}`} onClick={() => setTab(id)}>{label}</button>
            ))}
          </nav>
          <div hidden={tab !== "summary"}>
            <div className="mtg-insights">
              <Entities entities={notes.entities} attendees={people} client={client} source={source} />
              <TopicsDonut topics={notes.topics} />
            </div>
            {meeting.meet_id && <MeetFiles id={meeting.meet_id} />}
            <section className="mtg-card-box">
              <div className="prose mtg-notes" dangerouslySetInnerHTML={{ __html: markdownToHtml(split.rest) }} />
            </section>
          </div>
          <div hidden={tab !== "actions"}>
            <ActionItems meetingId={meeting.granola_id} markdown={split.actions}
              onJump={(secs) => { setTab("transcript"); setJump({ secs, at: Date.now() }); }} />
          </div>
          {split.disclosures && (
            <div hidden={tab !== "disclosures"}>
              <section className="mtg-card-box">
                <div className="prose mtg-notes" dangerouslySetInnerHTML={{ __html: markdownToHtml(split.disclosures) }} />
              </section>
            </div>
          )}
          {tab === "transcript" || jump ? (
            <div hidden={tab !== "transcript"}><Transcript meetingId={meeting.granola_id} jumpTo={jump} source={source} /></div>
          ) : null}
        </>
      )}

      <form className="mtg-ask" onSubmit={submitQuestion}>
        <input type="text" value={question} disabled={busy} onChange={(e) => setQuestion(e.target.value)}
          placeholder="Ask about this meeting…" aria-label="Ask about this meeting" />
        <button className="send" type="submit" aria-label="Ask" disabled={busy || !question.trim()}>
          <Icon name="send" />
        </button>
      </form>
    </div>
  );
}
