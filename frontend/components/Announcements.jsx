"use client";
import { useRef, useState } from "react";
import Icon from "./Icon";
import { initials } from "./Crew";
import { NOTICE_ICON, NOTICE_TITLE } from "./CrewNotices";
import { api } from "@/lib/api";
import { todayIso } from "@/lib/utils";
import { useLive } from "@/lib/useLive";

const ago = (iso) => {
  const s = Math.max(0, (Date.now() - Date.parse(iso)) / 1000);
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  if (s < 7 * 86400) return `${Math.floor(s / 86400)} d ago`;
  return new Date(iso).toLocaleDateString("en-IN", { day: "numeric", month: "short" });
};
const short = (iso) => new Date(`${iso}T12:00:00`).toLocaleDateString("en-IN", { day: "numeric", month: "short" });

/** HR's form to post an announcement: a title, a message, an optional picture or PDF, how long it shows, pinned. */
function PostForm({ onDone, onCancel }) {
  const [f, setF] = useState({ title: "", body: "", until: "", pinned: false });
  const [file, setFile] = useState(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const input = useRef(null);
  const set = (k, v) => setF((x) => ({ ...x, [k]: v }));
  async function submit(e) {
    e.preventDefault();
    if (!f.title.trim()) { setErr("Give it a title."); return; }
    setErr("");
    setBusy(true);
    try {
      await api.crewPostAnnouncement(f, file);
      await onDone();
    } catch (e2) {
      setErr(e2.message);
      setBusy(false);
    }
  }
  return (
    <form className="ann-form" onSubmit={submit}>
      <input type="text" value={f.title} maxLength={160} autoFocus placeholder="Title, e.g. Office closed on Friday"
        onChange={(e) => set("title", e.target.value)} aria-label="Title" />
      <textarea rows={3} value={f.body} maxLength={4000} placeholder="The details (optional)" onChange={(e) => set("body", e.target.value)} aria-label="Message" />
      <div className="ann-form-row">
        <button type="button" className="btn btn-quiet btn-sm" onClick={() => input.current?.click()}>
          <Icon name="clip" /><span>{file ? file.name : "Attach"}</span>
        </button>
        {file && <button type="button" className="icon-btn" aria-label="Remove attachment" onClick={() => setFile(null)}><Icon name="x" /></button>}
        <input ref={input} type="file" hidden accept=".pdf,.jpg,.jpeg,.png,image/jpeg,image/png,application/pdf"
          onChange={(e) => { setFile(e.target.files?.[0] || null); e.target.value = ""; }} />
      </div>
      <div className="ann-form-row">
        <label className="ann-until"><span>Show until</span>
          <input type="date" value={f.until} min={todayIso()} onChange={(e) => set("until", e.target.value)} /></label>
        <label className="ann-pin"><input type="checkbox" checked={f.pinned} onChange={(e) => set("pinned", e.target.checked)} />Pin to top</label>
      </div>
      {err && <p className="crew-form-error" role="alert">{err}</p>}
      <div className="ann-form-row is-end">
        <button type="button" className="btn btn-quiet btn-sm" onClick={onCancel} disabled={busy}>Cancel</button>
        <button type="submit" className="btn btn-primary btn-sm" disabled={busy}>{busy ? "Posting…" : "Post"}</button>
      </div>
    </form>
  );
}

function Announcement({ a, hr, onRemove }) {
  const [more, setMore] = useState(false);
  const long = (a.body || "").length > 180;
  const picture = a.mime?.startsWith("image/");
  return (
    <article className={`ann${a.pinned ? " is-pinned" : ""}${a.expired ? " is-ended" : ""}`}>
      <header>
        <span className="ann-mark"><Icon name="megaphone" /></span>
        <div>
          <strong>{a.title}</strong>
          <span className="hub-muted">{a.by_name} · {ago(a.posted_at)}{a.pinned ? " · Pinned" : ""}
            {hr && a.until ? (a.expired ? " · Ended" : ` · Until ${short(a.until)}`) : ""}</span>
        </div>
        {hr && <button type="button" className="icon-btn" aria-label={`Remove ${a.title}`} title="Remove" onClick={() => onRemove(a)}><Icon name="trash" /></button>}
      </header>
      {a.body && (
        <p className={`ann-body${long && !more ? " is-clamped" : ""}`}>{a.body}</p>
      )}
      {long && <button type="button" className="link ann-more" onClick={() => setMore((m) => !m)}>{more ? "Show less" : "Read more"}</button>}
      {a.filename && (picture
        ? <a href={api.crewAnnouncementFileUrl(a.id)} target="_blank" rel="noopener noreferrer" className="ann-pic">
            <img src={api.crewAnnouncementFileUrl(a.id)} alt={a.filename} loading="lazy" /></a>
        : <a href={api.crewAnnouncementFileUrl(a.id)} target="_blank" rel="noopener noreferrer" className="ann-file">
            <Icon name="clip" /><span>{a.filename}</span></a>)}
    </article>
  );
}

/** The dashboard's right side: what needs you, announcements (HR posts them here), recent notifications and the
 * next holiday. Refreshes by itself when the live check sees something new (rev). */
export default function HubFeed({ crew, onOpenCrew, rev, toast }) {
  const [ann, , reloadAnn] = useLive("crew:announcements", api.crewAnnouncements, rev);
  const [notes] = useLive("crew:notices", api.crewNotices, rev);
  const [posting, setPosting] = useState(false);
  const waiting = crew?.pending_for_me || 0;
  const hr = ann?.is_hr;
  const list = ann?.announcements || [];
  const recent = (notes?.notices || []).filter((n) => n.kind !== "announce").slice(0, 6);

  async function remove(a) {
    if (!window.confirm(`Remove "${a.title}"?`)) return;
    try { await api.crewDeleteAnnouncement(a.id); await reloadAnn(); toast?.("Announcement removed."); } catch (e) { toast?.(e.message); }
  }

  return (
    <aside className="hub-today hub-feed" aria-label="Announcements and notifications">
      {waiting > 0 && (
        <button type="button" className="hub-card hub-needs" onClick={() => onOpenCrew("team")}>
          <Icon name="inbox" />
          <span><strong>{waiting} leave {waiting === 1 ? "request" : "requests"}</strong> waiting for your approval</span>
          <Icon name="arrow" />
        </button>
      )}

      <section className="hub-feed-block">
        <div className="hub-feed-head">
          <h2>Announcements</h2>
          {hr && !posting && (
            <button type="button" className="icon-btn hub-feed-add" aria-label="Post an announcement" title="Post an announcement" onClick={() => setPosting(true)}>
              <Icon name="plus" />
            </button>
          )}
        </div>
        {posting && <PostForm onCancel={() => setPosting(false)}
          onDone={async () => { setPosting(false); await reloadAnn(); toast?.("Announcement posted. Everyone sees it now."); }} />}
        {!ann ? <div className="hub-skel" aria-hidden="true"><i /><i /></div>
          : list.length === 0 && !posting ? <p className="hub-feed-empty">{hr ? "Nothing posted yet. Press + to share news with everyone." : "No announcements right now."}</p>
          : <div className="ann-list">{list.map((a) => <Announcement key={a.id} a={a} hr={hr} onRemove={remove} />)}</div>}
      </section>

      <section className="hub-feed-block">
        <div className="hub-feed-head"><h2>Notifications</h2></div>
        {!notes ? <div className="hub-skel" aria-hidden="true"><i /></div>
          : recent.length === 0 ? <p className="hub-feed-empty">You're all caught up.</p>
          : (
            <ul className="hub-notes">
              {recent.map((n) => (
                <li key={n.key}>
                  <button type="button" onClick={() => onOpenCrew(n.tab === "calendar" ? "leave" : n.tab)}>
                    {n.kind === "away" || n.kind === "asked" || n.kind === "wait"
                      ? <span className="crew-avatar is-sm">{initials(n.name)}</span>
                      : <span className={`toast-icon is-${n.kind}`}><Icon name={NOTICE_ICON[n.kind] || "note"} /></span>}
                    <span><span className="toast-tag">{NOTICE_TITLE[n.kind] || "Note"}</span>{n.text}</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
      </section>

      {crew?.next_holiday && (
        <div className="hub-card hub-holiday">
          <span className="crew-date"><b>{new Date(`${crew.next_holiday.date}T12:00:00`).getDate()}</b>
            {new Date(`${crew.next_holiday.date}T12:00:00`).toLocaleDateString("en-IN", { month: "short" })}</span>
          <span><span className="hub-muted">Next holiday</span><strong>{crew.next_holiday.name}</strong></span>
        </div>
      )}
    </aside>
  );
}
