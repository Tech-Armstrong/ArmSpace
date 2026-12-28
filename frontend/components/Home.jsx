"use client";
import { Brand, ThemeToggle } from "./Brand";
import Icon from "./Icon";
import { formatDate, istWall } from "@/lib/utils";

/** Every section of ArmSpace, in the order the dashboard and the sidebar switcher show them. */
export const SECTIONS = [
  { id: "meetings", label: "Meetings", icon: "calendar" },
  { id: "eod", label: "EOD", icon: "mail" },
  { id: "tracker", label: "Client Tracker", short: "Tracker", icon: "grid" },
  { id: "workbench", label: "Workbench", icon: "flow" },
  { id: "crew", label: "Crew", icon: "users" },
];
export const sectionsFor = ({ showTracker, showWorkbench }) =>
  SECTIONS.filter((s) => (s.id !== "tracker" || showTracker) && (s.id !== "workbench" || showWorkbench));

function greeting() {
  const h = istWall().getHours();
  return h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : "Good evening";
}
/** ["a", "b", "c"] -> "A, b and c." */
function sentence(parts) {
  const text = parts.length > 1 ? `${parts.slice(0, -1).join(", ")} and ${parts[parts.length - 1]}` : parts[0];
  return `${text.charAt(0).toUpperCase()}${text.slice(1)}.`;
}
const short = (iso) => new Date(`${iso}T12:00:00`).toLocaleDateString("en-IN", { weekday: "short", day: "numeric", month: "short" });

