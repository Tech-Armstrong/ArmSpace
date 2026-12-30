"use client";
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import Icon from "./Icon";
import Architecture, { ArchThumb } from "./Architecture";
import { api } from "@/lib/api";
import { todayIso as istTodayIso } from "@/lib/utils";

/*
 * Workbench (Tech & Automation team): the team's GitHub repos as projects, with each member's Claude Code work on them.
 * Map:     every project as a node. Click a project: it opens to show its description, and the team branch out of it.
 *          Click a person: their Deliverables (in priority order); each one can be marked In progress or Overdue,
 *          and the In progress, Overdue and Completed panels (read-only) list them; ticked ones go to Completed.
 * Sprints: a week at a time: everyone's deliverables planned, in progress, overdue and delivered that week, read from
 *          each one's history (kept by the server). Click a card to open that person on the map.
 * Architecture: a project's architecture diagram (see Architecture.jsx), opened from the project's details.
 */

const STATUS_CLASS = { Planned: "planned", "In progress": "progress", "On hold": "hold", Done: "done" };
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

// Map layout (px)
const PAD = 32;
const LANE = { top: 16, head: 54, pad: 14 }; // kanban-style lanes behind the map's columns
const START = LANE.top + LANE.head; // first card's top
const NORMAL = {
  PROJ: { x: 32, w: 300, h: 104, open: 196, gap: 12 },
  SIDE: { x: 396, w: 344 },
  MEMB: { h: 92, gap: 12 },
};
// one or two projects on the map (e.g. filtered): bigger cards, easier to read
const LARGE = {
  PROJ: { x: 32, w: 420, h: 128, open: 280, gap: 16 },
  SIDE: { x: 540, w: 410 },
  MEMB: { h: 112, gap: 16 },
};
const LARGE_UPTO = 2;

const newId = () => Math.random().toString(36).slice(2, 10);

/** Today's date in India (IST), YYYY-MM-DD. */
export function todayIso() {
  return istTodayIso();
}

export function fmtDate(iso, withYear = true) {
  if (!iso) return "—";
  const [y, m, d] = iso.slice(0, 10).split("-").map(Number);
  return withYear ? `${d} ${MONTHS[m - 1]} ${y}` : `${d} ${MONTHS[m - 1]}`;
}

export function daysBetween(fromIso, toIso) {
  const p = (s) => { const [y, m, d] = s.slice(0, 10).split("-").map(Number); return Date.UTC(y, m - 1, d); };
  return Math.round((p(toIso) - p(fromIso)) / 86400000);
}

/** Where a deliverable is marked on the map: "progress" or "overdue" (null: not started). */
const STAGE_LABEL = { progress: "In progress", overdue: "Overdue" };

/** One person's open items in a stage: deliverables marked that way (plus older to-do tasks: open ones are in
 * progress, those past their due date overdue). */
export function stageOf(member, stage, today = todayIso()) {
  const late = (i) => i.due && i.due < today;
  const tasks = (member.agenda || []).filter((i) => !i.done && (stage === "overdue" ? late(i) : !late(i)));
  return [
    ...(member.deliverables || []).map((d, n) => ({ ...d, rank: n + 1, from: "deliverables" })).filter((d) => !d.done && d.stage === stage),
    ...tasks.map((t) => ({ ...t, from: "agenda" })),
  ];
}
const overdueOf = (member, today) => stageOf(member, "overdue", today);

/** When an item was ticked done (from its history kept by the server), or null if not known. */
const doneOn = (i) => { const l = i.log?.[i.log.length - 1]; return l?.s === "done" ? l.at : null; };

/** One person's ticked deliverables (and older to-do tasks), the most recently done first. */
export function completedOf(member) {
  const items = [
    ...(member.deliverables || []).map((d, n) => ({ ...d, rank: n + 1, from: "deliverables" })),
    ...(member.agenda || []).map((t) => ({ ...t, from: "agenda" })),
  ].filter((i) => i.done);
  return items.sort((a, b) => (doneOn(b) || "").localeCompare(doneOn(a) || ""));
}

/** Totals over everyone on a project. */
function projectCounts(p, today = todayIso()) {
  let late = 0, done = 0, total = 0;
  for (const m of p.members || []) {
    late += overdueOf(m, today).length;
    total += (m.agenda || []).length;
    done += (m.agenda || []).filter((a) => a.done).length;
  }
  return { late, done, total };
}

/** Connector with rounded elbows, left to right (map). */
function elbowH(x1, y1, x2, y2, r = 10) {
  const mx = x1 + (x2 - x1) / 2;
  const dy = y2 - y1;
  if (Math.abs(dy) < 1) return `M ${x1} ${y1} H ${x2}`;
  const s = Math.sign(dy);
  const rr = Math.min(r, Math.abs(dy) / 2, (x2 - x1) / 2);
  return `M ${x1} ${y1} H ${mx - rr} Q ${mx} ${y1} ${mx} ${y1 + s * rr} V ${y2 - s * rr} Q ${mx} ${y2} ${mx + rr} ${y2} H ${x2}`;
}

/** Connector with rounded elbows, top to bottom (project view). */
function elbowV(x1, y1, x2, y2, r = 12) {
  const my = y1 + (y2 - y1) / 2;
  const dx = x2 - x1;
  if (Math.abs(dx) < 1) return `M ${x1} ${y1} V ${y2}`;
  const s = Math.sign(dx);
  const rr = Math.min(r, Math.abs(dx) / 2, (y2 - y1) / 2);
  return `M ${x1} ${y1} V ${my - rr} Q ${x1} ${my} ${x1 + s * rr} ${my} H ${x2 - s * rr} Q ${x2} ${my} ${x2} ${my + rr} V ${y2}`;
}

function initials(name) {
  const parts = (name || "?").trim().split(/\s+/);
  return ((parts[0]?.[0] || "") + (parts.length > 1 ? parts[parts.length - 1][0] : "")).toUpperCase();
}

export function Avatar({ member, size = "md", active = true }) {
  return (
    <span className={`wb-avatar is-${size}${active ? "" : " is-idle"}`} title={member.name} aria-hidden="true">
      {initials(member.name)}
    </span>
  );
}

export function Status({ status }) {
  return <span className={`wb-status is-${STATUS_CLASS[status] || "progress"}`}><i />{status}</span>;
}

/* ================================================================== */
/** Who a deliverable counts for: who ticked it, else whose it is (null: nobody named yet). */
const creditOf = (i) => (i.done ? i.done_by : i.owner) || null;
/** A deliverable a GitHub commit ticked, worked on or added. */
const fromCommit = (i) => (i.commits || []).some((r) => r && r.sha);

/** "Who did this?": the team, then Other. Commits are all made as the team login, so a person picks the name. */
function CreditPick({ item, people, disabled, onPick, className = "" }) {
  const value = creditOf(item) || "";
  return (
    <select className={`wb-credit${value ? " is-set" : " is-empty"} ${className}`} value={value} disabled={disabled}
      aria-label={`Who did this: ${item.text}`} title="Who did this?" onChange={(e) => onPick(e.target.value || null)}>
      <option value="">Who did this?</option>
      {people.map((p) => <option key={p.id} value={p.id}>{p.name.split(" ")[0]}</option>)}
    </select>
  );
}

/** The GitHub work that has no name yet, across every project: pick who did each. */
function NeedsName({ projects, people, saving, onPick }) {
  const rows = projects.flatMap((p) => (p.deliverables || []).filter((i) => fromCommit(i) && !creditOf(i)).map((i) => ({ p, i })));
  if (!rows.length || !people.length) return null;
  return (
    <section className="wb-needs" aria-label="Commits waiting for a name">
      <header>
        <strong>Who did this?</strong>
        <span>{rows.length} GitHub {rows.length === 1 ? "commit is" : "commits are"} waiting for a name. Pick yours so it counts in your progress.</span>
      </header>
      <ul>
        {rows.map(({ p, i }) => {
          const refs = (i.commits || []).filter((r) => r && r.sha);
          return (
            <li key={`${p.key}:${i.id}`}>
              <span className="wb-needs-text">
                <span>{i.text}</span>
                <small>
                  <strong>{p.name}</strong>
                  {refs.map((r) => (
                    <span key={r.sha}> · {r.url ? <a href={r.url} target="_blank" rel="noreferrer noopener">{r.sha}</a> : r.sha}{r.at ? ` · ${fmtDate(r.at, false)}` : ""}</span>
                  ))}
                  {i.done ? " · delivered" : i.stage === "progress" ? " · in progress" : ""}
                </small>
              </span>
              <CreditPick item={i} people={people} disabled={saving === p.key} onPick={(to) => onPick(p.key, i.id, to)} />
            </li>
          );
        })}
      </ul>
    </section>
  );
}

