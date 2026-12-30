"""Web UI backend: serves frontend/ and exposes the agent over a small JSON API.

    python server.py            -> open http://127.0.0.1:8000

Sign-in (see auth.py): email -> Composio's Google sign-in -> we check the Gmail address matches -> device cookie.
    GET  /api/me                                           -> {user_id} or {user_id: null}
    POST /api/session   {user_id}                          -> {status: "sign_in" | "connect", steps} or
                                                              {status: "ready", session_id, user_id}
    POST /api/connect   {user_id, toolkit}                 -> {redirect_url}   (Composio's hosted sign-in)
    GET  /api/auth/callback?state=...                      <- Composio sends the browser back here
    GET  /api/google/callback?state=...&code=...           <- Google sends the browser back here (Sign in with
                                                              Google, when GOOGLE_CLIENT_ID is set; see google_signin.py)
    POST /api/logout
    POST /api/manager   {has_manager, manager_email}       -> reporting manager (Cc on EOD reports)

Agent (need the device cookie of the session's user):
    POST /api/chat      {session_id, message}              -> {status: "working", job_id}
    POST /api/approve   {session_id, decisions}            -> {status: "working", job_id}
    GET  /api/job/{job_id}?session_id=...                  -> {status: "working", seconds} ... then the Turn
    POST /api/notes     {session_id, title, summary, action_items, notes} -> {path}

A Turn is {status: "done", reply, todos} or {status: "needs_approval", approvals: [...]}.
"""
import json
import os
import re
import socket
import threading
from contextlib import asynccontextmanager
import sys
import time
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import quote, urlparse

from dotenv import load_dotenv

load_dotenv()
# Every time the app shows or writes is India time (IST), also on a server whose clock is UTC (Azure): the process
# runs in AGENT_TIMEZONE, so even a plain datetime.now() is IST.
os.environ["TZ"] = os.getenv("AGENT_TIMEZONE", "Asia/Kolkata")
if hasattr(time, "tzset"):  # Linux / macOS (Azure App Service); Windows uses the PC's own zone
    time.tzset()
from datetime_tools import TZ  # noqa: E402 - India time (IST)
import netfix  # noqa: E402,F401 - IPv4 first for every outgoing connection (see netfix.py)
import uvicorn
from fastapi import FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from langchain_core.messages import HumanMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command
from pydantic import BaseModel, Field

import auth
import claude_code
import company_holidays
import composio_setup as cs
import crew
import db
import eod
import google_signin
import memory
import clients
import summaries
import tracker
import upcoming
import work_report
import workbench
import dashboard
from agent import make_agent, pending_writes
from chat import OUTPUT_DIR, append_turn, new_transcript

ROOT = Path(__file__).parent  # backend/
FRONTEND = ROOT.parent / "frontend" / "out"  # static Next.js export, built by `npm run build` in frontend/
VERIFY_TOOLKIT = "gmail"  # signing in with Google through this toolkit proves who the user is
# The address people open the app at, e.g. https://eod.yourcompany.com. Used for the sign-in return link.
PUBLIC_URL = os.getenv("PUBLIC_URL", "").rstrip("/")
STARTED_AT = time.time()  # reported by /api/me so `npm run dev` can warn about a backend older than the code

@asynccontextmanager
async def _lifespan(_app):
    """Startup: check the database, load holidays, start the summary scheduler. Shutdown: stop the scheduler."""
    connect_database()
    start_scheduler()
    yield
    stop_scheduler()


app = FastAPI(title="Connected-apps agent", lifespan=_lifespan)
_checkpointer = InMemorySaver()  # chat history for all sessions, lost when the server stops
_agents: dict[str, object] = {}  # one agent per user_id (creating one opens a Composio session)
_sessions: dict[str, dict] = {}
_lock = threading.Lock()


def _warm_agent(user_id: str) -> None:
    """Build (and cache) the user's assistant ahead of their first message. Errors surface on that message."""
    try:
        agent_for(user_id)
    except Exception as e:  # noqa: BLE001
        print(f"Couldn't prepare the assistant for {user_id} yet: {e}")


def agent_for(user_id: str):
    """One agent per user. Rebuilt when their saved sign-off name changes (it's part of the agent's instructions)."""
    name = auth.get_display_name(user_id)
    with _lock:
        cached = _agents.get(user_id)
        key = (name, auth.get_role(user_id))  # both are part of the agent's instructions (sign-off, role's EOD format)
        if not cached or cached[1] != key:
            _agents[user_id] = (make_agent(user_id, _checkpointer), (auth.get_display_name(user_id), key[1]))
        return _agents[user_id][0]


def current_user(request: Request) -> str | None:
    return auth.device_user(request.cookies.get(auth.COOKIE))


def get_session(session_id: str, request: Request) -> dict:
    s = _sessions.get(session_id)
    if not s:
        raise HTTPException(404, "Session expired. Reload the page to start a new one.")
    if current_user(request) != s["user_id"]:
        raise HTTPException(401, "Please sign in again.")
    return s


def app_base_url(request: Request) -> str:
    """Where Composio should send the browser back to: PUBLIC_URL, or the page's own origin when it's safe."""
    if PUBLIC_URL:
        return PUBLIC_URL
    origin = request.headers.get("origin") or str(request.base_url).rstrip("/")
    host = (urlparse(origin).hostname or "").lower()
    allowed = {"localhost", "127.0.0.1", (request.url.hostname or "").lower()}
    if host not in allowed:
        # Only build sign-in return links to addresses we know (a forged Origin must not receive the sign-in).
        raise HTTPException(
            400,
            f"This page was opened at {origin}. To sign in from that address (e.g. a tunnel), set "
            f"PUBLIC_URL={origin} in .env and restart `npm run dev`.",
        )
    return origin.rstrip("/")


def save_turn(s: dict, question: str, reply: str, todos: list) -> None:
    """Store both sides of a finished turn in MySQL, title the conversation, and persist any memory the agent saved."""
    t = db.conversations
    with db.engine().begin() as c:
        now = db.utcnow()
        if question:
            c.execute(db.messages.insert().values(conversation_id=s["id"], role="user", content=question, created_at=now))
        c.execute(db.messages.insert().values(
            conversation_id=s["id"], role="assistant", content=reply, todos=todos or None, created_at=now))
        if question and not s.get("titled"):
            c.execute(t.update().where(t.c.id == s["id"]).values(title=question[:250]))
            s["titled"] = True
    memory.save_memory(s["user_id"])


def run_turn(s: dict, payload) -> dict:
    """Invoke the agent; return either the final reply or the approvals it is waiting for."""
    if s.get("agent") is None:  # built in the background at sign-in; waits here only if that isn't finished yet
        s["agent"] = agent_for(s["user_id"])
    result = s["agent"].invoke(payload, s["config"])
    interrupts = result.get("__interrupt__") or []
    if interrupts:
        s["pending"] = [i.id for i in interrupts]
        # the original tool calls, so an approval with edits can send the edited version (see /api/approve)
        s["pending_actions"] = {(i.id, n): {"name": r["name"], "args": r.get("args") or {}}
                                for i in interrupts for n, r in enumerate(i.value["action_requests"])}
        approvals = [
            {
                "interrupt_id": i.id,
                "index": n,
                "tool": r["name"],
                "description": r.get("description") or "",
                # The individual app actions (e.g. GMAIL_SEND_EMAIL + its arguments) for a readable card.
                "actions": eod.preview(s["user_id"], r.get("args") or {}) if r["name"] == eod.TOOL_NAME
                else eod.pick_preview(r.get("args") or {}) if r["name"] == eod.PICK_TOOL
                else crew.preview(s["user_id"], r.get("args") or {}) if r["name"] == crew.REQUEST_TOOL
                else pending_writes({"name": r["name"], "args": r.get("args") or {}}),
            }
            for i in interrupts
            for n, r in enumerate(i.value["action_requests"])
        ]
        return {"status": "needs_approval", "approvals": approvals}
    s["pending"] = []
    reply = result["messages"][-1].text
    todos = result.get("todos") or []
    question = s.pop("question", "")
    append_turn(s["transcript"], question, reply, todos)  # markdown copy in outputs/
    save_turn(s, question, reply, todos)
    return {"status": "done", "reply": reply, "todos": todos}


class NewSession(BaseModel):
    user_id: str
    role: str | None = None  # one of db.ROLES; saved once the device is verified as this user
    has_manager: bool | None = None  # "Do you have a reporting manager?" (Cc on EOD reports)
    manager_email: str | None = None
    person: str | None = None  # on a shared team login (auth.shared_logins): whose account, by name


class ManagerIn(BaseModel):
    has_manager: bool
    manager_email: str | None = None


class ChatIn(BaseModel):
    session_id: str
    message: str


class Decision(BaseModel):
    interrupt_id: str
    index: int
    approve: bool
    feedback: str = ""
    edited_body: str | None = None  # EOD only: the email body as the user edited it in the approval card
    edited_rows: list[dict] | None = None  # EOD only: the Daily Work Report rows as the user edited them (Interns)
    keep: list[int] | None = None  # "Should these go in?" card: the items the user ticked (0-based)


class EodBodyIn(BaseModel):
    body_html: str


class ApproveIn(BaseModel):
    session_id: str
    decisions: list[Decision]


