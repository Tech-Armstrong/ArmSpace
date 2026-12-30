"""Workbench: the Tech & Automation team's shared project board, built from everyone's Claude Code projects.

Who is on the team: everyone whose role is Tech & Automation, plus the emails in WORKBENCH_TEAM and TECH_TEAM_EMAILS
(.env, comma separated) whatever role their account has. Each of them connects their own Claude Code (Workbench or EOD rail ->
Claude Code -> Connect), and the uploader (armspace_claude_sync.py, version 2+) sends their project list with every
sync: folder, project name, first and last activity, number of sessions. It sends only names, dates and a short description from the README, nothing
from inside the sessions. Each person's list is kept in `claude_projects`.

A project is matched across people by its name (the project folder's name; case, spaces and punctuation ignored, see
_key), because the same repo sits in different folders on different computers. When the names differ more than that,
someone renames one project to the other's name and merges them: the old name is kept as an alias (`merged_into`). For each project the board shows:
- start date: the earliest first activity of anyone on the team (India date), unless someone sets it;
- status: one of STATUSES (the board columns). Until someone sets it: "In progress" if anyone worked on it in the
  last 14 days, else "On hold";
- description: from the project's README (sent by the uploader), unless someone writes one;
- deliverables (with due dates): ONE list per project for the whole team. Anyone can add, edit or tick one; a
  ticked deliverable shows who ticked it (done_by); GitHub commits tick them too (github_sync.py), with no name
  until someone picks who did it ("Who did this?": a team member or Other, set_credit). Each member also has an
  agenda (a to-do list) on it;
- members: every team member, with their first and last activity on it.
What each person sees: a team member sees only their own progress: the deliverables credited to them, plus the
GitHub ones that have no name yet (so they can claim theirs), and only themselves among the members. Everyone else
who can open the Workbench (the team login, leadership) sees the whole team.
Choices made in the Workbench (name, status, start date) are shared by the whole team (`workbench_projects`), and so
is each project's architecture diagram (see architecture.py).
Projects seen only in uploaded sessions (people on uploader version 1) are shown too.

Backend commands:
    python backend/workbench.py team
    python backend/workbench.py show
"""
import json
import os
import re
import secrets
import sys
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import or_, select, update

import architecture
import db
from armspace_claude_sync import is_ignored
from datetime_tools import TZ

ROLE = "Tech & Automation"
OTHER = "other"  # "Who did this?" -> Other: someone outside the team list (credited to nobody on the team)
STATUSES = ["Planned", "In progress", "On hold", "Done"]
ACTIVE_DAYS = 14
MAX_ITEMS = 200


def _when(ts) -> datetime | None:
    try:
        dt = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return dt.astimezone(timezone.utc).replace(tzinfo=None) if dt.tzinfo else dt


def _local_date(utc_naive: datetime | None) -> date | None:
    return utc_naive.replace(tzinfo=timezone.utc).astimezone(TZ).date() if utc_naive else None


def _iso_z(dt: datetime | None) -> str | None:
    return dt.isoformat() + "Z" if dt else None


def _date_str(d: date | None) -> str | None:
    return d.isoformat() if d else None


def _key(name: str) -> str:
    """How projects are matched: letters and digits only, case ignored, so historical-mf, historical_mf and
    "Historical MF" are one project."""
    low = (name or "").strip().lower()
    return (re.sub(r"[\W_]+", "", low) or low)[:255]


def _resolve(key: str, aliases: dict[str, str]) -> str:
    """Follow renames and merges (key -> merged_into) to the project's key now."""
    seen = set()
    while key in aliases and key not in seen:
        seen.add(key)
        key = aliases[key]
    return key


_migrated = False


def _migrate_keys() -> None:
    """Once per process: rows saved under the old keys (lower case only) move to the new ones. When two old keys
    become one, their lists are put together."""
    global _migrated
    if _migrated:
        return
    w = db.workbench_projects
    with db.engine().begin() as c:
        rows = {r.key: r for r in c.execute(select(w)).all()}
        for old, r in rows.items():
            new = _key(old)
            if new == old:
                continue
            target = c.execute(select(w).where(w.c.key == new)).first()
            if target is None:
                c.execute(update(w).where(w.c.key == old).values(key=new))
            else:
                c.execute(update(w).where(w.c.key == new).values(**_combined(target, r)))
                c.execute(w.delete().where(w.c.key == old))
        for r in c.execute(select(w.c.key, w.c.merged_into).where(w.c.merged_into.is_not(None))).all():
            if _key(r.merged_into) != r.merged_into:
                c.execute(update(w).where(w.c.key == r.key).values(merged_into=_key(r.merged_into)))
    _migrated = True


_purged = False


