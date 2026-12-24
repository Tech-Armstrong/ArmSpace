"""GitHub -> Workbench: every pushed commit updates the committer's deliverables on that project.

GitHub calls POST /api/github/webhook on every push (a webhook on the repo or the whole organisation, with the secret
in GITHUB_WEBHOOK_SECRET). Repos without a webhook are caught up by import_missed: the live server checks GitHub every
30 minutes, and Sync GitHub in the Workbench does it at once. For each new commit:
- the project: GITHUB_REPO_PROJECTS ("repo=Project name,..."), else the project whose local folder is this repo
  (each Claude Code uploader reads its folders' GitHub remote), else the same name (case, spaces and punctuation
  ignored, renamed/merged names followed). A repo with no project yet becomes one with the first team member's
  push, unless its project was deleted in the Workbench;
- the deliverables: the project's one list for the whole team; what a commit completes is credited to its author;
- the person: commits are made as the team login (techops), so mostly: the team member whose Claude Code work on
  this project (a session event) was nearest to when the commit was made (up to 3 hours before, 20 minutes after),
  else the only person who has worked on the project. A team member's own commit email or GITHUB_USERS ("github-login-or-email=member email")
  wins when there is one. When nobody can be told, the deliverables are still updated, just without a name;
- then, once per push for each person and project, the AI compares the commits with that person's open
  deliverables on the project: a deliverable a commit finishes is ticked, one it only works on is marked in progress,
  and a commit that matches none is added as a new deliverable, already ticked.
Each commit is handled once (table github_commits), also when it arrives again in a later push. Merge commits and
commits GitHub marks as not new ("distinct": false) are skipped.

Backend commands:
    python backend/github_sync.py recent        # the last commits handled, with what happened
    python backend/github_sync.py sync          # Workbench → Sync GitHub: commits no webhook delivered (last 7 days),
                                                # then who made each of the last 30 days' commits
"""
import hashlib
import hmac
import json
import os
import re
import secrets
import sys
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update

import db
import workbench
from datetime_tools import TZ

MAX_COMMITS = 50  # per push
SYSTEM = """You update a software team's task board from their git commits.

You get a team's open deliverables on ONE project (id, text, due date) and the commits one of them just pushed to
that project (sha, message). For each commit decide:
- completes: ids of open deliverables this commit clearly finishes (the commit says it is done, fixed, added,
  shipped). Only when the commit really finishes it; most commits finish nothing.
- works_on: ids of open deliverables this commit is clear progress on but does not finish.
- task: when the commit matches no deliverable (completes and works_on both empty), a short task describing the
  work done, in plain words a manager understands, at most 12 words, no commit jargon (no "feat:", "fix:", "WIP",
  hashes, file names, branch names). Otherwise null.
Several commits may work on the same deliverable. Never invent ids.

Reply with JSON only:
{"commits": [{"sha": "<sha>", "completes": ["<id>"], "works_on": ["<id>"], "task": "<text>" or null}]}"""


# ---------- settings ----------
def secret() -> str:
    return os.getenv("GITHUB_WEBHOOK_SECRET", "").strip()


def _pairs(name: str) -> dict[str, str]:
    out = {}
    for part in os.getenv(name, "").split(","):
        if "=" in part:
            k, v = part.split("=", 1)
            if k.strip() and v.strip():
                out[k.strip().lower()] = v.strip()
    return out


def verify(body: bytes, signature: str | None) -> bool:
    """GitHub's X-Hub-Signature-256 header: HMAC-SHA256 of the raw body with the shared secret."""
    key = secret()
    if not key or not signature or not signature.startswith("sha256="):
        return False
    expected = "sha256=" + hmac.new(key.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature.strip())