class ActionItem(BaseModel):
    text: str
    done: bool = False


class NotesIn(BaseModel):
    session_id: str
    title: str = ""
    summary: str = ""
    action_items: list[ActionItem | str] = []  # plain strings are accepted as open items
    notes: str = ""


class ConnectIn(BaseModel):
    user_id: str
    toolkit: str
    role: str | None = None
    has_manager: bool | None = None
    manager_email: str | None = None
    remember: bool = True  # "Remember me" on the sign-in page


def _manager_answer(user_id: str, has_manager: bool | None, manager_email: str | None) -> dict | None:
    """Validated sign-in answer about the reporting manager, or None if it wasn't given."""
    if has_manager is None:
        return None
    try:
        has, email = auth.clean_manager(user_id, has_manager, manager_email)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    return {"has_manager": has, "manager_email": email}


def _eod_info(user_id: str) -> dict:
    m = auth.get_manager(user_id)
    return {**m, **eod.fixed_recipients(), "workbench": workbench.is_member(user_id)}


@app.get("/api/apps")
async def list_apps(request: Request):
    """The signed-in user's apps (required and optional) and whether each is connected."""
    user_id = current_user(request)
    if not user_id:
        raise HTTPException(401, "Please sign in again.")
    try:
        return {"apps": await run_in_threadpool(cs.toolkit_status, user_id)}
    except Exception as e:
        raise HTTPException(500, f"Could not reach Composio: {e}") from e


@app.get("/api/me")
async def me(request: Request, response: Response):
    token = request.cookies.get(auth.COOKIE)
    found = await run_in_threadpool(auth.device, token)
    user_id = found[0] if found else None
    if found and found[1]:  # remembered: the year starts again from today's visit
        _set_device_cookie(response, request, token, True)
    role = await run_in_threadpool(auth.get_role, user_id) if user_id else None
    info = await run_in_threadpool(_eod_info, user_id) if user_id else eod.fixed_recipients()
    return {"user_id": user_id, "role": role, "roles": db.ROLES, "started_at": STARTED_AT,
            "shared_logins": auth.shared_logins(), "shared_people": auth.team_emails(), "leaders": auth.leaders(),
            "google_signin": google_signin.enabled(),
            "dashboard_preview": bool(user_id) and auth.dashboard_preview()
            and await run_in_threadpool(workbench.is_member, user_id), **info}


@app.post("/api/manager")
async def set_manager(body: ManagerIn, request: Request):
    """Change the signed-in user's reporting manager (Cc on their EOD reports)."""
    user_id = current_user(request)
    if not user_id:
        raise HTTPException(401, "Please sign in again.")
    try:
        await run_in_threadpool(auth.set_manager, user_id, body.has_manager, body.manager_email)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    return await run_in_threadpool(_eod_info, user_id)


def _shared_defaults(user_id: str, person: str | None) -> None:
    """A person on a shared login: their name (sign-off on EODs, Workbench) and no reporting manager, unless set."""
    if not auth.get_display_name(user_id):
        name = " ".join((person or "").split()) or auth._name_from_email(user_id)
        auth.set_display_name(user_id, name)
    if auth.get_manager(user_id).get("has_manager") is None:
        auth.set_manager(user_id, False, None)


@app.get("/api/profiles")
async def profiles(request: Request):
    """Everyone with a profile on the signed-in person's shared login (e.g. techops@...), to clean up duplicates."""
    user_id = current_user(request)
    if not user_id:
        raise HTTPException(401, "Please sign in again.")
    login = auth.login_for(user_id)
    if not login:
        return {"login": None, "profiles": []}
    found = await run_in_threadpool(auth.shared_profiles, login)
    return {"login": login, "profiles": [{**p, "you": p["id"] == user_id} for p in found]}


@app.delete("/api/profiles/{profile_id}")
async def delete_profile(profile_id: str, request: Request):
    """Delete another profile on the same shared login (e.g. one made by typing a name differently), with its data."""
    user_id = current_user(request)
    if not user_id:
        raise HTTPException(401, "Please sign in again.")
    target = auth.normalize_email(profile_id)
    if not target or not auth.login_for(user_id) or auth.login_for(target) != auth.login_for(user_id):
        raise HTTPException(403, "You can only delete profiles on your own shared login.")
    if not auth.is_profile(target):
        raise HTTPException(400, "That's a team member's own account; it can't be deleted here.")
    if target == user_id:
        raise HTTPException(400, "You can't delete the profile you're signed in with. Sign in as another one first.")
    try:
        accounts = await run_in_threadpool(auth.delete_profile, target)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    for account in accounts:  # their Composio connections (best effort: the rows are gone either way)
        try:
            await run_in_threadpool(cs.delete_account, account)
        except Exception:
            pass
    with _lock:
        _agents.pop(target, None)
    for sid in [k for k, v in _sessions.items() if v["user_id"] == target]:
        _sessions.pop(sid, None)
    return {"deleted": target}


@app.post("/api/session")
async def create_session(body: NewSession, request: Request):
    user_id = auth.normalize_email(body.user_id)
    if not user_id:
        raise HTTPException(400, "Enter a valid email address.")
    if user_id in auth.shared_logins():  # the team's shared login: each person has their own account on it
        if not (body.person or "").strip():
            return {"status": "choose_name", "user_id": user_id}
        try:
            user_id = await run_in_threadpool(auth.match_person, user_id, body.person)  # same name -> same person
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
    shared = auth.is_shared(user_id)
    if shared:  # always Tech & Automation; no role or manager question
        body.role = auth.SHARED_ROLE
    leader = auth.is_leader(user_id)
    if leader:  # the CEO: no role or manager question; set once the device is verified
        body.role, body.has_manager = None, None
    try:
        steps = await run_in_threadpool(cs.toolkit_status, user_id)
    except Exception as e:  # bad API key, network, etc.
        raise HTTPException(500, f"Could not reach Composio: {e}") from e

    if body.role and not auth.valid_role(body.role):
        raise HTTPException(400, f"Choose a role: {', '.join(db.ROLES)}.")
    manager = _manager_answer(user_id, body.has_manager, body.manager_email)
    if current_user(request) != user_id:  # this device hasn't proven it's this person yet
        return {"status": "sign_in", "user_id": user_id, "steps": [s for s in steps if not s.get("optional")]}
    if body.role:  # verified device: the role they picked is theirs to set
        await run_in_threadpool(auth.set_role, user_id, body.role)
    if shared:
        await run_in_threadpool(_shared_defaults, user_id, body.person)
    if leader:
        await run_in_threadpool(auth.make_leader, user_id)
    if manager:
        await run_in_threadpool(auth.set_manager, user_id, manager["has_manager"], manager["manager_email"])
    role = await run_in_threadpool(auth.get_role, user_id)
    if not role:  # signed up before roles existed
        return {"status": "choose_role", "user_id": user_id, "roles": db.ROLES}
    info = await run_in_threadpool(_eod_info, user_id)
    if info["has_manager"] is None:  # signed up before the reporting-manager question existed
        return {"status": "choose_manager", "user_id": user_id, **eod.fixed_recipients()}
    required = [s for s in steps if not s.get("optional")]
    if not all(s["connected"] for s in required):  # optional apps (e.g. Granola) are connected later from the rail
        return {"status": "connect", "user_id": user_id, "steps": required}

    # Building the assistant fetches its tools from Composio and takes a while on a cold server. Don't make sign-in
    # wait for it: start it in the background; the first chat turn picks it up (or waits for it) in run_turn.
    threading.Thread(target=_warm_agent, args=(user_id,), daemon=True, name=f"agent-{user_id}").start()
    session_id = uuid.uuid4().hex
    def start_conversation():
        with db.engine().begin() as c:
            db.ensure_user(c, user_id)
            c.execute(db.conversations.insert().values(id=session_id, user_id=user_id, started_at=db.utcnow()))

    await run_in_threadpool(start_conversation)
    _sessions[session_id] = {
        "id": session_id,
        "user_id": user_id,
        "agent": None,  # set on the first turn (agent_for is cached per user, so this is quick once warmed)
        "config": {"configurable": {"thread_id": session_id}},
        "transcript": new_transcript(user_id),
        "pending": [],
    }
    return {"status": "ready", "session_id": session_id, "user_id": user_id, "role": role, "apps": steps, **info}


