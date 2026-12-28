"use client";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Icon from "./Icon";
import { istWall } from "@/lib/utils";

/*
 * Architecture: a project's architecture diagram, shared by the team (saved with the project).
 * - Drawn by the AI from what the team did on the project in Claude Code (files touched, what was asked and built),
 *   or by hand. "Ask AI" changes it as asked ("add a Redis cache in front of the database").
 * - Components sit in columns by kind (Clients → Entry points → Services → AI → Data → External); drag to move,
 *   drag the dot on a component's edge to another one to connect them; Tidy up puts everything back in columns.
 * - Flows: the main journeys through the system, played step by step along the connections.
 * - Undo/redo, autosave, export as SVG, PNG or Mermaid (for a README).
 */

// 24px stroke icons (Lucide style), as markup so the export can use the same ones
const ICON = {
  user: '<circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/>',
  frontend: '<rect x="2" y="3" width="20" height="14" rx="2"/><path d="M8 21h8M12 17v4"/>',
  api: '<path d="M8 3 4 7l4 4M4 7h16M16 21l4-4-4-4M20 17H4"/>',
  service: '<rect x="3" y="3" width="18" height="7" rx="2"/><rect x="3" y="14" width="18" height="7" rx="2"/><path d="M7 6.5h.01M7 17.5h.01"/>',
  worker: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  ai: '<path d="M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9z"/><path d="M19 15l.8 2.2L22 18l-2.2.8L19 21l-.8-2.2L16 18l2.2-.8z"/>',
  database: '<ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v14c0 1.7 3.6 3 8 3s8-1.3 8-3V5M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3"/>',
  cache: '<path d="M13 2 3 14h9l-1 8 10-12h-9z"/>',
  queue: '<rect x="3" y="4" width="18" height="4" rx="1"/><rect x="3" y="10" width="18" height="4" rx="1"/><rect x="3" y="16" width="18" height="4" rx="1"/>',
  storage: '<path d="M21 8v13H3V8M1 3h22v5H1zM10 12h4"/>',
  external: '<circle cx="12" cy="12" r="10"/><path d="M2 12h20M12 2a15 15 0 0 1 0 20M12 2a15 15 0 0 0 0 20"/>',
  sparkle: '<path d="M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9z"/><path d="M19 15l.8 2.2L22 18l-2.2.8L19 21l-.8-2.2L16 18l2.2-.8z"/>',
  play: '<path d="M7 4v16l13-8z"/>',
  pause: '<path d="M8 4v16M16 4v16"/>',
  prev: '<path d="M18 6 9 12l9 6zM6 6v12"/>',
  next: '<path d="M6 6l9 6-9 6zM18 6v12"/>',
  undo: '<path d="M9 14 4 9l5-5"/><path d="M4 9h10.5a5.5 5.5 0 0 1 0 11H11"/>',
  redo: '<path d="m15 14 5-5-5-5"/><path d="M20 9H9.5a5.5 5.5 0 0 0 0 11H13"/>',
  tidy: '<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/>',
  fit: '<path d="M8 3H5a2 2 0 0 0-2 2v3M21 8V5a2 2 0 0 0-2-2h-3M3 16v3a2 2 0 0 0 2 2h3M16 21h3a2 2 0 0 0 2-2v-3"/>',
  minus: '<path d="M5 12h14"/>',
  download: '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M7 10l5 5 5-5M12 15V3"/>',
  swap: '<path d="M16 3l4 4-4 4M20 7H4M8 21l-4-4 4-4M4 17h16"/>',
  route: '<circle cx="6" cy="19" r="3"/><path d="M9 19h8.5a3.5 3.5 0 0 0 0-7h-11a3.5 3.5 0 0 1 0-7H15"/><circle cx="18" cy="5" r="3"/>',
};

function Glyph({ name, className = "" }) {
  return (
    <svg className={`arch-glyph ${className}`} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"
      strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" dangerouslySetInnerHTML={{ __html: ICON[name] || "" }} />
  );
}

export const KINDS = {
  user: { label: "Person", hint: "Someone who uses it", hue: "#7c5cc4", lane: "clients" },
  frontend: { label: "Frontend", hint: "Web, desktop or mobile UI", hue: "#0a8fb3", lane: "clients" },
  api: { label: "API", hint: "HTTP API, routes, MCP server", hue: "#0b68a0", lane: "entry" },
  service: { label: "Service", hint: "Backend module, business logic", hue: "#4a63d6", lane: "services" },
  worker: { label: "Job", hint: "Scheduled job, script, pipeline", hue: "#c27a0e", lane: "services" },
  ai: { label: "AI", hint: "LLM, agent or model", hue: "#c0479a", lane: "ai" },
  database: { label: "Database", hint: "SQL or NoSQL store", hue: "#2f8a3e", lane: "data" },
  cache: { label: "Cache", hint: "In-memory cache", hue: "#d0582a", lane: "data" },
  queue: { label: "Queue", hint: "Queue, stream or event bus", hue: "#8f6a2c", lane: "data" },
  storage: { label: "Files", hint: "Files, blobs, spreadsheets", hue: "#5b7b8f", lane: "data" },
  external: { label: "External", hint: "Third-party API or SaaS", hue: "#6f7c8a", lane: "external" },
};
const LANES = [
  { key: "clients", title: "Clients" },
  { key: "entry", title: "Entry points" },
  { key: "services", title: "Services & jobs" },
  { key: "ai", title: "AI" },
  { key: "data", title: "Data" },
  { key: "external", title: "External" },
];
const LANE_AT = Object.fromEntries(LANES.map((l, i) => [l.key, i]));
const EDGE_KINDS = {
  sync: { label: "Request", hint: "Calls it and waits for the answer" },
  async: { label: "Async", hint: "Event, job or message" },
  data: { label: "Data", hint: "Reads or writes data" },
};

const W = 220; // component card
const H = 72;
const COL = 132; // between columns
const ROW = 30; // between cards in a column
const SNAP = 8;
const SUGGESTIONS = [
  "Add a Redis cache in front of the database",
  "Show where authentication happens",
  "Split the backend into its main modules",
];

