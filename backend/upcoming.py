"""Upcoming meetings for the Meetings sidebar, from Google Calendar, Gmail invites, emails and Granola, merged.

- Calendar (Relationship Managers who connected Google Calendar): the events on their primary calendar, exactly as
  Google has them (repeats expanded, attendees, Meet link). Events they declined are left out.

- Gmail: recent invitation emails (Google Calendar, Outlook, ...). Each one carries the event as an iCalendar
  (text/calendar) part: start, end, title, organizer, meeting link, recurrence, cancellations. If an invite has no
  readable calendar part, Google's subject line is parsed instead ("Invitation: Title @ Wed Dec 3, 2026 10am - 11am").
- Email: meetings arranged in ordinary emails without an invite ("Let's meet Thursday at 3pm", Zoom/Teams/Meet links,
  Calendly or other booking confirmations). The model reads them (each email once; the answer is remembered).
- Granola: its meetings from now to DAYS ahead (Granola knows calendar events it will take notes for).
The same meeting from both sources is shown once (same title, start within 30 minutes) with both sources listed.
Results are cached per user for a few minutes; the sidebar's refresh button skips the cache.
"""
import base64
import html
import json
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone

from dateutil import parser as dateparser
from dateutil.rrule import rrulestr

from datetime_tools import TZ

DAYS = 14             # how far ahead to show
LOOKBACK_DAYS = 60    # invites sent this long ago can still be for an upcoming meeting
MAX_INVITES = 60
MAX_MEETINGS = 25
CACHE_SECONDS = 300

_cache: dict[str, tuple[float, dict]] = {}
_lock = threading.Lock()

# Outlook writes Windows time-zone names in TZID; the common ones here, anything else falls back to India time.
WINDOWS_TZ = {
    "india standard time": "Asia/Kolkata",
    "utc": "UTC",
    "gmt standard time": "Europe/London",
    "eastern standard time": "America/New_York",
    "pacific standard time": "America/Los_Angeles",
    "central standard time": "America/Chicago",
    "singapore standard time": "Asia/Singapore",
    "arabian standard time": "Asia/Dubai",
    "w. europe standard time": "Europe/Berlin",
}
LINK = re.compile(r"https://(?:meet\.google\.com/[a-z\-]+|[\w.-]*zoom\.us/j/[^\s\"<>\\]+|teams\.microsoft\.com/l/meetup-join/[^\s\"<>\\]+)", re.I)


def _now() -> datetime:
    return datetime.now(TZ)


# ---------- iCalendar ----------
def _zone(tzid: str | None):
    if not tzid:
        return TZ
    from zoneinfo import ZoneInfo

    name = WINDOWS_TZ.get(tzid.strip('"').lower(), tzid.strip('"'))
    try:
        return ZoneInfo(name)
    except Exception:
        return TZ


def _ics_time(params: str, value: str) -> tuple[datetime | None, bool]:
    """(time in India time, all-day?) from an iCalendar DTSTART/DTEND line's parameters and value."""
    value = value.strip()
    tzid = re.search(r"TZID=([^;:]+)", params or "")
    try:
        if "VALUE=DATE" in (params or "").upper() or re.fullmatch(r"\d{8}", value):
            d = datetime.strptime(value[:8], "%Y%m%d")
            return d.replace(tzinfo=TZ), True
        if value.endswith("Z"):
            return datetime.strptime(value, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc).astimezone(TZ), False
        d = datetime.strptime(value[:15], "%Y%m%dT%H%M%S")
        return d.replace(tzinfo=_zone(tzid.group(1) if tzid else None)).astimezone(TZ), False
    except ValueError:
        return None, False


def _unescape(v: str) -> str:
    return v.replace("\\n", "\n").replace("\\N", "\n").replace("\\,", ",").replace("\\;", ";").replace("\\\\", "\\")


