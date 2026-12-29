"""Google Meet, straight from Google's Meet API: a person's past calls, who joined, recordings and transcripts.

Access is a separate Google consent from sign-in ("Connect Google Meet" in the Meetings workspace). It asks to read
Meet calls and calendar events (for the meeting titles: Meet itself doesn't keep a title), with offline access so
ArmSpace can read them later. Google's refresh token is stored encrypted in google_tokens, keyed by a secret
derived from GOOGLE_TOKEN_KEY (or GOOGLE_CLIENT_SECRET when that isn't set); nothing is shown or logged.

Limits that come from Google, not from here:
- Transcripts and recordings exist only when someone turned them on in the call (some Workspace plans only).
- The Meet API lists the calls of meetings the person organised, or that are in their organisation.
"""
from __future__ import annotations

import base64
import hashlib
import os
import threading
import time
from datetime import date, datetime, time as dtime, timedelta, timezone

import requests
from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import delete, select

import db
import google_signin
from datetime_tools import TZ

MEET = "https://meet.googleapis.com/v2"
CALENDAR = "https://www.googleapis.com/calendar/v3"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
SCOPES = " ".join([
    "openid", "email",
    "https://www.googleapis.com/auth/meetings.space.readonly",  # calls, participants, recordings, transcripts
    "https://www.googleapis.com/auth/calendar.events.readonly",  # the title of the calendar event behind a call
])
MEET_SCOPE = "https://www.googleapis.com/auth/meetings.space.readonly"
MAX_ENTRIES = 5000  # transcript lines read for one call (a 2-hour call is roughly 1,000-2,000)

_tokens: dict[str, tuple[str, float]] = {}  # user_id -> (access token, expiry) for this process only
_lock = threading.Lock()


class NotConnected(Exception):
    """The person hasn't connected Google Meet (or Google withdrew the access)."""


class MeetError(Exception):
    """Google answered with an error worth showing (the message is safe to show)."""


# ---------- the stored token ----------
def _fernet() -> Fernet:
    secret = os.getenv("GOOGLE_TOKEN_KEY", "").strip() or google_signin.client_secret()
    if not secret:
        raise NotConnected("Google isn't set up on this server.")
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(f"armspace-google-tokens:{secret}".encode()).digest()))


def save(user_id: str, google_email: str, refresh_token: str, scopes: str) -> None:
    sealed = _fernet().encrypt(refresh_token.encode()).decode()
    now = db.utcnow()
    with db.engine().begin() as c:
        db.ensure_user(c, user_id)
        c.execute(delete(db.google_tokens).where(db.google_tokens.c.user_id == user_id))
        c.execute(db.google_tokens.insert().values(user_id=user_id, google_email=google_email, refresh_token=sealed,
                                                   scopes=scopes, created_at=now, updated_at=now))
    with _lock:
        _tokens.pop(user_id, None)


def status(user_id: str) -> dict:
    """{available, connected, google_email}: available = Google is set up on this server."""
    if not google_signin.enabled():
        return {"available": False, "connected": False, "google_email": None}
    with db.engine().connect() as c:
        row = c.execute(select(db.google_tokens.c.google_email, db.google_tokens.c.scopes)
                        .where(db.google_tokens.c.user_id == user_id)).first()
    ok = bool(row) and MEET_SCOPE in (row.scopes or "").split()
    return {"available": True, "connected": ok, "google_email": row.google_email if ok else None}


def disconnect(user_id: str) -> None:
    """Forget the access, and ask Google to withdraw it too (best effort: the row is gone either way)."""
    token = _refresh_token(user_id, missing_ok=True)
    with db.engine().begin() as c:
        c.execute(delete(db.google_tokens).where(db.google_tokens.c.user_id == user_id))
    with _lock:
        _tokens.pop(user_id, None)
    if token:
        try:
            requests.post(REVOKE_URL, data={"token": token}, timeout=10)
        except requests.RequestException:
            pass


def _refresh_token(user_id: str, missing_ok: bool = False) -> str | None:
    with db.engine().connect() as c:
        sealed = c.execute(select(db.google_tokens.c.refresh_token).where(db.google_tokens.c.user_id == user_id)).scalar()
    if not sealed:
        if missing_ok:
            return None
        raise NotConnected("Connect Google Meet first.")
    try:
        return _fernet().decrypt(sealed.encode()).decode()
    except InvalidToken:  # the key changed (e.g. a new client secret): the old token can't be read any more
        if missing_ok:
            return None
        raise NotConnected("Connect Google Meet again.") from None


def _access_token(user_id: str) -> str:
    with _lock:
        cached = _tokens.get(user_id)
    if cached and cached[1] > time.time() + 60:
        return cached[0]
    r = requests.post(google_signin.TOKEN_URL, timeout=20, data={
        "client_id": google_signin.client_id(), "client_secret": google_signin.client_secret(),
        "refresh_token": _refresh_token(user_id), "grant_type": "refresh_token"})
    if r.status_code in (400, 401) and (r.json() or {}).get("error") == "invalid_grant":  # access withdrawn
        with db.engine().begin() as c:
            c.execute(delete(db.google_tokens).where(db.google_tokens.c.user_id == user_id))
        raise NotConnected("Google withdrew ArmSpace's access to Meet. Connect Google Meet again.")
    if r.status_code != 200:
        raise MeetError(f"Google didn't renew the Meet access ({r.status_code}). Try again.")
    data = r.json()
    with _lock:
        _tokens[user_id] = (data["access_token"], time.time() + int(data.get("expires_in", 3600)))
    return data["access_token"]