const uid = () => Math.random().toString(36).slice(2, 9);
const snap = (v) => Math.round(v / SNAP) * SNAP;
const laneOf = (n) => LANE_AT[KINDS[n.kind]?.lane ?? "services"];
const inferred = (n) => /^inferred\b/i.test(n.note || "");
const typing = () => ["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement?.tagName) || document.activeElement?.isContentEditable;

/* ---------------- layout ---------------- */

/** Columns by kind, each ordered to keep connections short (barycentre sweeps). */
function tidy(nodes, edges) {
  const used = [...new Set(nodes.map(laneOf))].sort((a, b) => a - b);
  const cols = used.map((l) => nodes.filter((n) => laneOf(n) === l).map((n) => n.id));
  const colOf = {};
  cols.forEach((c, i) => c.forEach((id) => { colOf[id] = i; }));
  const nb = Object.fromEntries(nodes.map((n) => [n.id, []]));
  for (const e of edges) if (nb[e.from] && nb[e.to]) { nb[e.from].push(e.to); nb[e.to].push(e.from); }
  const pos = {};
  const place = (c) => c.forEach((id, i) => { pos[id] = i - (c.length - 1) / 2; });
  cols.forEach(place);
  for (let s = 0; s < 10; s++) {
    const order = s % 2 ? [...cols.keys()].reverse() : [...cols.keys()];
    for (const ci of order) {
      const bary = {};
      for (const id of cols[ci]) {
        const o = nb[id].filter((m) => colOf[m] !== ci);
        bary[id] = o.length ? o.reduce((t, m) => t + pos[m], 0) / o.length : pos[id];
      }
      cols[ci].sort((a, b) => bary[a] - bary[b]);
      place(cols[ci]);
    }
  }
  return nodes.map((n) => ({ ...n, x: colOf[n.id] * (W + COL), y: snap(pos[n.id] * (H + ROW)) }));
}

/** Places the nodes that have no position yet (all of them: tidy), next to the ones of their kind. */
export function layout(nodes, edges) {
  const placed = nodes.filter((n) => n.x != null && n.y != null);
  if (!placed.length) return tidy(nodes, edges);
  if (placed.length === nodes.length) return nodes;
  const out = nodes.map((n) => ({ ...n }));
  for (const n of out) {
    if (n.x != null && n.y != null) continue;
    const have = out.filter((m) => m !== n && m.x != null);
    const same = have.filter((m) => laneOf(m) === laneOf(n));
    let x;
    if (same.length) x = same[0].x;
    else {
      const left = have.filter((m) => laneOf(m) < laneOf(n));
      x = left.length ? Math.max(...left.map((m) => m.x)) + W + COL : Math.min(...have.map((m) => m.x)) - W - COL;
    }
    const col = have.filter((m) => Math.abs(m.x - x) < W);
    n.x = snap(x);
    n.y = col.length ? snap(Math.max(...col.map((m) => m.y)) + H + ROW) : 0;
  }
  return out;
}

function bounds(nodes) {
  if (!nodes.length) return { x: 0, y: 0, w: W, h: H };
  const xs = nodes.map((n) => n.x), ys = nodes.map((n) => n.y);
  const x = Math.min(...xs), y = Math.min(...ys);
  return { x, y, w: Math.max(...xs) + W - x, h: Math.max(...ys) + H - y };
}

/** A connection's curve: from the side of one card that faces the other. off: parallel connections apart. */
function curve(a, b, off = 0) {
  const ax = a.x + W / 2, ay = a.y + H / 2, bx = b.x + W / 2, by = b.y + H / 2;
  let s, e, c1, c2;
  if (Math.abs(bx - ax) >= W * 0.8) {
    const dir = bx > ax ? 1 : -1;
    s = [dir > 0 ? a.x + W : a.x, ay + off];
    e = [dir > 0 ? b.x : b.x + W, by + off];
    const k = Math.max(36, Math.abs(e[0] - s[0]) / 2);
    c1 = [s[0] + dir * k, s[1]];
    c2 = [e[0] - dir * k, e[1]];
  } else {
    const dir = by > ay ? 1 : -1;
    s = [ax + off, dir > 0 ? a.y + H : a.y];
    e = [bx + off, dir > 0 ? b.y : b.y + H];
    const k = Math.max(28, Math.abs(e[1] - s[1]) / 2);
    c1 = [s[0], s[1] + dir * k];
    c2 = [e[0], e[1] - dir * k];
  }
  const mid = [(s[0] + 3 * c1[0] + 3 * c2[0] + e[0]) / 8, (s[1] + 3 * c1[1] + 3 * c2[1] + e[1]) / 8];
  return { d: `M${s[0]} ${s[1]} C${c1[0]} ${c1[1]} ${c2[0]} ${c2[1]} ${e[0]} ${e[1]}`, mid };
}

/** Every connection's curve; connections between the same two cards are spread apart. */
function curves(nodes, edges) {
  const at = Object.fromEntries(nodes.map((n) => [n.id, n]));
  const pairs = {};
  for (const e of edges) {
    const k = [e.from, e.to].sort().join("|");
    (pairs[k] ||= []).push(e.id);
  }
  const out = {};
  for (const e of edges) {
    const a = at[e.from], b = at[e.to];
    if (!a || !b) continue;
    const same = pairs[[e.from, e.to].sort().join("|")];
    const off = (same.indexOf(e.id) - (same.length - 1) / 2) * 16;
    out[e.id] = curve(a, b, off);
  }
  return out;
}

/* ---------------- export ---------------- */
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
const cut = (s, n) => (s.length > n ? `${s.slice(0, n - 1)}…` : s);

function toSvg(d, title) {
  const css = getComputedStyle(document.documentElement);
  const v = (name, alt) => css.getPropertyValue(name).trim() || alt;
  const c = { bg: v("--paper", "#f3f6f9"), card: v("--raised", "#fff"), ink: v("--ink", "#16202a"), ink3: v("--ink-3", "#728291"),
    rule: v("--rule-strong", "#cfd8e1"), lane: v("--sheet", "#fbfcfd") };
  const font = "Plus Jakarta Sans Variable, Segoe UI, system-ui, sans-serif";
  const b = bounds(d.nodes);
  const pad = 48, top = 90;
  const ox = pad - b.x, oy = top - b.y;
  const width = b.w + pad * 2, height = b.h + top + pad;
  const paths = curves(d.nodes, d.edges);
  const out = [`<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}" font-family="${font}">`,
    `<defs><marker id="ah" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0 1 9 5 0 9z" fill="${c.ink3}"/></marker></defs>`,
    `<rect width="100%" height="100%" fill="${c.bg}"/>`,
    `<text x="${pad}" y="40" font-size="20" font-weight="600" fill="${c.ink}">${esc(title)}</text>`,
    `<text x="${pad}" y="62" font-size="12" fill="${c.ink3}">Architecture · ${d.nodes.length} components · ${d.edges.length} connections</text>`,
    `<g transform="translate(${ox} ${oy})">`];
  for (const lane of laneBands(d.nodes)) {
    out.push(`<rect x="${lane.x}" y="${lane.y}" width="${lane.w}" height="${lane.h}" rx="14" fill="${c.lane}" stroke="${c.rule}" stroke-opacity=".6"/>`,
      `<text x="${lane.x + 14}" y="${lane.y + 22}" font-size="10.5" font-weight="600" letter-spacing=".08em" fill="${c.ink3}">${esc(lane.title.toUpperCase())}</text>`);
  }
  for (const e of d.edges) {
    const p = paths[e.id];
    if (!p) continue;
    const dash = e.kind === "async" ? ' stroke-dasharray="6 5"' : e.kind === "data" ? ' stroke-dasharray="1.5 4" stroke-linecap="round"' : "";
    out.push(`<path d="${p.d}" fill="none" stroke="${c.ink3}" stroke-width="${e.kind === "data" ? 2.4 : 1.6}"${dash} marker-end="url(#ah)"/>`);
  }
  for (const e of d.edges) {
    const p = paths[e.id];
    if (!p || !e.label) continue;
    const t = cut(e.label, 28), w = t.length * 6 + 16;
    out.push(`<rect x="${p.mid[0] - w / 2}" y="${p.mid[1] - 10}" width="${w}" height="20" rx="10" fill="${c.card}" stroke="${c.rule}"/>`,
      `<text x="${p.mid[0]}" y="${p.mid[1] + 4}" font-size="10.5" text-anchor="middle" fill="${c.ink3}">${esc(t)}</text>`);
  }
  for (const n of d.nodes) {
    const k = KINDS[n.kind] || KINDS.service;
    out.push(`<g transform="translate(${n.x} ${n.y})">`,
      `<rect width="${W}" height="${H}" rx="12" fill="${c.card}" stroke="${inferred(n) ? k.hue : c.rule}"${inferred(n) ? ' stroke-dasharray="5 4"' : ""}/>`,
      `<rect x="0" y="10" width="3" height="${H - 20}" rx="1.5" fill="${k.hue}"/>`,
      `<rect x="14" y="${H / 2 - 18}" width="36" height="36" rx="9" fill="${k.hue}" fill-opacity=".14"/>`,
      `<g transform="translate(22 ${H / 2 - 10}) scale(.84)" fill="none" stroke="${k.hue}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${ICON[n.kind] || ICON.service}</g>`,
      `<text x="62" y="${H / 2 - 3}" font-size="13.5" font-weight="600" fill="${c.ink}">${esc(cut(n.label, 22))}</text>`,
      `<text x="62" y="${H / 2 + 15}" font-size="11" fill="${c.ink3}">${esc(cut(n.tech || k.label, 28))}</text>`,
      "</g>");
  }
  out.push("</g></svg>");
  return { svg: out.join(""), width, height };
}

function toMermaid(d) {
  const id = Object.fromEntries(d.nodes.map((n, i) => [n.id, `n${i}`]));
  const q = (s) => `"${String(s).replace(/"/g, "'")}"`;
  const shape = (n) => {
    const t = q(n.tech ? `${n.label}<br/><small>${n.tech}</small>` : n.label);
    switch (n.kind) {
      case "user": return `([${t}])`;
      case "database": case "storage": return `[(${t})]`;
      case "queue": case "cache": return `[[${t}]]`;
      case "external": return `{{${t}}}`;
      case "ai": return `[/${t}/]`;
      default: return `[${t}]`;
    }
  };
  const lines = ["flowchart LR"];
  for (const lane of LANES) {
    const ns = d.nodes.filter((n) => KINDS[n.kind]?.lane === lane.key);
    if (!ns.length) continue;
    lines.push(`  subgraph ${lane.key}[${q(lane.title)}]`);
    ns.forEach((n) => lines.push(`    ${id[n.id]}${shape(n)}`));
    lines.push("  end");
  }
  for (const e of d.edges) {
    const arrow = e.kind === "async" ? "-.->" : e.kind === "data" ? "==>" : "-->";
    lines.push(`  ${id[e.from]} ${arrow}${e.label ? `|${q(e.label)}|` : ""} ${id[e.to]}`);
  }
  return lines.join("\n");
}

function download(name, blob) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 2000);
}

