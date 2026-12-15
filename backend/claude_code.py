"""Claude Code work in the EOD, for the Tech & Automation role.

Claude Code keeps its history on each person's own computer (~/.claude/projects/*.jsonl), which the server can't
reach. So the person connects once from the EOD rail ("Claude Code" -> Connect):
1. POST /api/claude-code/connect makes a personal upload key (only its SHA-256 is stored, in `claude_tokens`) and
   returns a one-line command for their computer.
2. That command downloads armspace_claude_sync.py (served at GET /api/claude-code/uploader.py), which saves the
   key to ~/.armspace/credentials.json, adds a Claude Code hook, and uploads recent sessions to
   POST /api/claude-code/upload (Authorization: Bearer <key>). After that, every session syncs by itself.
3. `read_day_emails` (day_mail.py) calls read_day_sessions for Tech & Automation users, so the day's Claude Code
   sessions become EOD notes next to the day's emails and meetings.

An upload key can only add Claude Code sessions to its owner's account: it can't read anything, and it stops
working if the person's role is no longer Tech & Automation or they click Disconnect.

Backend commands:
    python backend/claude_code.py status <email>
    python backend/claude_code.py show <email> [YYYY-MM-DD]     (what the EOD would read for that day)
"""
import hashlib
import json
import re
import secrets
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, select, update

import db
from armspace_claude_sync import MAX_EVENTS, MAX_TEXT, VERSION, is_ignored, redact

ROLE = "Tech & Automation"
KEEP_DAYS = 45  # events older than this are dropped
MAX_SESSIONS = 50  # per upload request
MAX_DAY_CHARS = 60_000  # one session's text for one model call; beyond this the oldest events are dropped
WORKERS = 4
_SESSION_ID = re.compile(r"^[A-Za-z0-9_\-]{8,64}$")
_KINDS = {"user", "assistant", "tool"}


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _utc_naive(dt: datetime) -> datetime:
    return dt.astimezone(timezone.utc).replace(tzinfo=None) if dt.tzinfo else dt


def _iso_z(dt: datetime | None) -> str | None:
    return dt.isoformat() + "Z" if dt else None


def _when(ts) -> datetime | None:
    try:
        return _utc_naive(datetime.fromisoformat(str(ts).replace("Z", "+00:00")))
    except (TypeError, ValueError):
        return None


# ---------- upload keys ----------
def issue_token(user_id: str) -> str:
    """A new upload key for one computer. Returns the raw key (shown once; only its hash is kept)."""
    token = "acc_" + secrets.token_urlsafe(32)
    t = db.claude_tokens
    with db.engine().begin() as c:
        db.ensure_user(c, user_id)
        # keys whose command was never run are abandoned: only the newest one is offered now
        c.execute(delete(t).where(t.c.user_id == user_id, t.c.last_used_at.is_(None)))
        c.execute(db.claude_tokens.insert().values(token_hash=_hash(token), user_id=user_id, created_at=db.utcnow()))
    return token


def token_user(token: str | None, machine: str | None = None) -> str | None:
    if not token or not token.startswith("acc_"):
        return None
    t = db.claude_tokens
    with db.engine().begin() as c:
        row = c.execute(select(t.c.user_id).where(t.c.token_hash == _hash(token))).first()
        if not row:
            return None
        values = {"last_used_at": db.utcnow()}
        if machine:
            values["machine"] = str(machine)[:255]
        c.execute(update(t).where(t.c.token_hash == _hash(token)).values(**values))
    return row.user_id


def revoke_token(token: str) -> None:
    with db.engine().begin() as c:
        c.execute(delete(db.claude_tokens).where(db.claude_tokens.c.token_hash == _hash(token)))


def revoke_all(user_id: str) -> int:
    with db.engine().begin() as c:
        return c.execute(delete(db.claude_tokens).where(db.claude_tokens.c.user_id == user_id)).rowcount or 0


def status(user_id: str, lo: datetime | None = None, hi: datetime | None = None) -> dict:
    """Connected computers, last upload, and how many sessions fall in [lo, hi) (UTC-aware or naive UTC)."""
    t, s = db.claude_tokens, db.claude_sessions
    with db.engine().connect() as c:
        keys = c.execute(select(t.c.machine, t.c.created_at, t.c.last_used_at)
                         .where(t.c.user_id == user_id).order_by(t.c.created_at)).all()
        last = c.execute(select(s.c.uploaded_at).where(s.c.user_id == user_id)
                         .order_by(s.c.uploaded_at.desc()).limit(1)).scalar()
        count = None
        if lo and hi:
            count = len(c.execute(select(s.c.session_id).where(
                s.c.user_id == user_id, s.c.last_at >= _utc_naive(lo), s.c.first_at < _utc_naive(hi))).all())
    used = [k for k in keys if k.last_used_at]  # the uploader on that computer has checked in at least once
    return {
        "connected": bool(used),
        "waiting": bool(keys) and not used,  # a key was made, but its command hasn't been run successfully yet
        "computers": [{"machine": k.machine, "connected_at": _iso_z(k.created_at), "last_used_at": _iso_z(k.last_used_at)}
                      for k in used],
        "last_upload_at": _iso_z(last),
        "sessions_today": count,
    }