def _get(user_id: str, url: str, params: dict | None = None, quiet: bool = False) -> dict | None:
    r = requests.get(url, params=params, timeout=30, headers={"Authorization": f"Bearer {_access_token(user_id)}"})
    if r.status_code == 200:
        return r.json()
    if quiet:  # optional extras (a title, a meeting code): skip them rather than fail the page
        return None
    if r.status_code == 401:
        with _lock:
            _tokens.pop(user_id, None)
        raise MeetError("Google turned the request down. Try again, or connect Google Meet again.")
    if r.status_code == 403:
        raise MeetError("Google didn't allow this. Your Workspace admin may need to allow the Meet API for ArmSpace.")
    if r.status_code == 404:
        raise MeetError("Google couldn't find that call.")
    raise MeetError(f"Google Meet answered with an error ({r.status_code}).")


def _pages(user_id: str, url: str, key: str, params: dict | None = None, limit: int = 1000) -> list[dict]:
    out, token = [], None
    while len(out) < limit:
        data = _get(user_id, url, {**(params or {}), **({"pageToken": token} if token else {})}) or {}
        out += data.get(key, [])
        token = data.get("nextPageToken")
        if not token:
            break
    return out[:limit]


# ---------- calls ----------
def _rfc3339(d: datetime) -> str:
    return d.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _person(p: dict) -> str:
    for kind in ("signedinUser", "anonymousUser", "phoneUser"):
        if p.get(kind, {}).get("displayName"):
            return p[kind]["displayName"]
    return "Someone"


def _titles(user_id: str, start: datetime, end: datetime) -> dict[str, str]:
    """meeting code -> calendar event title, for the calendar events with a Meet link in that window."""
    data = _get(user_id, f"{CALENDAR}/calendars/primary/events", {
        "timeMin": _rfc3339(start), "timeMax": _rfc3339(end), "singleEvents": "true", "maxResults": 250,
        "fields": "items(summary,conferenceData(conferenceId,conferenceSolution(key)))"}, quiet=True) or {}
    return {e["conferenceData"]["conferenceId"]: e.get("summary") or "" for e in data.get("items", [])
            if e.get("conferenceData", {}).get("conferenceId")}


def calls_of_day(user_id: str, day: date) -> list[dict]:
    """The Meet calls that started on `day` (India time), earliest first, with title, code and who joined."""
    start = datetime.combine(day, dtime.min, TZ)
    end = start + timedelta(days=1)
    records = _pages(user_id, f"{MEET}/conferenceRecords", "conferenceRecords", {
        "filter": f'start_time>="{_rfc3339(start)}" AND start_time<"{_rfc3339(end)}"', "pageSize": 100}, limit=200)
    titles = _titles(user_id, start - timedelta(hours=6), end) if records else {}
    out = []
    for rec in records:
        space = _get(user_id, f"{MEET}/{rec['space']}", quiet=True) or {}
        code = space.get("meetingCode") or ""
        people = _pages(user_id, f"{MEET}/{rec['name']}/participants", "participants", {"pageSize": 100}, limit=300)
        states = {t.get("state") for t in _pages(user_id, f"{MEET}/{rec['name']}/transcripts", "transcripts")}
        out.append({
            "id": rec["name"].split("/", 1)[1],
            "title": titles.get(code) or (f"Google Meet {code}" if code else "Google Meet call"),
            "code": code, "link": space.get("meetingUri"),
            "start": rec.get("startTime"), "end": rec.get("endTime"),
            "people": sorted({_person(p) for p in people}),
            # ready: there's a finished transcript; making: Google is still writing it (or the call is still on);
            # none: nobody turned transcripts on in this call
            "transcript": "ready" if states & {"ENDED", "FILE_GENERATED"} else "making" if "STARTED" in states else "none",
            "live": not rec.get("endTime"),
        })
    return sorted(out, key=lambda c: c["start"] or "")


def _lines(user_id: str, transcripts: list[dict], who: dict[str, str]) -> list[dict]:
    """The finished transcripts' lines, in order: [{speaker, text, start}]."""
    lines = []
    for t in transcripts:
        if t.get("state") not in ("ENDED", "FILE_GENERATED"):  # STARTED: Google is still writing it
            continue
        for e in _pages(user_id, f"{MEET}/{t['name']}/entries", "transcriptEntries", {"pageSize": 100},
                        limit=MAX_ENTRIES - len(lines)):
            lines.append({"speaker": who.get(e.get("participant"), "Someone"), "text": e.get("text", ""),
                          "start": e.get("startTime")})
    return lines