function laneBands(nodes) {
  const out = [];
  if (!nodes.length) return out;
  const b = bounds(nodes);
  for (const lane of LANES) {
    const ns = nodes.filter((n) => KINDS[n.kind]?.lane === lane.key);
    if (!ns.length) continue;
    const x = Math.min(...ns.map((n) => n.x)) - 18;
    out.push({ key: lane.key, title: lane.title, x, y: b.y - 50, w: Math.max(...ns.map((n) => n.x)) + W + 18 - x, h: b.h + 68 });
  }
  return out;
}

const filename = (s) => (s || "architecture").replace(/[^\w.-]+/g, "-").replace(/^-|-$/g, "").toLowerCase() || "architecture";

/* ---------------- small parts ---------------- */

/** Text that is saved when you leave it (Enter, or Ctrl+Enter in a long one); Escape puts it back. */
function Field({ value, onCommit, multiline = false, ...rest }) {
  const [v, setV] = useState(value || "");
  const focused = useRef(false);
  const cancel = useRef(false);
  useEffect(() => { if (!focused.current) setV(value || ""); }, [value]);
  const Tag = multiline ? "textarea" : "input";
  return (
    <Tag {...rest} value={v}
      onFocus={() => { focused.current = true; cancel.current = false; }}
      onChange={(e) => setV(e.target.value)}
      onBlur={() => {
        focused.current = false;
        if (cancel.current) { cancel.current = false; setV(value || ""); return; }
        if (v.trim() !== (value || "").trim()) onCommit(v.trim());
      }}
      onKeyDown={(e) => {
        if (e.key === "Enter" && (!multiline || e.ctrlKey || e.metaKey)) { e.preventDefault(); e.currentTarget.blur(); }
        if (e.key === "Escape") { e.stopPropagation(); cancel.current = true; e.currentTarget.blur(); }
      }} />
  );
}

function Popover({ open, onClose, className = "", children }) {
  const ref = useRef(null);
  useEffect(() => {
    if (!open) return undefined;
    const away = (e) => { if (!ref.current?.contains(e.target)) onClose(); };
    const esc = (e) => { if (e.key === "Escape") onClose(); };
    setTimeout(() => document.addEventListener("pointerdown", away), 0);
    document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("pointerdown", away); document.removeEventListener("keydown", esc); };
  }, [open, onClose]);
  if (!open) return null;
  return <div ref={ref} className={`arch-pop ${className}`} role="menu">{children}</div>;
}

function KindTile({ kind, size = "md" }) {
  const k = KINDS[kind] || KINDS.service;
  return <span className={`arch-tile is-${size}`} style={{ "--k": k.hue }}><Glyph name={kind in KINDS ? kind : "service"} /></span>;
}

/** A small picture of the diagram, for the project's details. */
export function ArchThumb({ diagram }) {
  const nodes = useMemo(() => (diagram?.nodes?.length ? layout(diagram.nodes, diagram.edges || []) : []), [diagram]);
  if (!nodes.length) return null;
  const b = bounds(nodes);
  const pad = 40;
  const paths = curves(nodes, diagram.edges || []);
  return (
    <svg className="arch-thumb" viewBox={`${b.x - pad} ${b.y - pad} ${b.w + pad * 2} ${b.h + pad * 2}`} preserveAspectRatio="xMidYMid meet" aria-hidden="true">
      {(diagram.edges || []).map((e) => paths[e.id] && <path key={e.id} d={paths[e.id].d} className={`arch-thumb-edge is-${e.kind}`} />)}
      {nodes.map((n) => (
        <g key={n.id} transform={`translate(${n.x} ${n.y})`} style={{ "--k": KINDS[n.kind]?.hue }}>
          <rect width={W} height={H} rx="14" className="arch-thumb-node" />
          <rect x="14" y={H / 2 - 18} width="36" height="36" rx="9" className="arch-thumb-tile" />
          <rect x="62" y={H / 2 - 12} width={Math.min(140, 12 + n.label.length * 7)} height="10" rx="5" className="arch-thumb-text" />
          <rect x="62" y={H / 2 + 6} width="80" height="8" rx="4" className="arch-thumb-text is-faint" />
        </g>
      ))}
    </svg>
  );
}