def _purge_ignored() -> None:
    """Once per process: drop everything already kept for IGNORED_PROJECTS (project lists, sessions, Workbench
    entries), from before they were ignored."""
    global _purged
    if _purged:
        return
    p, s, w = db.claude_projects, db.claude_sessions, db.workbench_projects
    with db.engine().begin() as c:
        for r in c.execute(select(p.c.user_id, p.c.key, p.c.name)).all():
            if is_ignored(r.key, r.name):
                c.execute(p.delete().where(p.c.user_id == r.user_id, p.c.key == r.key))
        for r in c.execute(select(s.c.user_id, s.c.session_id, s.c.project)).all():
            if is_ignored(r.project):
                c.execute(s.delete().where(s.c.user_id == r.user_id, s.c.session_id == r.session_id))
        for r in c.execute(select(w.c.key, w.c.display_name)).all():
            if is_ignored(r.key, r.display_name):
                c.execute(w.delete().where(w.c.key == r.key))
    _purged = True


def _combined(target, source) -> dict:
    """Values for `target` after `source` is merged into it: everyone's lists put together, and the name, status,
    start date and description kept from the target where it has them."""
    values = {}
    a, b = _shared(getattr(target, "deliverables", None)), _shared(getattr(source, "deliverables", None))
    if b:
        have = {i.get("id") for i in a}
        values["deliverables"] = _dump_shared(a + [i for i in b if i.get("id") not in have])
    for field in ("agenda",):
        a, b = _by_member(getattr(target, field, None)), _by_member(getattr(source, field, None))
        if not b:
            continue
        for member, items in b.items():
            have = {i.get("id") for i in a.get(member, [])}
            a[member] = a.get(member, []) + [i for i in items if i.get("id") not in have]
        values[field] = json.dumps(a, ensure_ascii=False)
    for field in ("status", "start_date", "description", "architecture"):
        if getattr(target, field, None) is None and getattr(source, field, None) is not None:
            values[field] = getattr(source, field)
    return values


# ---------- team ----------
def _extra_members() -> list[str]:
    """WORKBENCH_TEAM plus TECH_TEAM_EMAILS: on the team whatever role their account has."""
    from auth import team_emails
    listed = [e.strip().lower() for e in os.getenv("WORKBENCH_TEAM", "").split(",") if e.strip()]
    return list(dict.fromkeys(listed + [e.lower() for e in team_emails()]))


def _name_for(user_id: str, display_name: str | None) -> str:
    if display_name and display_name.strip():
        return display_name.strip()
    first = user_id.split("@")[0].split(".")[0].split("_")[0]
    return first[:1].upper() + first[1:]


def team() -> list[dict]:
    """[{id, name}] for everyone on the team: the TECH_TEAM_EMAILS people in that order, then the rest by name."""
    u = db.users
    extra = _extra_members()
    with db.engine().connect() as c:
        rows = c.execute(select(u.c.id, u.c.display_name).where(
            or_(u.c.role == ROLE, u.c.id.in_(extra)) if extra else u.c.role == ROLE)).all()
    found = {r.id: _name_for(r.id, r.display_name) for r in rows}
    for e in extra:  # listed but never signed in yet
        found.setdefault(e, _name_for(e, None))
    from auth import shared_logins, team_emails
    for login in shared_logins():  # the team's sign-in address (techops@…) is not a person: its people are listed
        found.pop(login, None)
    order = {e: i for i, e in enumerate(team_emails())}
    return sorted(({"id": k, "name": v} for k, v in found.items()),
                  key=lambda m: (order.get(m["id"].lower(), len(order)), m["name"].lower()))


def is_member(user_id: str | None) -> bool:
    if not user_id:
        return False
    if user_id.lower() in _extra_members():
        return True
    from auth import get_role
    return get_role(user_id) == ROLE


# ---------- uploads ----------
def store_projects(user_id: str, projects: list) -> int:
    """Save one person's project list from their uploader. Returns how many were saved."""
    t = db.claude_projects
    now = db.utcnow()
    saved = 0
    with db.engine().begin() as c:
        db.ensure_user(c, user_id)
        existing = {r.key: r for r in c.execute(select(t).where(t.c.user_id == user_id)).all()}
        for p in projects[:500]:
            if not isinstance(p, dict):
                continue
            key = str(p.get("key") or "").strip()[:255]
            if not key:
                continue
            name = str(p.get("name") or key).strip()[:255] or key
            if is_ignored(key, name):
                continue  # never kept (IGNORED_PROJECTS)
            first = _local_date(_when(p.get("first_at")))
            last = _when(p.get("last_at"))
            try:
                sessions = max(0, int(p.get("sessions") or 0))
            except (TypeError, ValueError):
                sessions = 0
            desc = str(p.get("description") or "").strip()[:600] or None
            repo = str(p.get("repo") or "").strip()
            repo = repo[:255] if re.fullmatch(r"[\w.-]+/[\w.-]+", repo) else None
            row = existing.get(key)
            if row is None:
                c.execute(t.insert().values(user_id=user_id, key=key, name=name, start_date=first or _local_date(last),
                                            last_active=last, sessions=sessions, description=desc, repo=repo,
                                            updated_at=now))
            else:
                values = {"name": name, "sessions": sessions, "updated_at": now}
                if repo:
                    values["repo"] = repo
                if desc:
                    values["description"] = desc
                if last and (row.last_active is None or last > row.last_active):
                    values["last_active"] = last
                if first and (row.start_date is None or first < row.start_date):
                    values["start_date"] = first  # the first activity only moves earlier
                c.execute(update(t).where(t.c.user_id == user_id, t.c.key == key).values(**values))
            saved += 1
    return saved


