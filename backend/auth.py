"""Sign-in for the web app.

How someone gets in:
1. They type their email address.
2. They sign in with Google through Composio's hosted link (this also connects Gmail for the agent).
3. Back on our callback, we ask Gmail which address actually signed in. Only if it matches the typed address does
   that browser get a device cookie. A mismatch removes the new connection.

The cookie holds a random token. MySQL (table `devices`) keeps only its SHA-256 hash, so the database can't be used
to log in. A new device or browser repeats step 2. The confirmed Composio connection per user and app is kept in
`connected_accounts`, and the agent only ever uses that one.
"""
import hashlib
import json
import os
import re
import secrets
import threading
import time
from datetime import timedelta
from pathlib import Path

from sqlalchemy import delete, false, or_, select, update

import db

COOKIE = "eod_device"
COOKIE_MAX_AGE = 60 * 60 * 24 * 365  # "Remember me": a year from the last visit (the cookie is renewed on each visit)
SESSION_IDLE = 60 * 60 * 12  # not remembered: the cookie ends with the browser, the sign-in after 12 hours unused
PENDING_TTL = 15 * 60  # a sign-in link must be finished within 15 minutes

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_lock = threading.Lock()
_pending: dict[str, dict] = {}  # state -> {user_id, toolkit, account_id, created, role}  (short-lived, in memory)


def normalize_email(raw: str) -> str | None:
    e = (raw or "").strip().lower()
    return e if EMAIL_RE.match(e) else None


# ---------- shared team logins ----------
# The Tech & Automation team's main email, which everyone on the team signs in with (TECH_SHARED_LOGINS in .env, comma
# separated), e.g. techops@armstrong-cap.com. After it, the sign-in asks for their name and opens their own account:
# - the people in TECH_TEAM_EMAILS (comma separated): each one's dedicated address, e.g.
#   aishwarya.conveyingconcepts@gmail.com, divyanshu@armstrong-cap.com; their name is matched to it;
# - anyone else: a profile at a plus address of the login made from the name, techops+name@armstrong-cap.com.
# Google sign-in is done with the team mailbox (a dedicated person may also use their own). EODs, the Work Report,
# Claude Code uploads and Workbench lists stay apart per person.
SHARED_ROLE = "Tech & Automation"


def shared_logins() -> list[str]:
    return [e for e in (normalize_email(x) for x in os.getenv("TECH_SHARED_LOGINS", "").split(",")) if e]


def team_emails() -> list[str]:
    """The people who sign in through the team login with an address of their own (TECH_TEAM_EMAILS)."""
    return [e for e in (normalize_email(x) for x in os.getenv("TECH_TEAM_EMAILS", "").split(",")) if e]


def login_for(user_id: str | None) -> str | None:
    """The team login an account belongs to (the login itself, a techops+name profile or a dedicated address), or None."""
    logins = shared_logins()
    if not user_id or not logins:
        return None
    if user_id in logins:
        return user_id
    local, _, domain = user_id.partition("@")
    if "+" in local and f"{local.split('+', 1)[0]}@{domain}" in logins:
        return f"{local.split('+', 1)[0]}@{domain}"
    return logins[0] if user_id in team_emails() else None


def mailbox(user_id: str | None) -> str | None:
    """The Google account to sign in with: the team login for anyone on it, else the address itself."""
    return login_for(user_id) or user_id


def mailboxes(user_id: str) -> set[str]:
    """Google accounts accepted at sign-in: the team login, and a dedicated person's own address too."""
    login = login_for(user_id)
    if not login:
        return {user_id}
    return {login, user_id} if "+" not in user_id.split("@")[0] and user_id != login else {login}


def is_shared(user_id: str | None) -> bool:
    """On a team login: the login itself, a profile on it or a dedicated address."""
    return login_for(user_id) is not None


def is_profile(user_id: str | None) -> bool:
    """A techops+name profile (not a dedicated address, not the login): the kind that can be deleted from the rail."""
    login = login_for(user_id)
    return bool(login) and user_id != login and "+" in user_id.split("@")[0]


def person_id(login: str, name: str) -> str:
    """techops@armstrong-cap.com + "Aishwarya" -> techops+aishwarya@armstrong-cap.com. Case, spaces and punctuation
    are ignored, so "aishwarya " and "Aishwarya" are the same person."""
    slug = re.sub(r"[^a-z0-9]", "", (name or "").lower())[:40]
    if not slug:
        raise ValueError("Enter your name.")
    local, domain = login.split("@", 1)
    return f"{local}+{slug}@{domain}"


def _name_from_email(email: str) -> str:
    local = email.split("@")[0].split("+")[-1]
    first = re.split(r"[._-]", local)[0]
    return first[:1].upper() + first[1:]