# ---------- storing uploads ----------
def _clean_events(raw) -> list[dict]:
    out = []
    for e in raw if isinstance(raw, list) else []:
        if not isinstance(e, dict) or e.get("k") not in _KINDS:
            continue
        when = _when(e.get("t"))
        text = str(e.get("x") or "").strip()
        if when and text:
            text = redact(text)  # again on the server, in case an old uploader missed something
            out.append({"t": when.strftime("%Y-%m-%dT%H:%M:%SZ"), "k": e["k"],
                        "x": text if len(text) <= MAX_TEXT else text[:MAX_TEXT] + " [...]"})
    return out


def store_upload(user_id: str, body: dict) -> dict:
    sessions = body.get("sessions") if isinstance(body, dict) else None
    if not isinstance(sessions, list):
        raise ValueError("Expected {sessions: [...]}.")
    if isinstance(body.get("projects"), list):
        import workbench
        workbench.store_projects(user_id, body["projects"])
    if len(sessions) > MAX_SESSIONS:
        raise ValueError(f"At most {MAX_SESSIONS} sessions per upload.")
    machine = str(body.get("machine") or "")[:255] or None
    cutoff = db.utcnow() - timedelta(days=KEEP_DAYS)
    tbl = db.claude_sessions
    stored = 0
    with db.engine().begin() as c:
        db.ensure_user(c, user_id)
        for s in sessions:
            sid = str((s or {}).get("session_id") or "")
            if not _SESSION_ID.match(sid) or is_ignored(s.get("project")):
                continue  # not a session id, or an ignored project (never kept)
            new = _clean_events(s.get("events"))
            if not new:
                continue
            row = c.execute(select(tbl.c.events).where(tbl.c.user_id == user_id, tbl.c.session_id == sid)).first()
            first_new = min(e["t"] for e in new)
            old = [e for e in (json.loads(row.events) if row else []) if e["t"] < first_new]  # keep earlier days
            events = sorted(old + new, key=lambda e: e["t"])
            events = [e for e in events if _when(e["t"]) >= cutoff][-(MAX_EVENTS * 4):]
            if not events:
                continue
            values = {
                "project": str(s.get("project") or "")[:255] or None,
                "branch": str(s.get("branch") or "")[:255] or None,
                "title": redact(str(s.get("title") or ""))[:500] or None,
                "machine": machine,
                "first_at": _when(events[0]["t"]),
                "last_at": _when(events[-1]["t"]),
                "events": json.dumps(events, ensure_ascii=False),
                "uploaded_at": db.utcnow(),
            }
            if row:
                c.execute(update(tbl).where(tbl.c.user_id == user_id, tbl.c.session_id == sid).values(**values))
            else:
                c.execute(tbl.insert().values(user_id=user_id, session_id=sid, **values))
            stored += 1
    return {"stored": stored, "latest": VERSION}


# ---------- the day's sessions for the EOD ----------
def day_sessions(user_id: str, lo: datetime, hi: datetime) -> list[dict]:
    """Sessions with events in [lo, hi), each with only those events."""
    lo_u, hi_u = _utc_naive(lo), _utc_naive(hi)
    tbl = db.claude_sessions
    with db.engine().connect() as c:
        rows = c.execute(select(tbl).where(tbl.c.user_id == user_id, tbl.c.last_at >= lo_u, tbl.c.first_at < hi_u)
                         .order_by(tbl.c.first_at)).all()
    out = []
    for r in rows:
        events = [e for e in json.loads(r.events) if lo_u <= _when(e["t"]) < hi_u]
        if any(e["k"] == "user" for e in events):
            out.append({"session_id": r.session_id, "project": r.project, "branch": r.branch, "title": r.title,
                        "events": events})
    return out


def session_text(s: dict, tz) -> tuple[str, str]:
    """(time range, the session as text for the model), oldest events dropped if it's very long."""
    def local(e):
        return _when(e["t"]).replace(tzinfo=timezone.utc).astimezone(tz)

    label = {"user": "USER", "assistant": "CLAUDE", "tool": "ACTION"}
    lines = [f"[{local(e):%H:%M}] {label[e['k']]}: {e['x']}" for e in s["events"]]
    while len(lines) > 1 and sum(len(x) + 1 for x in lines) > MAX_DAY_CHARS:
        lines.pop(0)
    when = f"{local(s['events'][0]):%H:%M}-{local(s['events'][-1]):%H:%M}"
    head = (f"Project: {s['project'] or 'unknown'}" + (f" (git branch {s['branch']})" if s.get("branch") else "")
            + (f"\nSession title: {s['title']}" if s.get("title") else "") + f"\nTime: {when} IST")
    return when, head + "\n\n" + "\n".join(lines)