# ---------- the board ----------
def own_view(viewer: str | None, members: list[dict] | None = None) -> bool:
    """True when `viewer` sees only their own progress: a person on the team (not the team login, not leadership)."""
    ids = {m["id"] for m in (team() if members is None else members)}
    return bool(viewer) and viewer.lower() in ids


def visible(item: dict, viewer: str) -> bool:
    """In a team member's own view: credited to them, or a GitHub deliverable nobody has named yet."""
    who = _credited(item)
    return who == viewer or (who is None and bool(item.get("commits")))


def board(viewer: str | None = None) -> dict:
    """The team's projects: {statuses, team, credit_options, projects: [{key, name, folder, start_date, status,
    members, ...}]}. A team member (own_view) gets only their own progress; anyone else, the whole team."""
    _migrate_keys()
    _purge_ignored()
    members = team()
    mine = viewer.lower() if own_view(viewer, members) else None
    ids = [m["id"] for m in members]
    p, s, w, tok = db.claude_projects, db.claude_sessions, db.workbench_projects, db.claude_tokens
    with db.engine().connect() as c:
        prows = c.execute(select(p).where(p.c.user_id.in_(ids))).all() if ids else []
        srows = c.execute(select(s.c.user_id, s.c.project, s.c.first_at, s.c.last_at).where(s.c.user_id.in_(ids)).order_by(s.c.last_at.desc())).all() if ids else []
        rows = c.execute(select(w)).all()
        connected = {r.user_id for r in c.execute(select(tok.c.user_id).where(
            tok.c.user_id.in_(ids), tok.c.last_used_at.is_not(None))).all()} if ids else set()

    aliases = {r.key: r.merged_into for r in rows if r.merged_into}  # renamed or merged: other names, same project
    choices = {r.key: r for r in rows if not r.merged_into}

    def key_of(name):
        return _resolve(_key(name), aliases)

    # per project (see _key) -> per member -> what we know
    proj = defaultdict(lambda: {"names": [], "repos": set(), "desc": None, "desc_at": None, "members": defaultdict(lambda: {
        "sessions": 0, "first": None, "last": None, "uploaded": 0})})
    prows = [r for r in prows if not is_ignored(r.key, r.name)]
    srows = [r for r in srows if not is_ignored(r.project)]
    for r in prows:
        e = proj[key_of(r.name)]
        e["names"].append(r.name)
        if r.repo:
            e["repos"].add(r.repo)
        if r.description and (e["desc_at"] is None or (r.updated_at and r.updated_at > e["desc_at"])):
            e["desc"], e["desc_at"] = r.description, r.updated_at
        m = e["members"][r.user_id]
        m["sessions"] += r.sessions or 0
        m["first"] = min(filter(None, [m["first"], r.start_date]), default=None)
        if r.last_active and (m["last"] is None or r.last_active > m["last"]):
            m["last"] = r.last_active
    for r in srows:
        if not r.project:
            continue
        e = proj[key_of(r.project)]
        e["names"].append(r.project)
        m = e["members"][r.user_id]
        m["uploaded"] += 1
        first = _local_date(r.first_at)
        m["first"] = min(filter(None, [m["first"], first]), default=None)
        if r.last_at and (m["last"] is None or r.last_at > m["last"]):
            m["last"] = r.last_at

    for key in choices:  # projects added by hand in the Workbench (no Claude Code work on them yet)
        proj[key]
    _join_same_repo(proj, prows, srows, key_of)
    # The projects are the team's GitHub repos (github_repos.py). Claude Code work in a local folder counts towards
    # the repo it belongs to (its git remote, else the same name); a folder with no repo is not a project of its own.
    # GitHub never reached: the projects people worked on, as before.
    import github_repos

    listed = github_repos.repos()
    on_github = set()
    if listed is not None:
        by_repo = {r.lower(): k for k, e in proj.items() for r in e["repos"] if r}
        for r in listed:
            if is_ignored(r["name"]):
                continue
            k = by_repo.get(r["full_name"].lower()) or key_of(r["name"])
            if not k:
                continue
            e = proj[k]
            e["repos"].add(r["full_name"])
            e.setdefault("github", r)  # newest push first: the repo that names the project
            on_github.add(k)
    now = db.utcnow()
    names = {t["id"]: t["name"] for t in members}
    out = []
    for key, e in proj.items():
        if not key:
            continue
        mem = e["members"]
        for m in mem.values():
            m["sessions"] = max(m["sessions"], m["uploaded"])  # version-1 uploaders send no project list
        gh = e.get("github")
        choice = choices.get(key)
        # GitHub answered: only its repos are projects, plus projects someone added by hand with "Add project"
        # (they have a display name). A local folder, or a row made only by saving deliverables or settings under
        # a name with no repo, is not shown.
        if listed is not None and not gh and (e["names"] or not (choice is not None and choice.display_name)):
            continue
        first = min((m["first"] for m in mem.values() if m["first"]), default=None)
        last = max((m["last"] for m in mem.values() if m["last"]), default=None)
        if gh:  # GitHub's dates count too: created (start) and last push (activity)
            pushed, created = _gh_time(gh.get("pushed_at")), _gh_time(gh.get("created_at"))
            last = max(filter(None, [last, pushed]), default=None)
            first = first or (_local_date(created) if created else None)
        if choice is not None and choice.hidden_at and (last is None or last <= choice.hidden_at):
            continue  # deleted, and nobody has worked on it since
        status = choice.status if choice and choice.status in STATUSES else (
            "In progress" if last and last >= now - timedelta(days=ACTIVE_DAYS) else "On hold")
        manual = not e["names"] and not gh
        folder = gh["name"] if gh else max(set(e["names"]), key=e["names"].count) if e["names"] else (
            choice.display_name if choice and choice.display_name else key)
        agenda = _by_member(choice.agenda if choice else None)
        shared = _named(_shared(choice.deliverables if choice else None), names)
        out.append({
            "key": key,
            "name": (choice.display_name if choice and choice.display_name else None) or folder,
            "folder": folder,
            "folders": sorted(set(e["names"]), key=str.lower),  # everyone's folder names for it
            "repos": sorted(filter(None, e["repos"]), key=str.lower),  # its GitHub repos ("owner/name"), from the uploaders
            "start_date": _date_str(choice.start_date if choice and choice.start_date else first),
            "start_date_set": bool(choice and choice.start_date),
            "first_activity": _date_str(first),
            "last_active": _iso_z(last),
            "sessions": sum(m["sessions"] for m in mem.values()),
            "status": status,
            "status_set": bool(choice and choice.status),
            "description": (choice.description if choice and choice.description else None) or e["desc"]
                           or (gh or {}).get("description") or "",
            "github_url": (gh or {}).get("url"),
            "description_set": bool(choice and choice.description),
            "manual": manual,
            "architecture": architecture.load(choice.architecture if choice else None),
            "deliverables": shared,  # the whole team's list, in priority order
            "members": [{
                "id": t["id"], "name": t["name"], "connected": t["id"] in connected,
                "sessions": mem[t["id"]]["sessions"] if t["id"] in mem else 0,
                "first_activity": _date_str(mem[t["id"]]["first"]) if t["id"] in mem else None,
                "last_active": _iso_z(mem[t["id"]]["last"]) if t["id"] in mem else None,
                "agenda": agenda.get(t["id"], []),
                "deliverables": [i for i in shared if _credited(i) == t["id"]],  # ticked by them, or theirs and open
            } for t in members],
        })
    _fill_commit_notes(out)
    out.sort(key=lambda x: x["last_active"] or "", reverse=True)
    if mine:  # a team member: only their own progress
        for x in out:
            x["deliverables"] = [i for i in x["deliverables"] if visible(i, mine)]
            x["members"] = [m for m in x["members"] if m["id"] == mine]
            x["sessions"] = sum(m["sessions"] for m in x["members"])
    return {
        "statuses": STATUSES,
        "team": [{**m, "connected": m["id"] in connected, "you": m["id"] == viewer} for m in members
                 if not mine or m["id"] == mine],
        "own_view": bool(mine),
        # "Who did this?" on a GitHub deliverable: everyone on the team, then Other
        "credit_options": [{"id": m["id"], "name": m["name"]} for m in members] + [{"id": OTHER, "name": "Other"}],
        "projects": out,
    }