def _words(name: str) -> list[str]:
    return [w for w in re.split(r"[^a-z0-9]+", (name or "").lower()) if w]


def shared_profiles(login: str) -> list[dict]:
    """[{id, name, dedicated}] for everyone on a team login: the dedicated addresses, then techops+name profiles."""
    local, domain = login.split("@", 1)
    dedicated = [e for e in team_emails() if login_for(e) == login]
    with db.engine().connect() as c:
        rows = c.execute(select(db.users.c.id, db.users.c.display_name).where(or_(
            db.users.c.id.like(f"{local}+%@{domain}"), db.users.c.id.in_(dedicated) if dedicated else false()))).all()
    names = {r.id: r.display_name for r in rows}
    out = [{"id": e, "name": names.get(e) or _name_from_email(e), "dedicated": True} for e in dedicated]
    out += [{"id": r.id, "name": r.display_name or _name_from_email(r.id), "dedicated": False}
            for r in rows if is_profile(r.id) and login_for(r.id) == login]
    return sorted(out, key=lambda p: p["name"].lower())


def match_person(login: str, name: str) -> str:
    """The account for a name typed on a shared login: the same person as before when it's the same name written
    differently ("aishwarya", "Aishwarya Singh", "Aishwariya"), else a new one. Two people with the same first name
    stay apart when both give different surnames."""
    from difflib import SequenceMatcher

    new = person_id(login, name)  # raises on an empty name
    profiles = shared_profiles(login)
    if any(p["id"] == new for p in profiles):
        return new
    words = _words(name)
    best, best_score = None, 0.0
    for p in profiles:
        theirs = _words(p["name"]) or _words(_name_from_email(p["id"]))
        first = SequenceMatcher(None, words[0], theirs[0]).ratio()
        if first < 0.85:  # a different first name (allows a typo or two)
            continue
        rest, their_rest = words[1:], theirs[1:]
        if rest and their_rest and rest[0][0] != their_rest[0][0]:
            continue  # Rahul Sharma is not Rahul Verma
        score = first + SequenceMatcher(None, "".join(words), "".join(theirs)).ratio()
        if score > best_score:
            best, best_score = p["id"], score
    return best or new


# every table with a user's own rows (children before parents); see delete_profile
_USER_TABLES = ["notes", "messages", "conversations", "claude_sessions", "claude_projects", "claude_tokens",
                "daily_summaries", "monthly_summaries", "memories", "leave_days", "tracker_events", "tracker_data", "meeting_metadata",
                "work_reports", "crew_profiles", "leave_requests", "devices", "connected_accounts"]


def delete_profile(user_id: str) -> list[str]:
    """Delete an account on a shared login with everything that is theirs (EODs, chats, Claude Code uploads, Work
    Report, ...). Returns the Composio connection ids it had, for the caller to remove too."""
    if not is_profile(user_id):
        raise ValueError("Only a techops+name profile can be deleted here, not a team member's own address.")
    with db.engine().begin() as c:
        accounts = [r.account_id for r in c.execute(select(db.connected_accounts).where(
            db.connected_accounts.c.user_id == user_id)).all() if getattr(r, "account_id", None)]
        convs = [r.id for r in c.execute(select(db.conversations.c.id).where(db.conversations.c.user_id == user_id)).all()]
        for name in _USER_TABLES:
            t = db.metadata.tables[name]
            if name == "messages":
                if convs:
                    c.execute(delete(t).where(t.c.conversation_id.in_(convs)))
            else:
                c.execute(delete(t).where(t.c.user_id == user_id))
        c.execute(delete(db.users).where(db.users.c.id == user_id))
    return accounts


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


# ---------- devices ----------
def issue_device(user_id: str, remember: bool = True) -> str:
    """New device token for a verified user. Returns the raw token (goes into the cookie only)."""
    token = secrets.token_urlsafe(32)
    now = db.utcnow()
    with db.engine().begin() as c:
        db.ensure_user(c, user_id)
        c.execute(db.devices.insert().values(token_hash=_hash(token), user_id=user_id, created_at=now, last_seen_at=now,
                                             remember=bool(remember)))
        c.execute(update(db.users).where(db.users.c.id == user_id).values(last_login_at=now))
    return token


# Every request checks its cookie: remember the answer briefly so each one doesn't wait on the database.
# (Last-seen is only written every 10 / 60 minutes anyway.) revoke_device forgets it at once.
_DEVICE_TTL = 30
_device_memo: dict[str, tuple[float, tuple[str, bool] | None]] = {}