@app.post("/api/connect")
async def connect(body: ConnectIn, request: Request):
    """Start Composio's hosted sign-in. Gmail doubles as identity check; other apps need a signed-in device."""
    user_id = auth.normalize_email(body.user_id)
    toolkit = body.toolkit.strip().lower()
    if not user_id:
        raise HTTPException(400, "Enter a valid email address.")
    if toolkit not in cs.ALL_TOOLKITS:
        raise HTTPException(400, "Unknown app.")
    if user_id in auth.shared_logins():
        raise HTTPException(400, "This is the team's shared login: enter your name first.")
    if auth.is_shared(user_id):
        body.role = auth.SHARED_ROLE
    if auth.is_leader(user_id):
        body.role, body.has_manager = None, None
    if toolkit not in await run_in_threadpool(cs.user_toolkits, user_id):  # e.g. Google Calendar is for RMs only
        raise HTTPException(403, "That app isn't available for your role.")
    if toolkit != VERIFY_TOOLKIT and current_user(request) != user_id:
        raise HTTPException(401, "Sign in with Google first.")
    manager = _manager_answer(user_id, body.has_manager, body.manager_email)
    if toolkit == VERIFY_TOOLKIT and current_user(request) != user_id and google_signin.enabled():
        # Sign in with Google itself (name and email only). Gmail is connected through Composio afterwards.
        state = auth.new_pending(user_id, "google", body.role, manager, body.remember)
        nonce, redirect_uri = google_signin.new_nonce(), f"{app_base_url(request)}{google_signin.CALLBACK_PATH}"
        auth.update_pending(state, nonce=nonce, redirect_uri=redirect_uri)
        hint = user_id if user_id in auth.mailboxes(user_id) else sorted(auth.mailboxes(user_id))[0]
        return {"redirect_url": google_signin.auth_url(state, nonce, redirect_uri, hint)}
    state = auth.new_pending(user_id, toolkit, body.role, manager, body.remember)
    callback = f"{app_base_url(request)}/api/auth/callback?state={state}"
    try:
        redirect_url, account_id = await run_in_threadpool(cs.start_link, user_id, toolkit, callback)
    except Exception as e:
        raise HTTPException(500, f"Could not start sign-in: {e}") from e
    auth.set_pending_account(state, account_id)
    return {"redirect_url": redirect_url}


def _finish_sign_in(p: dict, device_user: str | None) -> tuple[str, str | None]:
    """Runs after Composio redirects back. Returns (where to send the browser, new device token or None)."""
    user_id, toolkit, account_id = p["user_id"], p["toolkit"], p["account_id"]
    if not account_id:
        return "/?auth_error=expired", None
    status = ""
    for _ in range(10):  # the connection can take a moment to turn ACTIVE
        status = cs.account_status(account_id)
        if status == "ACTIVE":
            break
        time.sleep(1)
    if status != "ACTIVE":
        return "/?auth_error=not_connected", None

    token = None
    if toolkit == VERIFY_TOOLKIT:
        address = (cs.gmail_address(user_id, account_id) or "").lower()
        if address not in auth.mailboxes(user_id):  # on the team login: its mailbox (or a dedicated person's own)
            cs.delete_account(account_id)  # never keep someone else's mailbox under this id
            return f"/?auth_error=mismatch&got={quote(address or 'unknown')}", None
        token = auth.issue_device(user_id, p.get("remember", True))
        if p.get("role"):  # chosen on the first screen; saved now that we know the email is theirs
            auth.set_role(user_id, p["role"])
        if p.get("manager"):  # reporting manager answer from the first screen, same rule
            auth.set_manager(user_id, p["manager"]["has_manager"], p["manager"]["manager_email"])
    elif device_user != user_id:
        cs.delete_account(account_id)
        return "/?auth_error=expired", None

    auth.set_verified_account(user_id, toolkit, account_id)
    cs.remove_older_accounts(user_id, toolkit, keep_id=account_id)
    with _lock:
        _agents.pop(user_id, None)  # rebuild with the fresh connection on next use
    clients.forget(user_id)
    upcoming.forget(user_id)  # e.g. Granola just connected: its meetings belong in the sidebar now
    return f"/?connected={quote(toolkit)}", token


@app.get("/api/auth/callback")
async def auth_callback(request: Request, state: str = ""):
    p = auth.take_pending(state)
    if not p:
        return RedirectResponse("/?auth_error=expired", status_code=303)
    try:
        location, token = await run_in_threadpool(_finish_sign_in, p, current_user(request))
    except Exception:
        return RedirectResponse("/?auth_error=failed", status_code=303)
    resp = RedirectResponse(location, status_code=303)
    if token:
        _set_device_cookie(resp, request, token, p.get("remember", True))
    return resp


def _finish_google_sign_in(p: dict, code: str) -> tuple[str, str | None]:
    """Runs after Google redirects back. Returns (where to send the browser, new device token or None)."""
    user_id = p["user_id"]
    try:
        address = google_signin.finish(code, p.get("redirect_uri") or "", p.get("nonce") or "")
    except google_signin.SignInError as e:
        print(f"Google sign-in for {user_id} didn't complete: {e}")
        return f"/?auth_error={quote(e.code)}", None
    if address not in auth.mailboxes(user_id):  # on the team login: its mailbox (or a dedicated person's own)
        return f"/?auth_error=mismatch&got={quote(address or 'unknown')}", None
    token = auth.issue_device(user_id, p.get("remember", True))
    if p.get("role"):  # chosen on the first screen; saved now that we know the email is theirs
        auth.set_role(user_id, p["role"])
    if p.get("manager"):
        auth.set_manager(user_id, p["manager"]["has_manager"], p["manager"]["manager_email"])
    return "/?signed_in=google", token


@app.get(google_signin.CALLBACK_PATH)
async def google_callback(request: Request, state: str = "", code: str = "", error: str = ""):
    """Google sends the browser back here after sign-in (or with ?error=access_denied if they cancelled)."""
    p = auth.take_pending(state)
    if not p or p.get("toolkit") != "google":
        return RedirectResponse("/?auth_error=expired", status_code=303)
    if error:
        return RedirectResponse("/?auth_error=cancelled", status_code=303)
    try:
        location, token = await run_in_threadpool(_finish_google_sign_in, p, code)
    except Exception as e:  # noqa: BLE001
        print(f"Google sign-in failed: {e}")
        return RedirectResponse("/?auth_error=failed", status_code=303)
    resp = RedirectResponse(location, status_code=303)
    if token:
        _set_device_cookie(resp, request, token, p.get("remember", True))
    return resp


def _set_device_cookie(resp: Response, request: Request, token: str, remember: bool) -> None:
    """Remembered: kept for a year (renewed on each visit). Not: a browser-session cookie, gone when it closes."""
    secure = request.url.scheme == "https" or PUBLIC_URL.startswith("https://")
    resp.set_cookie(auth.COOKIE, token, max_age=auth.COOKIE_MAX_AGE if remember else None, httponly=True,
                    samesite="lax", secure=secure)


@app.post("/api/logout")
async def logout(request: Request):
    auth.revoke_device(request.cookies.get(auth.COOKIE))
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(auth.COOKIE)
    return resp


class LeaveIn(BaseModel):
    date: str  # YYYY-MM-DD
    end: str | None = None  # optional last day of a range (YYYY-MM-DD)
    on: bool = True