def _aliases() -> dict[str, str]:
    w = db.workbench_projects
    with db.engine().connect() as c:
        return {r.key: r.merged_into for r in c.execute(
            select(w.c.key, w.c.merged_into).where(w.c.merged_into.is_not(None))).all()}


def _by_member(raw) -> dict[str, list[dict]]:
    """Stored lists: {member email: [{id, text, done, due}]}."""
    try:
        data = json.loads(raw) if raw else {}
    except ValueError:
        return {}
    return {k: v for k, v in data.items() if isinstance(v, list)} if isinstance(data, dict) else {}


SHARED = "_shared"


def in_project(folder: str | None, project: dict, aliases: dict[str, str]) -> bool:
    """A Claude Code session's folder is this project's: the same name (renamed/merged followed), or one of its
    folders (clones of the same repo under other names)."""
    if not folder:
        return False
    k = _key(folder)
    return _resolve(k, aliases) == project["key"] or k in {_key(f) for f in project.get("folders") or []}


def _repo_homes() -> dict[str, str]:
    """{repo (lower): project key} where each repo's GitHub commits have gone (github_sync), the newest first."""
    t = db.github_commits
    out = {}
    with db.engine().connect() as c:
        for r in c.execute(select(t.c.repo, t.c.project_key).where(t.c.project_key.is_not(None))
                           .order_by(t.c.created_at.desc())).all():
            out.setdefault(r.repo.lower(), r.project_key)
    return out


