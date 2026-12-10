"""Architecture diagrams for Workbench projects.

A project's diagram is kept as JSON in `workbench_projects.architecture`, shared by the whole team:

    {summary, nodes: [{id, label, kind, tech, note, x?, y?}],
     edges: [{id, from, to, label, kind: sync|async|data}],
     flows: [{id, name, steps: [edge id, ...]}],
     source: ai|hand, updated_by, updated_at}

Nodes without x/y are placed by the page (columns by kind). `draft()` asks the model to draw one from what the team
did on the project in Claude Code (files touched, what was asked and built, from `claude_sessions`) and the project's
description; with an instruction it changes the diagram given instead ("add a Redis cache in front of the database").
"""
import json
import re
from collections import Counter

KINDS = ("user", "frontend", "api", "service", "worker", "ai", "database", "cache", "queue", "storage", "external")
EDGE_KINDS = ("sync", "async", "data")
MAX_NODES, MAX_EDGES, MAX_FLOWS, MAX_STEPS = 60, 140, 10, 24
_ID = re.compile(r"[^A-Za-z0-9_\-]+")


def _txt(v, n: int) -> str:
    return re.sub(r"\s+", " ", str(v or "")).strip()[:n]


def _num(v) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return round(max(-20000.0, min(20000.0, f)), 1) if f == f else None  # NaN check


def clean(raw) -> dict | None:
    """A diagram from the page or the model, checked: known kinds, edges between nodes that exist, flows made of
    edges that exist. None when it has no nodes."""
    if not isinstance(raw, dict):
        return None
    nodes, ids = [], set()
    for n in (raw.get("nodes") or [])[:MAX_NODES]:
        if not isinstance(n, dict):
            continue
        label = _txt(n.get("label"), 60)
        if not label:
            continue
        nid = _ID.sub("_", str(n.get("id") or ""))[:40].strip("_") or _ID.sub("_", label.lower())[:40].strip("_") or "n"
        base, i = nid, 2
        while nid in ids:
            nid, i = f"{base}_{i}", i + 1
        ids.add(nid)
        kind = str(n.get("kind") or "").lower()
        node = {"id": nid, "label": label, "kind": kind if kind in KINDS else "service",
                "tech": _txt(n.get("tech"), 60), "note": str(n.get("note") or "").strip()[:500]}
        x, y = _num(n.get("x")), _num(n.get("y"))
        if x is not None and y is not None:
            node["x"], node["y"] = x, y
        nodes.append(node)
    if not nodes:
        return None

    edges, eids, pairs = [], set(), {}
    for e in (raw.get("edges") or [])[:MAX_EDGES]:
        if not isinstance(e, dict):
            continue
        a, b = str(e.get("from") or ""), str(e.get("to") or "")
        if a not in ids or b not in ids or a == b:
            continue
        kind = str(e.get("kind") or "").lower()
        label = _txt(e.get("label"), 48)
        if (a, b, label) in pairs:
            continue
        eid = _ID.sub("_", str(e.get("id") or ""))[:40].strip("_") or f"e{len(edges) + 1}"
        base, i = eid, 2
        while eid in eids:
            eid, i = f"{base}_{i}", i + 1
        eids.add(eid)
        pairs[(a, b, label)] = eid
        pairs.setdefault((a, b), eid)
        edges.append({"id": eid, "from": a, "to": b, "label": label, "kind": kind if kind in EDGE_KINDS else "sync"})

    flows = []
    for f in (raw.get("flows") or [])[:MAX_FLOWS]:
        if not isinstance(f, dict):
            continue
        steps = []
        for s in (f.get("steps") or [])[:MAX_STEPS]:
            if isinstance(s, str) and s in eids:
                steps.append(s)
            elif isinstance(s, dict) and (str(s.get("from")), str(s.get("to"))) in pairs:
                steps.append(pairs[(str(s.get("from")), str(s.get("to")))])
            elif isinstance(s, (list, tuple)) and len(s) == 2 and (str(s[0]), str(s[1])) in pairs:
                steps.append(pairs[(str(s[0]), str(s[1]))])
        name = _txt(f.get("name"), 60)
        if name and steps:
            fid = _ID.sub("_", str(f.get("id") or ""))[:40].strip("_") or f"f{len(flows) + 1}"
            flows.append({"id": fid, "name": name, "steps": steps})

    return {"summary": str(raw.get("summary") or "").strip()[:800], "nodes": nodes, "edges": edges, "flows": flows,
            "source": "ai" if raw.get("source") == "ai" else "hand"}