def parse_ics(text: str) -> list[dict]:
    """Events in an iCalendar text: uid, title, start, end, all_day, organizer, link, rrule, cancelled."""
    text = re.sub(r"\r?\n[ \t]", "", text)  # unfold continuation lines
    method = (re.search(r"(?m)^METHOD:(.+)$", text) or [None, ""])[1].strip().upper()
    events = []
    for block in re.findall(r"BEGIN:VEVENT(.*?)END:VEVENT", text, re.S):
        fields: dict[str, tuple[str, str]] = {}
        for line in block.splitlines():
            m = re.match(r"([A-Z\-]+)((?:;[^:]*)?):(.*)", line.strip())
            if m and m.group(1) not in fields:
                fields[m.group(1)] = (m.group(2), m.group(3))
        start, all_day = _ics_time(*fields.get("DTSTART", ("", "")))
        if not start:
            continue
        end, _ = _ics_time(*fields["DTEND"]) if "DTEND" in fields else (None, False)
        organizer = fields.get("ORGANIZER", ("", ""))
        cn = re.search(r'CN="?([^";:]+)', organizer[0])
        link = LINK.search(block)
        people = []
        for params, value in re.findall(r"(?m)^(?:ATTENDEE|ORGANIZER)((?:;[^:\n]*)?):(.*)$", block):
            name = re.search(r'CN="?([^";:]+)', params)
            email = value.replace("mailto:", "").strip()
            people.append(f"{name.group(1).strip()} <{email}>" if name else email)
        events.append({
            "uid": fields.get("UID", ("", ""))[1].strip(),
            "title": _unescape(fields.get("SUMMARY", ("", "(no title)"))[1]).strip() or "(no title)",
            "start": start,
            "end": end,
            "all_day": all_day,
            "organizer": cn.group(1).strip() if cn else organizer[1].replace("mailto:", "").strip(),
            "link": link.group(0) if link else None,
            "people": people,
            "rrule": fields.get("RRULE", ("", ""))[1].strip() or None,
            "recurrence_id": "RECURRENCE-ID" in fields,
            "sequence": int(re.sub(r"\D", "", fields.get("SEQUENCE", ("", "0"))[1]) or 0),
            "cancelled": method == "CANCEL" or fields.get("STATUS", ("", ""))[1].strip().upper() == "CANCELLED",
        })
    return events


def _next_occurrence(ev: dict, after: datetime) -> datetime | None:
    """The next start of a recurring event at or after `after` (None once the series has ended)."""
    try:
        start = ev["start"]
        rule = rrulestr(ev["rrule"], dtstart=start)
        nxt = rule.after(after - (ev["end"] - start if ev["end"] else timedelta(0)), inc=True)
        return nxt
    except Exception:
        return None


# ---------- Gmail ----------
def _b64(data: str) -> str:
    try:
        return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8", errors="replace")
    except Exception:
        return ""


def _calendar_parts(payload: dict | None) -> list[str]:
    found = []

    def walk(part):
        if not isinstance(part, dict):
            return
        mime = (part.get("mimeType") or "").lower()
        data = (part.get("body") or {}).get("data")
        if data and (mime.startswith("text/calendar") or mime == "application/ics"):
            found.append(_b64(data))
        for p in part.get("parts") or []:
            walk(p)

    walk(payload)
    return found


SUBJECT = re.compile(r"^(?:Updated )?[Ii]nvitation(?: with note)?:\s*(.+?)\s+@\s+(.+?)\s+\(([^)]*)\)\s*(?:\(|$)")


def _from_subject(subject: str) -> dict | None:
    """Google's invite subject: 'Invitation: Title @ Wed Dec 3, 2026 10am - 11am (IST) (you@company.com)'."""
    m = SUBJECT.match(subject or "")
    if not m:
        return None
    title, when, zone = m.groups()
    first = re.split(r"\s+[-–]\s+", when)[0]
    try:
        start = dateparser.parse(first, fuzzy=True)
    except (ValueError, OverflowError):
        return None
    off = re.search(r"GMT([+-])(\d{1,2}):?(\d{2})?", zone)
    tz = timezone((1 if off.group(1) == "+" else -1) * timedelta(hours=int(off.group(2)), minutes=int(off.group(3) or 0))) \
        if off else TZ
    all_day = not re.search(r"\d(am|pm)|\d:\d\d", first, re.I)
    return {"uid": f"subject:{title}:{first}", "title": title.strip(), "start": start.replace(tzinfo=tz).astimezone(TZ),
            "end": None, "all_day": all_day, "organizer": "", "link": None, "rrule": None, "recurrence_id": False,
            "sequence": 0, "cancelled": False}