/* ================================================================== */
export default function Architecture({ project, onSave, onDraft, whoName }) {
  const [diagram, setDiagram] = useState(() => {
    const a = project.architecture;
    return a?.nodes?.length ? { ...a, nodes: layout(a.nodes, a.edges || []), edges: a.edges || [], flows: a.flows || [] } : null;
  });
  const dRef = useRef(diagram);
  dRef.current = diagram;
  const past = useRef([]);
  const future = useRef([]);
  const [, setTick] = useState(0); // undo/redo buttons
  const [view, setView] = useState({ x: 0, y: 0, k: 1 });
  const viewRef = useRef(view);
  viewRef.current = view;
  const [sel, setSel] = useState(null); // { type: "node" | "edge", id }
  const [hover, setHover] = useState(null);
  const [link, setLink] = useState(null); // dragging a new connection: { from, x, y, to }
  const [drag, setDrag] = useState(null); // "pan" | "node"
  const [gen, setGen] = useState(0); // bumps when the AI draws: cards and lines come in again
  const [entering, setEntering] = useState(true);
  const [ai, setAi] = useState({ busy: false, error: "", ask: "" });
  const [toast, setToast] = useState("");
  const [save, setSaveState] = useState("saved"); // saved | pending | saving | error
  const [menu, setMenu] = useState(""); // add | export
  const [play, setPlay] = useState(null); // { id, i, on }
  const [rec, setRec] = useState(null); // recording a flow: { name, steps }
  const canvas = useRef(null);
  const ptr = useRef(null);
  const timer = useRef(null);
  const toastTimer = useRef(null);

  const nodes = diagram?.nodes || [];
  const edges = diagram?.edges || [];
  const flows = diagram?.flows || [];
  const at = useMemo(() => Object.fromEntries(nodes.map((n) => [n.id, n])), [nodes]);
  const paths = useMemo(() => curves(nodes, edges), [nodes, edges]);
  const lanes = useMemo(() => laneBands(nodes), [nodes]);

  const say = useCallback((msg) => {
    setToast(msg);
    clearTimeout(toastTimer.current);
    toastTimer.current = setTimeout(() => setToast(""), 4200);
  }, []);

  /* ---- saving ---- */
  const flush = useCallback(async () => {
    clearTimeout(timer.current);
    timer.current = null;
    const d = dRef.current;
    setSaveState("saving");
    try {
      await onSave(d?.nodes?.length ? { summary: d.summary || "", nodes: d.nodes, edges: d.edges, flows: d.flows, source: d.source } : null);
      setSaveState((s) => (s === "saving" ? "saved" : s));
    } catch {
      setSaveState("error");
    }
  }, [onSave]);
  const queueSave = useCallback(() => {
    setSaveState("pending");
    clearTimeout(timer.current);
    timer.current = setTimeout(flush, 800);
  }, [flush]);
  useEffect(() => () => { if (timer.current) flush(); }, [flush]); // leaving with a change not saved yet

  /** A change that can be undone (and is saved). */
  const commit = useCallback((next, before = dRef.current) => {
    past.current.push(before);
    if (past.current.length > 80) past.current.shift();
    future.current = [];
    dRef.current = next;
    setDiagram(next);
    setTick((t) => t + 1);
    queueSave();
  }, [queueSave]);
  const edit = useCallback((fn) => { const d = dRef.current; if (d) commit(fn(d), d); }, [commit]);

  const undo = useCallback(() => {
    if (!past.current.length) return;
    future.current.push(dRef.current);
    const d = past.current.pop();
    dRef.current = d;
    setDiagram(d);
    setTick((t) => t + 1);
    setSel(null);
    queueSave();
  }, [queueSave]);
  const redo = useCallback(() => {
    if (!future.current.length) return;
    past.current.push(dRef.current);
    const d = future.current.pop();
    dRef.current = d;
    setDiagram(d);
    setTick((t) => t + 1);
    queueSave();
  }, [queueSave]);

  /* ---- view ---- */
  const fit = useCallback((ns = dRef.current?.nodes || []) => {
    const el = canvas.current;
    if (!el || !ns.length) return;
    const b = bounds(ns);
    const cw = el.clientWidth, ch = el.clientHeight;
    const k = Math.max(0.3, Math.min(1.1, (cw - 120) / b.w, (ch - 160) / (b.h + 50)));
    setView({ k, x: (cw - b.w * k) / 2 - b.x * k, y: (ch - (b.h - 50) * k) / 2 - b.y * k });
  }, []);
  useEffect(() => { fit(); }, [fit, gen]);
  useEffect(() => {
    setEntering(true);
    const t = setTimeout(() => setEntering(false), 1400);
    return () => clearTimeout(t);
  }, [gen]);

  const zoomAt = useCallback((factor, cx, cy) => {
    setView((v) => {
      const k = Math.max(0.2, Math.min(2.4, v.k * factor));
      if (cx == null) { cx = canvas.current.clientWidth / 2; cy = canvas.current.clientHeight / 2; }
      return { k, x: cx - (cx - v.x) * (k / v.k), y: cy - (cy - v.y) * (k / v.k) };
    });
  }, []);

  useEffect(() => {
    const el = canvas.current;
    if (!el) return undefined;
    const wheel = (e) => {
      e.preventDefault();
      const r = el.getBoundingClientRect();
      if (e.ctrlKey || e.metaKey) zoomAt(Math.exp(-e.deltaY * 0.0045), e.clientX - r.left, e.clientY - r.top);
      else setView((v) => ({ ...v, x: v.x - e.deltaX, y: v.y - e.deltaY }));
    };
    el.addEventListener("wheel", wheel, { passive: false });
    return () => el.removeEventListener("wheel", wheel);
  }, [zoomAt, diagram == null]);

  const toWorld = (cx, cy) => {
    const r = canvas.current.getBoundingClientRect();
    const v = viewRef.current;
    return [(cx - r.left - v.x) / v.k, (cy - r.top - v.y) / v.k];
  };

  /* ---- changes ---- */
  const addNode = (kind, where) => {
    const k = KINDS[kind];
    const el = canvas.current;
    const [cx, cy] = where || toWorld(el.getBoundingClientRect().left + el.clientWidth / 2, el.getBoundingClientRect().top + el.clientHeight / 2);
    const n = { id: `${kind}_${uid()}`, label: `New ${k.label.toLowerCase()}`, kind, tech: "", note: "", x: snap(cx - W / 2), y: snap(cy - H / 2) };
    if (!dRef.current) { commit({ summary: "", nodes: [n], edges: [], flows: [], source: "hand" }, null); setGen((g) => g + 1); }
    else edit((d) => ({ ...d, nodes: [...d.nodes, n] }));
    setSel({ type: "node", id: n.id, fresh: true });
    setMenu("");
  };
  const patchNode = (id, ch) => edit((d) => ({ ...d, nodes: d.nodes.map((n) => (n.id === id ? { ...n, ...ch } : n)) }));
  const patchEdge = (id, ch) => edit((d) => ({ ...d, edges: d.edges.map((e) => (e.id === id ? { ...e, ...ch } : e)) }));
  const removeNode = (id) => {
    edit((d) => {
      const gone = new Set(d.edges.filter((e) => e.from === id || e.to === id).map((e) => e.id));
      return { ...d, nodes: d.nodes.filter((n) => n.id !== id), edges: d.edges.filter((e) => !gone.has(e.id)),
        flows: d.flows.map((f) => ({ ...f, steps: f.steps.filter((s) => !gone.has(s)) })).filter((f) => f.steps.length) };
    });
    setSel(null);
  };
  const removeEdge = (id) => {
    edit((d) => ({ ...d, edges: d.edges.filter((e) => e.id !== id),
      flows: d.flows.map((f) => ({ ...f, steps: f.steps.filter((s) => s !== id) })).filter((f) => f.steps.length) }));
    setSel(null);
  };
  const connect = (from, to) => {
    if (!from || !to || from === to) return;
    const have = dRef.current.edges.find((e) => e.from === from && e.to === to);
    if (have) { setSel({ type: "edge", id: have.id }); return; }
    const e = { id: `e_${uid()}`, from, to, label: "", kind: "sync" };
    edit((d) => ({ ...d, edges: [...d.edges, e] }));
    setSel({ type: "edge", id: e.id, fresh: true });
  };
  const duplicate = (id) => {
    const n = at[id];
    if (!n) return;
    const c = { ...n, id: `${n.kind}_${uid()}`, label: `${n.label} copy`, x: n.x + 24, y: n.y + H + ROW };
    edit((d) => ({ ...d, nodes: [...d.nodes, c] }));
    setSel({ type: "node", id: c.id });
  };
  const relayout = () => {
    edit((d) => ({ ...d, nodes: tidy(d.nodes, d.edges) }));
    setGen((g) => g + 1);
  };

  /* ---- AI ---- */
  const draw = async (instruction = "") => {
    setAi((a) => ({ ...a, busy: true, error: "" }));
    setPlay(null);
    try {
      const before = dRef.current;
      const res = await onDraft({ instruction, current: before ? { ...before } : null });
      const { sessions_read: read, ...d } = res;
      const next = { ...d, nodes: before ? layout(d.nodes, d.edges) : tidy(d.nodes, d.edges) };
      commit(next, before);
      setSel(null);
      setGen((g) => g + 1);
      setAi({ busy: false, error: "", ask: "" });
      say(instruction ? "Changed as asked · Ctrl+Z to undo"
        : `Drawn from ${read ? `${read} Claude Code session${read === 1 ? "" : "s"}` : "the project description"}${before ? " · Ctrl+Z to undo" : ""}`);
    } catch (e) {
      setAi((a) => ({ ...a, busy: false, error: e.message }));
    }
  };

  /* ---- pointer ---- */
  const onPointerDown = (e) => {
    if (e.button !== 0 || ai.busy) return;
    const nodeEl = e.target.closest("[data-node]");
    const handle = e.target.closest("[data-handle]");
    if (e.target.closest("[data-edge],[data-ui]")) return;
    canvas.current.setPointerCapture(e.pointerId);
    if (handle && nodeEl) {
      const [x, y] = toWorld(e.clientX, e.clientY);
      ptr.current = { type: "link", from: nodeEl.dataset.node };
      setLink({ from: nodeEl.dataset.node, x, y, to: null });
    } else if (nodeEl) {
      const n = at[nodeEl.dataset.node];
      ptr.current = { type: "node", id: n.id, sx: e.clientX, sy: e.clientY, ox: n.x, oy: n.y, moved: false, before: dRef.current };
    } else {
      ptr.current = { type: "pan", sx: e.clientX, sy: e.clientY, vx: viewRef.current.x, vy: viewRef.current.y, moved: false };
    }
  };
  const onPointerMove = (e) => {
    const p = ptr.current;
    if (!p) return;
    if (p.type === "pan") {
      const dx = e.clientX - p.sx, dy = e.clientY - p.sy;
      if (!p.moved && Math.abs(dx) + Math.abs(dy) < 3) return;
      p.moved = true;
      setDrag("pan");
      setView((v) => ({ ...v, x: p.vx + dx, y: p.vy + dy }));
    } else if (p.type === "node") {
      const k = viewRef.current.k;
      const dx = (e.clientX - p.sx) / k, dy = (e.clientY - p.sy) / k;
      if (!p.moved && Math.abs(dx) + Math.abs(dy) < 3) return;
      p.moved = true;
      setDrag("node");
      const next = { ...dRef.current, nodes: dRef.current.nodes.map((n) => (n.id === p.id ? { ...n, x: p.ox + dx, y: p.oy + dy } : n)) };
      dRef.current = next;
      setDiagram(next);
    } else if (p.type === "link") {
      const [x, y] = toWorld(e.clientX, e.clientY);
      const over = document.elementFromPoint(e.clientX, e.clientY)?.closest("[data-node]")?.dataset.node;
      setLink({ from: p.from, x, y, to: over && over !== p.from ? over : null });
    }
  };
  const onPointerUp = (e) => {
    const p = ptr.current;
    ptr.current = null;
    setDrag(null);
    if (!p) return;
    if (p.type === "node") {
      if (p.moved) {
        const next = { ...dRef.current, nodes: dRef.current.nodes.map((n) => (n.id === p.id ? { ...n, x: snap(n.x), y: snap(n.y) } : n)) };
        commit(next, p.before);
      } else {
        setSel({ type: "node", id: p.id });
      }
    } else if (p.type === "link") {
      const over = document.elementFromPoint(e.clientX, e.clientY)?.closest("[data-node]")?.dataset.node;
      setLink(null);
      connect(p.from, over);
    } else if (p.type === "pan" && !p.moved) {
      setSel(null);
    }
  };
  const onDoubleClick = (e) => {
    if (e.target.closest("[data-node],[data-edge],[data-ui]")) return;
    addNode("service", toWorld(e.clientX, e.clientY));
  };
  const clickEdge = (id) => {
    if (rec) { setRec((r) => ({ ...r, steps: [...r.steps, id] })); return; }
    setSel({ type: "edge", id });
  };

  /* ---- keys ---- */
  useEffect(() => {
    const key = (e) => {
      if (typing()) return;
      const mod = e.ctrlKey || e.metaKey;
      if (mod && e.key.toLowerCase() === "z") { e.preventDefault(); if (e.shiftKey) redo(); else undo(); return; }
      if (mod && e.key.toLowerCase() === "y") { e.preventDefault(); redo(); return; }
      if (mod) return;
      if ((e.key === "Delete" || e.key === "Backspace") && sel) {
        e.preventDefault();
        if (sel.type === "node") removeNode(sel.id); else removeEdge(sel.id);
      } else if (e.key === "Escape") {
        if (rec) setRec(null); else if (play) setPlay(null); else setSel(null);
      } else if (e.key === "f" || e.key === "F") fit();
      else if (e.key === "+" || e.key === "=") zoomAt(1.2);
      else if (e.key === "-") zoomAt(1 / 1.2);
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  });

  /* ---- flows ---- */
  const flow = play ? flows.find((f) => f.id === play.id) : null;
  useEffect(() => {
    if (!play?.on || !flow) return undefined;
    const t = setTimeout(() => {
      setPlay((p) => (p.i + 1 >= flow.steps.length ? { ...p, on: false } : { ...p, i: p.i + 1 }));
    }, 1700);
    return () => clearTimeout(t);
  }, [play, flow]);
  useEffect(() => { if (play && !flow) setPlay(null); }, [play, flow]);

  /* ---- what is lit ---- */
  const lit = useMemo(() => {
    if (flow) {
      const done = new Set(flow.steps.slice(0, play.i));
      const now = flow.steps[play.i];
      const ns = new Set();
      flow.steps.slice(0, play.i + 1).forEach((s) => { const e = edges.find((x) => x.id === s); if (e) { ns.add(e.from); ns.add(e.to); } });
      return { mode: "flow", done, now, nodes: ns };
    }
    if (rec) {
      const ns = new Set();
      rec.steps.forEach((s) => { const e = edges.find((x) => x.id === s); if (e) { ns.add(e.from); ns.add(e.to); } });
      return { mode: "flow", done: new Set(rec.steps), now: null, nodes: ns };
    }
    const focus = hover || (sel?.type === "node" ? sel.id : null);
    if (focus) {
      const es = new Set(edges.filter((e) => e.from === focus || e.to === focus).map((e) => e.id));
      const ns = new Set([focus]);
      edges.forEach((e) => { if (es.has(e.id)) { ns.add(e.from); ns.add(e.to); } });
      return { mode: "focus", edges: es, nodes: ns };
    }
    if (sel?.type === "edge") {
      const e = edges.find((x) => x.id === sel.id);
      return e ? { mode: "focus", edges: new Set([e.id]), nodes: new Set([e.from, e.to]) } : null;
    }
    return null;
  }, [flow, play, rec, hover, sel, edges]);

  const edgeClass = (e) => {
    let c = `arch-edge is-${e.kind}`;
    if (sel?.type === "edge" && sel.id === e.id) c += " is-selected";
    if (!lit) return c;
    if (lit.mode === "flow") return c + (lit.now === e.id ? " is-now" : lit.done.has(e.id) ? " is-trail" : " is-dim");
    return c + (lit.edges.has(e.id) ? " is-lit" : " is-dim");
  };
  const nodeDim = (id) => lit && !lit.nodes.has(id);

  /* ---- export ---- */
  const exportAs = async (kind) => {
    setMenu("");
    const d = dRef.current;
    if (!d) return;
    if (kind === "mermaid") {
      try { await navigator.clipboard.writeText(toMermaid(d)); say("Mermaid copied: paste it into a README or doc"); } catch { say("Couldn't copy: the browser said no"); }
      return;
    }
    const { svg, width, height } = toSvg(d, `${project.name}`);
    if (kind === "svg") { download(`${filename(project.name)}-architecture.svg`, new Blob([svg], { type: "image/svg+xml" })); return; }
    const img = new Image();
    img.onload = () => {
      const c = document.createElement("canvas");
      c.width = width * 2;
      c.height = height * 2;
      const g = c.getContext("2d");
      g.scale(2, 2);
      g.drawImage(img, 0, 0);
      c.toBlob((b) => b && download(`${filename(project.name)}-architecture.png`, b), "image/png");
    };
    img.src = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`;
  };

  /* ---------------- render ---------------- */
  if (!diagram) {
    return <EmptyState project={project} ai={ai} setAi={setAi} onDraw={draw} onBlank={() => addNode("frontend", [0, 0])} />;
  }

  const selNode = sel?.type === "node" ? at[sel.id] : null;
  const selEdge = sel?.type === "edge" ? edges.find((e) => e.id === sel.id) : null;
  const ghost = link && at[link.from] ? curve(at[link.from], link.to ? at[link.to] : { x: link.x - W / 2, y: link.y - H / 2 }).d : null;
  const svgBox = (() => { const b = bounds(nodes); return { x: b.x - 600, y: b.y - 600, w: b.w + 1200, h: b.h + 1200 }; })();
  const grid = 22 * view.k;

  return (
    <div className="arch">
      <div className="arch-stage">
        <div className="arch-toolbar" data-ui>
          <div className="arch-tools">
            <div className="arch-menu-wrap">
              <button type="button" className="btn btn-quiet btn-sm" onClick={() => setMenu((m) => (m === "add" ? "" : "add"))} aria-haspopup="menu" aria-expanded={menu === "add"}>
                <Icon name="plus" /> Add
              </button>
              <Popover open={menu === "add"} onClose={() => setMenu("")} className="arch-add">
                {Object.entries(KINDS).map(([k, v]) => (
                  <button key={k} type="button" role="menuitem" className="arch-add-opt" onClick={() => addNode(k)}>
                    <KindTile kind={k} size="sm" />
                    <span><strong>{v.label}</strong><small>{v.hint}</small></span>
                  </button>
                ))}
              </Popover>
            </div>
            <span className="arch-sep" />
            <button type="button" className="icon-btn" title="Undo (Ctrl+Z)" aria-label="Undo" disabled={!past.current.length} onClick={undo}><Glyph name="undo" /></button>
            <button type="button" className="icon-btn" title="Redo (Ctrl+Shift+Z)" aria-label="Redo" disabled={!future.current.length} onClick={redo}><Glyph name="redo" /></button>
            <button type="button" className="icon-btn" title="Tidy up: back into columns" aria-label="Tidy up" onClick={relayout}><Glyph name="tidy" /></button>
            <span className="arch-sep" />
            <button type="button" className="btn btn-quiet btn-sm arch-ai-btn" disabled={ai.busy} onClick={() => draw("")}
              title="Draw it again from the team's Claude Code work (Ctrl+Z to undo)">
              <Glyph name="sparkle" /> Redraw with AI
            </button>
          </div>
          <div className="arch-tools">
            <span className={`arch-save is-${save}`} aria-live="polite">
              {save === "saving" || save === "pending" ? "Saving…" : save === "error" ? (
                <>Not saved · <button type="button" className="link" onClick={flush}>Retry</button></>
              ) : "Saved"}
            </span>
            <div className="arch-menu-wrap">
              <button type="button" className="btn btn-quiet btn-sm" onClick={() => setMenu((m) => (m === "export" ? "" : "export"))} aria-haspopup="menu" aria-expanded={menu === "export"}>
                <Glyph name="download" /> Export
              </button>
              <Popover open={menu === "export"} onClose={() => setMenu("")} className="arch-export">
                <button type="button" role="menuitem" onClick={() => exportAs("png")}><strong>PNG image</strong><small>For slides and chats</small></button>
                <button type="button" role="menuitem" onClick={() => exportAs("svg")}><strong>SVG</strong><small>Sharp at any size</small></button>
                <button type="button" role="menuitem" onClick={() => exportAs("mermaid")}><strong>Copy as Mermaid</strong><small>Renders in GitHub READMEs</small></button>
              </Popover>
            </div>
          </div>
        </div>

        <div ref={canvas} className={`arch-canvas${drag ? ` is-${drag}` : ""}${link ? " is-linking" : ""}${rec ? " is-recording" : ""}${entering ? " is-entering" : ""}`}
          style={{ backgroundSize: `${grid}px ${grid}px`, backgroundPosition: `${view.x}px ${view.y}px` }}
          onPointerDown={onPointerDown} onPointerMove={onPointerMove} onPointerUp={onPointerUp} onPointerCancel={onPointerUp}
          onDoubleClick={onDoubleClick}>
          <div className="arch-world" style={{ transform: `translate(${view.x}px, ${view.y}px) scale(${view.k})` }}>
            {lanes.map((l) => (
              <div key={l.key} className="arch-lane" style={{ left: l.x, top: l.y, width: l.w, height: l.h }}>
                <span>{l.title}</span>
              </div>
            ))}

            <svg className="arch-edges" style={{ left: svgBox.x, top: svgBox.y, width: svgBox.w, height: svgBox.h }}
              viewBox={`${svgBox.x} ${svgBox.y} ${svgBox.w} ${svgBox.h}`}>
              <defs>
                {["base", "lit", "now", "sel"].map((m) => (
                  <marker key={m} id={`arch-ah-${m}`} viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
                    <path d="M0 1 9 5 0 9z" className={`arch-ah is-${m}`} />
                  </marker>
                ))}
              </defs>
              {edges.map((e, i) => {
                const p = paths[e.id];
                if (!p) return null;
                const cls = edgeClass(e);
                const m = /is-now/.test(cls) ? "now" : /is-selected/.test(cls) ? "sel" : /is-lit|is-trail/.test(cls) ? "lit" : "base";
                return (
                  <g key={e.id} data-edge={e.id} className={cls} style={{ "--i": i }}
                    onPointerDown={(ev) => ev.stopPropagation()} onClick={() => clickEdge(e.id)}>
                    <path d={p.d} className="arch-edge-hit" />
                    <path d={p.d} className="arch-edge-line" markerEnd={`url(#arch-ah-${m})`} />
                    {(/is-lit|is-now|is-selected/.test(cls)) && <path d={p.d} className="arch-edge-pulse" />}
                    {lit?.now === e.id && (
                      <circle r="5.5" className="arch-packet">
                        <animateMotion dur="1.3s" repeatCount="indefinite" path={p.d} />
                      </circle>
                    )}
                  </g>
                );
              })}
              {ghost && <path d={ghost} className={`arch-ghost${link.to ? " is-on" : ""}`} markerEnd="url(#arch-ah-sel)" />}
            </svg>

            {edges.map((e) => {
              const p = paths[e.id];
              if (!p || !e.label) return null;
              const cls = edgeClass(e);
              return (
                <button key={e.id} type="button" data-edge={e.id}
                  className={`arch-elabel${/is-dim/.test(cls) ? " is-dim" : ""}${/is-selected|is-now/.test(cls) ? " is-on" : ""}`}
                  style={{ left: p.mid[0], top: p.mid[1] }} onPointerDown={(ev) => ev.stopPropagation()} onClick={() => clickEdge(e.id)}>
                  {e.label}
                </button>
              );
            })}

            {nodes.map((n, i) => {
              const k = KINDS[n.kind] || KINDS.service;
              const ins = edges.filter((e) => e.to === n.id).length, outs = edges.filter((e) => e.from === n.id).length;
              return (
                <div key={n.id} data-node={n.id} role="button" tabIndex={0}
                  aria-label={`${n.label}, ${k.label}${n.tech ? `, ${n.tech}` : ""}. ${outs} out, ${ins} in.`}
                  className={`arch-node${sel?.type === "node" && sel.id === n.id ? " is-selected" : ""}${nodeDim(n.id) ? " is-dim" : ""}${lit?.nodes?.has(n.id) && lit.mode === "flow" ? " is-flow" : ""}${inferred(n) ? " is-inferred" : ""}${link?.to === n.id ? " is-target" : ""}`}
                  style={{ left: n.x, top: n.y, width: W, height: H, "--k": k.hue, "--i": i }}
                  title={n.note || undefined}
                  onPointerEnter={() => !ptr.current && setHover(n.id)} onPointerLeave={() => setHover((h) => (h === n.id ? null : h))}
                  onKeyDown={(e) => { if (e.key === "Enter") setSel({ type: "node", id: n.id }); }}
                  onDoubleClick={(e) => { e.stopPropagation(); setSel({ type: "node", id: n.id, fresh: true }); }}>
                  <KindTile kind={n.kind} />
                  <span className="arch-node-text">
                    <strong>{n.label}</strong>
                    <small>{n.tech || k.label}</small>
                  </span>
                  {inferred(n) && <span className="arch-node-flag" title="Inferred by the AI: check it">?</span>}
                  <span className="arch-handle" data-handle title="Drag to another component to connect" />
                </div>
              );
            })}
          </div>

          <MiniMap nodes={nodes} view={view} canvas={canvas} onJump={(x, y) => setView((v) => ({ ...v, x, y }))} />

          <div className="arch-zoom" data-ui>
            <button type="button" className="icon-btn" aria-label="Zoom out" title="Zoom out (−)" onClick={() => zoomAt(1 / 1.2)}><Glyph name="minus" /></button>
            <button type="button" className="arch-zoom-pct" title="Fit to screen (F)" onClick={() => fit()}>{Math.round(view.k * 100)}%</button>
            <button type="button" className="icon-btn" aria-label="Zoom in" title="Zoom in (+)" onClick={() => zoomAt(1.2)}><Icon name="plus" /></button>
            <button type="button" className="icon-btn" aria-label="Fit to screen" title="Fit to screen (F)" onClick={() => fit()}><Glyph name="fit" /></button>
          </div>

          {toast && <div className="arch-toast" role="status" data-ui>{toast}</div>}

          {rec && (
            <div className="arch-rec" data-ui role="region" aria-label="New flow">
              <span className="arch-rec-dot" aria-hidden="true" />
              <input value={rec.name} onChange={(e) => setRec((r) => ({ ...r, name: e.target.value }))} aria-label="Flow name" maxLength={60} />
              <span className="arch-rec-hint">{rec.steps.length ? `${rec.steps.length} step${rec.steps.length === 1 ? "" : "s"} · click the next connection` : "Click the connections in order"}</span>
              {rec.steps.length > 0 && <button type="button" className="btn btn-quiet btn-sm" onClick={() => setRec((r) => ({ ...r, steps: r.steps.slice(0, -1) }))}>Back a step</button>}
              <button type="button" className="btn btn-quiet btn-sm" onClick={() => setRec(null)}>Cancel</button>
              <button type="button" className="btn btn-primary btn-sm" disabled={!rec.steps.length || !rec.name.trim()}
                onClick={() => { const f = { id: `f_${uid()}`, name: rec.name.trim(), steps: rec.steps }; edit((d) => ({ ...d, flows: [...d.flows, f] })); setRec(null); setPlay({ id: f.id, i: 0, on: true }); }}>
                Save flow
              </button>
            </div>
          )}

          {flow && !rec && <FlowPlayer flow={flow} play={play} setPlay={setPlay} edges={edges} at={at} />}

          {!flow && !rec && (
            <form className={`arch-ask${ai.busy ? " is-busy" : ""}`} data-ui onSubmit={(e) => { e.preventDefault(); if (ai.ask.trim()) draw(ai.ask.trim()); }}>
              <Glyph name="sparkle" className="arch-ask-icon" />
              <input value={ai.ask} disabled={ai.busy} onChange={(e) => setAi((a) => ({ ...a, ask: e.target.value, error: "" }))}
                placeholder={ai.busy ? "Thinking it through…" : "Ask AI to change it — e.g. “add a Redis cache in front of the database”"} aria-label="Ask AI to change the diagram" maxLength={1500} />
              <button type="submit" className="btn btn-primary btn-sm" disabled={ai.busy || !ai.ask.trim()}>{ai.busy ? <span className="arch-spin" /> : "Ask"}</button>
              {ai.error && <span className="arch-ask-err" role="alert">{ai.error}</span>}
            </form>
          )}

          {ai.busy && <div className="arch-busy" aria-hidden="true"><span /></div>}
        </div>
      </div>

      <aside className="arch-side" data-ui aria-label="Diagram details">
        {selNode ? (
          <NodePanel key={selNode.id} node={selNode} fresh={sel.fresh} nodes={nodes} edges={edges} at={at}
            onPatch={(ch) => patchNode(selNode.id, ch)} onRemove={() => removeNode(selNode.id)} onDuplicate={() => duplicate(selNode.id)}
            onConnect={(to) => connect(selNode.id, to)} onPick={setSel} onClose={() => setSel(null)} />
        ) : selEdge ? (
          <EdgePanel key={selEdge.id} edge={selEdge} fresh={sel.fresh} at={at}
            onPatch={(ch) => patchEdge(selEdge.id, ch)} onRemove={() => removeEdge(selEdge.id)} onPick={setSel} onClose={() => setSel(null)} />
        ) : (
          <Overview project={project} diagram={diagram} whoName={whoName} play={play} rec={rec}
            onSummary={(summary) => edit((d) => ({ ...d, summary }))}
            onPlay={(id) => { setSel(null); setRec(null); setPlay({ id, i: 0, on: true }); }}
            onRecord={() => { setSel(null); setPlay(null); setRec({ name: `Flow ${flows.length + 1}`, steps: [] }); }}
            onRemoveFlow={(id) => { edit((d) => ({ ...d, flows: d.flows.filter((f) => f.id !== id) })); setPlay(null); }}
            onClear={() => { commit(null); setSel(null); say("Diagram cleared · Ctrl+Z to undo"); }} />
        )}
      </aside>
    </div>
  );
}