def _iso(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as e:
        raise HTTPException(400, "Dates must be YYYY-MM-DD.") from e


RM_ROLE = "Relationship Manager"


async def _rm_user(request: Request, what: str = "Client folders") -> str:
    """The signed-in user, if they are a Relationship Manager (client folders, Client Tracker)."""
    user_id = current_user(request)
    if not user_id:
        raise HTTPException(401, "Please sign in again.")
    if await run_in_threadpool(auth.get_role, user_id) != RM_ROLE:
        raise HTTPException(403, f"{what} is only for Relationship Managers.")
    return user_id


@app.get("/api/clients")
async def client_folders(request: Request, refresh: bool = False):
    """RM only: their part of the client master list (imported monthly with `python clients.py import <file>`) and
    their meetings sorted into existing / prospects folders."""
    user_id = await _rm_user(request)
    return await run_in_threadpool(clients.folders, user_id, refresh)


class TrackerIn(BaseModel):
    data: dict
    rev: int  # the rev the page loaded; a save from an older rev is refused (409)


@app.get("/api/tracker")
async def get_tracker(request: Request):
    """RM only: the signed-in user's own Client Tracker document (never anyone else's)."""
    user_id = await _rm_user(request, "The Client Tracker")
    return await run_in_threadpool(tracker.get, user_id)


@app.put("/api/tracker")
async def save_tracker(body: TrackerIn, request: Request):
    user_id = await _rm_user(request, "The Client Tracker")
    try:
        return await run_in_threadpool(tracker.put, user_id, body.data, body.rev)
    except tracker.Conflict as e:
        return JSONResponse(status_code=409, content={"detail": str(e), "current": e.current})
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@app.get("/api/tracker/calendar")
async def tracker_calendar(request: Request, refresh: bool = False):
    """RM only: their Google Calendar (meetings and reminders) for today and the next 30 days,
    shown in the Client Tracker's Meetings and Follow-ups & reminders."""
    user_id = await _rm_user(request, "The Client Tracker")
    return await run_in_threadpool(upcoming.tracker_calendar, user_id, refresh)


@app.get("/api/tracker/meetings")
async def tracker_meetings(request: Request):
    """RM only: their client meetings saved in the meeting history graph (last 180 days), which the Client Tracker
    logs once each as a conversation with that client."""
    import meeting_graph

    import meeting_notes

    user_id = await _rm_user(request, "The Client Tracker")
    if not meeting_graph.enabled():
        return {"enabled": False, "meetings": [], "not_client": []}
    feed = await run_in_threadpool(meeting_graph.tracker_feed, user_id)
    said = await run_in_threadpool(meeting_notes.overrides, user_id)
    # meetings the RM marked "not a client meeting": the tracker takes out the conversation it logged for them
    return {"enabled": True, "meetings": feed, "not_client": [k for k, v in said.items() if not v["client_meeting"]]}


@app.post("/api/tracker/investor-report")
async def tracker_investor_report(request: Request, file: UploadFile = File(...), apply: bool = False,
                                  add_new: bool = False, zero_missing: bool = False):
    """RM only: update client AUM or SIP in their own Client Tracker from the back office's Investor Report or SIP
    Investor Report (.xlsx; the kind is read from the file). apply=false: preview what would change; apply=true: save
    it (add_new: also add investors not in the tracker; zero_missing: set clients missing from the report to 0)."""
    import investor_report

    user_id = await _rm_user(request, "The Client Tracker")
    content = await file.read(investor_report.MAX_BYTES + 1)
    if len(content) > investor_report.MAX_BYTES:
        raise HTTPException(400, "The report is larger than 5 MB.")
    try:
        if not apply:
            return await run_in_threadpool(investor_report.preview, user_id, content)
        return await run_in_threadpool(investor_report.apply, user_id, content, file.filename, add_new,
                                     zero_missing)
    except investor_report.BadReport as e:
        raise HTTPException(400, str(e)) from e
    except tracker.Conflict as e:
        raise HTTPException(409, "Your tracker kept changing while the report was applied. Please try again.") from e


# ---------- Claude Code (Tech & Automation): see claude_code.py ----------
async def _tech_user(request: Request) -> str:
    user_id = current_user(request)
    if not user_id:
        raise HTTPException(401, "Please sign in again.")
    if not await run_in_threadpool(workbench.is_member, user_id):
        raise HTTPException(403, f"Claude Code and the Workbench are only for the {claude_code.ROLE} team.")
    return user_id


def _today_range() -> tuple[datetime, datetime]:
    from datetime_tools import TZ

    now = datetime.now(TZ)
    lo = now.replace(hour=0, minute=0, second=0, microsecond=0)
    return lo, lo + timedelta(days=1)


@app.get("/api/claude-code")
async def claude_code_status(request: Request):
    """Tech & Automation: connected computers, last upload, today's sessions."""
    user_id = await _tech_user(request)
    return await run_in_threadpool(claude_code.status, user_id, *_today_range())


@app.post("/api/claude-code/connect")
async def claude_code_connect(request: Request):
    """A new upload key for one computer, and the one-line command that installs the uploader with it.
    The key is shown only in this answer; the server keeps only its hash."""
    user_id = await _tech_user(request)
    base = app_base_url(request)
    token = await run_in_threadpool(claude_code.issue_token, user_id)
    script = f"{base}/api/claude-code/uploader.py"
    return {
        "server": base,
        "token": token,
        "commands": {
            "windows": (f'$ErrorActionPreference="Stop"; $d="$HOME\\.armspace"; New-Item -ItemType Directory -Force $d | Out-Null; '
                        f'irm "{script}" -OutFile "$d\\armspace_claude_sync.py"; '
                        f'python "$d\\armspace_claude_sync.py" connect --server "{base}" --token "{token}"'),
            "unix": (f'mkdir -p ~/.armspace && curl -fsSL "{script}" -o ~/.armspace/armspace_claude_sync.py && '
                     f'python3 ~/.armspace/armspace_claude_sync.py connect --server "{base}" --token "{token}"'),
        },
    }


@app.post("/api/claude-code/disconnect")
async def claude_code_disconnect(request: Request):
    """Revoke every upload key of the signed-in user. Sessions already uploaded stay."""
    user_id = await _tech_user(request)
    removed = await run_in_threadpool(claude_code.revoke_all, user_id)
    return {"revoked": removed, **(await run_in_threadpool(claude_code.status, user_id, *_today_range()))}


@app.get("/api/claude-code/uploader.py")
async def claude_code_uploader():
    """The uploader script people run on their own computer (no secrets in it)."""
    return FileResponse(ROOT / "armspace_claude_sync.py", media_type="text/x-python",
                        filename="armspace_claude_sync.py")


MAX_CLAUDE_UPLOAD = 10 * 1024 * 1024


async def _key_user(request: Request, machine: str | None = None) -> str:
    """The owner of the upload key in `Authorization: Bearer acc_...`, if they are still Tech & Automation."""
    header = request.headers.get("authorization") or ""
    token = header[7:].strip() if header.lower().startswith("bearer ") else ""
    user_id = await run_in_threadpool(claude_code.token_user, token, machine)
    if not user_id:
        raise HTTPException(401, "This upload key isn't valid any more. Connect Claude Code again in ArmSpace.")
    if not await run_in_threadpool(workbench.is_member, user_id):
        raise HTTPException(403, f"You aren't on the {claude_code.ROLE} team in ArmSpace, so Claude Code isn't used.")
    return user_id


@app.post("/api/claude-code/ping")
async def claude_code_ping(request: Request):
    body = await request.json() if int(request.headers.get("content-length") or 0) else {}
    return {"user_id": await _key_user(request, (body or {}).get("machine"))}


@app.post("/api/claude-code/upload")
async def claude_code_upload(request: Request):
    if int(request.headers.get("content-length") or 0) > MAX_CLAUDE_UPLOAD:
        raise HTTPException(413, "Upload too large: send fewer sessions at a time.")
    user_id = await _key_user(request)
    raw = await request.body()
    if len(raw) > MAX_CLAUDE_UPLOAD:
        raise HTTPException(413, "Upload too large: send fewer sessions at a time.")
    try:
        return await run_in_threadpool(claude_code.store_upload, user_id, json.loads(raw or b"{}"))
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@app.post("/api/claude-code/revoke")
async def claude_code_revoke(request: Request):
    """The uploader's `disconnect`: revoke the key it was called with (works even if the role has changed)."""
    header = request.headers.get("authorization") or ""
    token = header[7:].strip() if header.lower().startswith("bearer ") else ""
    if not await run_in_threadpool(claude_code.token_user, token):
        raise HTTPException(401, "This upload key isn't valid any more.")
    await run_in_threadpool(claude_code.revoke_token, token)
    return {"revoked": 1}


# ---------- Daily Work Report workbook: see work_report.py ----------
@app.get("/api/dashboard")
async def leadership_dashboard(request: Request):
    """The CEO's dashboard: the Tech & Automation team's projects, deliverables, EODs, leave and Claude Code activity."""
    user_id = current_user(request)
    if not user_id:
        raise HTTPException(401, "Please sign in again.")
    allowed = await run_in_threadpool(auth.is_leader, user_id) or (
        auth.dashboard_preview() and await run_in_threadpool(workbench.is_member, user_id))  # the team's preview
    if not allowed:
        raise HTTPException(403, "The dashboard is only for the leadership team.")
    return await run_in_threadpool(dashboard.tech_team)


@app.get("/api/workbench")
async def workbench_board(request: Request):
    """Workbench (Tech & Automation): the person's Claude Code projects with start dates, status and recent sessions."""
    user_id = await _tech_user(request)
    return {**(await run_in_threadpool(workbench.board, user_id)),
            "claude_code": await run_in_threadpool(claude_code.status, user_id, *_today_range())}


@app.post("/api/workbench/github-sync")
async def workbench_github_sync(request: Request):
    """Workbench → Sync GitHub: read the team's GitHub repos again, handle commits no webhook delivered (last 7 days,
    github_sync.import_missed). Who made each commit is picked in the Workbench, not worked out. Returns {imported}."""
    await _tech_user(request)
    import github_repos
    import github_sync

    def run():
        github_repos.repos(force=True)
        got = github_sync.import_missed(every_repo=True, log=lambda m: print(f"GitHub sync: {m}"))
        return {"imported": got["done"]}

    return await run_in_threadpool(run)


@app.post("/api/workbench/projects")
async def workbench_add(request: Request):
    """Add a project by hand: {name, description?, start_date?, status?}."""
    user_id = await _tech_user(request)
    try:
        body = await request.json()
    except ValueError:
        raise HTTPException(400, "Expected JSON.") from None
    if not isinstance(body, dict):
        raise HTTPException(400, "Expected a JSON object.")
    try:
        return await run_in_threadpool(workbench.add_project, user_id, body)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None


@app.delete("/api/workbench/projects/{key:path}")
async def workbench_delete(key: str, request: Request):
    user_id = await _tech_user(request)
    try:
        return await run_in_threadpool(workbench.delete_project, user_id, key)
    except LookupError as e:
        raise HTTPException(404, str(e)) from None


@app.post("/api/workbench/architecture/{key:path}")
async def workbench_architecture(key: str, request: Request):
    """Draw a project's architecture diagram with the AI: {instruction?, current?}. Not saved: the page saves it."""
    user_id = await _tech_user(request)
    try:
        body = await request.json()
    except ValueError:
        body = {}
    if not isinstance(body, dict):
        raise HTTPException(400, "Expected a JSON object.")
    try:
        return await run_in_threadpool(workbench.draft_architecture, key, body)
    except LookupError as e:
        raise HTTPException(404, str(e)) from None
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    except Exception as e:  # noqa: BLE001 - the model or its connection
        print(f"Architecture draft for {key} failed: {type(e).__name__}: {e}")
        raise HTTPException(502, f"The AI couldn't draw it just now ({type(e).__name__}). Try again.") from None


@app.patch("/api/workbench/projects/{key:path}")
async def workbench_update(key: str, request: Request):
    user_id = await _tech_user(request)
    try:
        body = await request.json()
    except ValueError:
        raise HTTPException(400, "Expected JSON.") from None
    if not isinstance(body, dict):
        raise HTTPException(400, "Expected a JSON object.")
    try:
        return await run_in_threadpool(workbench.update_project, user_id, key, body)
    except LookupError as e:
        raise HTTPException(404, str(e)) from None
    except PermissionError as e:
        raise HTTPException(403, str(e)) from None
    except ValueError as e:
        raise HTTPException(400, str(e)) from None


@app.get("/api/work-report")
async def work_report_status(request: Request):
    user_id = current_user(request)
    if not user_id:
        raise HTTPException(401, "Please sign in again.")
    return await run_in_threadpool(work_report.status, user_id)


@app.post("/api/work-report/upload")
async def work_report_upload(request: Request, file: UploadFile = File(...)):
    """The user's own Daily Work Report workbook (.xlsx): it replaces their copy, and every EOD from now on adds its
    rows to it."""
    user_id = current_user(request)
    if not user_id:
        raise HTTPException(401, "Please sign in again.")
    name = Path(file.filename or "Daily_Work_Report.xlsx").name
    if Path(name).suffix.lower() != ".xlsx":
        raise HTTPException(400, "Use an Excel workbook (.xlsx).")
    data = await file.read(work_report.MAX_BYTES + 1)
    try:
        await run_in_threadpool(work_report.put, user_id, name, data)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    return await run_in_threadpool(work_report.status, user_id)


@app.delete("/api/work-report")
async def work_report_reset(request: Request):
    """Back to the company template: the user's own workbook is dropped."""
    user_id = current_user(request)
    if not user_id:
        raise HTTPException(401, "Please sign in again.")
    await run_in_threadpool(work_report.reset, user_id)
    return await run_in_threadpool(work_report.status, user_id)


@app.get("/api/work-report/download")
async def work_report_download(request: Request):
    """The user's workbook as it is now (after their last sent EOD; before that, their copy of the template)."""
    from fastapi.responses import Response

    user_id = current_user(request)
    if not user_id:
        raise HTTPException(401, "Please sign in again.")
    doc = await run_in_threadpool(work_report.get, user_id)
    if not doc:
        raise HTTPException(404, f"The Daily Work Report template isn't at {work_report.TEMPLATE}.")
    return Response(doc["data"], media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(doc['filename'])}"})


@app.post("/api/github/webhook")
async def github_webhook(request: Request):
    """GitHub push events -> Workbench deliverables (github_sync.py). No sign-in: GitHub signs each call with
    GITHUB_WEBHOOK_SECRET, and anything without a valid signature is refused."""
    import github_sync

    if not github_sync.secret():
        raise HTTPException(503, "GitHub isn't set up on this server (GITHUB_WEBHOOK_SECRET).")
    body = await request.body()
    if not github_sync.verify(body, request.headers.get("X-Hub-Signature-256")):
        raise HTTPException(401, "Bad signature.")
    event = request.headers.get("X-GitHub-Event", "")
    if event == "ping":
        return {"ok": True}
    if event != "push":
        return {"ok": True, "ignored": event}
    try:
        payload = json.loads(body)
    except ValueError:
        raise HTTPException(400, "Not JSON.") from None
    # answer GitHub at once (it gives up after 10 s); the AI and the Workbench update run in the background
    threading.Thread(target=lambda: _github_push(payload), daemon=True).start()
    return JSONResponse({"ok": True, "queued": len(payload.get("commits") or [])}, status_code=202)


def _github_push(payload: dict) -> None:
    import github_sync

    try:
        print(f"GitHub push: {github_sync.handle_push(payload, log=lambda m: print(f'GitHub push: {m}'))}")
    except Exception as e:  # never break the server
        print(f"GitHub push failed: {e}")


class WorkReportPreviewIn(BaseModel):
    session_id: str
    interrupt_id: str
    index: int
    edited_body: str | None = None
    edited_rows: list[dict] | None = None
    download: bool = False


@app.post("/api/eod/work-report/preview")
async def eod_work_report_preview(body: WorkReportPreviewIn, request: Request):
    """The Daily Work Report as it would be attached to the EOD waiting for approval (with the card's edits):
    a table to look at, or (download) the .xlsx file itself. Nothing is saved."""
    from fastapi.responses import Response

    s = get_session(body.session_id, request)
    action = (s.get("pending_actions") or {}).get((body.interrupt_id, body.index)) or {}
    if action.get("name") != eod.TOOL_NAME:
        raise HTTPException(404, "This EOD is no longer waiting for approval.")
    args = {**action["args"]}
    if body.edited_body:
        args["body_html"] = body.edited_body
    if body.edited_rows:
        args["final_rows"] = body.edited_rows
    filled = await run_in_threadpool(eod.filled_work_report, s["user_id"], args)
    if not filled:
        raise HTTPException(404, "This EOD has no Daily Work Report to attach.")
    day, rows, data = filled
    if body.download:
        name = work_report.attachment_name(day)
        return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"})
    return await run_in_threadpool(work_report.preview_grid, data, day, rows)


@app.get("/api/meetings/upcoming")
async def upcoming_meetings(request: Request, refresh: bool = False):
    """The signed-in user's meetings in the next two weeks, from Gmail calendar invites and Granola (merged)."""
    user_id = current_user(request)
    if not user_id:
        raise HTTPException(401, "Please sign in again.")
    return await run_in_threadpool(upcoming.upcoming_meetings, user_id, refresh)


# ---------- Meetings tab: one meeting's notes (meeting_notes.py) ----------
GRANOLA_ID = __import__("re").compile(r"^[A-Za-z0-9_-]{3,80}$")


def _when(value) -> datetime | None:
    """An ISO time from the page -> an aware datetime (no offset = India time)."""
    from datetime_tools import TZ

    if not value:
        return None
    try:
        d = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=TZ)