def load(stored: str | None) -> dict | None:
    try:
        data = json.loads(stored) if stored else None
    except ValueError:
        return None
    return data if isinstance(data, dict) and data.get("nodes") else None


# ---------- what the model reads ----------
_FILE_TOOL = re.compile(r"^(Edit|Write|MultiEdit|NotebookEdit|Read)\s+(.+?)\s*$")


def _short_path(path: str, folders: list[str]) -> str:
    p = path.replace("\\", "/").strip().strip('"')
    low = p.lower()
    for f in folders:
        i = low.find("/" + f.lower() + "/")
        if i >= 0:
            return p[i + len(f) + 2:]
    p = re.sub(r"^[A-Za-z]:/", "", p).lstrip("/")
    parts = [s for s in p.split("/") if s]
    return "/".join(parts[-3:]) if len(parts) > 3 else "/".join(parts)


def evidence(project: dict, sessions: list) -> tuple[str, int]:
    """The project's name, description, the files the team touched and, per Claude Code session, what was asked,
    done and said (newest first), cut to fit one model call. Returns (text, sessions used)."""
    folders = [f for f in project.get("folders") or [] if f] + [project.get("name") or ""]
    files: Counter = Counter()
    blocks, used = [], 0
    for r in sessions[:40]:
        try:
            events = json.loads(r.events or "[]")
        except ValueError:
            continue
        asked, did, said = [], [], []
        for e in events if isinstance(events, list) else []:
            if not isinstance(e, dict):
                continue
            k, x = e.get("k"), str(e.get("x") or "")
            if k == "tool":
                m = _FILE_TOOL.match(x)
                if m:
                    files[_short_path(m.group(2), folders)] += 1 if m.group(1) == "Read" else 3
                elif ":" in x:
                    did.append(_txt(x.split(":", 1)[1], 110))
            elif k == "user":
                asked.append(_txt(x, 320))
            elif k == "assistant":
                said.append(_txt(x, 260))
        if not (asked or did or said):
            continue
        used += 1
        block = [f"### {r.title or 'Session'}"]
        if asked:
            block.append("Asked: " + " | ".join(asked[:6]))
        if did:
            block.append("Did: " + "; ".join(dict.fromkeys(did[:18])))
        if said:
            block.append("Said: " + " | ".join(said[-4:]))
        blocks.append("\n".join(block)[:2600])

    out = [f"PROJECT: {project.get('name')}"]
    if project.get("folders"):
        out.append("Folder names: " + ", ".join(project["folders"]))
    if project.get("description"):
        out.append("Description:\n" + project["description"][:2500])
    if files:
        out.append("FILES THE TEAM WORKED ON (path: how much):\n" + "\n".join(
            f"{p}: {n}" for p, n in sorted(files.most_common(140), key=lambda t: t[0].lower()))[:7000])
    budget = 22000
    if blocks:
        out.append("CLAUDE CODE SESSIONS (newest first):")
        for b in blocks:
            if budget - len(b) < 0:
                break
            out.append(b)
            budget -= len(b)
    return "\n\n".join(out), used