/* ---------------- empty ---------------- */
function EmptyState({ project, ai, setAi, onDraw, onBlank }) {
  const sessions = project.sessions || 0;
  return (
    <div className="arch-empty">
      <div className="arch-empty-art" aria-hidden="true">
        {["frontend", "api", "service", "ai", "database"].map((k, i) => (
          <span key={k} style={{ "--i": i }}><KindTile kind={k} /></span>
        ))}
      </div>
      <h2>Draw {project.name}’s architecture</h2>
      <p>
        The AI reads what the team built on this project in Claude Code{sessions ? ` (${sessions} session${sessions === 1 ? "" : "s"})` : ""}:
        the files touched, what was asked and done, and the description. It draws the components, how they connect and the main
        journeys through the system. Then you can change it however you like.
      </p>
      <form className="arch-empty-ask" onSubmit={(e) => { e.preventDefault(); onDraw(ai.ask.trim()); }}>
        <input value={ai.ask} disabled={ai.busy} onChange={(e) => setAi((a) => ({ ...a, ask: e.target.value, error: "" }))} maxLength={1500}
          placeholder="Optional: anything it should know, e.g. “Next.js on Vercel, FastAPI on Azure, Azure SQL”" aria-label="Anything the AI should know" />
        <button type="submit" className="btn btn-primary" disabled={ai.busy}>
          {ai.busy ? <><span className="arch-spin" /> Reading the project…</> : <><Glyph name="sparkle" /> Draw with AI</>}
        </button>
      </form>
      {ai.error && <p className="arch-empty-err" role="alert">{ai.error}</p>}
      <button type="button" className="link" onClick={onBlank} disabled={ai.busy}>or start from a blank canvas</button>
    </div>
  );
}