export default function Workbench({ onMenu }) {
  const [data, setData] = useState({ loading: true, error: "", statuses: [], projects: [], team: [], claude: null, people: [], own: false });
  const [view, setView] = useState("map");
  const [selected, setSelected] = useState(null); // project key: description and team shown on the map
  const [focus, setFocus] = useState(null); // { key, member }: one person's agenda, deliverables, overdue on a project
  const [picked, setPicked] = useState(() => new Set()); // project filter: keys shown (empty = all)
  const [saving, setSaving] = useState("");
  const [error, setError] = useState("");
  const [arch, setArch] = useState(null); // project key: its architecture diagram, full screen

  const latest = useRef({}); // project key -> number of its newest save
  const load = useCallback(async (quiet = false) => {
    if (!quiet) setData((d) => ({ ...d, loading: true, error: "" }));
    const asked = { ...latest.current };
    try {
      const res = await api.workbench();
      // a save made while this was loading is newer than what came back: keep the page as it is then
      if (Object.keys(latest.current).some((k) => latest.current[k] !== asked[k])) return;
      setData({ loading: false, error: "", statuses: res.statuses, projects: res.projects, team: res.team || [], claude: res.claude_code,
        people: res.credit_options || [], own: Boolean(res.own_view) });
    } catch (e) {
      if (!quiet) setData((d) => ({ ...d, loading: false, error: e.message }));
    }
  }, []);

  useEffect(() => { load(); }, [load]);
  // GitHub commits tick deliverables on the server: look again every 20 seconds while the page is open, and when
  // it comes back into view
  useEffect(() => {
    const quiet = () => { if (document.visibilityState === "visible") load(true); };
    const timer = setInterval(quiet, 20000);
    document.addEventListener("visibilitychange", quiet);
    window.addEventListener("focus", quiet);
    return () => { clearInterval(timer); document.removeEventListener("visibilitychange", quiet); window.removeEventListener("focus", quiet); };
  }, [load]);

  async function change(key, changes) {
    let before = null;
    setError("");
    setSaving(key);
    // optimistic: the page changes at once; put back if the server says no
    setData((d) => {
      before = d.projects;
      return {
        ...d,
        projects: d.projects.map((p) => {
          if (p.key !== key) return p;
          if (changes.member) { // one person's agenda; deliverables are the whole team's one list
            const { member, seen, deliverables, ...lists } = changes;
            const shared = deliverables ? { deliverables: deliverables.map((d) => ({ owner: member, ...d })) } : {};
            return { ...p, ...shared, members: p.members.map((m) => (m.id === member ? { ...m, ...lists } : m)) };
          }
          return { ...p, ...changes, ...(changes.name !== undefined ? { name: changes.name || p.folder } : {}) };
        }),
      };
    });
    const turn = (latest.current[key] || 0) + 1; // a newer save of this project wins over an older reply
    latest.current[key] = turn;
    try {
      const updated = await api.updateWorkbenchProject(key, changes);
      if (latest.current[key] === turn) setData((d) => ({ ...d, projects: d.projects.map((p) => (p.key === key ? updated : p)) }));
    } catch (e) {
      if (before && latest.current[key] === turn) setData((d) => ({ ...d, projects: before }));
      setError(e.message);
    } finally {
      if (latest.current[key] === turn) setSaving("");
    }
  }

  // "Who did this?" on one deliverable: to = a team member's id, "other", or null to clear it
  async function credit(key, id, to) {
    let before = null;
    setError("");
    setSaving(key);
    setData((d) => {
      before = d.projects;
      const name = d.people.find((p) => p.id === to)?.name;
      return {
        ...d,
        projects: d.projects.map((p) => (p.key !== key ? p : {
          ...p,
          deliverables: p.deliverables.map((i) => (i.id !== id ? i : {
            ...i, owner: to, owner_name: name, ...(i.done ? { done_by: to, done_by_name: name } : {}),
          })),
        })),
      };
    });
    const turn = (latest.current[key] || 0) + 1;
    latest.current[key] = turn;
    try {
      const updated = await api.updateWorkbenchProject(key, { credit: { id, to } });
      if (latest.current[key] === turn) setData((d) => ({ ...d, projects: d.projects.map((p) => (p.key === key ? updated : p)) }));
    } catch (e) {
      if (before && latest.current[key] === turn) setData((d) => ({ ...d, projects: before }));
      setError(e.message);
    } finally {
      if (latest.current[key] === turn) setSaving("");
    }
  }

  // rename a project; with merge, it joins the project that already has that name (e.g. the same repo in
  // differently named folders on two computers). A clash without merge is thrown back for the node to ask.
  async function rename(key, name, merge = false) {
    setError("");
    setSaving(key);
    try {
      const updated = await api.updateWorkbenchProject(key, merge ? { name, merge: true } : { name });
      setData((d) => ({
        ...d,
        projects: d.projects.filter((p) => p.key === updated.key || p.key !== key).map((p) => (p.key === updated.key ? updated : p)),
      }));
      if (updated.key !== key) { // merged: the other project is the one now
        setSelected(updated.key);
        setPicked((s) => { if (!s.has(key)) return s; const n = new Set(s); n.delete(key); n.add(updated.key); return n; });
        setFocus((f) => (f?.key === key ? { ...f, key: updated.key } : f));
      }
    } catch (e) {
      if (!merge && /already a project called/i.test(e.message)) throw e;
      setError(e.message);
    } finally {
      setSaving("");
    }
  }

  // Sync GitHub: new repos, and commits no webhook delivered (who made each is picked in "Who did this?")
  const [syncing, setSyncing] = useState(false);
  const [synced, setSynced] = useState("");
  async function syncGithub() {
    setSyncing(true);
    setError("");
    setSynced("");
    try {
      const r = await api.syncGithub();
      await load(true);
      setSynced(r.imported
        ? `Synced: ${r.imported} new commit${r.imported === 1 ? "" : "s"} added to deliverables. Pick who did each under “Who did this?”.`
        : "Synced: everything was already up to date.");
    } catch (e) {
      setError(e.message);
    } finally {
      setSyncing(false);
    }
  }

  const filtered = useMemo(
    () => (picked.size ? data.projects.filter((p) => picked.has(p.key)) : data.projects),
    [data.projects, picked],
  );
  const opened = selected ? filtered.find((p) => p.key === selected) || null : null; // details panel on the map
  const focused = focus ? data.projects.find((p) => p.key === focus.key) || null : null;
  const person = focused ? focused.members.find((m) => m.id === focus.member) || null : null;
  const showOnMap = (k) => { setView("map"); setSelected(k); };

  async function addProject(body) {
    const created = await api.addWorkbenchProject(body); // errors are shown in the form
    setData((d) => ({ ...d, projects: [created, ...d.projects.filter((p) => p.key !== created.key)] }));
    setPicked(new Set());
    showOnMap(created.key);
  }

  async function deleteProject(key) {
    await api.deleteWorkbenchProject(key); // errors are shown in the list
    setData((d) => ({ ...d, projects: d.projects.filter((p) => p.key !== key) }));
    setPicked((s) => { if (!s.has(key)) return s; const n = new Set(s); n.delete(key); return n; });
    setSelected((s) => (s === key ? null : s));
    setFocus((f) => (f?.key === key ? null : f));
  }

  // the diagram saves itself (debounced); the page keeps the project up to date without touching the diagram
  const saveArch = useCallback(async (diagram) => {
    const updated = await api.updateWorkbenchProject(arch, { architecture: diagram });
    setData((d) => ({ ...d, projects: d.projects.map((p) => (p.key === updated.key ? updated : p)) }));
  }, [arch]);
  const draftArch = useCallback((body) => api.draftArchitecture(arch, body), [arch]);
  const whoName = useCallback((id) => data.team.find((m) => m.id === id)?.name?.split(" ")[0] || String(id).split("@")[0], [data.team]);
  const archOf = arch ? data.projects.find((p) => p.key === arch) || null : null;
  const openArch = (k) => { setFocus(null); setArch(k); };
  const closeArch = () => { setSelected(arch); setView("map"); setArch(null); };

  const total = data.projects.length;
  const active = data.projects.filter((p) => p.status === "In progress").length;
  const late = data.projects.reduce((n, p) => n + projectCounts(p).late, 0);

  return (
    <>
      <header className="stage-head wb-head">
        <button className="icon-btn only-narrow" type="button" aria-label="Open menu" onClick={onMenu}>
          <Icon name="menu" />
        </button>
        {archOf ? (
          <button className="icon-btn wb-back" type="button" title="Back" aria-label={`Back to ${archOf.name}`} onClick={closeArch}>
            <Icon name="back" />
          </button>
        ) : (person || (selected && view === "map")) && (
          <button className="icon-btn wb-back" type="button" title="Back"
            aria-label={person ? `Back to ${focused.name}` : "Back to all projects"}
            onClick={() => (person ? (setFocus(null), setSelected(focused.key)) : setSelected(null))}>
            <Icon name="back" />
          </button>
        )}
        <div className="stage-title">
          {archOf ? (
            <span id="stageTitle" className="wb-crumbs">
              <button type="button" onClick={() => { setArch(null); setSelected(null); }}>Workbench</button>
              <span aria-hidden="true">/</span>
              <button type="button" onClick={closeArch}>{archOf.name}</button>
              <span aria-hidden="true">/</span>
              <span className="wb-crumbs-here">Architecture</span>
            </span>
          ) : person ? (
            <span id="stageTitle" className="wb-crumbs">
              <button type="button" onClick={() => setFocus(null)}>Workbench</button>
              <span aria-hidden="true">/</span>
              <button type="button" onClick={() => { setFocus(null); setSelected(focused.key); }}>{focused.name}</button>
              <span aria-hidden="true">/</span>
              <span className="wb-crumbs-here">{person.name}</span>
            </span>
          ) : <span id="stageTitle">Workbench</span>}
          <span className="stage-sub">
            {archOf ? (archOf.architecture
              ? `${archOf.architecture.nodes.length} components · ${archOf.architecture.edges.length} connections`
              : "No diagram yet") : data.loading && !total ? "Loading projects…" : (
              <>
                {total} project{total === 1 ? "" : "s"} · {active} in progress
                {late > 0 && <> · <span className="wb-late-text">{late} overdue</span></>}
              </>
            )}
          </span>
        </div>
        {!person && !archOf && (
          <div className="wb-seg" role="tablist" aria-label="View">
            {[["map", "Map"], ["sprints", "Sprints"]].map(([k, label]) => (
              <button key={k} type="button" role="tab" aria-selected={view === k}
                className={view === k ? "is-on" : ""} onClick={() => setView(k)}>{label}</button>
            ))}
          </div>
        )}
        {!archOf && (
          <button className="btn btn-quiet btn-sm wb-sync" type="button" onClick={syncGithub} disabled={syncing}
            title="Bring in commits from the last 7 days that haven't reached the Workbench, and check who made each recent commit">
            {syncing ? "Syncing…" : "Sync GitHub"}
          </button>
        )}
        <button className="icon-btn" type="button" aria-label="Refresh" title="Refresh" onClick={load} disabled={data.loading}>
          <Icon name="refresh" />
        </button>
      </header>

      {(error || data.error) && (
        <div className="wb-error" role="alert">
          <span>{error || data.error}</span>
          {error && <button type="button" className="link" onClick={() => setError("")}>Dismiss</button>}
        </div>
      )}

      {synced && (
        <div className="wb-synced" role="status">
          <span>{synced}</span>
          <button type="button" className="link" onClick={() => setSynced("")}>Dismiss</button>
        </div>
      )}

      {!person && !archOf && !(data.loading && !total) && (
        <div className="wb-toolbar">
          <ProjectFilter projects={data.projects} picked={picked} onChange={setPicked} onAdd={addProject} onDelete={deleteProject} />
          <TeamStrip team={data.team} />
        </div>
      )}

      {!person && !archOf && <NeedsName projects={data.projects} people={data.people} saving={saving} onPick={credit} />}

      <div className={`wb-body${view === "map" && opened && !person && !archOf ? " has-detail" : ""}`}>
        {archOf ? (
          <Architecture key={archOf.key} project={archOf} onSave={saveArch} onDraft={draftArch} whoName={whoName} />
        ) : !data.loading && !total ? (
          <Empty claude={data.claude} />
        ) : person ? (
          <MemberView key={focused.key + person.id} project={focused} member={person} saving={saving === focused.key}
            people={data.people} own={data.own} onCredit={(id, to) => credit(focused.key, id, to)}
            onChange={(changes) => change(focused.key, { member: person.id, ...changes })}
            onSwitch={(id) => setFocus({ key: focused.key, member: id })} onClose={() => setFocus(null)} />
        ) : view === "map" ? (
          <>
            <WorkMap projects={filtered} selected={selected} saving={saving}
              onSelect={(k) => setSelected((s) => (s === k ? null : k))}
              onPerson={(k, id) => { setSelected(k); setFocus({ key: k, member: id }); }}
              onChange={change} onRename={rename} />
            {opened && (
              <ProjectDetails key={opened.key} project={opened} saving={saving === opened.key}
                onChange={(changes) => change(opened.key, changes)}
                onRename={(name, merge) => rename(opened.key, name, merge)} onClose={() => setSelected(null)}
                onArchitecture={() => openArch(opened.key)} />
            )}
          </>
        ) : (
          <Sprints projects={filtered}
            onOpen={(k, id) => { setView("map"); setSelected(k); setFocus({ key: k, member: id }); }} />
        )}
      </div>
    </>
  );
}