SESSION_NOTES_PROMPT = """You read ONE Claude Code session: the user ({user}), a {role} employee, working with an AI
coding assistant on {day}. USER lines are the user's requests, CLAUDE lines the assistant's replies, ACTION lines
what was done (files edited, commands run). Prepare it for the user's EOD (end-of-day) work report.

STEP 1 - decide: is this session the user's WORK?
WORK means building, fixing, testing, deploying, configuring, automating, analysing or documenting something for the
company: code, scripts, dashboards, reports, data pipelines, integrations, tools, infrastructure. NOT WORK: personal
projects or questions unrelated to the company, a session with no real request, or one that only opened and closed.

STEP 2 - reply. The FIRST line of your reply must be exactly one of:
CLASS: NOT WORK - <a few words why>
CLASS: WORK
After "CLASS: NOT WORK" write nothing else.

After "CLASS: WORK", continue in this shape, with no other text:
TOPIC: <project or feature, a few words>
NOTES:
- <one specific fact per line: what the user set out to do, what was built, changed or fixed (name the feature,
  module or file when it helps), problems found and how they were solved, tests or checks run and their result,
  decisions taken, what was delivered or deployed>
- <as many lines as needed, but only what actually happened: a request that was abandoned or failed must be
  described as such, never as done>
NEXT STEPS:
- <work left open at the end of the session, or "none">

Write the notes as facts about the work in plain language a manager understands. Say "the user" for {user}. Do not
mention Claude, the AI assistant, prompts or the session itself: describe the work as the user's. Never include
passwords, keys or tokens even if they appear. Never invent anything."""


def read_day_sessions(user_id: str, llm, lo: datetime, hi: datetime, label: str, role_notes: str = "") -> dict:
    """The day's Claude Code sessions, each turned into EOD notes (same shape as emails and meetings)."""
    from langchain_core.messages import HumanMessage, SystemMessage

    from datetime_tools import TZ

    info = status(user_id)
    if not info["connected"] and not info["last_upload_at"]:  # never checked in (e.g. the command didn't finish)
        return {"status": "not_connected", "sessions": [], "not_work": [], "failed": [], "last_upload_at": None}
    sessions = day_sessions(user_id, lo, hi)

    def one(s: dict) -> dict:
        when, text = session_text(s, TZ)
        title = s.get("title") or s.get("project") or "Claude Code session"
        last_err = None
        for _ in range(2):
            try:
                prompt = SESSION_NOTES_PROMPT.format(user=user_id, role=ROLE, day=label) + role_notes
                notes = llm.invoke([SystemMessage(prompt), HumanMessage(text)]).text.strip()
                return {"title": title, "project": s.get("project"), "time": when, "notes": notes}
            except Exception as e:  # noqa: BLE001
                last_err = e
        return {"title": title, "time": when, "error": str(last_err)}

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        results = list(pool.map(one, sessions))
    work, not_work, failed = [], [], []
    for r in results:
        first = r.get("notes", "").strip().splitlines()[0].upper() if r.get("notes", "").strip() else ""
        if "error" in r:
            failed.append(r["title"])
        elif "NOT WORK" in first or not (first.startswith("CLASS: WORK") or first.startswith("TOPIC:")):
            not_work.append(r["title"])
        else:
            r["notes"] = re.sub(r"^\s*CLASS:\s*WORK\s*\n?", "", r["notes"], flags=re.I).strip()
            work.append(r)
    return {"status": "ok", "sessions": work, "not_work": not_work, "failed": failed,
            "last_upload_at": info["last_upload_at"]}


def main() -> None:
    import argparse
    import sys

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # Windows consoles default to cp1252

    from datetime_tools import TZ

    p = argparse.ArgumentParser(description="Claude Code sessions uploaded for EOD reports.")
    sub = p.add_subparsers(dest="cmd", required=True)
    ps = sub.add_parser("status")
    ps.add_argument("user")
    pw = sub.add_parser("show", help="the text the EOD reads for one day")
    pw.add_argument("user")
    pw.add_argument("day", nargs="?", default=None)
    a = p.parse_args()
    user = a.user.strip().lower()
    day = datetime.fromisoformat(a.day).date() if getattr(a, "day", None) else datetime.now(TZ).date()
    lo = datetime(day.year, day.month, day.day, tzinfo=TZ)
    hi = lo + timedelta(days=1)
    if a.cmd == "status":
        print(json.dumps(status(user, lo, hi), indent=2))
    else:
        for s in day_sessions(user, lo, hi):
            print("=" * 80)
            print(session_text(s, TZ)[1])


if __name__ == "__main__":
    main()