/* ---------------- flows ---------------- */
function FlowPlayer({ flow, play, setPlay, edges, at }) {
  const e = edges.find((x) => x.id === flow.steps[play.i]);
  const last = play.i >= flow.steps.length - 1;
  return (
    <div className="arch-player" data-ui role="region" aria-label={`Flow: ${flow.name}`}>
      <div className="arch-player-head">
        <Glyph name="route" />
        <strong>{flow.name}</strong>
        <span className="arch-player-count">{play.i + 1} / {flow.steps.length}</span>
      </div>
      <div className="arch-player-step" aria-live="polite">
        {e && <>
          <span className="arch-chip" style={{ "--k": KINDS[at[e.from]?.kind]?.hue }}>{at[e.from]?.label}</span>
          <Icon name="arrow" />
          <span className="arch-chip" style={{ "--k": KINDS[at[e.to]?.kind]?.hue }}>{at[e.to]?.label}</span>
          {e.label && <em>{e.label}</em>}
        </>}
      </div>
      <div className="arch-player-bar">{flow.steps.map((s, i) => <i key={s + i} className={i < play.i ? "is-done" : i === play.i ? "is-now" : ""} />)}</div>
      <div className="arch-player-ctl">
        <button type="button" className="icon-btn" aria-label="Previous step" disabled={play.i === 0} onClick={() => setPlay((p) => ({ ...p, i: p.i - 1, on: false }))}><Glyph name="prev" /></button>
        <button type="button" className="icon-btn arch-play" aria-label={play.on ? "Pause" : last ? "Replay" : "Play"}
          onClick={() => setPlay((p) => (p.on ? { ...p, on: false } : { ...p, on: true, i: last ? 0 : p.i }))}>
          <Glyph name={play.on ? "pause" : last ? "undo" : "play"} />
        </button>
        <button type="button" className="icon-btn" aria-label="Next step" disabled={last} onClick={() => setPlay((p) => ({ ...p, i: p.i + 1, on: false }))}><Glyph name="next" /></button>
        <button type="button" className="icon-btn" aria-label="Close flow" title="Close (Esc)" onClick={() => setPlay(null)}><Icon name="x" /></button>
      </div>
    </div>
  );
}