SYSTEM = f"""You are a principal software architect. You draw clear, accurate architecture diagrams of real projects
from evidence: file paths, what the developers asked for and built, and the project description.

Return ONE JSON object:
{{"summary": "2-3 sentences: what the system does and how it is put together",
 "nodes": [{{"id": "short_snake_id", "label": "Name people use (2-4 words)", "kind": one of {list(KINDS)},
            "tech": "main technology, e.g. Next.js 16, FastAPI, Azure SQL, GPT-4o", "note": "1-2 sentences: its job"}}],
 "edges": [{{"from": "node id", "to": "node id", "label": "what goes across, 1-4 words", "kind": "sync|async|data"}}],
 "flows": [{{"name": "A key journey, e.g. Sign in", "steps": [{{"from": "id", "to": "id"}}, ...]}}]}}

Kinds: user = a person or role using it; frontend = web/desktop/mobile UI; api = HTTP API, server routes, MCP server
or other entry point; service = backend module with business logic; worker = scheduled job, background task, script or
pipeline; ai = LLM, agent or model call; database = SQL/NoSQL store; cache = in-memory cache; queue = queue, stream or
event bus; storage = files, blobs, spreadsheets, PDFs; external = third-party API or SaaS (Gmail, Composio, Azure
OpenAI as a service, an AMC website, ...).

Rules:
- Use what the evidence shows: real component names, frameworks and services seen in paths and sessions. Group files
  into components at the level a new engineer needs (6-16 nodes); never one node per file.
- Edges point from the caller / producer to the callee / consumer. sync = request/response, async = event, job or
  queue, data = reads/writes data or files. Every node has at least one edge.
- Where something is inferred rather than seen, start its note with "Inferred:".
- 1-4 flows: the main journeys through the system, each 2-8 steps along edges that exist, in order.
- No markdown, no comments: JSON only."""


def _llm():
    from agent import default_llm

    llm = default_llm()
    try:
        return llm.bind(response_format={"type": "json_object"})
    except Exception:  # noqa: BLE001
        return llm


def _parse(text: str) -> dict:
    text = re.sub(r"^```(?:json)?|```$", "", (text or "").strip(), flags=re.M).strip()
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("no JSON")
    return json.loads(text[start:end + 1])


def draft(project: dict, sessions: list, instruction: str = "", current: dict | None = None) -> dict:
    """A diagram drawn by the model: from the project's evidence, or `current` changed as `instruction` says."""
    from langchain_core.messages import HumanMessage, SystemMessage

    facts, used = evidence(project, sessions)
    current = clean(current) if current else None
    instruction = (instruction or "").strip()[:1500]
    if not instruction and not used and not project.get("description"):
        raise ValueError("There's nothing to draw it from yet: add a description, work on it in Claude Code, "
                         "or tell the AI what the system is made of.")
    parts = [facts]
    if current:
        slim = {"summary": current["summary"],
                "nodes": [{k: n[k] for k in ("id", "label", "kind", "tech", "note")} for n in current["nodes"]],
                "edges": [{k: e[k] for k in ("from", "to", "label", "kind")} for e in current["edges"]],
                "flows": [{"name": f["name"], "steps": [
                    {"from": e["from"], "to": e["to"]} for s in f["steps"]
                    for e in current["edges"] if e["id"] == s]} for f in current["flows"]]}
        parts.append("CURRENT DIAGRAM:\n" + json.dumps(slim, ensure_ascii=False))
    if instruction:
        parts.append(("CHANGE THE CURRENT DIAGRAM AS ASKED (keep ids of what stays; return the whole diagram):\n"
                      if current else "WHAT THE USER SAYS ABOUT THE SYSTEM (follow it):\n") + instruction)
    elif current:
        parts.append("Redraw the diagram from the evidence; keep the ids of components that are still right.")
    else:
        parts.append("Draw the architecture diagram of this project.")

    llm = _llm()
    answer = llm.invoke([SystemMessage(SYSTEM), HumanMessage("\n\n".join(parts))]).text
    try:
        raw = _parse(answer)
    except ValueError:
        answer = llm.invoke([SystemMessage("Return the same content as one valid JSON object only."),
                             HumanMessage(answer)]).text
        raw = _parse(answer)
    raw["source"] = "ai"
    out = clean(raw)
    if not out:
        raise ValueError("The AI didn't return a diagram. Try again, or say what the system is made of.")
    if current:  # what stays keeps its place on the page
        where = {n["id"]: n for n in current["nodes"] if "x" in n}
        for n in out["nodes"]:
            if n["id"] in where:
                n["x"], n["y"] = where[n["id"]]["x"], where[n["id"]]["y"]
    return {**out, "sessions_read": used}
