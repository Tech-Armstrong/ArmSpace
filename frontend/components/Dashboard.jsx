"use client";
import { Fragment, useCallback, useEffect, useMemo, useState } from "react";
import { Brand, ThemeToggle } from "./Brand";
import Icon from "./Icon";
import { api } from "@/lib/api";
import { formatDate, istWall } from "@/lib/utils";
import { CommitNotes, addDays, dueText, fmtDate, mondayOf, sprintOf, todayIso } from "./Workbench";

/*
 * The CEO's dashboard (CEO_EMAILS): a read-only briefing on the Tech & Automation team, from what the team keeps in
 * ArmSpace. Laid out like a report, not a board: the week's figures, the week's sprint project by project, then the
 * projects as a table. The week (Monday to Sunday) drives the first two; the project filter narrows all three.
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

export default function Dashboard({ onSwitchUser, preview = false, onBack, onOpenCrew, crewWaiting = 0 }) {
  const [data, setData] = useState({ loading: true, error: "" });
  const today = todayIso();
  const thisWeek = mondayOf(today);
  const [monday, setMonday] = useState(thisWeek);
  const [pick, setPick] = useState("all"); // the project filter: "all" or a project key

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

  const allProjects = data.projects || [];
  const team = data.team || [];
  const picked = pick !== "all" && allProjects.find((p) => p.key === pick);
  const projects = useMemo(() => (picked ? [picked] : allProjects), [picked, allProjects]);
  const week = useMemo(() => sprintOf(projects, monday, today), [projects, monday, today]);
  const current = monday === thisWeek;
  const sunday = addDays(monday, 6);
  const weekName = current ? "This week" : monday === addDays(thisWeek, -7) ? "Last week" : `Week of ${fmtDate(monday, false)}`;
  const range = `${fmtDate(monday, false)} – ${fmtDate(sunday, sunday.slice(0, 4) !== today.slice(0, 4))}`;
  const active = projects.filter((p) => p.status === "In progress").length;
  const activeAll = allProjects.filter((p) => p.status === "In progress").length;
  const away = team.filter((m) => m.on_leave_today).length;

  return (
    <div className="dash">
      <header className="dash-top">
        <Brand size="sm" />
        <span className="dash-top-gap" />
        {onOpenCrew && (
          <button className="btn btn-quiet btn-sm dash-crew" type="button" onClick={onOpenCrew}>
            <Icon name="users" /><span>Crew</span>
            {crewWaiting > 0 && <span className="crew-badge">{crewWaiting}</span>}
          </button>
        )}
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
            <p className="dash-eyebrow">{formatDate(istWall(), { weekday: "long", day: "numeric", month: "long", year: "numeric" })}</p>
            <h1>Tech &amp; Automation</h1>
            <p className="dash-lede">
              {data.loading && !data.today ? "Loading the team’s updates…" : (
                <>{plural(team.length, "person", "people")} · {plural(activeAll, "project")} in progress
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
            {allProjects.length > 1 && (
              <div className="dash-filter" role="group" aria-label="Filter by project">
                <button type="button" aria-pressed={!picked} onClick={() => setPick("all")}>All projects</button>
                {[...allProjects].sort(byStatus).map((p) => (
                  <button key={p.key} type="button" aria-pressed={picked?.key === p.key} onClick={() => setPick(p.key)}>
                    <span className={`dash-dot is-${STATUS_CLASS[p.status] || "planned"}`} />{p.name}
                  </button>
                ))}
              </div>
            )}

            <dl className="dash-figures" aria-label={`${weekName}, ${range}`}>
              <div><dt>Projects in progress</dt><dd>{active}<small>/{projects.length}</small></dd></div>
              <div><dt>Deliverables in progress</dt><dd>{week.progress.length}</dd></div>
              <div className={week.overdue.length ? "is-alert" : ""}><dt>Overdue</dt><dd>{week.overdue.length}</dd></div>
              <div><dt>Delivered {current ? "this week" : "that week"}</dt><dd>{week.done.length}</dd></div>
            </dl>

            <section className="dash-sec" aria-labelledby="dash-week">
              <header className="dash-sec-head">
                <h2 id="dash-week">Sprint</h2>
                <span>{weekName}, {range}</span>
              </header>
              <WeekTable key={pick} week={week} current={current} openFirst={Boolean(picked)} />
            </section>

            <section className="dash-sec" aria-labelledby="dash-projects">
              <header className="dash-sec-head">
                <h2 id="dash-projects">Projects</h2>
                <span>{picked ? picked.name : `${plural(projects.length, "project")} · select one for its deliverables`}</span>
              </header>
              {projects.length ? <ProjectTable key={pick} projects={projects} today={today} openFirst={Boolean(picked)} />
                : <p className="dash-none">No projects yet.</p>}
            </section>

          </>
        )}
      </main>
    </div>
  );
}

/** The week's sprint, project by project: who worked on it and how many deliverables were in progress, overdue and
 * delivered that week (overdue first). A row opens to that week's deliverables. */