@app.get("/api/meetings/day")
async def meetings_of_day(request: Request, date: str):
    """The signed-in user's Granola meetings on one day (YYYY-MM-DD), earliest first."""
    user_id = current_user(request)
    if not user_id:
        raise HTTPException(401, "Please sign in again.")
    try:
        day = datetime.strptime(date, "%Y-%m-%d").date()
    except ValueError:
        raise HTTPException(400, "Use a date like 2026-12-15.") from None

    def fetch():
        found = upcoming.granola_list(user_id, {
            "time_range": "custom", "from_date": day.isoformat(), "to_date": day.isoformat(), "limit": 100,
            "max_participants": 10, "intent": "Show the user their meetings of one day"})
        if found is None:
            return None
        return sorted(({"granola_id": m["granola_id"], "title": m["title"], "start": m["start"].isoformat(),
                        "end": m["end"].isoformat() if m.get("end") else None, "people": upcoming.people_of(m)}
                       for m in found if m.get("granola_id") and m["start"].date() == day),
                      key=lambda m: m["start"])

    meetings = await run_in_threadpool(fetch)
    if meetings is None:
        raise HTTPException(409, "Granola isn't connected. Connect it from the Meetings workspace.")
    return {"date": day.isoformat(), "meetings": meetings}


@app.post("/api/meetings/notes")
async def meeting_notes_view(request: Request):
    """One meeting's notes for the Meetings tab: {granola_id, title, start, end?, people?, refresh?}.
    Saved notes come back at once; new ones are written in the background (30-120 seconds) and this answers
    {"status": "working", "seconds": n} until they're ready."""
    import meeting_notes

    user_id = current_user(request)
    if not user_id:
        raise HTTPException(401, "Please sign in again.")
    try:
        body = await request.json()
    except ValueError:
        raise HTTPException(400, "Expected JSON.") from None
    gid = str((body or {}).get("granola_id") or "")
    start = _when(body.get("start"))
    if not GRANOLA_ID.match(gid) or not start:
        raise HTTPException(400, "Expected a Granola meeting id and its start time.")
    people = [str(p)[:200] for p in (body.get("people") or [])[:40] if p]
    meeting = {"granola_id": gid, "title": str(body.get("title") or "")[:500], "start": start,
               "end": _when(body.get("end")), "people": people}
    refresh = bool(body.get("refresh"))
    if isinstance(body.get("client_meeting"), bool):  # the "Client meeting" switch: remember it, write them again
        name = str(body.get("client_name") or "").strip()[:255]
        if body["client_meeting"] and not name:
            raise HTTPException(400, "Say which client or prospect the meeting was with.")
        await run_in_threadpool(meeting_notes.set_override, user_id, gid, body["client_meeting"], name or None)
        refresh = True
    try:  # {"status": "working"} until the background job is done: the page asks again every few seconds
        return await run_in_threadpool(meeting_notes.request_notes, user_id, meeting, refresh)
    except Exception as e:  # noqa: BLE001 - e.g. Neo4j unreachable
        print(f"Meeting notes for {gid} failed: {type(e).__name__}: {e}")
        raise HTTPException(502, f"Couldn't write the notes just now ({type(e).__name__}). Try again.") from None


