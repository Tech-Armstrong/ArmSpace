"""GitHub -> Workbench: every pushed commit updates the committer's deliverables on that project.

GitHub calls POST /api/github/webhook on every push (a webhook on the repo or the whole organisation, with the secret
in GITHUB_WEBHOOK_SECRET). For each new commit:
- the project: GITHUB_REPO_PROJECTS ("repo=Project name,..."), else the project whose local folder is this repo
  (each Claude Code uploader reads its folders' GitHub remote), else the same name (case, spaces and punctuation
  ignored, renamed/merged names followed). A repo with no project yet becomes one with the first team member's
  push, unless its project was deleted in the Workbench;
- the deliverables: the project's one list for the whole team; what a commit completes is credited to its author;
- the person: the commit author's email if it is a team member's, else GITHUB_USERS ("github-login-or-email=member
  email,..."), else the pusher's;
- then, once per push for each person and project, the AI compares the commits with that person's open
  deliverables on the project: a deliverable a commit finishes is ticked, one it only works on is marked in progress,
  and a commit that matches none is added as a new deliverable, already ticked.
Each commit is handled once (table github_commits), also when it arrives again in a later push. Merge commits and
commits GitHub marks as not new ("distinct": false) are skipped.

Backend commands:
    python backend/github_sync.py recent        # the last commits handled, with what happened
"""
import hashlib
import hmac
import json
import os
import re
import secrets
import sys
from datetime import datetime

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
    from agent import default_llm

    llm = default_llm()
    try:
        return llm.bind(response_format={"type": "json_object"})
    except Exception:  # noqa: BLE001
        return llm


def decide(open_items: list[dict], commits: list[dict], llm=None) -> dict[str, dict]:
    """{sha: {completes: [ids], works_on: [ids], task: str|None}} for each commit."""
    from langchain_core.messages import HumanMessage, SystemMessage

    ids = {i["id"] for i in open_items}
    payload = {"open_deliverables": [{"id": i["id"], "text": i["text"], "due": i.get("due")} for i in open_items],
               "commits": [{"sha": c["sha"], "message": c["message"][:1500]} for c in commits]}
    reply = (llm or _llm()).invoke([SystemMessage(SYSTEM), HumanMessage(json.dumps(payload, ensure_ascii=False))])
    text = reply.content if isinstance(reply.content, str) else str(reply.content)
    try:
        data = json.loads(re.sub(r"^```(?:json)?|```$", "", text.strip()))
    except ValueError:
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
    results = {}
    with db.engine().begin() as c:
        row = c.execute(select(w.c.key, w.c.deliverables).where(w.c.key == key)).first()
        old = workbench._shared(row.deliverables if row else None)  # the team's one list
        items = [dict(i) for i in old]
        by_id = {i.get("id"): i for i in items}

        def link(item, sha):
            refs = [r for r in item.get("commits") or [] if isinstance(r, dict)]
            if not any(r.get("sha") == short[sha] for r in refs):
                refs.append({"sha": short[sha], "url": urls[sha]})
            item["commits"] = refs[-10:]

        for sha, d in decisions.items():
            done = []
            for i in d["completes"]:
                if i in by_id:
                    by_id[i]["done"], by_id[i]["stage"] = True, None
                    if not by_id[i].get("done_by"):  # completed by whoever made the commit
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
    t = db.github_commits
    with db.engine().connect() as c:
        return {r.sha for r in c.execute(select(t.c.sha).where(t.c.sha.in_(shas))).all()} if shas else set()


def _record(rows: list[dict]) -> None:
    t = db.github_commits
    with db.engine().begin() as c:
        for r in rows:
            if not c.execute(select(t.c.sha).where(t.c.sha == r["sha"])).first():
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
    if not key:  # no project yet: made from the repo once a team member's commit is in this push
        first = next((m for c in commits if c["id"] not in seen and c.get("distinct") is not False
                      and not str(c.get("message") or "").lower().startswith("merge ")
                      and (m := _member(c, payload.get("pusher") or {}, team))), None)
        if first:
            key = _new_project(repo, first)
            if key:
                projects = workbench.board()["projects"]
                log(f"{repo}: new Workbench project {key}")
    for c in commits:
        sha, message = c["id"], str(c.get("message") or "").strip()
        if sha in seen:
            continue
        base = {"sha": sha, "repo": repo[:255], "project_key": key, "message": message[:4000]}
        if c.get("distinct") is False or message.lower().startswith("merge ") or not message:
            records.append({**base, "user_id": None, "status": "skipped", "result": "merge or not a new commit"})
            counts["skipped"] += 1
            continue
        member = _member(c, payload.get("pusher") or {}, team)
        if not key:
            records.append({**base, "user_id": member, "status": "no_project",
                            "result": f"no Workbench project for the repo {repo} (deleted there, or no team member's commit yet)"})
            counts["no_project"] += 1
            continue
        if not member:
            author = (c.get("author") or {})
            records.append({**base, "user_id": None, "status": "no_member",
                            "result": f"author {author.get('email') or author.get('username')} is not on the team"})
            counts["no_member"] += 1
            continue
        groups.setdefault(member, []).append({"sha": sha, "message": message, "url": c.get("url")})
    for member, group in groups.items():
        try:
            row = next((p for p in projects if p["key"] == key), None)
            open_items = [i for i in (row or {}).get("deliverables") or [] if not i.get("done")]  # the team's list
            decisions = decide(open_items, group, llm)
            results = _apply(key, member, decisions, group)
            for c, r in zip(group, results):
                records.append({"sha": c["sha"], "repo": repo[:255], "project_key": key, "user_id": member,
                                "message": c["message"][:4000], "status": "done", "result": r[:2000]})
            counts["done"] += len(group)
            log(f"{repo} -> {key}, {member}: {len(group)} commit(s)")
        except Exception as e:  # noqa: BLE001 - recorded; the push is answered anyway
            for c in group:
                records.append({"sha": c["sha"], "repo": repo[:255], "project_key": key, "user_id": member,
                                "message": c["message"][:4000], "status": "failed", "result": str(e)[:2000]})
            counts["failed"] += len(group)
            log(f"{repo}: failed for {member}: {e}")
    _record([r for r in records if r["status"] != "failed"])  # failed ones are tried again if pushed again
    return counts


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
    print(__doc__)


if __name__ == "__main__":
    main()