def gmail_events(user_id: str) -> list[dict]:
    from day_mail import _executor

    run = _executor(user_id)
    query = (f'(filename:ics OR subject:invitation OR subject:"updated invitation" OR subject:canceled '
             f'OR subject:cancelled) -subject:(accepted OR declined OR tentative OR "new time proposed") '
             f"newer_than:{LOOKBACK_DAYS}d")
    data = run("GMAIL_FETCH_EMAILS", {"query": query, "max_results": MAX_INVITES, "include_payload": True,
                                      "verbose": True})
    by_uid: dict[str, dict] = {}
    for msg in data.get("messages") or []:
        sent = msg.get("messageTimestamp") or ""
        events = [e for text in _calendar_parts(msg.get("payload")) for e in parse_ics(text)]
        if not events:
            e = _from_subject(msg.get("subject") or "")
            events = [e] if e else []
        for e in events:
            e["_sent"] = sent
            key = e["uid"] + ("#" + e["start"].isoformat() if e["recurrence_id"] else "")
            old = by_uid.get(key)
            # the newest version of an invite wins (higher SEQUENCE, then the later email)
            if not old or (e["sequence"], sent) >= (old["sequence"], old["_sent"]):
                by_uid[key] = e
    return [e for e in by_uid.values() if not e["cancelled"]]


# ---------- meetings set up in ordinary emails (no calendar invite) ----------
EMAIL_DAYS = 14
MAX_EMAILS = 30
EMAIL_QUERY = (
    "(meet.google.com OR zoom.us OR teams.microsoft.com OR webex OR calendly OR \"meeting\" OR \"call\" OR "
    "\"scheduled\" OR \"catch up\" OR \"let's meet\" OR \"meeting link\") "
    "-filename:ics -subject:invitation -subject:\"updated invitation\" -subject:accepted -subject:declined "
    "-category:promotions -category:social -category:forums "
    f"newer_than:{EMAIL_DAYS}d"
)
EXTRACT_PROMPT = """You find meetings that were arranged in ordinary emails (not calendar invites).
Now: {now} (India time, IST, UTC+05:30). The user is {user}.

For each email below, decide if it fixes a specific meeting or call that the user is expected to attend AFTER now:
a date AND a time (or a clear "all day"), e.g. "Let's meet Thursday at 3pm", a Zoom/Teams/Meet link with a time,
or a booking confirmation (Calendly, Zoom, Teams, Google, a client's scheduler).
Skip: webinars, events, newsletters or marketing; proposals without a fixed time ("let me know when you're free");
meetings already over; reminders about deadlines that aren't meetings; anything you're unsure about.
Resolve relative dates ("tomorrow", "Thursday") from the email's sent time, not from now. If a later email in the list
moves or cancels the same meeting, use the latest information (and leave out cancelled ones).

Reply with JSON only, no other text:
{{"meetings": [{{"email_id": "<id>", "title": "<short meeting title>", "start": "<ISO 8601 with offset>",
"end": "<ISO 8601 with offset or null>", "all_day": false, "with": "<other person or company, or empty>",
"link": "<join link or null>"}}]}}
Use {{"meetings": []}} if there are none."""

_extracted: dict[str, list[dict]] = {}   # Gmail message id -> meetings the model found in it (emails don't change)


def _llm():
    from agent import default_llm

    return default_llm()


def email_events(user_id: str) -> list[dict]:
    from langchain_core.messages import HumanMessage, SystemMessage

    from day_mail import _executor, message_text

    run = _executor(user_id)
    data = run("GMAIL_FETCH_EMAILS", {"query": EMAIL_QUERY, "max_results": MAX_EMAILS, "include_payload": True,
                                      "verbose": True})
    msgs = []
    for m in data.get("messages") or []:
        mid = m.get("messageId") or m.get("id")
        if mid:
            msgs.append({**m, "messageId": mid})
    new = [m for m in msgs if m["messageId"] not in _extracted]
    if new:
        blocks = []
        for m in sorted(new, key=lambda m: m.get("messageTimestamp") or ""):
            body = message_text(m)[:1500]
            blocks.append(f"<email id=\"{m['messageId']}\">\nFrom: {m.get('sender', '')}\nTo: {m.get('to', '')}\n"
                          f"Sent: {m.get('messageTimestamp', '')}\nSubject: {m.get('subject', '')}\n\n{body}\n</email>")
        prompt = EXTRACT_PROMPT.format(now=_now().strftime("%A %d %B %Y, %H:%M"), user=user_id)
        answer = _llm().invoke([SystemMessage(prompt), HumanMessage("\n\n".join(blocks))]).text.strip()
        answer = re.sub(r"^```(?:json)?|```$", "", answer, flags=re.M).strip()
        try:
            found = json.loads(answer).get("meetings") or []
        except (ValueError, AttributeError):
            found = []
        with _lock:
            for m in new:
                _extracted[m["messageId"]] = []
            for f in found:
                if isinstance(f, dict) and f.get("email_id") in _extracted:
                    _extracted[f["email_id"]].append(f)

    out = []
    for m in msgs:
        for f in _extracted.get(m["messageId"], []):
            start = _parse_when(f.get("start"))
            if not start or not f.get("title"):
                continue
            title = str(f["title"]).strip()
            if f.get("with") and f["with"].lower() not in title.lower():
                title = f"{title} · {f['with']}"
            link = f.get("link") if isinstance(f.get("link"), str) and f["link"].startswith("https://") else None
            out.append({"title": title, "start": start, "end": _parse_when(f.get("end")),
                        "all_day": bool(f.get("all_day")), "organizer": m.get("sender", ""), "link": link,
                        "email_id": m["messageId"],
                        "people": [p for p in (m.get("sender"), m.get("to"), f.get("with")) if p]})
    return out