function Empty({ claude }) {
  const connected = claude?.connected;
  return (
    <div className="wb-empty">
      <h2>{connected ? "No projects yet" : "Connect your Claude Code"}</h2>
      <p>
        {connected
          ? "Projects appear here after your next Claude Code session ends."
          : "The Workbench lists the team’s GitHub repos. Connect your Claude Code once from Claude Code → Connect in the menu on the left, so your work shows up on them."}
      </p>
    </div>
  );
}

/* ---------------- Team ---------------- */
function TeamStrip({ team }) {
  if (!team?.length) return null;
  return (
    <div className="wb-team" aria-label="Team">
      {team.map((m) => (
        <span key={m.id} className="wb-team-member"
          title={`${m.name}${m.you ? " (you)" : ""} · ${m.connected ? "Claude Code connected" : "Claude Code not connected"}`}>
          <Avatar member={m} size="sm" active={m.connected} />
          <span>{m.name.split(" ")[0]}</span>
          <i className={m.connected ? "is-on" : ""} aria-hidden="true" />
        </span>
      ))}
    </div>
  );
}

/* ---------------- Project filter ---------------- */
function ProjectFilter({ projects, picked, onChange, onAdd, onDelete }) {
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const [adding, setAdding] = useState(false);
  const [confirm, setConfirm] = useState(null); // key of the project asking "Delete?"
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  useEffect(() => { if (!open) { setAdding(false); setConfirm(null); setErr(""); } }, [open]);
  const remove = async (key) => {
    setBusy(true);
    setErr("");
    try {
      await onDelete(key);
      setConfirm(null);
    } catch (e) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };
  const box = useRef(null);
  useEffect(() => {
    if (!open) return undefined;
    const close = (e) => { if (!box.current?.contains(e.target)) setOpen(false); };
    const esc = (e) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("mousedown", close); document.removeEventListener("keydown", esc); };
  }, [open]);

  const list = [...projects].sort((a, b) => a.name.localeCompare(b.name));
  const match = list.filter((p) => p.name.toLowerCase().includes(q.trim().toLowerCase()));
  const all = !picked.size;
  const toggle = (key) => {
    const n = new Set(all ? [] : picked);
    n.has(key) ? n.delete(key) : n.add(key);
    onChange(n.size === projects.length ? new Set() : n);
  };
  const label = all ? "All projects"
    : picked.size === 1 ? (projects.find((p) => picked.has(p.key))?.name || "1 project") : `${picked.size} projects`;

  return (
    <div className="wb-filter" ref={box}>
      <button type="button" className={`wb-filter-btn${all ? "" : " is-active"}`} aria-haspopup="listbox" aria-expanded={open}
        onClick={() => setOpen((o) => !o)}>
        <span className="wb-filter-label">{label}</span>
        <svg viewBox="0 0 12 12" width="10" height="10" aria-hidden="true"><path d="M2.5 4.5 6 8l3.5-3.5" fill="none" stroke="currentColor" strokeWidth="1.5" /></svg>
      </button>
      {!all && <button type="button" className="wb-filter-clear" onClick={() => onChange(new Set())}>Clear</button>}
      {open && (
        <div className="wb-pop" role="listbox" aria-multiselectable="true" aria-label="Filter by project">
          <input type="search" placeholder="Search" value={q} autoFocus onChange={(e) => setQ(e.target.value)} />
          <button type="button" className={`wb-opt${all ? " is-on" : ""}`} onClick={() => onChange(new Set())}>
            <span className="wb-box" aria-hidden="true">{all && <Icon name="check" />}</span>
            <span className="wb-opt-name">All projects</span>
            <small>{projects.length}</small>
          </button>
          <div className="wb-pop-list">
            {match.map((p) => {
              const on = !all && picked.has(p.key);
              if (confirm === p.key) {
                return (
                  <div key={p.key} className="wb-confirm" role="alertdialog" aria-label={`Delete ${p.name}?`}>
                    <span>
                      Delete <strong>{p.name}</strong>?
                      <small>{p.manual ? "Its agendas and deliverables go too." : "It comes back if someone works on it in Claude Code again."}</small>
                    </span>
                    <span className="wb-confirm-actions">
                      <button type="button" className="btn btn-quiet btn-sm" disabled={busy} onClick={() => setConfirm(null)}>Cancel</button>
                      <button type="button" className="btn btn-danger btn-sm" disabled={busy} autoFocus onClick={() => remove(p.key)}>
                        {busy ? "Deleting…" : "Delete"}
                      </button>
                    </span>
                  </div>
                );
              }
              return (
                <div key={p.key} className="wb-opt-row">
                  <button type="button" role="option" aria-selected={on}
                    className={`wb-opt${on ? " is-on" : ""}`} onClick={() => toggle(p.key)}>
                    <span className="wb-box" aria-hidden="true">{on && <Icon name="check" />}</span>
                    <span className="wb-opt-name" title={p.name}>{p.name}</span>
                    <Status status={p.status} />
                  </button>
                  <button type="button" className="wb-opt-del" aria-label={`Delete ${p.name}`} title="Delete"
                    onClick={() => { setErr(""); setConfirm(p.key); }}>
                    <Icon name="trash" />
                  </button>
                </div>
              );
            })}
            {err && <p className="wb-new-err wb-pop-none" role="alert">{err}</p>}
            {!match.length && <p className="wb-pop-none">No project matches “{q}”.</p>}
          </div>
          <div className="wb-pop-foot">
            {adding ? (
              <AddProject initialName={match.length ? "" : q.trim()} onCancel={() => setAdding(false)}
                onAdd={async (body) => { await onAdd(body); setOpen(false); setQ(""); }} />
            ) : (
              <button type="button" className="wb-opt wb-opt-add" onClick={() => setAdding(true)}>
                <Icon name="plus" /><span className="wb-opt-name">Add project</span>
              </button>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

function AddProject({ initialName, onAdd, onCancel }) {
  const [name, setName] = useState(initialName || "");
  const [desc, setDesc] = useState("");
  const [start, setStart] = useState(todayIso());
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const submit = async (e) => {
    e.preventDefault();
    if (!name.trim() || busy) return;
    setBusy(true);
    setErr("");
    try {
      await onAdd({ name: name.trim(), description: desc.trim(), start_date: start });
    } catch (x) {
      setErr(x.message);
      setBusy(false);
    }
  };
  return (
    <form className="wb-new" onSubmit={submit} onKeyDown={(e) => { if (e.key === "Escape") { e.stopPropagation(); onCancel(); } }}>
      <span className="wb-label">New project</span>
      <input value={name} onChange={(e) => setName(e.target.value)} placeholder="Project name" autoFocus aria-label="Project name" />
      <textarea value={desc} onChange={(e) => setDesc(e.target.value)} rows={2} placeholder="Description (optional)" aria-label="Description" />
      <div className="wb-new-row">
        <span className="wb-faint">Starts</span>
        <DateField value={start} label="Start date" onChange={(v) => setStart(v || todayIso())}>{fmtDate(start)}</DateField>
      </div>
      {err && <p className="wb-new-err" role="alert">{err}</p>}
      <div className="wb-new-actions">
        <button type="button" className="btn btn-quiet btn-sm" onClick={onCancel}>Cancel</button>
        <button type="submit" className="btn btn-primary btn-sm" disabled={!name.trim() || busy}>{busy ? "Adding…" : "Add project"}</button>
      </div>
    </form>
  );
}

/* ---------------- Map ---------------- */
function WorkMap({ projects, selected, saving, onSelect, onPerson, onChange, onRename }) {
  const scroller = useRef(null);
  const [room, setRoom] = useState(Infinity); // the map's visible width (it ends where the details card starts)
  useLayoutEffect(() => {
    const el = scroller.current;
    if (!el || typeof ResizeObserver === "undefined") return undefined;
    const ro = new ResizeObserver(() => setRoom(el.clientWidth));
    ro.observe(el);
    setRoom(el.clientWidth);
    return () => ro.disconnect();
  }, []);
  // bigger cards for one or two projects, but only when the whole map still fits beside the details card
  const large = projects.length > 0 && projects.length <= LARGE_UPTO && LARGE.SIDE.x + LARGE.SIDE.w + PAD <= room;
  const { PROJ, SIDE, MEMB } = large ? LARGE : NORMAL;
  // oldest first: the map reads like a timeline of when each project started
  const shown = useMemo(
    () => [...projects].sort((a, b) => (a.start_date || "9").localeCompare(b.start_date || "9") || a.name.localeCompare(b.name)),
    [projects],
  );
  const hOf = (p) => (p.key === selected ? PROJ.open : PROJ.h);
  const tops = [];
  shown.reduce((y, p) => { tops.push(y); return y + hOf(p) + PROJ.gap; }, START);
  const projBottom = shown.length ? tops[tops.length - 1] + hOf(shown[shown.length - 1]) : START;
  const si = shown.findIndex((p) => p.key === selected);
  const proj = si >= 0 ? shown[si] : null;

  // the team branches out of the opened project
  const members = proj?.members || [];
  const sideTotal = members.length * (MEMB.h + MEMB.gap) - MEMB.gap;
  const top0 = proj ? Math.max(START, tops[si] + PROJ.open / 2 - sideTotal / 2) : 0;
  const my = (j) => top0 + j * (MEMB.h + MEMB.gap);

  const height = Math.max(projBottom, proj ? top0 + sideTotal : 0) + PAD;
  const laneH = height - LANE.top - PAD / 2;
  const width = (proj ? SIDE.x + SIDE.w : PROJ.x + PROJ.w) + PAD;
  const x1 = PROJ.x + PROJ.w;
  const y1 = proj ? tops[si] + PROJ.open / 2 : 0;
  const today = todayIso();

  // bring the opened project into view (e.g. one just added, which sorts to the bottom)
  useEffect(() => {
    if (!selected) return undefined;
    const t = setTimeout(() => {
      const el = scroller.current?.querySelector(`[data-key="${CSS.escape(selected)}"]`);
      el?.scrollIntoView({ block: "nearest", behavior: "smooth" });
    }, 280); // after the node has opened
    return () => clearTimeout(t);
  }, [selected]);

  return (
    <div className="wb-map" ref={scroller}>
      <div className={`wb-canvas${large ? " is-large" : ""}`} style={{ width, height }}>
        <div className="wb-lane" style={{ left: PROJ.x - LANE.pad, top: LANE.top, width: PROJ.w + LANE.pad * 2, height: laneH }} aria-hidden="true">
          <span className="wb-lane-head"><span>Projects</span><span className="wb-lane-count">{shown.length}</span></span>
        </div>
        {proj && (
          <div key={`lane-${proj.key}`} className="wb-lane is-team wb-fade" aria-hidden="true"
            style={{ left: SIDE.x - LANE.pad, top: LANE.top, width: SIDE.w + LANE.pad * 2, height: laneH }}>
            <span className="wb-lane-head"><span>Team</span><span className="wb-lane-count">{members.length}</span></span>
          </div>
        )}
        {proj && (
          <svg key={proj.key} className="wb-links wb-fade" width={width} height={height} aria-hidden="true">
            {members.map((m, j) => (
              <path key={m.id} d={elbowH(x1, y1, SIDE.x, my(j) + MEMB.h / 2)}
                className={`wb-link${m.sessions || m.agenda?.length || m.deliverables?.length ? " is-on" : " is-idle"}`} />
            ))}
            <circle cx={x1} cy={y1} r="3" className="wb-link-dot" />
          </svg>
        )}

        {shown.map((p, i) => (
          <ProjectNode key={p.key} project={p} left={PROJ.x} width={PROJ.w} open={selected === p.key} muted={Boolean(selected) && selected !== p.key}
            top={tops[i]} height={hOf(p)} today={today} saving={saving === p.key}
            onToggle={() => onSelect(p.key)} onChange={(changes) => onChange(p.key, changes)}
            onRename={(name, merge) => onRename(p.key, name, merge)} />
        ))}

        {members.map((m, j) => {
          const late = overdueOf(m, today).length;
          const open = (m.agenda || []).filter((a) => !a.done && !(a.due && a.due < today)).length;
          const items = (m.agenda || []).length + (m.deliverables || []).length;
          return (
            <button key={proj.key + m.id} type="button"
              className={`wb-node wb-member wb-fade${m.sessions || items ? "" : " is-idle"}`}
              style={{ left: SIDE.x, top: my(j), width: SIDE.w, height: MEMB.h, animationDelay: `${j * 40}ms` }}
              onClick={() => onPerson(proj.key, m.id)} aria-label={`${m.name}: deliverables, in progress and overdue on ${proj.name}`}>
              <Avatar member={m} active={Boolean(m.sessions || items)} />
              <span className="wb-member-text">
                <strong>{m.name}</strong>
                <small>
                  {m.sessions
                    ? `On it since ${fmtDate(m.first_activity, false)}`
                    : m.connected ? "Not on this project yet" : "Claude Code not connected"}
                </small>
                <span className="wb-meta">
                  {(m.deliverables || []).length > 0 && <span>{m.deliverables.length} deliverable{m.deliverables.length === 1 ? "" : "s"}</span>}
                  {open > 0 && <span>{open} in progress</span>}
                  {late > 0 && <span className="wb-late-text">{late} overdue</span>}
                  {!items && <span>Nothing planned yet</span>}
                </span>
              </span>
              <Icon name="arrow" />
            </button>
          );
        })}
      </div>
    </div>
  );
}

function ProjectNode({ project: p, left, width, open, muted, top, height, today, saving, onToggle, onChange, onRename }) {
  const [editing, setEditing] = useState(false);
  const [naming, setNaming] = useState(false);
  const [name, setName] = useState(p.name);
  const [clash, setClash] = useState(null); // { message, name }: that name is taken, merge into it?
  useEffect(() => { if (!naming && !clash) setName(p.name); }, [p.name, naming, clash]);
  useEffect(() => { if (!open) { setNaming(false); setClash(null); } }, [open]);
  const [desc, setDesc] = useState(p.description || "");
  useEffect(() => { if (!editing) setDesc(p.description || ""); }, [p.description, editing]);
  const worked = (p.members || []).filter((m) => m.sessions);
  const { late, done, total } = projectCounts(p, today);
  const stop = (e) => e.stopPropagation();
  const saveName = async () => {
    const v = name.trim();
    setNaming(false);
    if (!v || v === p.name) { setName(p.name); return; }
    try {
      await onRename(v);
    } catch (e) {
      setClash({ message: e.message, name: v });
    }
  };
  const cancelName = () => { setNaming(false); setClash(null); setName(p.name); };
  const folders = (p.folders || []).filter((f) => f !== p.name);
  const nameTitle = folders.length ? `${p.name} · folder${folders.length > 1 ? "s" : ""}: ${folders.join(", ")}` : p.name;
  const save = () => {
    setEditing(false);
    if (desc.trim() !== (p.description || "").trim()) onChange({ description: desc.trim() });
  };

  return (
    <div role="button" tabIndex={0} aria-expanded={open} data-key={p.key}
      className={`wb-node wb-proj${open ? " is-open" : ""}${muted ? " is-muted" : ""}`}
      style={{ left, top, width, height }}
      onClick={() => !editing && !naming && !clash && onToggle()}
      onKeyDown={(e) => { if (e.target === e.currentTarget && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); onToggle(); } }}>
      <span className="wb-proj-row">
        {open && naming ? (
          <input className="wb-name-input" value={name} autoFocus maxLength={255} aria-label="Project name"
            onClick={stop} onChange={(e) => setName(e.target.value)} onBlur={saveName}
            onFocus={(e) => e.target.select()}
            onKeyDown={(e) => {
              e.stopPropagation();
              if (e.key === "Enter") e.currentTarget.blur();
              if (e.key === "Escape") cancelName();
            }} />
        ) : open ? (
          <button type="button" className="wb-proj-name is-editable" title={`${nameTitle} — click to rename`}
            onClick={(e) => { stop(e); setClash(null); setNaming(true); }}>
            <span>{p.name}</span><Icon name="pencil" />
          </button>
        ) : (
          <strong className="wb-proj-name" title={nameTitle}>{p.name}</strong>
        )}
        <span className="wb-stack">{worked.map((m) => <Avatar key={m.id} member={m} size="xs" />)}</span>
      </span>
      <span className="wb-proj-row wb-meta">
        <Status status={p.status} />
        {open ? (
          <span onClick={stop}>
            Started{" "}
            <DateField value={p.start_date} disabled={saving} label="Start date" onChange={(v) => v && onChange({ start_date: v })}>
              {fmtDate(p.start_date)}
            </DateField>
          </span>
        ) : <span>Started {fmtDate(p.start_date)}</span>}
      </span>
      {open && clash && (
        <div className="wb-merge" role="alertdialog" aria-label="Merge projects" onClick={stop}>
          <p>{clash.message.replace(/^There is already a project called/, "").replace(/\.$/, "").trim()} already exists. Same project? Merge them into one.</p>
          <span>
            <button type="button" className="btn btn-primary btn-sm" disabled={saving}
              onClick={() => { const v = clash.name; setClash(null); onRename(v, true); }}>Merge</button>
            <button type="button" className="btn btn-quiet btn-sm" onClick={cancelName}>Cancel</button>
          </span>
        </div>
      )}
      {open && !clash && (
        <div className="wb-proj-desc" onClick={stop}>
          {editing ? (
            <textarea value={desc} autoFocus onChange={(e) => setDesc(e.target.value)} onBlur={save}
              onKeyDown={(e) => { if (e.key === "Escape") { setDesc(p.description || ""); setEditing(false); } }}
              placeholder="What is this project about?" aria-label="Project description" />
          ) : (
            <p onClick={() => setEditing(true)} title="Click to edit">
              {p.description || <span className="wb-faint">Add a description…</span>}
            </p>
          )}
        </div>
      )}
      <span className="wb-proj-row wb-meta">
        <span>{total > 0 ? `${done}/${total} tasks done` : "No tasks yet"}</span>
        {late > 0 && <span className="wb-late-text">{late} overdue</span>}
      </span>
    </div>
  );
}

/* ---------------- Project details: a card floating over the map, top right ---------------- */
function ProjectDetails({ project: p, saving, onChange, onRename, onClose, onArchitecture }) {
  const today = todayIso();
  const [editing, setEditing] = useState(false);
  const [desc, setDesc] = useState(p.description || "");
  useEffect(() => { if (!editing) setDesc(p.description || ""); }, [p.description, editing]);
  const [naming, setNaming] = useState(false);
  const [name, setName] = useState(p.name);
  const [clash, setClash] = useState(null); // { message, name }: that name is taken, merge into it?
  useEffect(() => { if (!naming && !clash) setName(p.name); }, [p.name, naming, clash]);
  const saveName = async () => {
    const v = name.trim();
    setNaming(false);
    if (!v || v === p.name) { setName(p.name); return; }
    try {
      await onRename(v);
    } catch (e) {
      setClash({ message: e.message, name: v });
    }
  };
  const cancelName = () => { setNaming(false); setClash(null); setName(p.name); };

  const members = p.members || [];
  const { done, total } = projectCounts(p, today);
  const delivered = (p.deliverables || []).filter((d) => d.done).length;
  const deliverables = (p.deliverables || []).length;
  const folders = p.folders?.length ? p.folders : (p.folder && !p.manual ? [p.folder] : []);
  const pct = (a, b) => (b ? Math.round((a / b) * 100) : 0);

  function save() {
    setEditing(false);
    if (desc.trim() !== (p.description || "").trim()) onChange({ description: desc.trim() });
  }

  return (
    <aside className="wb-detail" aria-label={`${p.name}: details`}>
      <header className="wb-detail-head">
        <div>
          <span className="wb-detail-kicker">Project details</span>
          {naming ? (
            <input className="wb-name-input wb-detail-name-input" value={name} autoFocus maxLength={255} aria-label="Project name"
              onChange={(e) => setName(e.target.value)} onBlur={saveName} onFocus={(e) => e.target.select()}
              onKeyDown={(e) => {
                if (e.key === "Enter") e.currentTarget.blur();
                if (e.key === "Escape") cancelName();
              }} />
          ) : (
            <h2 className="wb-detail-name" title={p.name}>
              <span>{p.name}</span>
              <button type="button" className="icon-btn wb-rename-btn" aria-label={`Rename ${p.name}`} title="Rename"
                disabled={saving} onClick={() => { setClash(null); setNaming(true); }}>
                <Icon name="pencil" />
              </button>
            </h2>
          )}
          {clash && (
            <div className="wb-merge wb-detail-merge" role="alertdialog" aria-label="Merge projects">
              <p>{clash.message.replace(/^There is already a project called/, "").replace(/\.$/, "").trim()} already exists. Same project? Merge them into one.</p>
              <span>
                <button type="button" className="btn btn-primary btn-sm" disabled={saving}
                  onClick={() => { const v = clash.name; setClash(null); onRename(v, true); }}>Merge</button>
                <button type="button" className="btn btn-quiet btn-sm" onClick={cancelName}>Cancel</button>
              </span>
            </div>
          )}
          <span className="wb-detail-state"><Status status={p.status} /></span>
        </div>
        <button type="button" className="icon-btn" aria-label="Close details" title="Close" onClick={onClose}>
          <Icon name="x" />
        </button>
      </header>

      <dl className="wb-detail-facts">
        <div>
          <dt>Started</dt>
          <dd>
            <DateField value={p.start_date} disabled={saving} label="Start date" onChange={(v) => v && onChange({ start_date: v })}>
              {fmtDate(p.start_date)}
            </DateField>
          </dd>
        </div>
        <div><dt>First work</dt><dd>{p.first_activity ? fmtDate(p.first_activity) : "—"}</dd></div>
        <div className="is-wide">
          <dt>{folders.length > 1 ? "Folders" : "Folder"}</dt>
          <dd>{folders.length ? folders.map((f) => <code key={f}>{f}</code>) : <span className="wb-faint">Added by hand</span>}</dd>
        </div>
        {p.repos?.length > 0 && (
          <div className="is-wide">
            <dt>GitHub</dt>
            <dd>{p.repos.map((r) => (
              <a key={r} className="wb-repo" href={`https://github.com/${r}`} target="_blank" rel="noreferrer noopener"><code>{r}</code></a>
            ))}</dd>
          </div>
        )}
      </dl>

      <section className="wb-detail-sec">
        <h3>
          About
          {!editing && <button type="button" className="link" onClick={() => setEditing(true)}>{p.description ? "Edit" : "Add"}</button>}
        </h3>
        {editing ? (
          <div className="wb-detail-edit">
            <textarea value={desc} autoFocus rows={6} onChange={(e) => setDesc(e.target.value)} aria-label="Project description"
              placeholder="What is this project about?"
              onKeyDown={(e) => {
                if (e.key === "Escape") { setDesc(p.description || ""); setEditing(false); }
                if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) save();
              }} />
            <span>
              <button type="button" className="btn btn-quiet btn-sm" onClick={() => { setDesc(p.description || ""); setEditing(false); }}>Cancel</button>
              <button type="button" className="btn btn-primary btn-sm" onClick={save}>Save</button>
            </span>
          </div>
        ) : (
          <p className="wb-detail-desc">{p.description || <span className="wb-faint">No description yet.</span>}</p>
        )}
      </section>

      <section className="wb-detail-sec">
        <h3>
          Architecture
          {p.architecture && <button type="button" className="link" onClick={onArchitecture}>Open</button>}
        </h3>
        {p.architecture ? (
          <button type="button" className="wb-arch-card" onClick={onArchitecture} aria-label={`Open ${p.name}'s architecture diagram`}>
            <ArchThumb diagram={p.architecture} />
            <span className="wb-arch-meta">
              {p.architecture.nodes.length} components · {p.architecture.edges.length} connections
              {p.architecture.flows?.length ? ` · ${p.architecture.flows.length} flow${p.architecture.flows.length === 1 ? "" : "s"}` : ""}
            </span>
          </button>
        ) : (
          <button type="button" className="wb-arch-card is-empty" onClick={onArchitecture}>
            <span className="wb-arch-cta"><Icon name="flow" /> Draw the architecture</span>
            <span className="wb-arch-meta">The AI drafts it from the team’s Claude Code work on this project</span>
          </button>
        )}
      </section>

      <section className="wb-detail-sec">
        <h3>Progress</h3>
        <div className="wb-meter">
          <span>Tasks done</span><strong>{done}/{total}</strong>
          <span className="wb-bar"><i style={{ width: `${pct(done, total)}%` }} /></span>
        </div>
        <div className="wb-meter">
          <span>Deliverables delivered</span><strong>{delivered}/{deliverables}</strong>
          <span className="wb-bar"><i style={{ width: `${pct(delivered, deliverables)}%` }} /></span>
        </div>
      </section>

    </aside>
  );
}

/* ---------------- Sprints: the week's deliverables, from each one's history ---------------- */

/** What was done on a deliverable, from its GitHub commit messages (oldest first): its description in Sprints and on
 * the CEO dashboard. Nothing when no commit has a message (made by hand, or linked before messages were kept). */
export function CommitNotes({ item, className = "" }) {
  const notes = (item.commits || []).filter((r) => r && r.message);
  if (!notes.length) return null;
  return (
    <ul className={`commit-notes ${className}`} aria-label="Commits">
      {notes.map((r) => (
        <li key={r.sha}>
          <span className="commit-note-text">{r.message}</span>
          <span className="commit-note-sha">{r.sha}{r.at ? ` · ${fmtDate(r.at, false)}` : ""}</span>
        </li>
      ))}
    </ul>
  );
}
const SPRINT_COLS = [
  { key: "planned", title: "Planned", cls: "is-planned", empty: "Nothing new" },
  { key: "progress", title: "In progress", cls: "is-progress", empty: "Nothing in progress" },
  { key: "overdue", title: "Overdue", cls: "is-overdue", empty: "Nothing overdue" },
  { key: "done", title: "Delivered", cls: "is-done", empty: "Nothing delivered" },
];

export function addDays(iso, n) {
  const d = new Date(`${iso}T12:00:00`);
  d.setDate(d.getDate() + n);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}
export const mondayOf = (iso) => addDays(iso, -((new Date(`${iso}T12:00:00`).getDay() + 6) % 7));

/** A deliverable's history: [{s, at}] (from the server; an item saved before there was one: its state now). */
function historyOf(d, today) {
  if (d.log?.length) return d.log;
  return [{ s: d.done ? "done" : d.stage || "planned", at: d.added || today }];
}

/** Everyone's deliverables in the week from monday: where each one stood at the week's end (or today), for those
 * that were in progress or overdue then, or changed during the week. */
export function sprintOf(projects, monday, today) {
  const end = addDays(monday, 6) < today ? addDays(monday, 6) : today;
  const out = { planned: [], progress: [], overdue: [], done: [] };
  for (const p of projects) {
    for (const m of p.members || []) {
      for (const d of m.deliverables || []) {
        const log = historyOf(d, today);
        const upto = log.filter((e) => e.at <= end);
        if (!upto.length) continue; // added after this week
        const state = upto[upto.length - 1].s;
        const moved = log.find((e) => e.at >= monday && e.at <= end && e.s === state);
        const dueNow = d.due && d.due >= monday && d.due <= end;
        if (!["progress", "overdue"].includes(state) && !moved && !(state === "planned" && dueNow)) continue;
        out[state]?.push({ ...d, state, since: moved?.at, project: p, member: m });
      }
    }
  }
  return out;
}

function Sprints({ projects, onOpen }) {
  const today = todayIso();
  const thisWeek = mondayOf(today);
  const [monday, setMonday] = useState(thisWeek);
  const cols = useMemo(() => sprintOf(projects, monday, today), [projects, monday, today]);
  const sunday = addDays(monday, 6);
  const range = `${fmtDate(monday, false)} – ${fmtDate(sunday, sunday.slice(0, 4) !== today.slice(0, 4))}`;
  const current = monday === thisWeek;
  const [shown, setShown] = useState(null); // the card opened in the pop-up: { ...deliverable, col }
  return (
    <div className="wb-sprints">
      {shown && <SprintTask item={shown} today={today} onClose={() => setShown(null)}
        onOpen={() => { setShown(null); onOpen(shown.project.key, shown.member.id); }} />}
      <header className="wb-sprint-head">
        <div className="wb-sprint-nav">
          <button type="button" className="icon-btn" aria-label="Previous week" onClick={() => setMonday(addDays(monday, -7))}>
            <Icon name="back" />
          </button>
          <div>
            <h2>{current ? "This week" : monday === addDays(thisWeek, -7) ? "Last week" : `Week of ${fmtDate(monday, false)}`}</h2>
            <span>{range}</span>
          </div>
          <button type="button" className="icon-btn wb-next" aria-label="Next week" disabled={current}
            onClick={() => setMonday(addDays(monday, 7))}>
            <Icon name="back" />
          </button>
          {!current && <button type="button" className="link" onClick={() => setMonday(thisWeek)}>This week</button>}
        </div>
        <p className="wb-sprint-sum">
          {cols.progress.length} in progress · <span className={cols.overdue.length ? "wb-late-text" : ""}>{cols.overdue.length} overdue</span>
          {" · "}{cols.done.length} delivered
        </p>
      </header>
      <div className="wb-board">
        {SPRINT_COLS.map((c) => (
          <section key={c.key} className={`wb-col ${c.cls}`}>
            <header className="wb-col-head">
              <span className="wb-status"><i aria-hidden="true" />{c.title}</span><span>{cols[c.key].length}</span>
            </header>
            <div className="wb-col-list">
              {cols[c.key].map((d) => (
                <article key={`${d.project.key}:${d.member.id}:${d.id}`} className="wb-card wb-sprint-card" tabIndex={0}
                  onClick={() => setShown({ ...d, col: c })}
                  onKeyDown={(e) => { if (e.key === "Enter") setShown({ ...d, col: c }); }}
                  aria-label={`${d.text}, ${d.member.name} on ${d.project.name}`}>
                  <span className="wb-card-desc">{d.text}</span>
                  <CommitNotes item={d} />
                  <span className="wb-sprint-who">
                    <Avatar member={d.member} size="xs" />
                    <span>{d.member.name.split(" ")[0]} · <strong>{d.project.name}</strong></span>
                  </span>
                  <span className="wb-meta">
                    {d.since && <span>{c.key === "done" ? "Delivered" : c.key === "planned" ? "Added" : "Since"} {fmtDate(d.since, false)}</span>}
                    {d.due && <span className={!d.done && d.due < today ? "wb-late-text" : ""}>Due {dueText(d.due, today)}</span>}
                  </span>
                </article>
              ))}
              {!cols[c.key].length && <p className="wb-col-empty">{c.empty}</p>}
            </div>
          </section>
        ))}
      </div>
    </div>
  );
}

/** A sprint card in full: the deliverable, who and where, and every commit's whole description. */
function SprintTask({ item: d, today, onClose, onOpen }) {
  const box = useRef(null);
  const back = useRef(typeof document !== "undefined" ? document.activeElement : null);
  useEffect(() => {
    box.current?.focus();
    const esc = (e) => { if (e.key === "Escape") onClose(); };
    document.addEventListener("keydown", esc);
    const opener = back.current;
    return () => { document.removeEventListener("keydown", esc); opener?.focus?.(); };
  }, [onClose]);
  const commits = (d.commits || []).filter((r) => r && r.sha);
  const late = !d.done && d.due && d.due < today;
  return (
    <div className="wb-task-scrim" onClick={onClose}>
      <section className="wb-task" role="dialog" aria-modal="true" aria-labelledby="wb-task-title" tabIndex={-1} ref={box}
        onClick={(e) => e.stopPropagation()}>
        <header className="wb-task-head">
          <span className={`${d.col.cls} wb-task-state`}><span className="wb-status"><i aria-hidden="true" />{d.col.title}</span></span>
          <button type="button" className="icon-btn" aria-label="Close" onClick={onClose}><Icon name="x" /></button>
        </header>
        <h2 id="wb-task-title" className="wb-task-title">{d.text}</h2>
        <p className="wb-task-who">
          <Avatar member={d.member} size="xs" />
          <span>{d.member.name} · <strong>{d.project.name}</strong></span>
        </p>
        <dl className="wb-task-facts">
          {d.since && <><dt>{d.col.key === "done" ? "Delivered" : d.col.key === "planned" ? "Added" : "Since"}</dt><dd>{fmtDate(d.since)}</dd></>}
          {d.due && <><dt>Due</dt><dd className={late ? "wb-late-text" : ""}>{dueText(d.due, today)}</dd></>}
          {d.done && d.done_by_name && <><dt>Completed by</dt><dd>{d.done_by_name}{d.done_at ? ` · ${fmtDate(d.done_at)}` : ""}</dd></>}
        </dl>
        <div className="wb-task-desc">
          <h3>Description</h3>
          {commits.some((r) => r.message) ? (
            <ul className="wb-task-commits">
              {commits.filter((r) => r.message).map((r) => (
                <li key={r.sha}>
                  <p>{r.message}</p>
                  <span className="commit-note-sha">
                    {r.url ? <a href={r.url} target="_blank" rel="noreferrer noopener">GitHub · {r.sha}</a> : r.sha}
                    {r.at ? ` · ${fmtDate(r.at, false)}` : ""}
                  </span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="wb-faint">No commit description yet. It is filled in from the GitHub commit that works on this deliverable.</p>
          )}
        </div>
        <footer className="wb-task-foot">
          <button type="button" className="btn btn-sm" onClick={onClose}>Close</button>
          <button type="button" className="btn btn-primary btn-sm" onClick={onOpen}>Open in project</button>
        </footer>
      </section>
    </div>
  );
}

/* ---------------- One person on a project ---------------- */
const NODES = [
  { key: "progress", title: "In progress", empty: "Nothing in progress. Mark a deliverable In progress to see it here." },
  { key: "overdue", title: "Overdue", empty: "Nothing overdue." },
  { key: "done", title: "Completed", empty: "Nothing completed yet. Tick a deliverable to see it here." },
];

function MemberView({ project, member, saving, people, own, onCredit, onChange, onSwitch, onClose }) {
  const inner = useRef(null);
  const hub = useRef(null);
  const nodeRefs = useRef({});
  const [paths, setPaths] = useState([]);
  const today = todayIso();
  const overdue = stageOf(member, "overdue", today);
  const progress = stageOf(member, "progress", today);
  const completed = completedOf(member);
  const lists = { progress, overdue, done: completed };
  const tasks = member.agenda || [];

  useEffect(() => {
    const esc = (e) => { if (e.key === "Escape" && !["INPUT", "TEXTAREA"].includes(document.activeElement?.tagName)) onClose(); };
    document.addEventListener("keydown", esc);
    return () => document.removeEventListener("keydown", esc);
  }, [onClose]);

  // connectors from the person's card to each node, measured on the page
  useLayoutEffect(() => {
    const measure = () => {
      const box = inner.current?.getBoundingClientRect();
      const h = hub.current?.getBoundingClientRect();
      if (!box || !h) return;
      const x1 = h.left + h.width / 2 - box.left;
      const y1 = h.bottom - box.top;
      setPaths(NODES.map((n) => {
        const r = nodeRefs.current[n.key]?.getBoundingClientRect();
        if (!r) return null;
        const x2 = r.left + r.width / 2 - box.left;
        const y2 = r.top - box.top;
        if (y2 - y1 < 16) return null; // stacked on narrow screens: no connector
        return { key: n.key, d: elbowV(x1, y1, x2, y2) };
      }).filter(Boolean));
    };
    measure();
    const ro = new ResizeObserver(measure);
    [inner.current, hub.current, ...Object.values(nodeRefs.current)].forEach((el) => el && ro.observe(el));
    return () => ro.disconnect();
  }, []);

  const others = (project.members || []).filter((m) => m.id !== member.id);
  const deliverables = project.deliverables || []; // one list for the whole team
  const delivered = deliverables.filter((d) => d.done).length;

  return (
    <div className="wb-project">
      <div className="wb-project-inner" ref={inner}>
        <svg className="wb-links" aria-hidden="true">
          {paths.map((p) => <path key={p.key} d={p.d} className={`wb-link${p.key === "overdue" && overdue.length ? " is-late" : " is-on"}`} />)}
        </svg>

        <section className="wb-hub" ref={hub}>
          <div className="wb-hub-head">
            <div className="wb-person">
              <Avatar member={member} size="lg" active={Boolean(member.sessions || tasks.length || deliverables.length)} />
              <div>
                <h2>{member.name}</h2>
                <p>on <strong>{project.name}</strong> · <Status status={project.status} /></p>
              </div>
            </div>
            {others.length > 0 && (
              <div className="wb-switch">
                {others.map((m) => (
                  <button key={m.id} type="button" className="wb-text-btn" onClick={() => onSwitch(m.id)}>
                    <Avatar member={m} size="xs" active={Boolean(m.sessions)} />{m.name.split(" ")[0]}
                  </button>
                ))}
              </div>
            )}
          </div>
          <dl className="wb-hub-facts">
            <div><dt>On it since</dt><dd>{member.first_activity ? fmtDate(member.first_activity) : "—"}</dd></div>
            <div><dt>Project started</dt><dd>{fmtDate(project.start_date)}</dd></div>
            {!member.connected && <div className="wb-hub-note"><span className="wb-faint">Claude Code not connected</span></div>}
          </dl>

          <div className="wb-deliver">
            <header className="wb-deliver-head">
              <h3>Deliverables <small className="wb-faint">{own ? "· yours, and GitHub work with no name yet" : "· whole team"}</small></h3>
              <span className="wb-panel-count">
                {deliverables.length ? `${delivered}/${deliverables.length} delivered` : "In priority order"}
              </span>
            </header>
            <DeliverableList items={deliverables} today={today} disabled={false} people={people} onCredit={onCredit}
              onSave={(items) => onChange({ deliverables: items, seen: deliverables.map((d) => d.id) })} />
          </div>
        </section>

        <div className="wb-nodes">
          {NODES.map((n, i) => {
            const late = n.key === "overdue";
            return (
              <section key={n.key} ref={(el) => { nodeRefs.current[n.key] = el; }}
                className={`wb-panel wb-fade${late && overdue.length ? " is-late" : ""}`}
                style={{ animationDelay: `${60 + i * 50}ms` }}>
                <header className="wb-panel-head">
                  <h3>{n.title}</h3>
                  <span className="wb-panel-count">{lists[n.key].length || ""}</span>
                </header>
                <StageList items={lists[n.key]} today={today} empty={n.empty} late={late} />
              </section>
            );
          })}
        </div>
      </div>
    </div>
  );
}

/** Deliverables in priority order: numbered, drag (or Alt+↑/↓) to reorder. */
/** The GitHub commits that ticked this deliverable or worked on it (github_sync.py), as links. */
function Commits({ item }) {
  const refs = (item.commits || []).filter((r) => r && r.sha);
  if (!refs.length) return null;
  return (
    <span className="wb-commits">
      {item.source === "github" ? "From GitHub · " : "GitHub · "}
      {refs.map((r, k) => (
        <span key={r.sha}>
          {k > 0 && ", "}
          {r.url ? <a href={r.url} target="_blank" rel="noreferrer noopener">{r.sha}</a> : r.sha}
        </span>
      ))}
    </span>
  );
}

function DeliverableList({ items, today, disabled, people = [], onCredit, onSave }) {
  const [text, setText] = useState("");
  const [due, setDue] = useState("");
  const [stage, setStage] = useState(null); // In progress or Overdue for the one being added
  const [editing, setEditing] = useState(null);
  const [drag, setDrag] = useState(null); // id being dragged
  const [over, setOver] = useState(null); // { id, after }

  const add = () => {
    const t = text.trim();
    if (!t) return;
    onSave([...items, { id: newId(), text: t, done: false, due: due || null, stage }]);
    setText("");
    setDue("");
    setStage(null);
  };
  const patch = (id, changes) => onSave(items.map((i) => (i.id === id ? { ...i, ...changes } : i)));
  const remove = (id) => onSave(items.filter((i) => i.id !== id));
  const moveTo = (id, targetId, after) => {
    if (id === targetId) return;
    const rest = items.filter((i) => i.id !== id);
    const moving = items.find((i) => i.id === id);
    let at = rest.findIndex((i) => i.id === targetId);
    if (at < 0 || !moving) return;
    if (after) at += 1;
    onSave([...rest.slice(0, at), moving, ...rest.slice(at)]);
  };
  const nudge = (id, step) => {
    const at = items.findIndex((i) => i.id === id);
    const to = at + step;
    if (at < 0 || to < 0 || to >= items.length) return;
    const next = [...items];
    [next[at], next[to]] = [next[to], next[at]];
    onSave(next);
  };

  return (
    <>
      {items.length > 0 && (
        <ol className="wb-dl">
          {items.map((i, n) => {
            const late = !i.done && i.due && i.due < today;
            const cls = over?.id === i.id ? (over.after ? " is-drop-after" : " is-drop-before") : "";
            return (
              <li key={i.id} className={`wb-dl-item${i.done ? " is-done" : ""}${drag === i.id ? " is-dragging" : ""}${cls}`}
                draggable={!disabled && editing !== i.id}
                onDragStart={(e) => { e.dataTransfer.effectAllowed = "move"; e.dataTransfer.setData("text/plain", i.id); setDrag(i.id); }}
                onDragEnd={() => { setDrag(null); setOver(null); }}
                onDragOver={(e) => {
                  if (!drag || drag === i.id) return;
                  e.preventDefault();
                  const r = e.currentTarget.getBoundingClientRect();
                  setOver({ id: i.id, after: e.clientY > r.top + r.height / 2 });
                }}
                onDrop={(e) => { e.preventDefault(); if (drag && over) moveTo(drag, over.id, over.after); setDrag(null); setOver(null); }}
                onKeyDown={(e) => {
                  if (!e.altKey || e.target !== e.currentTarget) return;
                  if (e.key === "ArrowUp") { e.preventDefault(); nudge(i.id, -1); }
                  if (e.key === "ArrowDown") { e.preventDefault(); nudge(i.id, 1); }
                }}
                tabIndex={0} aria-label={`Priority ${n + 1}: ${i.text}. Alt+Up or Alt+Down to move.`}>
                <span className="wb-grip" aria-hidden="true" title="Drag to reorder"><Icon name="grip" /></span>
                <span className="wb-rank">{n + 1}</span>
                <button type="button" className="wb-check" role="checkbox" aria-checked={i.done} disabled={disabled}
                  aria-label={`Delivered: ${i.text}`} onClick={() => patch(i.id, { done: !i.done })}>
                  <Icon name="check" />
                </button>
                {editing === i.id ? (
                  <input className="wb-item-input" defaultValue={i.text} autoFocus aria-label="Edit deliverable"
                    onBlur={(e) => { const v = e.target.value.trim(); setEditing(null); if (v && v !== i.text) patch(i.id, { text: v }); }}
                    onKeyDown={(e) => { if (e.key === "Enter") e.currentTarget.blur(); if (e.key === "Escape") setEditing(null); }} />
                ) : (
                  <span className="wb-item-text" onDoubleClick={() => !i.done && setEditing(i.id)}>
                    {i.text}
                    {i.done && i.done_by_name && !(fromCommit(i) && onCredit && people.length) && (
                      <small className="wb-item-meta">
                        <span className="wb-done-by"><Icon name="check" />Completed by {i.done_by_name}{i.done_at ? ` · ${fmtDate(i.done_at)}` : ""}</span>
                      </small>
                    )}
                    <CommitNotes item={i} className="is-list" />
                    <Commits item={i} />
                  </span>
                )}
                {fromCommit(i) && onCredit && people.length > 0 && (
                  <CreditPick item={i} people={people} disabled={disabled} onPick={(to) => onCredit(i.id, to)} />
                )}
                {!i.done && (
                  <select className={`wb-stage${i.stage ? ` is-set is-${i.stage}` : ""}`} value={i.stage || ""} disabled={disabled}
                    aria-label={`Stage of ${i.text}`} onChange={(e) => patch(i.id, { stage: e.target.value || null })}>
                    <option value="">Not started</option>
                    <option value="progress">In progress</option>
                    <option value="overdue">Overdue</option>
                  </select>
                )}
                <DateField value={i.due} disabled={disabled} label="Due date"
                  className={`wb-due${late ? " is-late" : ""}${i.due ? "" : " is-empty"}`}
                  onChange={(v) => patch(i.id, { due: v })}>
                  {i.due ? dueText(i.due, today) : <Icon name="calendar" />}
                </DateField>
                <button type="button" className="wb-remove" aria-label={`Remove ${i.text}`} disabled={disabled}
                  onClick={() => remove(i.id)}><Icon name="x" /></button>
              </li>
            );
          })}
        </ol>
      )}
      <form className="wb-add" onSubmit={(e) => { e.preventDefault(); add(); }}>
        <Icon name="plus" />
        <input value={text} onChange={(e) => setText(e.target.value)}
          placeholder={items.length ? "Add the next deliverable" : "What needs to be delivered? Add them in priority order"} aria-label="New deliverable" />
        <span className="wb-stage-pick" role="radiogroup" aria-label="Goes into">
          {Object.entries(STAGE_LABEL).map(([k, label]) => (
            <button key={k} type="button" role="radio" aria-checked={stage === k}
              className={`wb-chip is-${k}${stage === k ? " is-on" : ""}`} onClick={() => setStage(stage === k ? null : k)}>
              <i aria-hidden="true" />{label}
            </button>
          ))}
        </span>
        <DateField value={due} label="Due date" className={`wb-due${due ? "" : " is-empty"}`} onChange={(v) => setDue(v || "")}>
          {due ? dueText(due, today) : <Icon name="calendar" />}
        </DateField>
      </form>
    </>
  );
}

/** A date shown as text; clicking it opens the browser's date picker. */
function DateField({ value, onChange, disabled, label, className = "", children }) {
  return (
    <label className={`wb-date ${className}`}>
      <span>{children}</span>
      <input type="date" value={value || ""} disabled={disabled} aria-label={label}
        onChange={(e) => onChange(e.target.value || null)}
        onClick={(e) => { try { e.currentTarget.showPicker?.(); } catch { /* not allowed: the native control still works */ } }} />
    </label>
  );
}

export function dueText(due, today) {
  if (!due) return "";
  const d = daysBetween(today, due);
  if (d === 0) return "Today";
  if (d === 1) return "Tomorrow";
  return fmtDate(due, due.slice(0, 4) !== today.slice(0, 4));
}

/** The deliverables marked In progress or Overdue: read-only (change the stage in Deliverables). */
function StageList({ items, today, empty, late }) {
  if (!items.length) {
    return <p className={`wb-panel-empty${late ? " wb-all-clear" : ""}`}>{late && <Icon name="check" />}{empty}</p>;
  }
  return (
    <ul className="wb-items is-readonly">
      {items.map((i) => (
        <li key={i.from + i.id} className={`wb-item${i.done ? " is-done" : ""}`}>
          {i.rank ? <span className="wb-rank">{i.rank}</span> : <span className="wb-rank is-task" aria-hidden="true">·</span>}
          <span className="wb-item-text">
            {i.text}
            {i.done ? (
              <small>{i.from === "agenda" ? "Task" : "Deliverable"}{doneOn(i) ? ` · completed ${doneOn(i) === today ? "today" : fmtDate(doneOn(i), false)}` : " · completed"}</small>
            ) : (
              <small>{i.from === "agenda" ? "Task" : "Deliverable"}{i.due ? ` · due ${dueText(i.due, today)}` : ""}
                {late && i.due && i.due < today ? ` · ${daysBetween(i.due, today)} day${daysBetween(i.due, today) === 1 ? "" : "s"} late` : ""}</small>
            )}
          </span>
        </li>
      ))}
    </ul>
  );
}