def _join_same_repo(proj: dict, prows, srows, key_of) -> None:
    """Folders that are clones of the same GitHub repo, on different computers and under different names (e.g.
    "ArmSpace" and "ArmSpace-main"), are one project: each such folder's work moves to the repo's project, the one
    its GitHub commits go to (else the one named like the repo, else the first by name). Only those folders move: an
    older hand merge of the folder into some other project (from before projects were repos) doesn't hold it there."""
    groups = defaultdict(set)
    for r in prows:
        if r.repo:
            groups[r.repo.lower()].add(key_of(r.name))
    if not any(len(k) > 1 for k in groups.values()):
        return
    homes = _repo_homes()
    for repo, keys in groups.items():
        if len(keys) < 2:
            continue
        named = key_of(repo.split("/")[-1])
        home = homes.get(repo) if homes.get(repo) in keys else min(keys, key=lambda k: (k != named, k))
        into = proj[home]
        moved = {(r.user_id, r.name) for r in prows if r.repo and r.repo.lower() == repo and key_of(r.name) != home}
        for r in prows:
            if (r.user_id, r.name) not in moved:
                continue
            e = proj[key_of(r.name)]
            if r.name in e["names"]:
                e["names"].remove(r.name)
            into["names"].append(r.name)
            if r.repo:  # the same folder name on another computer may have no repo: nothing to add for that one
                into["repos"].add(r.repo)
            src, dst = e["members"][r.user_id], into["members"][r.user_id]
            dst["sessions"] += r.sessions or 0
            src["sessions"] = max(0, src["sessions"] - (r.sessions or 0))
            dst["first"] = min(filter(None, [dst["first"], r.start_date]), default=None)
            if r.last_active and (dst["last"] is None or r.last_active > dst["last"]):
                dst["last"] = r.last_active
        for r in srows:  # the uploaded sessions of those folders
            if (r.user_id, r.project) not in moved:
                continue
            e = proj[key_of(r.project)]
            while r.project in e["names"]:
                e["names"].remove(r.project)
            into["names"].append(r.project)
            dst = into["members"][r.user_id]
            dst["uploaded"] += 1
            e["members"][r.user_id]["uploaded"] = max(0, e["members"][r.user_id]["uploaded"] - 1)
            dst["first"] = min(filter(None, [dst["first"], _local_date(r.first_at)]), default=None)
            if r.last_at and (dst["last"] is None or r.last_at > dst["last"]):
                dst["last"] = r.last_at
        for k in keys - {home}:  # a repo's other entries no longer claim it
            if k in proj and not any(r.repo and r.repo.lower() == repo and key_of(r.name) == k
                                     for r in prows if (r.user_id, r.name) not in moved):
                proj[k]["repos"] = {x for x in proj[k]["repos"] if x and x.lower() != repo}


def _shared(raw) -> list[dict]:
    """A project's deliverables as one list. Rows saved before the list was shared ({member: [...]}) are read as one
    list too: each item is that member's (owner), and a ticked one was ticked by them."""
    data = _by_member(raw)
    items = [dict(i) for i in data.get(SHARED, []) if isinstance(i, dict)]
    have = {i.get("id") for i in items}
    for member, lst in data.items():
        if member == SHARED:
            continue
        for i in lst:
            if isinstance(i, dict) and i.get("id") not in have:
                i = {**i, "owner": i.get("owner") or member}
                if i.get("done") and not i.get("done_by"):
                    i["done_by"] = member
                items.append(i)
                have.add(i.get("id"))
    return items


def _dump_shared(items: list[dict]) -> str:
    return json.dumps({SHARED: items}, ensure_ascii=False)


def _credited(item: dict) -> str | None:
    """Whose deliverable it counts as in the per-person views: who ticked it, else who it is for."""
    return item.get("done_by") if item.get("done") else item.get("owner")


def _gh_time(raw) -> datetime | None:
    """GitHub's '2026-12-21T15:30:00Z' as the naive UTC the database uses."""
    try:
        return datetime.fromisoformat(str(raw).replace("Z", "+00:00")).astimezone(timezone.utc).replace(tzinfo=None)
    except (TypeError, ValueError):
        return None


def _fill_commit_notes(projects: list[dict]) -> None:
    """Commit links saved without their message (linked before messages were kept) get it from the GitHub log, so
    the description shows in Sprints and on the dashboard."""
    missing = [r for p in projects for i in p["deliverables"] for r in i.get("commits") or []
               if isinstance(r, dict) and r.get("sha") and not r.get("message")]
    shas = sorted({str(r["sha"])[:7] for r in missing})
    if not shas:
        return
    from github_sync import note
    g = db.github_commits
    try:
        with db.engine().connect() as c:
            rows = c.execute(select(g.c.sha, g.c.message).where(or_(*[g.c.sha.like(f"{s}%") for s in shas]))).all()
    except Exception:  # noqa: BLE001 - only the descriptions are missing then
        return
    found = {r.sha[:7]: note(r.message or "") for r in rows}
    for r in missing:
        if found.get(str(r["sha"])[:7]):
            r["message"] = found[str(r["sha"])[:7]]


def _named(items: list[dict], names: dict) -> list[dict]:
    """Items with the names of who ticked them and who they are for (for the page)."""
    out = []
    for i in items:
        i = dict(i)
        names = {OTHER: "Other", **names}
        if i.get("done_by"):
            i["done_by_name"] = names.get(i["done_by"]) or i["done_by"].split("@")[0].replace(".", " ").title()
        if i.get("owner"):
            i["owner_name"] = names.get(i["owner"]) or i["owner"].split("@")[0].replace(".", " ").title()
        out.append(i)
    return out


