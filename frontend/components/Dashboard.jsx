"use client";
import { Fragment, useCallback, useEffect, useMemo, useState } from "react";
import { Brand, ThemeToggle } from "./Brand";
import Icon from "./Icon";
import { api } from "@/lib/api";
import { formatDate, markdownToHtml } from "@/lib/utils";
import { addDays, dueText, fmtDate, mondayOf, sprintOf, todayIso } from "./Workbench";

/*
 * The CEO's dashboard (CEO_EMAILS): a read-only briefing on the Tech & Automation team, from what the team keeps in
 * ArmSpace. Laid out like a report, not a board: the week's figures, the week's deliverables (overdue first), the
 * projects as a table, then each person with their latest EOD. The week (Monday to Sunday) drives the first two.
 */

const GROUPS = [
  { key: "overdue", title: "Overdue" },
  { key: "progress", title: "In progress" },
  { key: "done", title: "Delivered" },
];
const STAGE_NAME = { overdue: "Overdue", progress: "In progress", done: "Delivered" };

/** How many of a person's open deliverables are marked In progress or Overdue (the same as the week's numbers). */
const marked = (m, stage) => (m?.deliverables || []).filter((d) => !d.done && d.stage === stage).length;
const firstOf = (name) => (name || "").split(" ")[0];
const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
const longDay = (iso) => formatDate(new Date(`${iso}T12:00:00`), { weekday: "short", day: "numeric", month: "short" });

export default function Dashboard({ onSwitchUser, preview = false, onBack }) {
  const [data, setData] = useState({ loading: true, error: "" });
  const today = todayIso();
  const thisWeek = mondayOf(today);
  const [monday, setMonday] = useState(thisWeek);

  const load = useCallback(async () => {
    setData((d) => ({ ...d, loading: true, error: "" }));
    try {
      const res = await api.dashboard();
      setData({ loading: false, error: "", ...res });
    } catch (e) {
      setData((d) => ({ ...d, loading: false, error: e.message || "Couldn’t load the dashboard." }));
    }
  }, []);
  useEffect(() => { load(); }, [load]);

  const projects = data.projects || [];
  const team = data.team || [];
  const week = useMemo(() => sprintOf(projects, monday, today), [projects, monday, today]);
  const current = monday === thisWeek;
  const sunday = addDays(monday, 6);
  const weekName = current ? "This week" : monday === addDays(thisWeek, -7) ? "Last week" : `Week of ${fmtDate(monday, false)}`;
  const range = `${fmtDate(monday, false)} – ${fmtDate(sunday, sunday.slice(0, 4) !== today.slice(0, 4))}`;
  const active = projects.filter((p) => p.status === "In progress").length;
  const away = team.filter((m) => m.on_leave_today).length;

  return (
    <div className="dash">
      <header className="dash-top">
        <Brand size="sm" />
        <span className="dash-top-gap" />
        <button className="icon-btn" type="button" aria-label="Refresh" title="Refresh" onClick={load} disabled={data.loading}>
          <Icon name="refresh" />
        </button>
        <ThemeToggle />
        {preview
          ? <button className="btn btn-quiet btn-sm" type="button" onClick={onBack}>Back to ArmSpace</button>
          : <button className="btn btn-quiet btn-sm" type="button" onClick={onSwitchUser}>Sign out</button>}
      </header>
      {preview && <div className="dash-preview">Preview: this is the dashboard the CEO sees.</div>}

      <main className="dash-main">
        <header className="dash-head">
          <div>
            <p className="dash-eyebrow">{formatDate(new Date(), { weekday: "long", day: "numeric", month: "long", year: "numeric" })}</p>
            <h1>Tech &amp; Automation</h1>
            <p className="dash-lede">
              {data.loading && !data.today ? "Loading the team’s updates…" : (
                <>{plural(team.length, "person", "people")} · {plural(active, "project")} in progress
                  {away > 0 && <> · {away} on leave today</>}</>
              )}
            </p>
          </div>
          <div className="dash-weekpick" role="group" aria-label="Week">
            <button type="button" className="icon-btn" aria-label="Previous week" onClick={() => setMonday(addDays(monday, -7))}>
              <Icon name="back" />
            </button>
            <div>
              <strong>{weekName}</strong>
              <span>{range}</span>
            </div>
            <button type="button" className="icon-btn dash-next" aria-label="Next week" disabled={current}
              onClick={() => setMonday(addDays(monday, 7))}>
              <Icon name="back" />
            </button>
          </div>
        </header>

        {data.error && (
          <div className="wb-error" role="alert">
            <span>{data.error}</span>
            <button type="button" className="link" onClick={load}>Try again</button>
          </div>
        )}

        {data.today && (
          <>
            <dl className="dash-figures" aria-label={`${weekName}, ${range}`}>
              <div><dt>Projects in progress</dt><dd>{active}<small>/{projects.length}</small></dd></div>
              <div><dt>Deliverables in progress</dt><dd>{week.progress.length}</dd></div>
              <div className={week.overdue.length ? "is-alert" : ""}><dt>Overdue</dt><dd>{week.overdue.length}</dd></div>
              <div><dt>Delivered {current ? "this week" : "that week"}</dt><dd>{week.done.length}</dd></div>
            </dl>

            <section className="dash-sec" aria-labelledby="dash-week">
              <header className="dash-sec-head">
                <h2 id="dash-week">Deliverables</h2>
                <span>{weekName}, {range}</span>
              </header>
              <WeekTable week={week} today={today} current={current} />
            </section>

            <section className="dash-sec" aria-labelledby="dash-projects">
              <header className="dash-sec-head">
                <h2 id="dash-projects">Projects</h2>
                <span>{plural(projects.length, "project")} · select one for its deliverables</span>
              </header>
              {projects.length ? <ProjectTable projects={projects} today={today} />
                : <p className="dash-none">No projects yet.</p>}
            </section>

            <section className="dash-sec" aria-labelledby="dash-team">
              <header className="dash-sec-head">
                <h2 id="dash-team">Team</h2>
                <span>Workload and end-of-day reports, last two weeks</span>
              </header>
              {team.length ? (
                <div className="dash-people">
                  {team.map((m) => <Person key={m.id} person={m} projects={projects} today={today} />)}
                </div>
              ) : <p className="dash-none">Nobody on the team yet.</p>}
            </section>
          </>
        )}
      </main>
    </div>
  );
}