def device(token: str | None) -> tuple[str, bool] | None:
    """(user id, remembered) for a device cookie, or None. Kept alive by use: a remembered sign-in lasts a year
    from the last visit, one that isn't 12 hours."""
    if not token:
        return None
    import time

    key = _hash(token)
    hit = _device_memo.get(key)
    if hit and time.monotonic() - hit[0] < _DEVICE_TTL and hit[1]:
        return hit[1]
    found = _device(token)
    if len(_device_memo) > 5000:
        _device_memo.clear()
    _device_memo[key] = (time.monotonic(), found)
    return found


def _device(token: str) -> tuple[str, bool] | None:
    with db.engine().begin() as c:
        row = c.execute(select(db.devices).where(db.devices.c.token_hash == _hash(token))).first()
        if not row:
            return None
        remember = row.remember is not False  # older sign-ins (before the choice existed) are remembered
        idle = db.utcnow() - (row.last_seen_at or row.created_at)
        if idle > timedelta(seconds=COOKIE_MAX_AGE if remember else SESSION_IDLE):
            c.execute(delete(db.devices).where(db.devices.c.token_hash == row.token_hash))
            return None
        if idle > timedelta(minutes=10 if not remember else 60):  # don't write on every call
            c.execute(update(db.devices).where(db.devices.c.token_hash == row.token_hash).values(last_seen_at=db.utcnow()))
        return row.user_id, remember


def device_user(token: str | None) -> str | None:
    found = device(token)
    return found[0] if found else None


def revoke_device(token: str | None) -> None:
    if token:
        _device_memo.pop(_hash(token), None)
        with db.engine().begin() as c:
            c.execute(delete(db.devices).where(db.devices.c.token_hash == _hash(token)))


# ---------- confirmed connections ----------
def verified_accounts(user_id: str) -> dict[str, str]:
    with db.engine().connect() as c:
        rows = c.execute(select(db.connected_accounts).where(db.connected_accounts.c.user_id == user_id)).all()
    return {r.toolkit: r.account_id for r in rows}


def set_verified_account(user_id: str, toolkit: str, account_id: str) -> None:
    """Pin the agent to the connection the user just completed, so a stray connection can never be used."""
    t = db.connected_accounts
    with db.engine().begin() as c:
        db.ensure_user(c, user_id)
        exists = c.execute(select(t).where(t.c.user_id == user_id, t.c.toolkit == toolkit)).first()
        if exists:
            c.execute(update(t).where(t.c.user_id == user_id, t.c.toolkit == toolkit)
                      .values(account_id=account_id, verified_at=db.utcnow()))
        else:
            c.execute(t.insert().values(user_id=user_id, toolkit=toolkit, account_id=account_id, verified_at=db.utcnow()))


# ---------- role ----------
def valid_role(role: str | None) -> str | None:
    """The canonical role name if it's one of db.ROLES (case-insensitive), else None."""
    wanted = (role or "").strip().lower()
    return next((r for r in db.ROLES if r.lower() == wanted), None)


CEO_ROLE = "CEO"


def leaders() -> list[str]:
    """The CEO's address(es) (CEO_EMAILS): no role or manager question; they get the leadership dashboard."""
    return [e for e in (normalize_email(x) for x in os.getenv("CEO_EMAILS", "").split(",")) if e]


def dashboard_preview() -> bool:
    """DASHBOARD_PREVIEW=1: the Tech & Automation team may open the CEO dashboard too (to check it), without becoming CEO."""
    return os.getenv("DASHBOARD_PREVIEW", "").strip().lower() in ("1", "true", "yes", "on")


def is_leader(user_id: str | None) -> bool:
    return bool(user_id) and user_id in leaders()


def make_leader(user_id: str) -> None:
    """The CEO's role (not one people can pick) and no reporting manager."""
    with db.engine().begin() as c:
        db.ensure_user(c, user_id)
        c.execute(update(db.users).where(db.users.c.id == user_id).values(role=CEO_ROLE, has_manager=False, manager_email=None))


def get_role(user_id: str) -> str | None:
    with db.engine().connect() as c:
        return c.execute(select(db.users.c.role).where(db.users.c.id == user_id)).scalar()


# Called after a person's role, manager or name changes (crew.py drops its short cache of people and roles).
on_change: list = []


def _changed(fn):
    import functools

    @functools.wraps(fn)
    def run(*a, **k):
        try:
            return fn(*a, **k)
        finally:
            for f in on_change:
                f()
    return run


@_changed
def set_role(user_id: str, role: str) -> None:
    role = valid_role(role)
    if not role:
        raise ValueError(f"Role must be one of: {', '.join(db.ROLES)}")
    with db.engine().begin() as c:
        db.ensure_user(c, user_id)
        c.execute(update(db.users).where(db.users.c.id == user_id).values(role=role))