# ---------- who and which project ----------
def _member(commit: dict, pusher: dict, team: dict[str, str]) -> str | None:
    """The team member (email) a commit belongs to, None if nobody on the team."""
    users = {k: v.lower() for k, v in _pairs("GITHUB_USERS").items()}
    author = commit.get("author") or {}
    candidates = [author.get("email"), author.get("username"), (commit.get("committer") or {}).get("email"),
                  (commit.get("committer") or {}).get("username"), pusher.get("email"), pusher.get("name")]
    for c in candidates:
        c = str(c or "").strip().lower()
        if not c:
            continue
        if c in team:
            return c
        if users.get(c) in team:
            return users[c]
    name = str(author.get("name") or "").strip().lower()  # last resort: the same display name
    hits = [m for m, n in team.items() if name and n.lower() == name]
    return hits[0] if len(hits) == 1 else None


SESSION_BEFORE = timedelta(hours=3)  # a commit belongs to a Claude Code session that ended at most this long before it
SESSION_AFTER = timedelta(minutes=20)  # ... or started at most this long after it (clocks, a commit made mid-session)


def _commit_time(commit: dict) -> datetime | None:
    """The commit's time as naive UTC (like claude_sessions), from GitHub's ISO timestamp with offset."""
    try:
        t = datetime.fromisoformat(str(commit.get("timestamp") or "").replace("Z", "+00:00"))
    except ValueError:
        return None
    return t.astimezone(timezone.utc).replace(tzinfo=None) if t.tzinfo else t


def _event_times(raw) -> list[datetime]:
    """The times (naive UTC) of a Claude Code session's events: [{t: ISO time, k, x}, ...]."""
    try:
        events = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        return []
    out = []
    for e in events or []:
        try:
            t = datetime.fromisoformat(str(e.get("t") or "").replace("Z", "+00:00"))
        except (ValueError, AttributeError):
            continue
        out.append(t.astimezone(timezone.utc).replace(tzinfo=None) if t.tzinfo else t)
    return out


def _gap(when: datetime, first_at: datetime, last_at: datetime, events) -> timedelta | None:
    """How far a commit is from someone's work in one session: from the session's nearest event (a session can stay
    open for days, so two people's sessions both "going on" says nothing; who was typing right then does). None
    when no event is in the window (at most SESSION_BEFORE before the commit, SESSION_AFTER after it)."""
    times = [t for t in _event_times(events) if when - SESSION_BEFORE <= t <= when + SESSION_AFTER]
    if times:
        return min(abs(t - when) for t in times)
    if _event_times(events):  # events, none near the commit: not this session
        return None
    # no event times kept: the session's span, as before
    return timedelta(0) if first_at - SESSION_AFTER <= when <= last_at else abs(when - last_at)


def _from_sessions(key: str, when: datetime | None, team: dict[str, str], project: dict | None,
                   aliases: dict[str, str] | None = None) -> str | None:
    """Who made a commit that names nobody (everyone commits as the team login): the team member who was working on
    this project in Claude Code closest to when it was made (their nearest session event). Else, if only one person
    has ever worked on the project in Claude Code, them. None when it can't be told."""
    if when is not None and team:
        s = db.claude_sessions
        aliases = workbench._aliases() if aliases is None else aliases
        with db.engine().connect() as c:
            rows = c.execute(select(s.c.user_id, s.c.project, s.c.first_at, s.c.last_at, s.c.events).where(
                s.c.user_id.in_(list(team)), s.c.last_at >= when - SESSION_BEFORE,
                s.c.first_at <= when + SESSION_AFTER)).all()
        best = None
        mine = project if project and project.get("key") == key else {"key": key}
        for r in rows:
            if not workbench.in_project(r.project, mine, aliases):
                continue
            gap = _gap(when, r.first_at, r.last_at, r.events)
            if gap is not None and (best is None or gap < best[0]):
                best = (gap, r.user_id)
        if best:
            return best[1]
    workers = [m["id"] for m in (project or {}).get("members") or [] if m.get("sessions") and m["id"] in team]
    return workers[0] if len(workers) == 1 else None