/** The week's deliverables in one table, grouped: overdue first, since that's what needs a word. */
function WeekTable({ week, today, current }) {
  const total = GROUPS.reduce((n, g) => n + week[g.key].length, 0);
  if (!total) return <p className="dash-none">No deliverables were in progress, overdue or delivered {current ? "this week" : "that week"}.</p>;
  return (
    <table className="dash-table dash-week">
      <colgroup><col /><col className="c-who" /><col className="c-proj" /><col className="c-date" /></colgroup>
      <thead>
        <tr><th scope="col">Deliverable</th><th scope="col">Owner</th><th scope="col">Project</th><th scope="col">Date</th></tr>
      </thead>
      {GROUPS.filter((g) => week[g.key].length).map((g) => (
        <tbody key={g.key} className={`is-${g.key}`}>
          <tr className="dash-group">
            <th colSpan={4} scope="rowgroup"><span className="dash-dot" />{g.title}<span className="dash-n">{week[g.key].length}</span></th>
          </tr>
          {week[g.key].map((d) => {
            const late = g.key !== "done" && d.due && d.due < today;
            return (
              <tr key={`${d.project.key}:${d.member.id}:${d.id}`}>
                <td className="dash-what">{d.text}</td>
                <td data-label="Owner">{firstOf(d.member.name)}</td>
                <td data-label="Project" className="dash-muted">{d.project.name}</td>
                <td data-label="Date" className={late ? "dash-late" : "dash-muted"}>
                  {g.key === "done" ? (d.since ? `Delivered ${fmtDate(d.since, false)}` : "Delivered")
                    : d.due ? `Due ${dueText(d.due, today)}` : "No due date"}
                </td>
              </tr>
            );
          })}
        </tbody>
      ))}
    </table>
  );
}

const STATUS_ORDER = { "In progress": 0, "On hold": 1, Planned: 2, Done: 3 };
const byStatus = (a, b) => (STATUS_ORDER[a.status] ?? 9) - (STATUS_ORDER[b.status] ?? 9) || a.name.localeCompare(b.name);
const STATUS_CLASS = { "In progress": "progress", "On hold": "hold", Planned: "planned", Done: "done" };