# ---------- Granola ----------
def _walk_json(value, out: list):
    if isinstance(value, dict):
        title = value.get("title") or value.get("name") or value.get("summary")
        when = (value.get("meeting_at") or value.get("start") or value.get("start_time") or value.get("started_at")
                or value.get("date") or value.get("meeting_started_at") or value.get("scheduled_start"))
        if isinstance(when, dict):
            when = when.get("dateTime") or when.get("date")
        if isinstance(title, str) and isinstance(when, str):
            out.append({"id": value.get("id") or value.get("meeting_id") or value.get("note_id"), "title": title,
                        "start": when, "end": value.get("end") or value.get("end_time") or value.get("ended_at"),
                        "text": json.dumps(value, ensure_ascii=False, default=str)[:4000]})
        for v in value.values():
            _walk_json(v, out)
    elif isinstance(value, list):
        for v in value:
            _walk_json(v, out)
    elif isinstance(value, str) and value.strip()[:1] in "[{<":
        s = value.strip()
        try:
            _walk_json(json.loads(s), out)
        except ValueError:  # Granola's MCP often answers in XML-ish text: <meeting id=".." title=".." date="..">
            for tag, inner in re.findall(r"<meeting\b([^>]*)>(.*?)(?=<meeting\b|$)", s, re.S):
                attrs = dict(re.findall(r'(\w+)="([^"]*)"', tag))
                # Granola: <meeting id="not_…" title="…" meeting_at="2026-12-01T14:34:19+05:30">
                when = (attrs.get("meeting_at") or attrs.get("date") or attrs.get("start") or attrs.get("start_time")
                        or attrs.get("started_at"))
                if attrs.get("title") and when:
                    out.append({"id": attrs.get("id"), "title": html.unescape(attrs["title"]), "start": when,
                                "end": attrs.get("end") or attrs.get("ended_at"), "text": (tag + inner)[:4000]})


def _parse_when(value) -> datetime | None:
    if not value:
        return None
    try:
        d = dateparser.parse(str(value))
    except (ValueError, OverflowError):
        return None
    return (d if d.tzinfo else d.replace(tzinfo=TZ)).astimezone(TZ)


def granola_events(user_id: str) -> list[dict] | None:
    """Granola meetings from now to DAYS ahead. None when Granola isn't connected for this user."""
    today = _now().date()
    return granola_list(user_id, {
        "time_range": "custom", "from_date": today.isoformat(), "to_date": (today + timedelta(days=DAYS)).isoformat(),
        "limit": 50, "max_participants": 10, "intent": "Show the user's upcoming meetings in the app sidebar"})


def granola_call(user_id: str, slug: str, args: dict):
    """Run one Granola tool for this user (their own confirmed connection). Returns its `data`, or None when Granola
    isn't connected. Raises when Granola answers with an error."""
    from auth import verified_accounts
    from composio_setup import client

    account = verified_accounts(user_id).get("granola_mcp")
    if not account:
        return None
    res = client().tools.execute(slug, args, user_id=user_id, connected_account_id=account,
                                 dangerously_skip_version_check=True)
    data = res if isinstance(res, dict) else getattr(res, "__dict__", {})
    if data.get("successful") is False:
        raise RuntimeError(str(data.get("error") or "Granola didn't answer"))
    return data.get("data") or {}


def text_of(value) -> str:
    """All the text inside a tool answer (MCP content parts, nested JSON), joined: what the model should read."""
    parts: list[str] = []

    def walk(v):
        if isinstance(v, str):
            if v.strip():
                parts.append(v.strip())
        elif isinstance(v, dict):
            for k, x in v.items():
                if k in {"type", "annotations", "mimeType"}:
                    continue
                walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)
        elif v is not None:
            parts.append(str(v))

    walk(value)
    return "\n".join(parts)