function WeekTable({ week, current, openFirst = false }) {
  const [chosen, setOpen] = useState(openFirst ? "first" : null); // "first": the top row, until one is chosen
  const rows = useMemo(() => {
    const by = {};
    for (const g of GROUPS) {
      for (const d of week[g.key]) {
        const r = (by[d.project.key] ||= { project: d.project, overdue: [], progress: [], done: [], people: new Map() });
        r[g.key].push(d);
        r.people.set(d.member.id, d.member.name);
      }
    }
    return Object.values(by).sort((a, b) => b.overdue.length - a.overdue.length || b.progress.length - a.progress.length
      || b.done.length - a.done.length || a.project.name.localeCompare(b.project.name));
  }, [week]);
  const open = chosen === "first" ? rows[0]?.project.key ?? null : chosen;
  if (!rows.length) return <p className="dash-none">No deliverables were in progress, overdue or delivered {current ? "this week" : "that week"}.</p>;
  return (
    <table className="dash-table dash-wtable">
      <colgroup><col /><col className="c-team" /><col className="c-n" /><col className="c-n" /><col className="c-n" /></colgroup>
      <thead>
        <tr>
          <th scope="col">Project</th><th scope="col">Team</th>
          <th scope="col" className="num">In progress</th><th scope="col" className="num">Overdue</th><th scope="col" className="num">Delivered</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((r) => {
          const isOpen = open === r.project.key;
          const total = r.overdue.length + r.progress.length + r.done.length;
          return (
            <Fragment key={r.project.key}>
              <tr className={`dash-prow${isOpen ? " is-open" : ""}`} onClick={() => setOpen(isOpen ? null : r.project.key)}>
                <td>
                  <button type="button" className="dash-pname" aria-expanded={isOpen}
                    onClick={(e) => { e.stopPropagation(); setOpen(isOpen ? null : r.project.key); }}>
                    <i className="dash-caret" aria-hidden="true" />
                    <span>
                      <strong>{r.project.name}</strong>
                      <small>
                        <span className="dash-wbar" aria-hidden="true">
                          {GROUPS.map((g) => r[g.key].length > 0 && <i key={g.key} className={`is-${g.key}`} style={{ flexGrow: r[g.key].length }} />)}
                        </span>
                        {plural(total, "deliverable")}
                      </small>
                    </span>
                  </button>
                </td>
                <td data-label="Team" className="dash-muted">{[...r.people.values()].map(firstOf).join(", ")}</td>
                <td data-label="In progress" className={`num${r.progress.length ? "" : " dash-muted"}`}>{r.progress.length || "—"}</td>
                <td data-label="Overdue" className={`num${r.overdue.length ? " dash-late" : " dash-muted"}`}>{r.overdue.length || "—"}</td>
                <td data-label="Delivered" className={`num${r.done.length ? " dash-ok" : " dash-muted"}`}>{r.done.length || "—"}</td>
              </tr>
              {isOpen && (
                <tr className="dash-pdetail">
                  <td colSpan={5}>
                    <div className="dash-wgroups">
                      {GROUPS.filter((g) => r[g.key].length).map((g) => (
                        <div key={g.key} className={`is-${g.key}`}>
                          <h4><span className="dash-dot" />{g.title}<span className="dash-n">{r[g.key].length}</span></h4>
                          <ul>
                            {r[g.key].map((d) => (
                              <li key={`${d.member.id}:${d.id}`} className={g.key === "done" ? "is-done" : ""}>
                                <span className="dash-what">{d.text}<CommitNotes item={d} className="is-dash" /></span>
                                <span className="dash-muted">{firstOf(d.member.name)}</span>
                              </li>
                            ))}
                          </ul>
                        </div>
                      ))}
                    </div>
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

const STATUS_ORDER = { "In progress": 0, "On hold": 1, Planned: 2, Done: 3 };
const byStatus = (a, b) => (STATUS_ORDER[a.status] ?? 9) - (STATUS_ORDER[b.status] ?? 9) || a.name.localeCompare(b.name);
const STATUS_CLASS = { "In progress": "progress", "On hold": "hold", Planned: "planned", Done: "done" };

/** Projects as a table: status, team, delivered so far, overdue; a row opens to the deliverables by person. */
function ProjectTable({ projects, today, openFirst = false }) {
  const [open, setOpen] = useState(() => (openFirst ? projects[0]?.key ?? null : null));
  return (
    <table className="dash-table dash-ptable">
      <colgroup><col /><col className="c-status" /><col className="c-team" /><col className="c-bar" /><col className="c-late" /></colgroup>
      <thead>
        <tr><th scope="col">Project</th><th scope="col">Status</th><th scope="col">Team</th><th scope="col">Delivered</th><th scope="col" className="num">Overdue</th></tr>
      </thead>
      <tbody>
        {[...projects].sort(byStatus).map((p) => {
          const members = p.members || [];
          const all = p.deliverables || members.flatMap((m) => m.deliverables || []); // the team's one list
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