/* ---------------- minimap ---------------- */
function MiniMap({ nodes, view, canvas, onJump }) {
  const el = canvas.current;
  if (!el || nodes.length < 4) return null;
  const b = bounds(nodes);
  const pad = 80;
  const box = { x: b.x - pad, y: b.y - pad, w: b.w + pad * 2, h: b.h + pad * 2 };
  const cw = el.clientWidth, ch = el.clientHeight;
  const vp = { x: -view.x / view.k, y: -view.y / view.k, w: cw / view.k, h: ch / view.k };
  const MW = 168, MH = Math.max(70, Math.min(120, (MW * box.h) / box.w));
  const jump = (e) => {
    const r = e.currentTarget.getBoundingClientRect();
    const s = Math.max(box.w / MW, box.h / MH);
    const wx = box.x + (e.clientX - r.left) * s - (MW * s - box.w) / 2;
    const wy = box.y + (e.clientY - r.top) * s - (MH * s - box.h) / 2;
    onJump(cw / 2 - wx * view.k, ch / 2 - wy * view.k);
  };
  return (
    <svg className="arch-mini" data-ui width={MW} height={MH} viewBox={`${box.x} ${box.y} ${box.w} ${box.h}`} preserveAspectRatio="xMidYMid meet"
      onPointerDown={(e) => { e.stopPropagation(); jump(e); }} role="img" aria-label="Overview of the diagram: click to move there">
      {nodes.map((n) => <rect key={n.id} x={n.x} y={n.y} width={W} height={H} rx="14" style={{ fill: KINDS[n.kind]?.hue }} />)}
      <rect className="arch-mini-vp" x={vp.x} y={vp.y} width={vp.w} height={vp.h} rx="12" />
    </svg>
  );
}

/* ---------------- side panels ---------------- */
function PanelHead({ kicker, title, onClose, children }) {
  return (
    <header className="arch-side-head">
      <div>
        <span className="arch-kicker">{kicker}</span>
        {title}
      </div>
      {children}
      {onClose && <button type="button" className="icon-btn" aria-label="Close" title="Close (Esc)" onClick={onClose}><Icon name="x" /></button>}
    </header>
  );
}

function NodePanel({ node, fresh, nodes, edges, at, onPatch, onRemove, onDuplicate, onConnect, onPick, onClose }) {
  const outs = edges.filter((e) => e.from === node.id);
  const ins = edges.filter((e) => e.to === node.id);
  const others = nodes.filter((n) => n.id !== node.id && !outs.some((e) => e.to === n.id));
  const k = KINDS[node.kind] || KINDS.service;
  return (
    <div className="arch-panel">
      <PanelHead kicker="Component" onClose={onClose} title={<h2 className="arch-panel-title"><KindTile kind={node.kind} size="sm" />{node.label}</h2>} />
      <label className="arch-field">
        <span>Name</span>
        <Field value={node.label} onCommit={(v) => v && onPatch({ label: v })} maxLength={60} autoFocus={fresh} onFocusCapture={(e) => fresh && e.target.select()} />
      </label>
      <div className="arch-field">
        <span>Kind</span>
        <div className="arch-kinds" role="radiogroup" aria-label="Kind">
          {Object.entries(KINDS).map(([key, v]) => (
            <button key={key} type="button" role="radio" aria-checked={node.kind === key} title={`${v.label}: ${v.hint}`}
              className={node.kind === key ? "is-on" : ""} style={{ "--k": v.hue }} onClick={() => node.kind !== key && onPatch({ kind: key })}>
              <Glyph name={key} /><span>{v.label}</span>
            </button>
          ))}
        </div>
      </div>
      <label className="arch-field">
        <span>Technology</span>
        <Field value={node.tech} onCommit={(v) => onPatch({ tech: v })} maxLength={60} placeholder={`e.g. ${({ frontend: "Next.js", api: "FastAPI", database: "Azure SQL", ai: "GPT-4o", worker: "cron + Python", external: "Gmail API" })[node.kind] || "Python"}`} />
      </label>
      <label className="arch-field">
        <span>What it does</span>
        <Field multiline rows={3} value={node.note} onCommit={(v) => onPatch({ note: v })} maxLength={500} placeholder="Its job in the system (Ctrl+Enter to save)" />
      </label>
      {inferred(node) && (
        <p className="arch-note-inferred">The AI inferred this one rather than seeing it in the work. Check it, then remove “Inferred:” from the note.</p>
      )}

      <section className="arch-conns">
        <h3>Calls / sends to <span>{outs.length}</span></h3>
        {outs.length ? outs.map((e) => <ConnRow key={e.id} e={e} other={at[e.to]} dir="out" onPick={onPick} />) : <p className="arch-faint">Nothing yet.</p>}
        <h3>Used by <span>{ins.length}</span></h3>
        {ins.length ? ins.map((e) => <ConnRow key={e.id} e={e} other={at[e.from]} dir="in" onPick={onPick} />) : <p className="arch-faint">Nothing yet.</p>}
        {others.length > 0 && (
          <select className="arch-connect" value="" onChange={(e) => e.target.value && onConnect(e.target.value)} aria-label={`Connect ${node.label} to`}>
            <option value="">+ Connect to…</option>
            {others.map((n) => <option key={n.id} value={n.id}>{n.label}</option>)}
          </select>
        )}
        <p className="arch-faint arch-tip">Tip: drag the dot on the card’s edge onto another component.</p>
      </section>

      <footer className="arch-panel-foot">
        <button type="button" className="btn btn-quiet btn-sm" onClick={onDuplicate}><Icon name="copy" /> Duplicate</button>
        <button type="button" className="btn btn-danger btn-sm" onClick={onRemove}><Icon name="trash" /> Delete</button>
      </footer>
      <span className="arch-faint arch-kind-hint">{k.hint}</span>
    </div>
  );
}