def _project(repo: str, projects: list[dict]) -> str | None:
    """The Workbench project key for a repo ("owner/name"), None if the board has none:
    1. GITHUB_REPO_PROJECTS, 2. the project whose local folder is this repo (the uploaders read each folder's GitHub
    remote), 3. the same name (folder, project name or a renamed/merged name)."""
    mapped = {k: v for k, v in _pairs("GITHUB_REPO_PROJECTS").items()}
    short = repo.split("/")[-1]
    if not mapped.get(repo.lower()) and not mapped.get(short.lower()):
        hits = [p["key"] for p in projects if repo.lower() in {r.lower() for r in p.get("repos") or []}]
        if hits:
            return hits[0]
    name = mapped.get(repo.lower()) or mapped.get(short.lower()) or short
    aliases = workbench._aliases()
    want = workbench._resolve(workbench._key(name), aliases)
    for p in projects:
        if p["key"] == want or want in {workbench._key(f) for f in p.get("folders") or []} \
                or workbench._key(p["name"]) == want:
            return p["key"]
    return None


def _new_project(repo: str, by: str) -> str | None:
    """A repo with pushes but no project yet: becomes a Workbench project named after it (In progress). None when a
    project of that name was deleted in the Workbench: a deleted project stays deleted."""
    name = repo.split("/")[-1]
    key = workbench._key(name)
    w, t = db.workbench_projects, db.github_commits
    with db.engine().connect() as c:
        row = c.execute(select(w.c.hidden_at).where(w.c.key == key)).first()
        # this repo's commits went to a project before, and it's gone now: someone deleted it in the Workbench
        before = c.execute(select(t.c.sha).where(t.c.repo == repo[:255], t.c.status == "done",
                                                  t.c.project_key.is_not(None)).limit(1)).first()
    if (row and row.hidden_at) or before:
        return None
    try:
        return workbench.add_project(by, {"name": name, "status": "In progress",
                                          "description": f"GitHub repo {repo}"})["key"]
    except ValueError:  # made meanwhile (another push), or excluded from the Workbench
        return _project(repo, workbench.board()["projects"])


# ---------- the AI ----------
def _llm():
    from agent import default_llm, json_mode

    return json_mode(default_llm())  # OpenAI's JSON mode; Claude is asked for JSON in the prompt


def decide(open_items: list[dict], commits: list[dict], llm=None) -> dict[str, dict]:
    """{sha: {completes: [ids], works_on: [ids], task: str|None}} for each commit."""
    from langchain_core.messages import HumanMessage, SystemMessage

    ids = {i["id"] for i in open_items}
    payload = {"open_deliverables": [{"id": i["id"], "text": i["text"], "due": i.get("due")} for i in open_items],
               "commits": [{"sha": c["sha"], "message": c["message"][:1500]} for c in commits]}
    reply = (llm or _llm()).invoke([SystemMessage(SYSTEM), HumanMessage(json.dumps(payload, ensure_ascii=False))])
    from agent import json_object

    try:  # .text: only the reply's text (Claude's content is a list of thinking and text blocks)
        data = json_object(reply.text)
    except ValueError:
        data = {}
    if not isinstance(data, dict):
        data = {}
    out = {}
    for c in data.get("commits") or []:
        if not isinstance(c, dict) or c.get("sha") not in {x["sha"] for x in commits}:
            continue
        done = [i for i in c.get("completes") or [] if i in ids]
        work = [i for i in c.get("works_on") or [] if i in ids and i not in done]
        task = str(c.get("task") or "").strip()[:300] or None
        out[c["sha"]] = {"completes": done, "works_on": work, "task": None if done or work else task}
    for c in commits:  # anything the AI left out: added as done work, from the commit's first line
        out.setdefault(c["sha"], {"completes": [], "works_on": [], "task": None})
        if not out[c["sha"]]["completes"] and not out[c["sha"]]["works_on"] and not out[c["sha"]]["task"]:
            out[c["sha"]]["task"] = _first_line(c["message"])
    return out


_TRAILER = re.compile(r"^\s*(co-authored-by|signed-off-by|reviewed-by|change-id|generated with)\b.*$", re.I | re.M)


def note(message: str) -> str:
    """A commit message as a task description (Sprints, CEO dashboard): its own words, without git trailers
    (Co-Authored-By, Signed-off-by, ...), blank lines squeezed, at most 600 characters."""
    text = _TRAILER.sub("", message or "")
    text = re.sub(r"\n{3,}", "\n\n", re.sub(r"[ \t]+\n", "\n", text)).strip()
    return text if len(text) <= 600 else text[:597].rstrip() + "…"