def granola_list(user_id: str, args: dict) -> list[dict] | None:
    """GRANOLA_MCP_LIST_MEETINGS with `args`, as [{title, start, end, all_day, granola_id, text}].
    None when Granola isn't connected for this user."""
    data = granola_call(user_id, "GRANOLA_MCP_LIST_MEETINGS", args)
    if data is None:
        return None
    data = {"data": data}
    found: list[dict] = []
    _walk_json(data.get("data"), found)
    out = []
    for f in found:
        start = _parse_when(f["start"])
        if start:
            out.append({"title": f["title"].strip(), "start": start, "end": _parse_when(f.get("end")),
                        "all_day": False, "granola_id": f.get("id"), "text": f.get("text") or ""})
    return out


# ---------- Google Calendar (role app: Relationship Managers, see composio_setup.ROLE_TOOLKITS) ----------
CALENDAR = "googlecalendar"
SKIP_EVENT_TYPES = {"workingLocation", "outOfOffice", "focusTime", "birthday"}


def calendar_call(user_id: str, slug: str, args: dict):
    """Run one Google Calendar tool on this user's own confirmed connection. None when Calendar isn't theirs or
    isn't connected; raises when Google answers with an error."""
    from auth import verified_accounts
    from composio_setup import client, user_toolkits

    account = verified_accounts(user_id).get(CALENDAR)
    if not account or CALENDAR not in user_toolkits(user_id):
        return None
    res = client().tools.execute(slug, args, user_id=user_id, connected_account_id=account,
                                 dangerously_skip_version_check=True)
    data = res if isinstance(res, dict) else getattr(res, "__dict__", {})
    if data.get("successful") is False:
        raise RuntimeError(str(data.get("error") or "Google Calendar didn't answer"))
    return data.get("data") or {}


def _event_items(value) -> tuple[list[dict], str | None]:
    """(events, nextPageToken) wherever the answer nests them."""
    if isinstance(value, dict):
        for key in ("items", "events"):
            if isinstance(value.get(key), list):
                return [e for e in value[key] if isinstance(e, dict)], value.get("nextPageToken")
        for v in value.values():
            items, token = _event_items(v)
            if items:
                return items, token
    return [], None


def _gtime(t: dict | None) -> tuple[datetime | None, bool]:
    t = t or {}
    if t.get("dateTime"):
        return _parse_when(t["dateTime"]), False
    if t.get("date"):
        d = date.fromisoformat(t["date"])
        return datetime(d.year, d.month, d.day, tzinfo=TZ), True
    return None, False


def _person(a: dict) -> str:
    email, name = a.get("email") or "", (a.get("displayName") or "").strip()
    return f"{name} <{email}>" if name else email


def calendar_list(user_id: str, lo: datetime, hi: datetime) -> list[dict] | None:
    """The user's primary-calendar events overlapping [lo, hi), as [{title, start, end, all_day, organizer, link,
    people, recurring, description, location}]. None when Google Calendar isn't connected for this user."""
    events, token = [], None
    for _ in range(5):
        args = {"calendarId": "primary", "timeMin": lo.isoformat(), "timeMax": hi.isoformat(), "singleEvents": True,
                "orderBy": "startTime", "maxResults": 250, "maxAttendees": 30, "timeZone": "Asia/Kolkata"}
        if token:
            args["pageToken"] = token
        data = calendar_call(user_id, "GOOGLECALENDAR_EVENTS_LIST", args)
        if data is None:
            return None
        items, token = _event_items(data)
        events += items
        if not token:
            break
    out = []
    for ev in events:
        if ev.get("status") == "cancelled" or ev.get("eventType") in SKIP_EVENT_TYPES:
            continue
        attendees = [a for a in ev.get("attendees") or [] if isinstance(a, dict) and not a.get("resource")]
        if any(a.get("self") and a.get("responseStatus") == "declined" for a in attendees):
            continue  # the user said they won't go
        start, all_day = _gtime(ev.get("start"))
        end, _ = _gtime(ev.get("end"))
        if not start:
            continue
        entry = next((e.get("uri") for e in (ev.get("conferenceData") or {}).get("entryPoints") or []
                      if e.get("entryPointType") == "video"), None)
        found = LINK.search(" ".join(str(ev.get(k) or "") for k in ("location", "description")))
        organizer = ev.get("organizer") or {}
        out.append({
            "title": (ev.get("summary") or "(no title)").strip(),
            "start": start, "end": end, "all_day": all_day,
            "organizer": "" if organizer.get("self") else _person(organizer),
            "link": ev.get("hangoutLink") or entry or (found.group(0) if found else None),
            "people": [_person(a) for a in attendees if not a.get("self") and a.get("email")],
            "recurring": bool(ev.get("recurringEventId")),
            "description": re.sub(r"<[^>]+>", " ", html.unescape(ev.get("description") or ""))[:3000].strip(),
            "location": ev.get("location") or "",
            "calendar_id": ev.get("id"),
        })
    return out