def _merge_deliverables(current: list[dict], submitted: list[dict], seen, user_id: str, member: str | None,
                        today: str) -> list[dict]:
    """The list after one person's change. `submitted` is the list as they see it now, `seen` the ids their page had
    loaded (None: all of them): items added meanwhile (by a teammate or from GitHub) are kept, not lost. Who
    ticked an item (done_by, done_at), who it is for (owner) and where it came from (source) are the server's own."""
    before = {i.get("id"): i for i in current}
    seen = set(before) if seen is None else {str(x) for x in seen}
    out = []
    for item in submitted:
        prev = before.get(item["id"]) or {}
        # an item already on the list keeps whose it is (a GitHub one with no name stays unnamed until someone
        # picks "Who did this?"); a new one is for whoever adds it
        item["owner"] = prev.get("owner") if prev else (member or user_id)
        if prev.get("source"):
            item["source"] = prev["source"]
        if item["done"]:
            if prev.get("done"):  # ticked before: by whoever it was (a GitHub one may have no name yet)
                item["done_by"], item["done_at"] = prev.get("done_by"), prev.get("done_at")
            else:  # ticked now: by whoever ticked it
                item["done_by"], item["done_at"] = user_id, today
        out.append(item)
    ids = {i["id"] for i in out}
    out += [i for i in current if i.get("id") not in ids and i.get("id") not in seen]
    return _stamp(current, out, today)[:MAX_ITEMS]


STAGES = ("progress", "overdue")  # what a deliverable is marked as on the map; None: not started yet
MAX_LOG = 60


def _clean_items(items, with_due: bool) -> list[dict]:
    """[{id, text, done, due?, stage?}] from the page: text required, ids kept (or made), at most MAX_ITEMS.
    Dates and history (added, log) are the server's own: see _stamp."""
    if not isinstance(items, list):
        raise ValueError("Expected a list.")
    out = []
    for it in items[:MAX_ITEMS]:
        if not isinstance(it, dict):
            continue
        text = str(it.get("text") or "").strip()[:500]
        if not text:
            continue
        item = {"id": str(it.get("id") or "")[:32] or secrets.token_hex(6), "text": text, "done": bool(it.get("done"))}
        if with_due:
            try:
                item["due"] = date.fromisoformat(str(it["due"])[:10]).isoformat() if it.get("due") else None
            except ValueError:
                item["due"] = None
        stage = it.get("stage")
        item["stage"] = stage if stage in STAGES else None
        out.append(item)
    return out


def _state(item: dict) -> str:
    return "done" if item.get("done") else (item.get("stage") or "planned")


def _stamp(old: list[dict], new: list[dict], today: str) -> list[dict]:
    """Keep each item's history: when it was added and a log of [{s: planned|progress|overdue|done, at: date}],
    one entry a day at most (the day's last state). The Sprints view reads each week from it."""
    before = {i.get("id"): i for i in old or [] if isinstance(i, dict)}
    for item in new:
        prev = before.get(item["id"], {})
        item["added"] = prev.get("added") or today
        for k in ("source", "commits"):  # set by the server (GitHub commits, see github_sync.py): the page doesn't send them
            if prev.get(k) and not item.get(k):
                item[k] = prev[k]
        log = [e for e in prev.get("log") or [] if isinstance(e, dict) and e.get("s") and e.get("at")]
        if not log and prev:  # an item from before there was a history: it was in this state already
            log = [{"s": _state(prev), "at": prev.get("added") or today}]
        state = _state(item)
        if not log or log[-1]["s"] != state:
            if log and log[-1]["at"] == today:
                log[-1] = {"s": state, "at": today}
                if len(log) > 1 and log[-2]["s"] == state:  # changed back the same day
                    log.pop()
            else:
                log.append({"s": state, "at": today})
        item["log"] = log[-MAX_LOG:]
    return new


def add_project(user_id: str, body: dict) -> dict:
    """A project added by hand (e.g. not started in Claude Code yet). If someone later works on a folder with the same
    name in Claude Code, it becomes that project."""
    name = str(body.get("name") or "").strip()[:255]
    if not name:
        raise ValueError("Give the project a name.")
    if is_ignored(name):
        raise ValueError(f"“{name}” is excluded from the Workbench.")
    key = _key(name)
    projects = board()["projects"]
    same = _resolve(key, _aliases())
    if any(p["key"] in (key, same) for p in projects):
        other = next(p["name"] for p in projects if p["key"] in (key, same))
        raise ValueError(f"There is already a project called “{other}”.")
    w = db.workbench_projects
    status = body.get("status") or "Planned"
    if status not in STATUSES:
        raise ValueError(f"Status must be one of: {', '.join(STATUSES)}.")
    try:
        start = date.fromisoformat(str(body["start_date"])[:10]) if body.get("start_date") else datetime.now(TZ).date()
    except ValueError:
        raise ValueError("Start date must be YYYY-MM-DD.") from None
    values = dict(display_name=name, status=status, start_date=start, hidden_at=None, merged_into=None,
                  description=str(body.get("description") or "").strip()[:4000] or None,
                  updated_by=user_id, updated_at=db.utcnow())
    with db.engine().begin() as c:
        db.ensure_user(c, user_id)
        if c.execute(select(w.c.key).where(w.c.key == key)).first():  # deleted earlier: bring it back, fresh
            c.execute(update(w).where(w.c.key == key).values(agenda=None, deliverables=None, **values))
        else:
            c.execute(w.insert().values(key=key, **values))
    return next(p for p in board(user_id)["projects"] if p["key"] == key)