def _first_line(message: str) -> str:
    line = (message or "").strip().splitlines()[0] if (message or "").strip() else "Code changes"
    line = re.sub(r"^(feat|fix|chore|refactor|docs|style|test|perf|build|ci)(\([^)]*\))?!?:\s*", "", line, flags=re.I)
    return (line[:1].upper() + line[1:])[:300] or "Code changes"


# ---------- writing to the Workbench ----------
def _apply(key: str, member: str, decisions: dict[str, dict], commits: list[dict]) -> list[str]:
    """Write the decisions into the member's deliverables on the project, in one transaction. Returns a line per
    commit saying what happened."""
    w = db.workbench_projects
    today = datetime.now(TZ).date().isoformat()
    short = {c["sha"]: c["sha"][:7] for c in commits}
    urls = {c["sha"]: c.get("url") for c in commits}
    notes = {c["sha"]: note(c["message"]) for c in commits}
    results = {}
    with db.engine().begin() as c:
        row = c.execute(select(w.c.key, w.c.deliverables).where(w.c.key == key)).first()
        old = workbench._shared(row.deliverables if row else None)  # the team's one list
        items = [dict(i) for i in old]
        by_id = {i.get("id"): i for i in items}

        def link(item, sha):
            refs = [r for r in item.get("commits") or [] if isinstance(r, dict)]
            if not any(r.get("sha") == short[sha] for r in refs):
                refs.append({"sha": short[sha], "url": urls[sha], "message": notes[sha], "at": today})
            item["commits"] = refs[-10:]

        for sha, d in decisions.items():
            done = []
            for i in d["completes"]:
                if i in by_id:
                    by_id[i]["done"], by_id[i]["stage"] = True, None
                    if not by_id[i].get("done_by"):  # completed by whoever made the commit (None: not known)
                        by_id[i]["done_by"], by_id[i]["done_at"] = member, today
                    link(by_id[i], sha)
                    done.append(by_id[i]["text"])
            prog = []
            for i in d["works_on"]:
                if i in by_id and not by_id[i].get("done"):
                    by_id[i]["stage"] = "progress"
                    link(by_id[i], sha)
                    prog.append(by_id[i]["text"])
            if d["task"] and not done and not prog:
                item = {"id": secrets.token_hex(6), "text": d["task"], "done": True, "due": None, "stage": None,
                        "source": "github", "owner": member, "done_by": member, "done_at": today}
                link(item, sha)
                items.append(item)
                by_id[item["id"]] = item
                results[sha] = f"added as done: {d['task']}"
            else:
                results[sha] = "; ".join(filter(None, [f"ticked: {', '.join(done)}" if done else "",
                                                       f"in progress: {', '.join(prog)}" if prog else ""]))
        value = workbench._dump_shared(workbench._stamp(old, items, today)[:workbench.MAX_ITEMS])
        if row:
            c.execute(update(w).where(w.c.key == key).values(deliverables=value, updated_by=member,
                                                             updated_at=db.utcnow()))
        else:
            c.execute(w.insert().values(key=key, deliverables=value, updated_by=member, updated_at=db.utcnow()))
    return [results.get(c["sha"], "") for c in commits]


def _seen(shas: list[str]) -> set[str]:
    """Commits already handled for good (done, or skipped as a merge). One that found no project or no person, or
    failed, is tried again when GitHub delivers it again (e.g. Redeliver after a fix)."""
    t = db.github_commits
    with db.engine().connect() as c:
        return {r.sha for r in c.execute(select(t.c.sha).where(
            t.c.sha.in_(shas), t.c.status.in_(("done", "skipped")))).all()} if shas else set()


def _record(rows: list[dict]) -> None:
    t = db.github_commits
    with db.engine().begin() as c:
        for r in rows:
            if c.execute(select(t.c.sha).where(t.c.sha == r["sha"])).first():  # tried before: this is the newer try
                c.execute(update(t).where(t.c.sha == r["sha"]).values(**r, created_at=db.utcnow()))
            else:
                c.execute(t.insert().values(**r, created_at=db.utcnow()))