def calendar_events(user_id: str) -> list[dict] | None:
    now = _now()
    return calendar_list(user_id, now - timedelta(hours=12), now + timedelta(days=DAYS))


# ---------- the Client Tracker: Google Calendar and Google Tasks (RM role apps) ----------
TASKS = "googletasks"
TRACKER_DAYS = 30        # today and the next 30 days
TASKS_OVERDUE_DAYS = 60  # open tasks due this long ago still show (as overdue)
# A calendar entry is a meeting when it has other people or a video link, or its title says so; anything else
# (a block such as "Send Ravi the SIP form", "Pay insurance") is a reminder.
MEETING_WORDS = re.compile(r"\b(meet(ing)?s?|call|review|catch[\s-]?up|discuss(ion)?|sync|demo|interview|session|"
                           r"consult(ation)?|visit|lunch|dinner|coffee|appointment|presentation|onboarding)\b", re.I)
_tracker_cache: dict[str, tuple[float, dict]] = {}
_tracker_lock = threading.Lock()


def _is_meeting(e: dict) -> bool:
    return bool(e.get("people") or e.get("link") or MEETING_WORDS.search(e.get("title") or ""))


def _tracker_event(e: dict) -> dict:
    """One calendar_list event as the Client Tracker shows it (dates and times in IST)."""
    start, end = e["start"].astimezone(TZ), e["end"].astimezone(TZ) if e.get("end") else None
    return {
        "id": e["calendar_id"],
        "title": e["title"],
        "date": start.date().isoformat(),
        "time": "" if e["all_day"] else start.strftime("%H:%M"),
        "end_time": "" if e["all_day"] or not end else end.strftime("%H:%M"),
        "all_day": e["all_day"],
        "link": e["link"],
        "people": e["people"][:20],
        "location": (e.get("location") or "")[:300],
        "notes": (e.get("description") or "")[:500],
    }


def tasks_call(user_id: str, slug: str, args: dict):
    """Run one Google Tasks tool on this user's own confirmed connection. None when Tasks isn't theirs or isn't
    connected; raises when Google answers with an error."""
    from auth import verified_accounts
    from composio_setup import client, user_toolkits

    account = verified_accounts(user_id).get(TASKS)
    if not account or TASKS not in user_toolkits(user_id):
        return None
    res = client().tools.execute(slug, args, user_id=user_id, connected_account_id=account,
                                 dangerously_skip_version_check=True)
    data = res if isinstance(res, dict) else getattr(res, "__dict__", {})
    if data.get("successful") is False:
        raise RuntimeError(str(data.get("error") or "Google Tasks didn't answer"))
    return data.get("data") or {}


def _task_items(value, out: list) -> list:
    """Every task-like dict ({title, due or status}) wherever the answer nests them."""
    if isinstance(value, dict):
        if value.get("title") is not None and ("due" in value or "status" in value or value.get("kind") == "tasks#task"):
            out.append(value)
            return out
        for v in value.values():
            _task_items(v, out)
    elif isinstance(value, list):
        for v in value:
            _task_items(v, out)
    return out


def tasks_list(user_id: str, lo: datetime, hi: datetime) -> list[dict] | None:
    """Open Google Tasks due in [lo, hi), as [{id, title, date, notes, list}]. None when Tasks isn't connected."""
    data = tasks_call(user_id, "GOOGLETASKS_LIST_ALL_TASKS", {
        "dueMin": lo.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "dueMax": hi.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "showCompleted": False, "showHidden": False})
    if data is None:
        return None
    out, seen = [], set()
    for t in _task_items(data, []):
        if t.get("status") == "completed" or t.get("deleted") or not t.get("due") or t.get("id") in seen:
            continue
        seen.add(t.get("id"))
        # Google keeps only the date of a task's due time (as midnight UTC)
        out.append({"id": t.get("id"), "title": (t.get("title") or "(no title)").strip(), "date": str(t["due"])[:10],
                    "notes": (t.get("notes") or "")[:500], "list": t.get("tasklist_title") or t.get("list_title") or ""})
    return out