# ---------- reporting manager (Cc on EOD reports) ----------
def clean_manager(user_id: str, has_manager: bool | None, manager_email: str | None) -> tuple[bool, str | None]:
    """Validate the sign-in answer. Raises ValueError with a readable message."""
    if has_manager is None:
        raise ValueError("Tell us whether you have a reporting manager.")
    if not has_manager:
        return False, None
    email = normalize_email(manager_email or "")
    if not email:
        raise ValueError("Enter your reporting manager's email address.")
    if email == user_id:
        raise ValueError("Enter your manager's email, not your own.")
    return True, email


def get_manager(user_id: str) -> dict:
    """{has_manager: None | bool, manager_email}. None means the user hasn't answered yet."""
    with db.engine().connect() as c:
        row = c.execute(select(db.users.c.has_manager, db.users.c.manager_email).where(db.users.c.id == user_id)).first()
    if not row:
        return {"has_manager": None, "manager_email": None}
    return {"has_manager": None if row.has_manager is None else bool(row.has_manager),
            "manager_email": row.manager_email if row.has_manager else None}


@_changed
def set_manager(user_id: str, has_manager: bool | None, manager_email: str | None = None) -> dict:
    has, email = clean_manager(user_id, has_manager, manager_email)
    with db.engine().begin() as c:
        db.ensure_user(c, user_id)
        c.execute(update(db.users).where(db.users.c.id == user_id).values(has_manager=has, manager_email=email))
    return {"has_manager": has, "manager_email": email}


# ---------- display name (sign-off on emails and EODs) ----------
def get_display_name(user_id: str) -> str | None:
    with db.engine().connect() as c:
        return c.execute(select(db.users.c.display_name).where(db.users.c.id == user_id)).scalar()


@_changed
def set_display_name(user_id: str, name: str) -> str:
    name = " ".join((name or "").split())[:255]
    if not name:
        raise ValueError("The name is empty.")
    with db.engine().begin() as c:
        db.ensure_user(c, user_id)
        c.execute(update(db.users).where(db.users.c.id == user_id).values(display_name=name))
    return name


# ---------- pending sign-in links (in memory) ----------
def new_pending(user_id: str, toolkit: str, role: str | None = None, manager: dict | None = None,
                remember: bool = True) -> str:
    """One-time state for a sign-in link, so the callback knows who and what it is for."""
    state = secrets.token_urlsafe(24)
    now = time.time()
    with _lock:
        for k in [k for k, v in _pending.items() if now - v["created"] > PENDING_TTL]:
            _pending.pop(k, None)
        # role is only applied after Google sign-in proves the email is theirs
        _pending[state] = {"user_id": user_id, "toolkit": toolkit, "account_id": None, "created": now,
                           "role": valid_role(role), "manager": manager, "remember": bool(remember)}  # manager: already validated, or None
    return state


def set_pending_account(state: str, account_id: str) -> None:
    with _lock:
        if state in _pending:
            _pending[state]["account_id"] = account_id


def update_pending(state: str, **values) -> None:
    """Extra details for a pending sign-in, e.g. the nonce and return address of a Google sign-in."""
    with _lock:
        if state in _pending:
            _pending[state].update(values)


def take_pending(state: str) -> dict | None:
    with _lock:
        p = _pending.pop(state, None)
    if p and time.time() - p["created"] <= PENDING_TTL:
        return p
    return None


# ---------- one-time import of the old JSON files ----------
def import_legacy_files(data_dir: Path) -> int:
    """Move data/devices.json and data/accounts.json (from before MySQL) into the database. Returns rows imported."""
    imported = 0
    dev_file, acc_file = data_dir / "devices.json", data_dir / "accounts.json"
    with db.engine().begin() as c:
        if dev_file.exists():
            for token_hash, entry in json.loads(dev_file.read_text(encoding="utf-8") or "{}").items():
                if c.execute(select(db.devices).where(db.devices.c.token_hash == token_hash)).first():
                    continue
                db.ensure_user(c, entry["user_id"])
                created = db.utcnow() - timedelta(seconds=max(0, time.time() - entry.get("created", time.time())))
                c.execute(db.devices.insert().values(token_hash=token_hash, user_id=entry["user_id"], created_at=created))
                imported += 1
            dev_file.rename(dev_file.with_suffix(".json.imported"))
    if acc_file.exists():
        for user_id, toolkits in json.loads(acc_file.read_text(encoding="utf-8") or "{}").items():
            for toolkit, account_id in toolkits.items():
                set_verified_account(user_id, toolkit, account_id)
                imported += 1
        acc_file.rename(acc_file.with_suffix(".json.imported"))
    return imported