# ---------- a push ----------
def handle_push(payload: dict, llm=None, log=print) -> dict:
    """Process one push event. Returns {done, skipped, no_project, no_member, failed} counts."""
    repo = str((payload.get("repository") or {}).get("full_name") or (payload.get("repository") or {}).get("name") or "")
    counts = {"done": 0, "skipped": 0, "no_project": 0, "no_member": 0, "failed": 0}
    commits = [c for c in payload.get("commits") or [] if isinstance(c, dict) and c.get("id")][:MAX_COMMITS]
    if not repo or not commits:
        return counts
    seen = _seen([c["id"] for c in commits])
    team = {m["id"]: m["name"] for m in workbench.team()}
    projects = workbench.board()["projects"]
    key = _project(repo, projects)
    groups, records = {}, []
    fresh = [c for c in commits if c["id"] not in seen and c.get("distinct") is not False
             and str(c.get("message") or "").strip() and not str(c.get("message")).lower().startswith("merge ")]
    if not key and fresh:  # no project yet: made from the repo (by whoever is known, else the team login)
        from auth import shared_logins

        by = next((m for c in fresh if (m := _member(c, payload.get("pusher") or {}, team))), None) \
            or (shared_logins() or [None])[0] or next(iter(team), None)
        if by:
            key = _new_project(repo, by)
            if key:
                projects = workbench.board()["projects"]
                log(f"{repo}: new Workbench project {key}")
    project = next((p for p in projects if p["key"] == key), None)
    aliases = workbench._aliases() if key and fresh else {}
    for c in commits:
        sha, message = c["id"], str(c.get("message") or "").strip()
        if sha in seen:
            continue
        base = {"sha": sha, "repo": repo[:255], "project_key": key, "message": message[:4000]}
        if c.get("distinct") is False or message.lower().startswith("merge ") or not message:
            records.append({**base, "user_id": None, "status": "skipped", "result": "merge or not a new commit"})
            counts["skipped"] += 1
            continue
        if not key:
            records.append({**base, "user_id": None, "status": "no_project",
                            "result": f"no Workbench project for the repo {repo} (deleted there, or no team member's commit yet)"})
            counts["no_project"] += 1
            continue
        # who: a team member's own commit email / GITHUB_USERS, else (the team login) whose Claude Code session on
        # this project it was made in. Nobody known: the deliverables are still updated, just without a name.
        member = _member(c, payload.get("pusher") or {}, team) or _from_sessions(key, _commit_time(c), team, project, aliases)
        if not member:
            counts["no_member"] += 1
        groups.setdefault(member, []).append({"sha": sha, "message": message, "url": c.get("url")})
    decisions, error = {}, None
    if groups:  # one AI call for the whole push, whoever made each commit
        open_items = [i for i in (project or {}).get("deliverables") or [] if not i.get("done")]  # the team's list
        try:
            decisions = decide(open_items, [c for g in groups.values() for c in g], llm)
        except Exception as e:  # noqa: BLE001 - every commit of the push is recorded as failed below
            error = e
    for member, group in groups.items():
        try:
            if error is not None:
                raise error
            results = _apply(key, member, {c["sha"]: decisions[c["sha"]] for c in group}, group)
            for c, r in zip(group, results):
                records.append({"sha": c["sha"], "repo": repo[:255], "project_key": key, "user_id": member,
                                "message": c["message"][:4000], "status": "done", "result": r[:2000]})
            counts["done"] += len(group)
            log(f"{repo} -> {key}, {member or 'nobody known'}: {len(group)} commit(s)")
        except Exception as e:  # noqa: BLE001 - recorded; the push is answered anyway
            for c in group:
                records.append({"sha": c["sha"], "repo": repo[:255], "project_key": key, "user_id": member,
                                "message": c["message"][:4000], "status": "failed", "result": str(e)[:2000]})
            counts["failed"] += len(group)
            log(f"{repo}: failed for {member}: {e}")
    _record([r for r in records if r["status"] != "failed"])  # failed ones are tried again if pushed again
    return counts