def tasks_completed(user_id: str, lo: datetime, hi: datetime) -> list[dict] | None:
    """Google Tasks the user completed in [lo, hi), as [{title, notes, completed}] (completed: HH:MM IST).
    None when Google Tasks isn't connected."""
    fmt = "%Y-%m-%dT%H:%M:%SZ"
    data = tasks_call(user_id, "GOOGLETASKS_LIST_ALL_TASKS", {
        "completedMin": lo.astimezone(timezone.utc).strftime(fmt),
        "completedMax": hi.astimezone(timezone.utc).strftime(fmt),
        "showCompleted": True, "showHidden": True})
    if data is None:
        return None
    out, seen = [], set()
    for t in _task_items(data, []):
        done = _parse_when(t.get("completed")) if t.get("completed") else None
        if t.get("status") != "completed" or t.get("deleted") or not done or t.get("id") in seen:
            continue
        if not (lo <= done < hi):
            continue
        seen.add(t.get("id"))
        out.append({"title": (t.get("title") or "").strip(), "notes": (t.get("notes") or "")[:500],
                    "completed": done.astimezone(TZ).strftime("%H:%M")})
    return out


def tracker_calendar(user_id: str, refresh: bool = False) -> dict:
    """The Client Tracker's view of the RM's Google Calendar and Google Tasks:
    {calendar: {connected, error?}, tasks: {connected, error?},
     meetings: [calendar events with people, a video link or a meeting-like title],
     reminders: [other calendar events + open tasks: {id, source: calendar|task, title, date, time, notes}]}
    for today and the next TRACKER_DAYS days (plus overdue open tasks). Cached for CACHE_SECONDS."""
    with _tracker_lock:
        hit = _tracker_cache.get(user_id)
    if hit and not refresh and time.time() - hit[0] < CACHE_SECONDS:
        return hit[1]
    lo = _now().replace(hour=0, minute=0, second=0, microsecond=0)
    hi = lo + timedelta(days=TRACKER_DAYS + 1)
    out = {"calendar": {"connected": False}, "tasks": {"connected": False}, "meetings": [], "reminders": []}
    try:
        events = calendar_list(user_id, lo, hi)
        if events is not None:
            out["calendar"]["connected"] = True
            for e in events:
                if not e.get("calendar_id"):
                    continue
                row = _tracker_event(e)
                if _is_meeting(e):
                    out["meetings"].append(row)
                else:
                    out["reminders"].append({"id": row["id"], "source": "calendar", "title": row["title"],
                                             "date": row["date"], "time": row["time"], "notes": row["notes"]})
    except Exception:  # noqa: BLE001 - shown on the page, never breaks the tracker
        out["calendar"] = {"connected": True, "error": "Couldn’t read Google Calendar. Try Refresh in a minute."}
    try:
        tasks = tasks_list(user_id, lo - timedelta(days=TASKS_OVERDUE_DAYS), hi)
        if tasks is not None:
            out["tasks"]["connected"] = True
            out["reminders"] += [{**t, "source": "task", "time": ""} for t in tasks]
    except Exception:  # noqa: BLE001
        out["tasks"] = {"connected": True, "error": "Couldn’t read Google Tasks. Try Refresh in a minute."}
    out["reminders"].sort(key=lambda r: (r["date"], r["time"] or "99"))
    if "error" not in out["calendar"] and "error" not in out["tasks"]:
        with _tracker_lock:
            _tracker_cache[user_id] = (time.time(), out)
    return out


def has_calendar(user_id: str) -> bool:
    from composio_setup import user_toolkits

    return CALENDAR in user_toolkits(user_id)