function ConnRow({ e, other, dir, onPick }) {
  if (!other) return null;
  return (
    <button type="button" className="arch-conn" onClick={() => onPick({ type: "edge", id: e.id })}>
      <span className={`arch-conn-line is-${e.kind}`} aria-hidden="true" />
      <KindTile kind={other.kind} size="xs" />
      <span className="arch-conn-text">
        <strong>{dir === "out" ? "→ " : "← "}{other.label}</strong>
        {e.label && <small>{e.label}</small>}
      </span>
    </button>
  );
}

function EdgePanel({ edge, fresh, at, onPatch, onRemove, onPick, onClose }) {
  const a = at[edge.from], b = at[edge.to];
  if (!a || !b) return null;
  return (
    <div className="arch-panel">
      <PanelHead kicker="Connection" onClose={onClose} title={<h2 className="arch-panel-title">{edge.label || "Connection"}</h2>} />
      <div className="arch-edge-ends">
        <button type="button" className="arch-chip" style={{ "--k": KINDS[a.kind]?.hue }} onClick={() => onPick({ type: "node", id: a.id })}>{a.label}</button>
        <button type="button" className="icon-btn" title="Swap direction" aria-label="Swap direction" onClick={() => onPatch({ from: edge.to, to: edge.from })}><Glyph name="swap" /></button>
        <button type="button" className="arch-chip" style={{ "--k": KINDS[b.kind]?.hue }} onClick={() => onPick({ type: "node", id: b.id })}>{b.label}</button>
      </div>
      <label className="arch-field">
        <span>What goes across</span>
        <Field value={edge.label} onCommit={(v) => onPatch({ label: v })} maxLength={48} autoFocus={fresh} placeholder="e.g. REST calls, writes EODs, events" />
      </label>
      <div className="arch-field">
        <span>Kind</span>
        <div className="arch-ekinds" role="radiogroup" aria-label="Kind of connection">
          {Object.entries(EDGE_KINDS).map(([k, v]) => (
            <button key={k} type="button" role="radio" aria-checked={edge.kind === k} className={edge.kind === k ? "is-on" : ""} onClick={() => onPatch({ kind: k })}>
              <svg viewBox="0 0 48 10" aria-hidden="true"><path d="M2 5h40" className={`arch-ek is-${k}`} /><path d="M40 1l6 4-6 4z" className="arch-ek-head" /></svg>
              <strong>{v.label}</strong>
              <small>{v.hint}</small>
            </button>
          ))}
        </div>
      </div>
      <footer className="arch-panel-foot">
        <button type="button" className="btn btn-danger btn-sm" onClick={onRemove}><Icon name="trash" /> Delete connection</button>
      </footer>
    </div>
  );
}

function Overview({ project, diagram, whoName, play, rec, onSummary, onPlay, onRecord, onRemoveFlow, onClear }) {
  const [sure, setSure] = useState(false);
  const counts = Object.keys(KINDS).map((k) => [k, diagram.nodes.filter((n) => n.kind === k).length]).filter(([, n]) => n);
  const guesses = diagram.nodes.filter(inferred).length;
  const when = diagram.updated_at ? istWall(diagram.updated_at) : null;
  return (
    <div className="arch-panel">
      <PanelHead kicker="Architecture" title={<h2 className="arch-panel-title">{project.name}</h2>} />
      <div className="arch-stats">
        <div><strong>{diagram.nodes.length}</strong><span>components</span></div>
        <div><strong>{diagram.edges.length}</strong><span>connections</span></div>
        <div><strong>{diagram.flows.length}</strong><span>flows</span></div>
      </div>
      <label className="arch-field">
        <span>Summary</span>
        <Field multiline rows={4} value={diagram.summary} onCommit={onSummary} maxLength={800} placeholder="What the system does and how it fits together" />
      </label>

      <section className="arch-flows">
        <h3>Flows <button type="button" className="link" onClick={onRecord} disabled={!diagram.edges.length || !!rec}>+ New</button></h3>
        {diagram.flows.length ? diagram.flows.map((f) => (
          <div key={f.id} className={`arch-flow${play?.id === f.id ? " is-on" : ""}`}>
            <button type="button" className="arch-flow-play" onClick={() => onPlay(f.id)} aria-label={`Play ${f.name}`}>
              <Glyph name="play" />
            </button>
            <span className="arch-flow-text"><strong>{f.name}</strong><small>{f.steps.length} step{f.steps.length === 1 ? "" : "s"}</small></span>
            <button type="button" className="icon-btn arch-flow-x" aria-label={`Delete ${f.name}`} title="Delete flow" onClick={() => onRemoveFlow(f.id)}><Icon name="x" /></button>
          </div>
        )) : <p className="arch-faint">A flow walks through one journey, step by step: “Sign in”, “Send the EOD”… Click + New, then the connections in order.</p>}
      </section>

      <section className="arch-legend">
        <h3>Legend</h3>
        <ul>
          {counts.map(([k, n]) => (
            <li key={k}><KindTile kind={k} size="xs" /><span>{KINDS[k].label}</span><em>{n}</em></li>
          ))}
        </ul>
        <ul className="arch-legend-lines">
          {Object.entries(EDGE_KINDS).map(([k, v]) => (
            <li key={k}><svg viewBox="0 0 48 10" aria-hidden="true"><path d="M2 5h40" className={`arch-ek is-${k}`} /><path d="M40 1l6 4-6 4z" className="arch-ek-head" /></svg><span>{v.label}</span></li>
          ))}
          {guesses > 0 && <li><span className="arch-legend-guess" aria-hidden="true" /><span>Inferred by the AI</span><em>{guesses}</em></li>}
        </ul>
      </section>

      <section className="arch-help">
        <h3>Shortcuts</h3>
        <dl>
          <div><dt>Move around</dt><dd>Drag the background · scroll</dd></div>
          <div><dt>Zoom</dt><dd>Ctrl + scroll · + / − · F to fit</dd></div>
          <div><dt>Add</dt><dd>Double-click the background</dd></div>
          <div><dt>Connect</dt><dd>Drag a card’s dot onto another</dd></div>
          <div><dt>Delete</dt><dd>Select, then Delete</dd></div>
          <div><dt>Undo</dt><dd>Ctrl + Z · Ctrl + Shift + Z</dd></div>
        </dl>
      </section>

      <footer className="arch-panel-foot arch-meta">
        <span className="arch-faint">
          {diagram.source === "ai" ? "Drawn with AI" : "Drawn by hand"}
          {when && !Number.isNaN(when.getTime()) && <> · saved {when.toLocaleDateString(undefined, { day: "numeric", month: "short" })}{diagram.updated_by ? ` by ${whoName(diagram.updated_by)}` : ""}</>}
        </span>
        {sure ? (
          <span className="arch-sure">
            <button type="button" className="btn btn-danger btn-sm" onClick={() => { setSure(false); onClear(); }}>Clear it</button>
            <button type="button" className="btn btn-quiet btn-sm" onClick={() => setSure(false)}>Keep</button>
          </span>
        ) : <button type="button" className="link arch-clear" onClick={() => setSure(true)}>Clear diagram</button>}
      </footer>
    </div>
  );
}