def delete_project(user_id: str, key: str) -> dict:
    """Delete a project from the Workbench. One added by hand is removed for good; one from Claude Code is hidden
    (its folder is still on someone's computer) until someone works on it again."""
    proj_list = board()["projects"]
    key = _resolve(_key(key), _aliases())
    proj = next((p for p in proj_list if p["key"] == key), None)
    if proj is None:
        raise LookupError("No such project.")
    w = db.workbench_projects
    with db.engine().begin() as c:
        if proj["manual"]:
            c.execute(w.delete().where(w.c.key == key))
        elif c.execute(select(w.c.key).where(w.c.key == key)).first():
            c.execute(update(w).where(w.c.key == key).values(hidden_at=db.utcnow(), updated_by=user_id, updated_at=db.utcnow()))
        else:
            c.execute(w.insert().values(key=key, hidden_at=db.utcnow(), updated_by=user_id, updated_at=db.utcnow()))
    return {"deleted": key, "removed": proj["manual"]}


def update_project(user_id: str, key: str, changes: dict) -> dict:
    """Change a project's name, status, start date or description (for the whole team), or one member's agenda or
    deliverables on it (changes["member"] says whose)."""
    key = _key(key)
    values = {}
    if "status" in changes:
        if changes["status"] not in STATUSES:
            raise ValueError(f"Status must be one of: {', '.join(STATUSES)}.")
        values["status"] = changes["status"]
    if "start_date" in changes:
        raw = changes["start_date"]
        try:
            values["start_date"] = date.fromisoformat(str(raw)[:10]) if raw else None  # None: first activity
        except ValueError:
            raise ValueError("Start date must be YYYY-MM-DD.") from None
    new_name = None
    if "name" in changes:
        new_name = str(changes["name"] or "").strip()[:255]
        if not new_name:
            raise ValueError("Give the project a name.")
        values["display_name"] = new_name
    if "description" in changes:  # empty: back to the one from the README
        values["description"] = str(changes["description"] or "").strip()[:4000] or None
    if "architecture" in changes:  # None or no nodes: the diagram is cleared
        diagram = architecture.clean(changes["architecture"])
        if diagram:
            diagram.update(updated_by=user_id, updated_at=_iso_z(db.utcnow()))
        values["architecture"] = json.dumps(diagram, ensure_ascii=False) if diagram else None
    if "credit" in changes:  # "Who did this?" on one deliverable: its own small change
        return set_credit(user_id, key, changes["credit"])
    lists = {f: _clean_items(changes[f], with_due=True) for f in ("agenda", "deliverables") if f in changes}
    member = str(changes.get("member") or "").strip().lower()
    team_ids = {m["id"] for m in team()} if member else set()
    if "agenda" in lists and member not in team_ids:
        raise ValueError("Say whose list this is: a member of the team.")
    if member not in team_ids:
        member = None  # deliverables are the whole team's: a new one is for whoever adds it
    if not values and not lists:
        raise ValueError("Nothing to change.")
    w = db.workbench_projects
    with db.engine().connect() as c:  # one read: renames and merges, and whether this project is stored already
        rows = c.execute(select(w.c.key, w.c.merged_into)).all()
    aliases = {r.key: r.merged_into for r in rows if r.merged_into}
    key = _resolve(key, aliases)
    projects = None
    if new_name or not any(r.key == key and not r.merged_into for r in rows):
        projects = board()["projects"]  # a project only seen in Claude Code work, or a rename that may clash
        if not any(p["key"] == key for p in projects):
            raise LookupError("No such project.")
    alias = None
    if new_name:
        alias = _key(new_name)
        other = next((p for p in projects if p["key"] in (alias, _resolve(alias, aliases)) and p["key"] != key), None)
        if other is not None:
            if not changes.get("merge"):
                raise ValueError(f"There is already a project called “{other['name']}”.")
            return _merge(user_id, key, other["key"], new_name)
        if alias == key:
            alias = None
    values.update(updated_by=user_id, updated_at=db.utcnow())
    with db.engine().begin() as c:
        db.ensure_user(c, user_id)
        if alias:  # renamed: a folder with the new name (on anyone's computer) is this project too
            if c.execute(select(w.c.key).where(w.c.key == alias)).first():
                c.execute(update(w).where(w.c.key == alias).values(merged_into=key, updated_by=user_id, updated_at=db.utcnow()))
            else:
                c.execute(w.insert().values(key=alias, merged_into=key, updated_by=user_id, updated_at=db.utcnow()))
        row = c.execute(select(w.c.key, w.c.agenda, w.c.deliverables).where(w.c.key == key)).first()
        today = datetime.now(TZ).date().isoformat()
        if "agenda" in lists:  # read and write in one transaction: other members' agendas stay as they are
            current = _by_member(row.agenda if row else None)
            current[member] = _stamp(current.get(member, []), lists["agenda"], today)
            values["agenda"] = json.dumps(current, ensure_ascii=False)
        if "deliverables" in lists:  # the team's one list
            seen = changes.get("seen") if isinstance(changes.get("seen"), list) else None
            values["deliverables"] = _dump_shared(_merge_deliverables(
                _shared(row.deliverables if row else None), lists["deliverables"], seen, user_id, member, today))
        if row:
            c.execute(update(w).where(w.c.key == key).values(**values))
        else:
            c.execute(w.insert().values(key=key, **values))
    return next(p for p in board(user_id)["projects"] if p["key"] == key)