@app.get("/api/meetings/client-names")
async def meeting_client_names(request: Request):
    """Suggestions for the Meetings tab's "Change client" box: for an RM, the names on their part of the client list
    and in their Client Tracker; for anyone else, none."""
    user_id = current_user(request)
    if not user_id:
        raise HTTPException(401, "Please sign in again.")
    if await run_in_threadpool(auth.get_role, user_id) != RM_ROLE:
        return {"names": []}
    return {"names": await run_in_threadpool(clients.client_names, user_id)}


@app.get("/api/meetings/transcript")
async def meeting_transcript(request: Request, id: str):
    """The Transcript tab: one meeting's whole transcript from Granola, as segments (never stored)."""
    import meeting_notes

    user_id = current_user(request)
    if not user_id:
        raise HTTPException(401, "Please sign in again.")
    if not GRANOLA_ID.match(id or ""):
        raise HTTPException(400, "Expected a Granola meeting id.")
    try:
        return await run_in_threadpool(meeting_notes.transcript_for, user_id, id)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"Couldn't read the transcript from Granola ({type(e).__name__}).") from None


@app.get("/api/leave")
async def list_leave(request: Request, start: str, end: str):
    """Leave days of the signed-in user between start and end (YYYY-MM-DD), as YYYY-MM-DD."""
    user_id = current_user(request)
    if not user_id:
        raise HTTPException(401, "Please sign in again.")
    days = await run_in_threadpool(summaries.get_leave, user_id, _iso(start), _iso(end))
    return {"leave": [d.isoformat() for d in days]}


@app.post("/api/leave")
async def toggle_leave(body: LeaveIn, request: Request):
    """Mark or unmark leave for one day or a range (only for the signed-in user)."""
    user_id = current_user(request)
    if not user_id:
        raise HTTPException(401, "Please sign in again.")
    try:
        changed = await run_in_threadpool(
            summaries.set_leave, user_id, _iso(body.date), _iso(body.end) if body.end else None, body.on)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    return {"changed": [d.isoformat() for d in changed], "on": body.on}


HR_ROLE = "Human Resources"


@app.get("/api/holidays")
async def list_holidays(request: Request, start: str, end: str):
    """Company holidays between start and end (YYYY-MM-DD). Any signed-in user."""
    if not current_user(request):
        raise HTTPException(401, "Please sign in again.")
    items = await run_in_threadpool(company_holidays.get, _iso(start), _iso(end))
    return {"holidays": [{"date": h["date"].isoformat(), "name": h["name"]} for h in items]}


@app.post("/api/holidays/upload")
async def upload_holidays(request: Request, file: UploadFile = File(...), check: bool = False):
    """HR only: read a holiday list (PDF, Excel or CSV), replace those years' holidays, and keep the file.
    check=true only reads it (nothing saved), so HR can look at what was found and confirm."""
    user_id = current_user(request)
    if not user_id:
        raise HTTPException(401, "Please sign in again.")
    if await run_in_threadpool(auth.get_role, user_id) != HR_ROLE:
        raise HTTPException(403, "Only Human Resources can upload the holiday list.")
    name = company_holidays.safe_filename(file.filename or "holidays")
    if Path(name).suffix not in company_holidays.ALLOWED:
        raise HTTPException(400, "Use a PDF, Excel (.xlsx) or CSV file.")
    data = await file.read(company_holidays.MAX_BYTES + 1)
    try:
        items = await run_in_threadpool(company_holidays.parse_file, name, data)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    except Exception as e:  # unreadable/corrupt file
        raise HTTPException(400, f"Couldn't read that file: {e}") from e
    found = [{"date": d.isoformat(), "name": n} for d, n in items]
    if check:  # shown to HR to confirm; the same file is sent again to save it
        return {"count": len(items), "years": sorted({d.year for d, _ in items}), "file": name, "holidays": found,
                "saved": False}

    company_holidays.FOLDER.mkdir(exist_ok=True)
    stored = company_holidays.FOLDER / f"{datetime.now(TZ):%Y%m%d-%H%M%S} {name}"
    stored.write_bytes(data)  # newest file wins for its years when the folder is loaded again
    result = await run_in_threadpool(company_holidays.save, items, stored.name, user_id)
    return {
        "count": result["count"],
        "years": result["years"],
        "file": f"holidays/{stored.name}",
        "holidays": found,
        "saved": True,
    }


# ---------- Crew: personal details, leave requests and approvals, who's out, directory (see crew.py) ----------
class CrewProfileIn(BaseModel):
    changes: dict


class CrewPhotoIn(BaseModel):
    data: str = Field(max_length=1_000_000)  # a data: URL; crew.save_photo checks the picture itself


class LeaveRequestIn(BaseModel):
    type: str
    start: str
    end: str | None = None
    half_day: str | None = None
    reason: str = ""


class LeaveDecisionIn(BaseModel):
    approve: bool
    note: str = ""


class CrewSettingsIn(BaseModel):
    leave_types: list[dict] | None = None
    weekly_off: list[int] | None = None
    year_start_month: int | None = None


def _crew_user(request: Request) -> str:
    user_id = current_user(request)
    if not user_id:
        raise HTTPException(401, "Please sign in again.")
    return user_id


async def _crew_call(fn, *args):
    """Run a crew function; its readable errors become 400 / 403 / 404."""
    try:
        return await run_in_threadpool(fn, *args)
    except PermissionError as e:
        raise HTTPException(403, str(e)) from e
    except LookupError as e:
        raise HTTPException(404, str(e)) from e
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


async def _crew_hr(request: Request) -> str:
    user_id = _crew_user(request)
    if not await run_in_threadpool(crew.is_hr, user_id):
        raise HTTPException(403, "Only Human Resources can open this.")
    return user_id


@app.get("/api/crew/me")
async def crew_me(request: Request):
    """The signed-in person's Crew: profile, field list, leave balances and requests, settings, approver."""
    return await _crew_call(crew.me, _crew_user(request))


@app.get("/api/crew/summary")
async def crew_summary(request: Request):
    """For the Home strip and the sidebar: leave left, next holiday, who's out today, requests waiting."""
    return await _crew_call(crew.summary, _crew_user(request))


@app.get("/api/crew/pulse")
async def crew_pulse(request: Request):
    """Cheap "has anything changed?" for the live notifications (see crew.pulse)."""
    _crew_user(request)
    return {"stamp": await run_in_threadpool(crew.pulse)}


@app.get("/api/crew/notices")
async def crew_notices(request: Request):
    """Pop-up notes at sign-in: team members on leave (managers), requests waiting, decisions on my requests."""
    return {"notices": await _crew_call(crew.notices, _crew_user(request))}


@app.put("/api/crew/me/profile")
async def crew_save_profile(body: CrewProfileIn, request: Request):
    user_id = _crew_user(request)
    return {"profile": await _crew_call(crew.save_profile, user_id, body.changes, user_id)}


@app.put("/api/crew/me/photo")
async def crew_save_photo(body: CrewPhotoIn, request: Request):
    user_id = _crew_user(request)
    return {"photo": await _crew_call(crew.save_photo, user_id, body.data, user_id)}


@app.delete("/api/crew/me/photo")
async def crew_delete_photo(request: Request):
    user_id = _crew_user(request)
    await _crew_call(crew.delete_photo, user_id, user_id)
    return {"photo": None}


# ---------- Crew announcements: HR posts, everyone sees them on the dashboard ----------
@app.get("/api/crew/announcements")
async def crew_announcements(request: Request):
    return await _crew_call(crew.announcements, _crew_user(request))


@app.post("/api/crew/announcements")
async def crew_post_announcement(request: Request, title: str = Form(""), body: str = Form(""), until: str = Form(""),
                                 pinned: bool = Form(False), file: UploadFile | None = File(None)):
    user_id = await _crew_hr(request)
    data = await file.read(crew.MAX_POLICY_FILE + 1) if file is not None else b""
    return await _crew_call(crew.post_announcement, user_id, title, body, until, pinned,
                            (file.filename or "") if file is not None else "", data)


@app.delete("/api/crew/announcements/{aid}")
async def crew_delete_announcement(aid: str, request: Request):
    user_id = await _crew_hr(request)
    await _crew_call(crew.delete_announcement, user_id, aid)
    return {"ok": True}


@app.get("/api/crew/announcements/{aid}/file")
async def crew_announcement_file(aid: str, request: Request):
    _crew_user(request)
    data, mime, name = await _crew_call(crew.announcement_file, aid)
    safe = re.sub(r'[^A-Za-z0-9._ -]', "_", name) or "attachment"
    return Response(content=data, media_type=mime, headers={
        "Content-Disposition": f'inline; filename="{safe}"; filename*=UTF-8\'\'{quote(name)}',
        "X-Content-Type-Options": "nosniff", "Cache-Control": "private, max-age=86400"})


# ---------- Crew policies: HR uploads, everyone reads (and says they have) ----------
@app.get("/api/crew/policies")
async def crew_policies(request: Request):
    return await _crew_call(crew.policies, _crew_user(request))


@app.post("/api/crew/policies")
async def crew_add_policy(request: Request, file: UploadFile = File(...), title: str = Form(""), category: str = Form(""),
                          effective: str = Form(""), note: str = Form("")):
    user_id = await _crew_hr(request)
    data = await file.read(crew.MAX_POLICY_FILE + 1)
    return await _crew_call(crew.add_policy, user_id, title, category, effective, note, file.filename or "", data)