/** Projects as a table: status, team, delivered so far, overdue; a row opens to the deliverables by person. */
function ProjectTable({ projects, today }) {
  const [open, setOpen] = useState(null);
  return (
    <table className="dash-table dash-ptable">
      <colgroup><col /><col className="c-status" /><col className="c-team" /><col className="c-bar" /><col className="c-late" /></colgroup>
      <thead>
        <tr><th scope="col">Project</th><th scope="col">Status</th><th scope="col">Team</th><th scope="col">Delivered</th><th scope="col" className="num">Overdue</th></tr>
      </thead>
      <tbody>
        {[...projects].sort(byStatus).map((p) => {
          const members = p.members || [];
          const all = members.flatMap((m) => m.deliverables || []);
          const delivered = all.filter((d) => d.done).length;
          const late = members.reduce((n, m) => n + marked(m, "overdue"), 0);
          const isOpen = open === p.key;
          return (
            <Fragment key={p.key}>
              <tr className={`dash-prow${isOpen ? " is-open" : ""}`} onClick={() => setOpen(isOpen ? null : p.key)}>
                <td>
                  <button type="button" className="dash-pname" aria-expanded={isOpen}
                    onClick={(e) => { e.stopPropagation(); setOpen(isOpen ? null : p.key); }}>
                    <i className="dash-caret" aria-hidden="true" />
                    <span>
                      <strong>{p.name}</strong>
                      {p.start_date && <small>Since {fmtDate(p.start_date, p.start_date.slice(0, 4) !== today.slice(0, 4))}</small>}
                    </span>
                  </button>
                </td>
                <td data-label="Status"><span className={`dash-status is-${STATUS_CLASS[p.status] || "planned"}`}><span className="dash-dot" />{p.status}</span></td>
                <td data-label="Team" className="dash-muted">{members.map((m) => firstOf(m.name)).join(", ") || "—"}</td>
                <td data-label="Delivered">
                  {all.length ? (
                    <span className="dash-meter" title={`${delivered} of ${all.length} deliverables delivered`}>
                      <span className="dash-meter-bar"><i style={{ width: `${Math.round((delivered / all.length) * 100)}%` }} /></span>
                      <span>{delivered} of {all.length}</span>
                    </span>
                  ) : <span className="dash-muted">—</span>}
                </td>
                <td data-label="Overdue" className={`num${late ? " dash-late" : " dash-muted"}`}>{late || "—"}</td>
              </tr>
              {isOpen && (
                <tr className="dash-pdetail">
                  <td colSpan={5}>
                    {p.description && <p className="dash-pdesc">{p.description}</p>}
                    {members.length ? (
                      <div className="dash-pmembers">
                        {members.map((m) => (
                          <div key={m.id}>
                            <h4>{m.name}</h4>
                            {(m.deliverables || []).length ? (
                              <ol>
                                {m.deliverables.map((d) => {
                                  const stage = d.done ? "done" : d.stage;
                                  const late = !d.done && d.due && d.due < today;
                                  return (
                                    <li key={d.id} className={d.done ? "is-done" : ""}>
                                      <span className="dash-what">{d.text}</span>
                                      <span className="dash-pmeta">
                                        {stage && <span className={`dash-status is-${stage}`}><span className="dash-dot" />{STAGE_NAME[stage]}</span>}
                                        {d.due && <span className={late ? "dash-late" : ""}>{dueText(d.due, today)}</span>}
                                      </span>
                                    </li>
                                  );
                                })}
                              </ol>
                            ) : <p className="dash-none">No deliverables yet.</p>}
                          </div>
                        ))}
                      </div>
                    ) : <p className="dash-none">Nobody has worked on it yet.</p>}
                  </td>
                </tr>
              )}
            </Fragment>
          );
        })}
      </tbody>
    </table>
  );
}

/** One person: their workload on the left, their EOD (stepping back through the last two weeks) on the right. */
function Person({ person: m, projects, today }) {
  const eods = m.eods || [];
  const [i, setI] = useState(0);
  const [full, setFull] = useState(false);
  const on = projects.filter((p) => (p.members || []).some((x) => x.id === m.id));
  const mine = on.map((p) => p.members.find((x) => x.id === m.id));
  const progress = mine.reduce((n, x) => n + marked(x, "progress"), 0);
  const late = mine.reduce((n, x) => n + marked(x, "overdue"), 0);
  const eod = eods[i];
  const html = useMemo(() => (eod ? markdownToHtml(eod.summary) : ""), [eod]);
  const daysAgo = eods[0] ? Math.round((new Date(`${today}T12:00:00`) - new Date(`${eods[0].date}T12:00:00`)) / 864e5) : null;
  const go = (n) => { setI(n); setFull(false); };

  return (
    <article className="dash-person">
      <div className="dash-person-side">
        <h3>{m.name}</h3>
        {m.on_leave_today ? <p className="dash-leave">On leave today</p>
          : m.leave_this_week?.length ? <p className="dash-leave">Leave {m.leave_this_week.map((d) => fmtDate(d, false)).join(", ")}</p> : null}
        <dl className="dash-facts">
          <div><dt>Projects</dt><dd>{on.length ? on.map((p) => p.name).join(", ") : "—"}</dd></div>
          <div><dt>In progress</dt><dd>{progress}</dd></div>
          <div><dt>Overdue</dt><dd className={late ? "dash-late" : ""}>{late}</dd></div>
          <div><dt>Claude Code</dt><dd>{m.connected ? `${plural(m.sessions_week ?? 0, "session")} this week` : <span className="dash-muted">Not connected</span>}</dd></div>
        </dl>
      </div>

      <div className="dash-eod">
        <div className="dash-eod-head">
          <h4>End-of-day report{eod && <span> · {longDay(eod.date)}</span>}</h4>
          {eods.length > 1 && (
            <div className="dash-eod-step">
              <button type="button" className="icon-btn" aria-label="Earlier EOD" disabled={i >= eods.length - 1} onClick={() => go(i + 1)}>
                <Icon name="back" />
              </button>
              <button type="button" className="icon-btn dash-next" aria-label="Later EOD" disabled={i === 0} onClick={() => go(i - 1)}>
                <Icon name="back" />
              </button>
            </div>
          )}
        </div>
        {eod ? (
          <>
            {i === 0 && daysAgo > 1 && <p className="dash-stale">Latest report is {daysAgo} days old.</p>}
            <div className={`dash-eod-body prose${full ? " is-full" : ""}`} dangerouslySetInnerHTML={{ __html: html }} />
            <button type="button" className="link dash-more" onClick={() => setFull((f) => !f)}>{full ? "Show less" : "Read in full"}</button>
          </>
        ) : <p className="dash-none">No end-of-day report in the last two weeks.</p>}
      </div>
    </article>
  );
}