# ---------- merge ----------
def _norm(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", title.lower()).strip()


def _upcoming(events: list[dict], now: datetime, horizon: datetime) -> list[dict]:
    out = []
    for e in events:
        start, end = e["start"], e.get("end")
        if e.get("rrule"):
            nxt = _next_occurrence(e, now)
            if not nxt:
                continue
            if end:
                end = nxt + (end - start)
            start = nxt
        finish = end or start + (timedelta(days=1) if e.get("all_day") else timedelta(hours=1))
        if finish < now or start > horizon:
            continue
        out.append({**e, "start": start, "end": end})
    return out


def _words(title: str) -> set[str]:
    return {w for w in _norm(title).split() if len(w) >= 4}


def _same(a: dict, b: dict) -> bool:
    """One meeting seen by two sources: same title and start within 30 min, or start within 15 min with the same
    join link or a shared word in the title (titles written from an email rarely match the invite exactly)."""
    gap = abs((a["start"] - b["start"]).total_seconds())
    if _norm(a["title"]) == _norm(b["title"]) and gap <= 1800:
        return True
    return gap <= 900 and ((a.get("link") and a.get("link") == b.get("link")) or bool(_words(a["title"]) & _words(b["title"])))


EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")


def people_of(e: dict) -> list[str]:
    """Who is in a meeting, as 'Name <email>' strings (for Granola: the emails found in its raw answer)."""
    people = list(e.get("people") or [])
    if e.get("text"):
        people += sorted(set(EMAIL.findall(e["text"])))
    return people[:30]


def _fetch(user_id: str) -> dict:
    now = _now()
    horizon = now + timedelta(days=DAYS)
    jobs = {"invite": gmail_events, "email": email_events, "granola": granola_events}
    if has_calendar(user_id):  # Relationship Managers: Google Calendar is the most exact source
        jobs = {"calendar": calendar_events, **jobs}
    status, found = {}, {}
    with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
        futures = {k: pool.submit(fn, user_id) for k, fn in jobs.items()}
        for k, f in futures.items():
            try:
                res = f.result()
                found[k], status[k] = (res, "ok") if res is not None else ([], "not_connected")
            except Exception as e:  # noqa: BLE001 - shown in the sidebar, the other sources still work
                found[k], status[k] = [], f"error: {e}"[:200]

    meetings: list[dict] = []
    for source in ("calendar", "invite", "granola", "email"):  # the most exact sources first
        for e in _upcoming(found.get(source) or [], now, horizon):
            same = next((m for m in meetings if _same(m, e)), None)
            if same:
                if source not in same["sources"]:
                    same["sources"].append(source)
                same["granola_id"] = same["granola_id"] or e.get("granola_id")
                same["link"] = same["link"] or e.get("link")
                same["people"] += [p for p in people_of(e) if p not in same["people"]]
                continue
            meetings.append({"title": e["title"], "start": e["start"], "end": e.get("end"),
                             "all_day": bool(e.get("all_day")), "organizer": e.get("organizer") or "",
                             "link": e.get("link"), "recurring": bool(e.get("rrule") or e.get("recurring")),
                             "sources": [source],
                             "granola_id": e.get("granola_id"), "people": people_of(e)})
    meetings.sort(key=lambda m: (m["start"], m["title"]))
    meetings = meetings[:MAX_MEETINGS]
    for m in meetings:
        m["start"] = m["start"].isoformat()
        m["end"] = m["end"].isoformat() if m["end"] else None
    return {"meetings": meetings, "sources": status, "days": DAYS, "fetched_at": now.isoformat()}


def upcoming_meetings(user_id: str, refresh: bool = False) -> dict:
    with _lock:
        hit = _cache.get(user_id)
    if hit and not refresh and time.time() - hit[0] < CACHE_SECONDS:
        return hit[1]
    result = _fetch(user_id)
    with _lock:
        _cache[user_id] = (time.time(), result)
    return result


def forget(user_id: str) -> None:
    """Drop the cached list (e.g. after connecting Granola)."""
    with _lock:
        _cache.pop(user_id, None)


if __name__ == "__main__":  # quick self-check of the parsers (no network)
    sample = ("BEGIN:VCALENDAR\r\nMETHOD:REQUEST\r\nBEGIN:VEVENT\r\nDTSTART;TZID=Asia/Kolkata:20261203T100000\r\n"
              "DTEND;TZID=Asia/Kolkata:20261203T110000\r\nSUMMARY:Weekly sync\\, team\r\nUID:abc@google.com\r\n"
              "ORGANIZER;CN=Asha R:mailto:asha@example.com\r\nRRULE:FREQ=WEEKLY;BYDAY=TH\r\n"
              "DESCRIPTION:Join https://meet.google.com/abc-defg-hij\r\n  more\r\nEND:VEVENT\r\nEND:VCALENDAR")
    ev = parse_ics(sample)[0]
    print(ev["title"], ev["start"], ev["end"], ev["organizer"], ev["link"], ev["rrule"])
    print(_from_subject("Invitation: Fund review @ Wed Dec 9, 2026 3pm - 4pm (IST) (me@example.com)"))
    print(_upcoming([ev], datetime(2026, 12, 2, 9, tzinfo=TZ), datetime(2026, 12, 20, tzinfo=TZ))[0]["start"])
    print(_upcoming([ev], datetime(2026, 12, 4, 9, tzinfo=TZ), datetime(2026, 12, 20, tzinfo=TZ))[0]["start"])