@app.delete("/api/crew/policies/{pid}")
async def crew_delete_policy(pid: str, request: Request):
    user_id = await _crew_hr(request)
    await _crew_call(crew.delete_policy, user_id, pid)
    return {"ok": True}


@app.post("/api/crew/policies/{pid}/read")
async def crew_read_policy_mark(pid: str, request: Request):
    return {"read_on": await _crew_call(crew.mark_policy_read, _crew_user(request), pid)}


@app.get("/api/crew/policies/{pid}/file")
async def crew_policy_file(pid: str, request: Request, download: bool = False):
    """The policy itself: a PDF opens in the browser, a Word file downloads."""
    _crew_user(request)
    data, mime, name = await _crew_call(crew.policy_file, pid)
    inline = mime == "application/pdf" and not download
    safe = re.sub(r'[^A-Za-z0-9._ -]', "_", name) or "policy"
    return Response(content=data, media_type=mime, headers={
        "Content-Disposition": f'{"inline" if inline else "attachment"}; filename="{safe}"; filename*=UTF-8\'\'{quote(name)}',
        "X-Content-Type-Options": "nosniff", "Cache-Control": "private, max-age=3600"})


@app.post("/api/crew/me/policy")
async def crew_read_policy(request: Request, file: UploadFile = File(...)):
    """Read an insurance policy (PDF or picture) and return the details found in it, to confirm and save. The file
    itself is not kept."""
    user_id = _crew_user(request)
    data = await file.read(crew.MAX_POLICY + 1)
    return await _crew_call(crew.read_policy, user_id, file.filename or "", data)


@app.put("/api/crew/admin/people/{person:path}/photo")
async def crew_admin_photo(person: str, body: CrewPhotoIn, request: Request):
    user_id = await _crew_hr(request)
    target = auth.normalize_email(person)
    if not target:
        raise HTTPException(400, "Unknown person.")
    return {"photo": await _crew_call(crew.save_photo, target, body.data, user_id)}


@app.get("/api/crew/photo/{person:path}")
async def crew_photo(person: str, request: Request):
    """Someone's profile photo, for anyone signed in (the directory shows it). ?v= is its version: cached long."""
    _crew_user(request)
    found = await _crew_call(crew.photo, auth.normalize_email(person) or person)
    if not found:
        raise HTTPException(404, "No photo.")
    data, mime = found
    return Response(content=data, media_type=mime,
                    headers={"Cache-Control": "private, max-age=31536000, immutable", "X-Content-Type-Options": "nosniff"})


@app.get("/api/crew/leave/count")
async def crew_leave_count(request: Request, start: str, end: str | None = None, half_day: str | None = None):
    """Working days a request would take (weekly offs and holidays left out)."""
    _crew_user(request)
    a = _iso(start)
    b = _iso(end) if end else a
    if b < a or (b - a).days >= crew.MAX_DAYS:
        return {"halves": 0, "days": 0, "working_days": [], "skipped": []}
    return await _crew_call(crew.count, a, b, half_day or None)


@app.post("/api/crew/leave")
async def crew_apply(body: LeaveRequestIn, request: Request):
    user_id = _crew_user(request)
    return await _crew_call(crew.apply, user_id, body.type, body.start, body.end, body.half_day, body.reason)


@app.post("/api/crew/leave/{req_id}/cancel")
async def crew_cancel(req_id: str, request: Request):
    return await _crew_call(crew.cancel, _crew_user(request), req_id)


@app.post("/api/crew/leave/{req_id}/decide")
async def crew_decide(req_id: str, body: LeaveDecisionIn, request: Request):
    return await _crew_call(crew.decide, _crew_user(request), req_id, body.approve, body.note)


@app.get("/api/crew/team")
async def crew_team(request: Request):
    """Requests waiting for the signed-in manager (or HR), recent decisions, and their people's balances."""
    return await _crew_call(crew.team, _crew_user(request))


@app.get("/api/crew/calendar")
async def crew_calendar(request: Request, start: str, end: str):
    user_id = _crew_user(request)
    a, b = _iso(start), _iso(end)
    if b < a or (b - a).days > 62:
        raise HTTPException(400, "Ask for at most two months at a time.")
    out = await _crew_call(crew.who_is_out, a, b, user_id)
    hol = await run_in_threadpool(company_holidays.get, a, b)
    conf = await run_in_threadpool(crew.settings)
    return {"out": out, "holidays": [{"date": h["date"].isoformat(), "name": h["name"]} for h in hol],
            "weekly_off": conf["weekly_off"]}


@app.get("/api/crew/directory")
async def crew_directory(request: Request):
    return {"people": await _crew_call(crew.directory, _crew_user(request))}


@app.get("/api/crew/admin/people")
async def crew_admin_people(request: Request):
    await _crew_hr(request)
    return {"people": await _crew_call(crew.admin_people), **crew.fields(), "settings": await run_in_threadpool(crew.settings)}


@app.put("/api/crew/admin/people/{person:path}")
async def crew_admin_save(person: str, body: CrewProfileIn, request: Request):
    user_id = await _crew_hr(request)
    target = auth.normalize_email(person)
    if not target:
        raise HTTPException(400, "Unknown person.")
    return {"profile": await _crew_call(crew.save_profile, target, body.changes, user_id)}


@app.get("/api/crew/admin/requests")
async def crew_admin_requests(request: Request, start: str | None = None, end: str | None = None, status: str | None = None):
    await _crew_hr(request)
    rows = await _crew_call(crew.requests, None, [status] if status else None,
                            _iso(start) if start else None, _iso(end) if end else None)
    names = {p["id"]: p["name"] for p in await run_in_threadpool(crew.people)}
    return {"requests": [{**r, "name": names.get(r["user_id"], r["user_id"])} for r in rows]}


@app.put("/api/crew/settings")
async def crew_save_settings(body: CrewSettingsIn, request: Request):
    user_id = await _crew_hr(request)
    return {"settings": await _crew_call(crew.save_settings, user_id, body.model_dump(exclude_none=True))}


@app.get("/api/crew/admin/report.csv")
async def crew_report(request: Request, on: str | None = None):
    await _crew_hr(request)
    text = await _crew_call(crew.report_csv, _iso(on) if on else None)
    return Response(text, media_type="text/csv",
                    headers={"Content-Disposition": f"attachment; filename=Leave_report_{datetime.now(TZ):%Y-%m-%d}.csv"})


# ---------- attachments for the next EOD email (added in the approval card) ----------
@app.get("/api/attachments")
async def list_eod_attachments(request: Request):
    user_id = current_user(request)
    if not user_id:
        raise HTTPException(401, "Please sign in again.")
    return {"attachments": await run_in_threadpool(eod.public_attachments, user_id),
            "max_files": eod.MAX_FILES, "max_total": eod.MAX_TOTAL}


@app.post("/api/attachments")
async def add_eod_attachment(request: Request, file: UploadFile = File(...)):
    user_id = current_user(request)
    if not user_id:
        raise HTTPException(401, "Please sign in again.")
    data = await file.read(eod.MAX_TOTAL + 1)
    try:
        item = await run_in_threadpool(eod.add_attachment, user_id, file.filename or "file", data)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    return {"attachment": item, "attachments": await run_in_threadpool(eod.public_attachments, user_id)}


@app.delete("/api/attachments/{attachment_id}")
async def remove_eod_attachment(attachment_id: str, request: Request):
    user_id = current_user(request)
    if not user_id:
        raise HTTPException(401, "Please sign in again.")
    await run_in_threadpool(eod.remove_attachment, user_id, attachment_id)
    return {"attachments": await run_in_threadpool(eod.public_attachments, user_id)}


@app.post("/api/eod/normalize")
async def normalize_eod(body: EodBodyIn, request: Request):
    """After an edit in the approval card: the body as it would be sent (times worked out, summary recounted)."""
    if not current_user(request):
        raise HTTPException(401, "Please sign in again.")
    return {"body_html": await run_in_threadpool(eod.final_body, body.body_html)}


# ---------- long turns run in the background ----------
# An EOD can take minutes, but proxies give up long before that (the Next.js dev proxy after 30 s, Cloudflare
# after ~100 s). So /api/chat and /api/approve start the turn and return {status: "working", job_id} at once;
# the page asks GET /api/job/{job_id} every couple of seconds until it gets the Turn.
JOB_TTL = 60 * 60
_jobs: dict[str, dict] = {}


def start_job(s: dict, work) -> dict:
    now = time.time()
    for k in [k for k, j in _jobs.items() if now - j["started"] > JOB_TTL]:
        _jobs.pop(k, None)
    job = {"id": uuid.uuid4().hex, "session_id": s["id"], "status": "working", "result": None, "error": None,
           "started": now}
    _jobs[job["id"]] = job
    s["job"] = job["id"]

    def run():
        try:
            job["result"] = work()
            job["status"] = "done"
        except Exception as e:
            job["error"] = f"Agent error: {e}"
            job["status"] = "error"
        finally:
            s["job"] = None

    threading.Thread(target=run, daemon=True, name=f"turn-{job['id'][:8]}").start()
    return {"status": "working", "job_id": job["id"]}


def _check_free(s: dict) -> None:
    if s.get("job"):
        raise HTTPException(409, "Still working on your last request. Wait for it to finish.")