def transcript_text(user_id: str, record_id: str) -> dict:
    """For writing notes: the transcript as "[HH:MM:SS] Name: text" lines (India time), plus who joined.
    -> {text, people, transcribing, complete}"""
    name = f"conferenceRecords/{record_id}"
    people = _pages(user_id, f"{MEET}/{name}/participants", "participants", {"pageSize": 100}, limit=300)
    who = {p["name"]: _person(p) for p in people}
    transcripts = _pages(user_id, f"{MEET}/{name}/transcripts", "transcripts")
    lines = _lines(user_id, transcripts, who)
    out = []
    for l in lines:
        when = datetime.fromisoformat(l["start"].replace("Z", "+00:00")).astimezone(TZ).strftime("%H:%M:%S") \
            if l.get("start") else ""
        speaker = " ".join(l["speaker"].replace(":", " ").split())[:40] or "Someone"
        out.append(f"[{when}] {speaker}: {' '.join((l['text'] or '').split())}" if when else f"{speaker}: {l['text']}")
    return {"text": "\n".join(out), "people": sorted(set(who.values())), "lines": len(lines),
            "transcribing": any(t.get("state") == "STARTED" for t in transcripts),
            "complete": len(lines) < MAX_ENTRIES}


def files(user_id: str, record_id: str) -> dict:
    """The call's files in Drive: recordings and transcript documents (links only)."""
    name = f"conferenceRecords/{record_id}"
    recordings = _pages(user_id, f"{MEET}/{name}/recordings", "recordings")
    transcripts = _pages(user_id, f"{MEET}/{name}/transcripts", "transcripts")
    return {"recordings": [r["driveDestination"]["exportUri"] for r in recordings
                           if r.get("driveDestination", {}).get("exportUri")],
            "transcript_docs": [t["docsDestination"]["exportUri"] for t in transcripts
                                if t.get("docsDestination", {}).get("exportUri")]}


def call(user_id: str, record_id: str) -> dict:
    """One call: who joined and for how long, its recordings, and its transcript as lines with the speaker."""
    name = f"conferenceRecords/{record_id}"
    rec = _get(user_id, f"{MEET}/{name}")
    people = _pages(user_id, f"{MEET}/{name}/participants", "participants", {"pageSize": 100}, limit=300)
    who = {p["name"]: _person(p) for p in people}
    recordings = _pages(user_id, f"{MEET}/{name}/recordings", "recordings")
    transcripts = _pages(user_id, f"{MEET}/{name}/transcripts", "transcripts")
    lines = _lines(user_id, transcripts, who)
    space = _get(user_id, f"{MEET}/{rec['space']}", quiet=True) or {}
    return {
        "id": record_id, "code": space.get("meetingCode"), "link": space.get("meetingUri"),
        "start": rec.get("startTime"), "end": rec.get("endTime"),
        "people": sorted(({"name": _person(p), "joined": p.get("earliestStartTime"), "left": p.get("latestEndTime")}
                          for p in people), key=lambda p: p["joined"] or ""),
        "recordings": [{"link": r.get("driveDestination", {}).get("exportUri"), "start": r.get("startTime"),
                        "state": r.get("state")} for r in recordings],
        "transcript_docs": [t.get("docsDestination", {}).get("exportUri") for t in transcripts
                            if t.get("docsDestination", {}).get("exportUri")],
        "transcript": lines,
        "transcribing": any(t.get("state") == "STARTED" for t in transcripts),
    }


# ---------- the assistant's tools (read-only) ----------
def meet_tools(user_id: str) -> list:
    """google_meet_calls and google_meet_transcript, when the person has connected Google Meet; nothing otherwise."""
    try:
        if not status(user_id)["connected"]:
            return []
    except Exception:  # noqa: BLE001 - the assistant works without them
        return []
    from langchain_core.tools import tool

    from crew import parse_date

    def safe(fn):
        try:
            return fn()
        except (NotConnected, MeetError) as e:
            return {"error": str(e)}
        except requests.RequestException:
            return {"error": "Couldn't reach Google Meet just now."}

    @tool
    def google_meet_calls(day: str) -> dict:
        """The user's Google Meet calls on one day (India time): id, title (from the calendar invite), meeting code,
        start, end and who joined. Use the id with google_meet_transcript.

        Args:
            day: The day, e.g. 'today', 'yesterday', '2026-12-29', '29 dec'.
        """
        return safe(lambda: {"calls": calls_of_day(user_id, parse_date(day))})

    @tool
    def google_meet_transcript(call_id: str) -> dict:
        """One Google Meet call's full transcript ("[HH:MM:SS] Name: text" lines, India time) and who joined.
        Empty text means Google made no transcript (someone has to turn transcripts on in the call).

        Args:
            call_id: The call's id from google_meet_calls (or the Meetings tab), e.g. 'abc123'; a 'meet-' prefix is fine.
        """
        cid = call_id.removeprefix("meet-").removeprefix("conferenceRecords/")
        return safe(lambda: transcript_text(user_id, cid))

    return [google_meet_calls, google_meet_transcript]