# ---------- Sync: work out again who made each commit ----------
SYNC_DAYS = 30  # commits handled in the last this many days
SYNC_MAX = 200


def _as_push(data: dict) -> dict:
    """A commit from GitHub's REST API in the shape the push webhook gives it (id, author, committer, timestamp)."""
    info = data.get("commit") or {}

    def who(part):
        login = data.get(part) if isinstance(data.get(part), dict) else {}
        return {"email": (info.get(part) or {}).get("email"), "name": (info.get(part) or {}).get("name"),
                "username": login.get("login")}

    return {"id": data.get("sha"), "author": who("author"), "committer": who("committer"),
            "timestamp": (info.get("author") or {}).get("date") or (info.get("committer") or {}).get("date"),
            "message": info.get("message") or "", "url": data.get("html_url"),
            "merge": len(data.get("parents") or []) > 1}


def _github_commits(repo: str, since: datetime) -> dict[str, dict]:
    """{sha: commit} for a repo's commits since a time, read from GitHub (one call per 100 commits, so the sync stays
    well inside GitHub's limit without a token). Empty if unreadable (a private repo without GITHUB_TOKEN, ...)."""
    import github_repos

    out = {}
    try:
        for page in (1, 2, 3):
            data, _ = github_repos._get(f"/repos/{repo}/commits?since={since.strftime('%Y-%m-%dT%H:%M:%SZ')}"
                                        f"&per_page=100&page={page}")
            for d in data if isinstance(data, list) else []:
                if isinstance(d, dict) and d.get("sha"):
                    out[d["sha"]] = _as_push(d)
            if not isinstance(data, list) or len(data) < 100:
                break
    except Exception:  # noqa: BLE001 - what was read is kept
        pass
    return out


def _rename(items: list[dict], short: str, old: str | None, new: str) -> bool:
    """Credit what one commit did on the deliverables to `new` instead of `old`. True if anything changed."""
    changed = False
    for i in items:
        if not any(isinstance(r, dict) and r.get("sha") == short for r in i.get("commits") or []):
            continue
        if i.get("source") == "github" and i.get("owner") in (old, None):
            i["owner"], changed = new, True
        if i.get("done") and i.get("done_by") in (old, None) and i.get("done_by") != new:
            i["done_by"], changed = new, True
    return changed


def resync(log=print) -> dict:
    """Work out again who made each commit of the last SYNC_DAYS days (its author and time from GitHub, then whose
    Claude Code work was nearest to it) and move the credit on the Workbench to them where it was wrong or missing.
    Returns {checked, changed, unread}."""
    t, w = db.github_commits, db.workbench_projects
    since = db.utcnow() - timedelta(days=SYNC_DAYS)
    with db.engine().connect() as c:
        rows = c.execute(select(t.c.sha, t.c.repo, t.c.project_key, t.c.user_id, t.c.created_at).where(
            t.c.status == "done", t.c.project_key.is_not(None), t.c.created_at >= since)
            .order_by(t.c.created_at.desc()).limit(SYNC_MAX)).all()
    team = {m["id"]: m["name"] for m in workbench.team()}
    projects = {p["key"]: p for p in workbench.board()["projects"]}
    aliases = workbench._aliases()
    counts = {"checked": 0, "changed": 0, "unread": 0}
    moves = []  # (sha, project key, old, new)
    read = {repo: _github_commits(repo, since - timedelta(days=SYNC_DAYS)) for repo in {r.repo for r in rows}}
    for r in rows:
        counts["checked"] += 1
        commit = read.get(r.repo, {}).get(r.sha)
        if commit is None:
            counts["unread"] += 1
            commit = {"id": r.sha, "timestamp": r.created_at.isoformat() + "Z"}  # pushed then: near enough
        who = _member(commit, {}, team) or _from_sessions(r.project_key, _commit_time(commit), team,
                                                           projects.get(r.project_key), aliases)
        if who and who != r.user_id:
            moves.append((r.sha, r.project_key, r.user_id, who))
    with db.engine().begin() as c:
        for key in {m[1] for m in moves}:
            row = c.execute(select(w.c.deliverables).where(w.c.key == key)).first()
            items = [dict(i) for i in workbench._shared(row.deliverables if row else None)]
            touched = False
            for sha, k, old, new in moves:
                if k == key:
                    touched = _rename(items, sha[:7], old, new) or touched
            if row and touched:
                c.execute(update(w).where(w.c.key == key).values(deliverables=workbench._dump_shared(items),
                                                                 updated_at=db.utcnow()))
        for sha, key, old, new in moves:
            c.execute(update(t).where(t.c.sha == sha).values(user_id=new))
            counts["changed"] += 1
            log(f"{sha[:7]} ({key}): {old or 'nobody'} -> {new}")
    return counts