def set_credit(user_id: str, key: str, credit) -> dict:
    """"Who did this?": who made the work behind one deliverable (a team member, OTHER, or None to clear it).
    credit = {id: deliverable id, to: member id | "other" | None}. A ticked one counts as done by them, an open one
    as theirs. A team member (own_view) can name only what has no name yet or is theirs."""
    if not isinstance(credit, dict) or not str(credit.get("id") or "").strip():
        raise ValueError("Say which deliverable.")
    members = team()
    to = str(credit.get("to") or "").strip().lower() or None
    if to is not None and to != OTHER and to not in {m["id"] for m in members}:
        raise ValueError("Pick someone from the team, or Other.")
    mine = user_id.lower() if own_view(user_id, members) else None
    w = db.workbench_projects
    with db.engine().begin() as c:
        rows = c.execute(select(w.c.key, w.c.merged_into)).all()
        key = _resolve(_key(key), {r.key: r.merged_into for r in rows if r.merged_into})
        row = c.execute(select(w.c.deliverables).where(w.c.key == key)).first()
        items = _shared(row.deliverables if row else None)
        item = next((i for i in items if i.get("id") == str(credit["id"])), None)
        if item is None:
            raise LookupError("That deliverable isn't on this project any more.")
        if mine and _credited(item) not in (None, mine):
            raise PermissionError("Someone else has already been named for this one.")
        item["owner"] = to
        if item.get("done"):
            item["done_by"] = to
            item["done_at"] = item.get("done_at") or datetime.now(TZ).date().isoformat()
        item["credited_by"] = user_id
        c.execute(update(w).where(w.c.key == key).values(deliverables=_dump_shared(items), updated_by=user_id,
                                                         updated_at=db.utcnow()))
    return next(p for p in board(user_id)["projects"] if p["key"] == key)


def draft_architecture(key: str, body: dict) -> dict:
    """An architecture diagram drawn by the AI from the team's Claude Code work on the project (not saved: the page
    shows it and saves it). body: {instruction?, current?}: with them, the current diagram changed as asked."""
    aliases = _aliases()
    key = _resolve(_key(key), aliases)
    project = next((p for p in board()["projects"] if p["key"] == key), None)
    if project is None:
        raise LookupError("No such project.")
    ids = [m["id"] for m in team()]
    s = db.claude_sessions
    with db.engine().connect() as c:
        rows = c.execute(select(s.c.project, s.c.title, s.c.events).where(s.c.user_id.in_(ids))
                         .order_by(s.c.last_at.desc())).all() if ids else []
    mine = [r for r in rows if in_project(r.project, project, aliases)]
    return architecture.draft(project, mine, str(body.get("instruction") or ""), body.get("current"))


def _merge(user_id: str, source: str, target: str, name: str) -> dict:
    """Two entries are the same project (e.g. folders named differently on two computers): `source` becomes another
    name for `target`, everyone's lists are put together, and the project is called `name`."""
    w = db.workbench_projects
    now = db.utcnow()
    with db.engine().begin() as c:
        db.ensure_user(c, user_id)
        src = c.execute(select(w).where(w.c.key == source)).first()
        dst = c.execute(select(w).where(w.c.key == target)).first()
        values = dict(_combined(dst, src) if src else {}, display_name=name, hidden_at=None,
                      updated_by=user_id, updated_at=now)
        if dst:
            c.execute(update(w).where(w.c.key == target).values(**values))
        else:
            c.execute(w.insert().values(key=target, **values))
        moved = dict(merged_into=target, agenda=None, deliverables=None, updated_by=user_id, updated_at=now)
        if src:
            c.execute(update(w).where(w.c.key == source).values(**moved))
        else:
            c.execute(w.insert().values(key=source, **moved))
        c.execute(update(w).where(w.c.merged_into == source).values(merged_into=target))
    return next(p for p in board(user_id)["projects"] if p["key"] == target)


def main() -> None:
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "team":
        for m in team():
            print(f"{m['name']:<24} {m['id']}")
    elif cmd == "show":
        for p in board()["projects"]:
            who = ", ".join(f"{m['name']} {m['sessions']}" for m in p["members"] if m["sessions"])
            print(f"{p['status']:<12} {p['start_date'] or '-':<11} {p['sessions']:>4}  {p['name']}  ({who})")
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