/** The dashboard: every section as a tile with what's going on in it, and today's people news on the side. */
export default function Home({
  userId, role, showTracker, showWorkbench, onPick, onSwitchUser, onPreviewDashboard, crew, onOpenCrew, onWriteEod,
}) {
  const fromCrew = crew?.name && !crew.name.includes("@") ? crew.name : "";
  const name = fromCrew || userId.split("@")[0].split(/[._+-]/)[0];
  const first = name ? name.charAt(0).toUpperCase() + name.slice(1).split(" ")[0] : "";
  const waiting = crew?.pending_for_me || 0;
  const out = crew?.out_today || [];

  // the one line under the greeting: what needs attention today
  const news = [];
  if (crew?.on_leave_today) news.push("you’re on leave today");
  if (waiting) news.push(`${waiting} leave ${waiting === 1 ? "request needs" : "requests need"} your approval`);
  if (out.length) news.push(`${out.map((o) => o.name.split(" ")[0]).slice(0, 2).join(" and ")}${out.length > 2 ? ` and ${out.length - 2} more` : ""} ${out.length === 1 ? "is" : "are"} out today`);
  if (crew?.next_leave) news.push(`your next leave starts ${short(crew.next_leave.start)}`);

  const tiles = {
    meetings: {
      hint: "Summaries, action items and full transcripts from your Granola meetings.",
      actions: [{ label: "Open meetings", go: () => onPick("meetings") }],
    },
    eod: {
      hint: "Your end-of-day report from today’s emails and meetings, plus email summaries.",
      actions: [{ label: "Write today’s EOD", primary: true, icon: "send", go: onWriteEod }, { label: "Open", go: () => onPick("eod") }],
    },
    tracker: {
      hint: "Follow-ups, quarterly reviews, reminders, meetings and references for every client.",
      actions: [{ label: "Open tracker", go: () => onPick("tracker") }],
    },
    workbench: {
      hint: "The team’s Claude Code projects as a live map and a board: status, sprints and deliverables.",
      actions: [{ label: "Open workbench", go: () => onPick("workbench") }],
    },
    crew: {
      hint: "Your leave, your details, holidays and the team directory.",
      actions: [
        { label: "Apply for leave", icon: "plane", go: () => onOpenCrew("leave") },
        waiting ? { label: "Review requests", primary: true, go: () => onOpenCrew("team") } : { label: "Open Crew", go: () => onOpenCrew("leave") },
      ],
    },
  };
  const sections = sectionsFor({ showTracker, showWorkbench });

  return (
    <div className="hub">
      <header className="hub-top">
        <Brand size="sm" />
        <span className="hub-gap" />
        {onPreviewDashboard && <button type="button" className="link hub-preview" onClick={onPreviewDashboard}>CEO dashboard preview</button>}
        <ThemeToggle />
        <button type="button" className="hub-me" onClick={() => onOpenCrew("details")} title="Your details (Crew)">
          <span className="avatar" aria-hidden="true">{(first || userId).charAt(0).toUpperCase()}</span>
          <span className="hub-me-text">
            <span className="hub-me-name">{fromCrew || userId}</span>
            {role && <span className="hub-me-role">{role}</span>}
          </span>
        </button>
      </header>

      <main className="hub-main">
        <section className="hub-hello">
          <p className="hub-date">{formatDate(istWall(), { weekday: "long", day: "numeric", month: "long" })}</p>
          <h1>{greeting()}{first ? `, ${first}` : ""}</h1>
          <p className="hub-news">{news.length ? sentence(news) : "Here’s everything in ArmSpace. Pick up where you left off."}</p>
        </section>

        <div className="hub-layout">
          <section className="hub-sections" aria-label="Sections">
            {sections.map((s) => {
              const t = tiles[s.id];
              return (
                <article key={s.id} className={`hub-tile is-${s.id}`}>
                  <button type="button" className="hub-tile-open" onClick={() => (s.id === "crew" ? onOpenCrew("leave") : onPick(s.id))}
                    aria-label={`Open ${s.label}`}>
                    <span className="hub-tile-icon"><Icon name={s.icon} /></span>
                    <span className="hub-tile-title">{s.label}</span>
                    <Icon name="arrow" />
                  </button>
                  <p className="hub-tile-hint">{t.hint}</p>
                  <div className="hub-tile-actions">
                    {t.actions.map((a) => (
                      <button key={a.label} type="button" className={`btn btn-sm ${a.primary ? "btn-primary" : "btn-quiet"}`} onClick={a.go}>
                        {a.icon && <Icon name={a.icon} />}<span>{a.label}</span>
                      </button>
                    ))}
                  </div>
                </article>
              );
            })}
          </section>

          <aside className="hub-today" aria-label="Today">
            <h2>Today</h2>
            {waiting > 0 && (
              <button type="button" className="hub-card hub-needs" onClick={() => onOpenCrew("team")}>
                <Icon name="inbox" />
                <span><strong>{waiting} leave {waiting === 1 ? "request" : "requests"}</strong> waiting for your approval</span>
                <Icon name="arrow" />
              </button>
            )}
            <div className="hub-card">
              <h3>Who’s out</h3>
              {!crew ? <p className="hub-muted">Checking…</p> : out.length === 0 ? <p className="hub-muted">Everyone’s in today.</p> : (
                <ul className="hub-people">
                  {out.slice(0, 5).map((o) => (
                    <li key={o.name}><span className="crew-avatar is-sm">{o.name.split(" ").map((w) => w[0]).slice(0, 2).join("")}</span>
                      <span>{o.name}</span>{o.half_day && <span className="hub-muted">{o.half_day} half</span>}</li>
                  ))}
                  {out.length > 5 && <li className="hub-muted">and {out.length - 5} more</li>}
                </ul>
              )}
            </div>
            {crew?.balances?.length > 0 && (
              <button type="button" className="hub-card hub-balance" onClick={() => onOpenCrew("leave")}>
                <h3>Your leave</h3>
                <div className="hub-balance-row">
                  {crew.balances.slice(0, 3).map((b) => (
                    <span key={b.name}><b>{b.left}</b>{b.name.replace(/ leave$/i, "")}</span>
                  ))}
                </div>
              </button>
            )}
            {crew?.next_holiday && (
              <div className="hub-card hub-holiday">
                <span className="crew-date"><b>{new Date(`${crew.next_holiday.date}T12:00:00`).getDate()}</b>
                  {new Date(`${crew.next_holiday.date}T12:00:00`).toLocaleDateString("en-IN", { month: "short" })}</span>
                <span><span className="hub-muted">Next holiday</span><strong>{crew.next_holiday.name}</strong></span>
              </div>
            )}
            <div className="hub-card hub-quick">
              <h3>Quick actions</h3>
              <button type="button" onClick={onWriteEod}><Icon name="mail" />Write today’s EOD</button>
              <button type="button" onClick={() => onOpenCrew("leave")}><Icon name="plane" />Apply for leave</button>
              <button type="button" onClick={() => onOpenCrew("calendar")}><Icon name="calendar" />Team calendar</button>
              <button type="button" onClick={() => onOpenCrew("details")}><Icon name="user" />Your details</button>
            </div>
          </aside>
        </div>

        <p className="hub-foot">
          Signed in as <strong>{userId}</strong> · <button type="button" className="link" onClick={onSwitchUser}>Switch account</button>
        </p>
      </main>
    </div>
  );
}