# ---------- commits the webhook never delivered ----------
IMPORT_DAYS = 7  # Sync GitHub / the server's own check read commits pushed in the last this many days
_last_import: datetime | None = None  # when this server last checked (repos not pushed since are not opened)


def import_missed(days: int = IMPORT_DAYS, every_repo: bool = False, llm=None, log=print) -> dict:
    """Commits on the team's GitHub repos that never reached the webhook (a repo without one: GitHub user accounts
    have no account-wide webhook, so each repo needs its own) are read from GitHub and handled exactly as a push.
    Only repos pushed since the last check are opened (every_repo: all pushed in the last `days`), and commits
    already handled are skipped, so a check costs a call or two to GitHub when nothing changed.
    Returns {repos, done, skipped, no_project, no_member, failed}."""
    global _last_import
    import github_repos

    now = db.utcnow()
    since = now - timedelta(days=days)
    cutoff = since if every_repo or _last_import is None else max(since, _last_import - timedelta(minutes=15))
    totals = {"repos": 0, "done": 0, "skipped": 0, "no_project": 0, "no_member": 0, "failed": 0}
    for r in github_repos.repos(force=True) or []:
        try:
            pushed = datetime.fromisoformat(str(r.get("pushed_at") or "").replace("Z", "+00:00"))
        except ValueError:
            continue
        if pushed.astimezone(timezone.utc).replace(tzinfo=None) < cutoff:
            continue
        repo = r["full_name"]
        found = _github_commits(repo, since)
        seen = _seen(list(found))
        fresh = sorted((c for sha, c in found.items() if sha not in seen), key=lambda c: c.get("timestamp") or "")
        if not fresh:
            continue
        totals["repos"] += 1
        for i in range(0, len(fresh), MAX_COMMITS):
            batch = [{**c, "distinct": not c.get("merge")} for c in fresh[i:i + MAX_COMMITS]]
            got = handle_push({"repository": {"full_name": repo}, "commits": batch, "pusher": {}}, llm, log)
            for k, v in got.items():
                totals[k] += v
        log(f"{repo}: {len(fresh)} commit(s) not delivered by a webhook, handled now")
    _last_import = now
    return totals


def recent(limit: int = 30) -> list[dict]:
    t = db.github_commits
    with db.engine().connect() as c:
        rows = c.execute(select(t).order_by(t.c.created_at.desc()).limit(limit)).all()
    return [{"sha": r.sha[:7], "repo": r.repo, "project": r.project_key, "who": r.user_id, "status": r.status,
             "result": r.result, "message": (r.message or "").splitlines()[0][:80] if r.message else "",
             "at": r.created_at.isoformat() + "Z"} for r in rows]


def main() -> None:
    db.engine()
    if len(sys.argv) > 1 and sys.argv[1] == "recent":
        for r in recent():
            print(f"{r['at'][:16]}  {r['repo']}  {r['sha']}  {r['status']:<10}  {r['who'] or '-'}  {r['message']}  -> {r['result']}")
        return
    if len(sys.argv) > 1 and sys.argv[1] == "sync":
        print(import_missed(every_repo=True))
        print(resync())
        return
    print(__doc__)


if __name__ == "__main__":
    main()