@app.get("/api/job/{job_id}")
async def job_status(job_id: str, session_id: str, request: Request):
    """{status: "working", seconds} while the turn runs; then the Turn (done / needs_approval) or an error."""
    s = get_session(session_id, request)
    job = _jobs.get(job_id)
    if not job or job["session_id"] != s["id"]:
        raise HTTPException(404, "That request has expired. Send your message again.")
    if job["status"] == "working":
        return {"status": "working", "seconds": int(time.time() - job["started"])}
    _jobs.pop(job_id, None)
    if job["status"] == "error":
        raise HTTPException(500, job["error"])
    return job["result"]


@app.post("/api/chat")
async def chat(body: ChatIn, request: Request):
    s = get_session(body.session_id, request)
    _check_free(s)
    if s["pending"]:
        raise HTTPException(409, "Answer the approval request first.")
    if not body.message.strip():
        raise HTTPException(400, "Message is empty.")
    s["question"] = body.message.strip()
    return start_job(s, lambda: run_turn(s, {"messages": [HumanMessage(s["question"])]}))


@app.post("/api/approve")
async def approve(body: ApproveIn, request: Request):
    s = get_session(body.session_id, request)
    _check_free(s)
    if not s["pending"]:
        raise HTTPException(409, "Nothing is waiting for approval.")
    resume: dict[str, dict] = {i: {"decisions": []} for i in s["pending"]}
    for d in sorted(body.decisions, key=lambda d: d.index):
        if d.interrupt_id not in resume:
            raise HTTPException(400, "Unknown approval request.")
        action = (s.get("pending_actions") or {}).get((d.interrupt_id, d.index)) or {}
        if action.get("name") == eod.PICK_TOOL:  # the ticked items go in (a decline: none of them)
            keep = [n for n in (d.keep or []) if isinstance(n, int)] if d.approve else []
            decision = {"type": "edit", "edited_action": {"name": eod.PICK_TOOL,
                                                          "args": {**action.get("args", {}), "keep": keep}}}
        elif d.approve and (d.edited_body or d.edited_rows) and action.get("name") == eod.TOOL_NAME:
            # send exactly what the user edited in the card (the summary line and the times are worked out again)
            args = {**action["args"]}
            if d.edited_body:
                args["body_html"] = d.edited_body
            if d.edited_rows:
                args["final_rows"] = d.edited_rows
            decision = {"type": "edit", "edited_action": {"name": eod.TOOL_NAME, "args": args}}
        elif d.approve:
            decision = {"type": "approve"}
        else:
            decision = {"type": "reject", "message": d.feedback.strip() or "The user declined this action. Do not retry it."}
        resume[d.interrupt_id]["decisions"].append(decision)
    s["pending"] = []  # answered; a new approval request may come back from this turn
    return start_job(s, lambda: run_turn(s, Command(resume=resume)))


@app.post("/api/notes")
async def save_notes(body: NotesIn, request: Request):
    s = get_session(body.session_id, request)
    now = datetime.now(TZ)
    title = body.title.strip() or "Email summary"
    parts = [f"# {title}\n\n_Saved {now:%Y-%m-%d %H:%M} by {s['user_id']}_\n"]
    if body.summary.strip():
        parts.append(f"\n## Summary\n\n{body.summary.strip()}\n")
    items = [i if isinstance(i, ActionItem) else ActionItem(text=i) for i in body.action_items]
    items = [i for i in items if i.text.strip()]
    if items:
        lines = "\n".join(f"- [{'x' if i.done else ' '}] {i.text.strip()}" for i in items)
        parts.append(f"\n## To-dos\n\n{lines}\n")
    if body.notes.strip():
        parts.append(f"\n## My notes\n\n{body.notes.strip()}\n")
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    safe = "".join(c if c.isalnum() or c in "-_" else "-" for c in title.lower())[:40].strip("-") or "notes"
    path = OUTPUT_DIR / f"notes-{now:%Y%m%d-%H%M%S}-{safe}.md"
    path.write_text("".join(parts), encoding="utf-8")  # notes are kept as files only (no database table)
    return {"path": f"outputs/{path.name}"}


@app.get("/")
async def index():
    page = FRONTEND / "index.html"
    if not page.exists():
        return HTMLResponse(
            "<h2>The web app isn't built yet.</h2><p>Run <code>cd frontend && npm install && npm run build</code>, "
            "then reload this page.</p>",
            status_code=503,
        )
    return FileResponse(page)


@app.middleware("http")
async def revalidate_pages(request: Request, call_next):
    """The site's pages and the Client Tracker's files (tracker/armspace.js, .css, index.html) keep the same names
    on every deploy, so browsers must check them each time (an unchanged file is a quick 304); otherwise people keep
    an old copy after a deploy. Next.js's /_next/static files have new names per build and stay cached."""
    resp = await call_next(request)
    path = request.url.path
    if (request.method == "GET" and not path.startswith(("/api/", "/_next/static/"))
            and "cache-control" not in resp.headers):
        resp.headers["Cache-Control"] = "no-cache"
    return resp


if FRONTEND.exists():
    app.mount("/", StaticFiles(directory=FRONTEND), name="frontend")


def connect_database():
    """Fail fast with a clear message if the database isn't reachable; import pre-database JSON files once."""
    print(f"Database: {db.check()}")
    if moved := auth.import_legacy_files(ROOT / "data"):
        print(f"Imported {moved} sign-in records from data/*.json into the database.")
    for line in company_holidays.import_folder():
        print(f"Holidays: {line}")


def _summary_scheduler(stop: threading.Event) -> None:
    """Every 30 minutes: month-end consolidation of the sent EODs (see summaries.py), meeting analysis, GitHub."""
    stop.wait(60)  # let the server finish starting
    while not stop.is_set():
        try:
            done = summaries.run_due_jobs(agent_for)
            if done.get("daily") or done.get("monthly") or done.get("errors"):
                print(f"Summaries: {done}")
        except Exception as e:  # never let the scheduler die
            print(f"Summaries job failed: {e}")
        try:  # RM client meetings -> machine-readable analysis (backend only, see meeting_metadata.py)
            import meeting_metadata

            done = meeting_metadata.run_due(log=lambda m: print(f"Meeting analysis: {m}"))
            if done.get("ok") or done.get("failed"):
                print(f"Meeting analysis: {done}")
        except Exception as e:  # never let the scheduler die
            print(f"Meeting analysis job failed: {e}")
        try:  # RM client meetings -> summaries in the meeting history graph (Neo4j, see meeting_graph.py)
            import meeting_graph

            if meeting_graph.enabled():
                done = meeting_graph.run_due(log=lambda m: print(f"Meeting graph: {m}"))
                if done.get("stored") or done.get("failed"):
                    print(f"Meeting graph: {done}")
        except Exception as e:  # never let the scheduler die
            print(f"Meeting graph job failed: {e}")
        if _github_poll():  # repos without a webhook: their new commits reach the Workbench within 30 minutes
            try:
                import github_sync

                done = github_sync.import_missed(log=lambda m: print(f"GitHub check: {m}"))
                if done.get("repos"):
                    print(f"GitHub check: {done}")
            except Exception as e:  # never let the scheduler die
                print(f"GitHub check failed: {e}")
        stop.wait(30 * 60)


def _github_poll() -> bool:
    """Only the live server checks GitHub on its own (GITHUB_POLL=on/off overrides): teammates' local servers share
    the database, and two servers handling the same commit at once would add it twice."""
    flag = os.getenv("GITHUB_POLL", "").strip().lower()
    if flag:
        return flag not in {"0", "false", "no", "off"}
    return bool(os.getenv("WEBSITE_SITE_NAME"))  # set by Azure App Service


_stop_scheduler = threading.Event()


def start_scheduler():
    if os.getenv("SUMMARY_SCHEDULER", "on").lower() not in {"0", "false", "no", "off"}:
        threading.Thread(target=_summary_scheduler, args=(_stop_scheduler,), daemon=True, name="summaries").start()


def stop_scheduler():
    _stop_scheduler.set()


def _port_in_use(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(1)
        return s.connect_ex(("127.0.0.1", port)) == 0


if __name__ == "__main__":
    port = int(os.getenv("PORT", "8000"))
    # HOST=0.0.0.0 lets other devices on your network open the app (set PUBLIC_URL to the address they use).
    host = os.getenv("HOST", "127.0.0.1")
    if _port_in_use(port):
        print(f"Port {port} is already in use, so this copy won't start.\n"
              f"If you ran `npm run dev` in frontend/, it already started the server: just open "
              f"http://localhost:3000.\nOtherwise another program is using the port: stop it, or run with "
              f"a different PORT.")
        raise SystemExit(0)
    print(f"Open {PUBLIC_URL or f'http://127.0.0.1:{port}'} in your browser. Ctrl+C to stop.")
    if "--reload" in sys.argv or os.getenv("RELOAD", "").lower() in {"1", "true", "yes", "on"}:
        # Development: restart automatically whenever a .py file in backend/ changes.
        print("Auto-reload is on: the server restarts when you change backend code (open chats reset).")
        uvicorn.run("server:app", app_dir=str(ROOT), host=host, port=port, reload=True, reload_dirs=[str(ROOT)])
    else:
        uvicorn.run(app, host=host, port=port)
