"""Read ALL of a day's email for the EOD, in code, so nothing can be skipped.

`read_day_emails` (a tool for the agent) does this:
1. Searches Gmail for the day's RECEIVED mail and SENT mail (every page).
2. Collects the unique conversations (threads) from both.
3. Fetches every thread completely: every message (every page), every line of each body. If a message has no
   plain text, its HTML/MIME payload is decoded instead. Quoted replies and forwarded chains inside a message are
   part of its body, so they are read too.
4. Gives each whole thread to the model with a strict "extract every work detail" prompt (several threads in
   parallel). Each thread is processed on its own, so a long day can't push threads out of the model's context.
5. Returns the notes per thread and a coverage line (threads and messages read, anything that failed).
The agent then writes the EOD from those notes.
"""
import base64
import html
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.tools import tool

from datetime_tools import TZ, resolve_date_range

MAX_PAGES = 20            # 20 x 100 messages per search
MAX_THREAD_CHARS = 120_000  # per thread sent to the model; beyond this the OLDEST bodies are shortened
WORKERS = 6
MAX_DAYS = 7
RM_ROLE = "Relationship Manager"

NOTES_PROMPT = """You read ONE complete email conversation for the user ({user}) and prepare it for their EOD
(end-of-day) work report covering {day}.

STEP 1 - decide: is this conversation the user's WORK?
WORK means an exchange with colleagues, clients, partners or vendors about projects, tasks, reports, approvals or
decisions. It is NOT WORK if it is any of these:
- promotions, offers, sales, discounts, advertising or marketing mail;
- newsletters, digests, blogs, webinars or event invitations from companies; product updates or launches;
- social media, LinkedIn, job alerts or recruiter mass mail;
- automated notifications: OTPs, sign-in or security alerts, password resets, delivery or order updates, receipts,
  bank, card or payment alerts, subscription or app notifications;
- automated messages from a company's support or ticket system (case updates, "we haven't heard from you"
  reminders, case closures), even about a work account, unless the user replied or acted on them ON THE DAY;
- personal matters: family, friends, siblings, shopping, non-work travel or bookings, studies, college, hostel,
  fees, refunds, health;
- spam, or an EOD report itself;
- a notice or invitation the user only received for an event on a LATER day (a training, session, meeting or
  holiday announced in advance) when the user did nothing with it on the day: the event belongs to the report of
  the day it happens, not this one.
Mail the user SENT is not automatically work: judge it by its topic the same way. Short messages between the user
and a colleague or client that share a link, file or quick work update ARE work, even with little text.
If it only might be one of the NOT WORK kinds above (a promotion, alert, newsletter, personal mail), it is NOT WORK.
UNSURE: a real work conversation where you can't tell whether it is the USER's work for this report: e.g. the
user was only in Cc or To with others and didn't reply, a colleague may have handled it, it may be information only
with no ask of the user, or the user's own role in it is unclear. The user is asked about these before the report
is sent, so don't guess either way.

STEP 2 - reply. The FIRST line of your reply must be exactly one of:
CLASS: NOT WORK - <a few words why>
CLASS: UNSURE - <a few words why, e.g. "only in Cc, a colleague replied">
CLASS: WORK
After "CLASS: NOT WORK" write nothing else.

After "CLASS: WORK" or "CLASS: UNSURE", read every message and every line, including quoted replies and forwarded emails inside a
message ("On ... wrote:", "Forwarded message", "From: ... Sent: ... Subject:" blocks): they often hold the actual
task, figures, decisions or approvals. Ignore only signatures, legal disclaimers and exact repeats. Messages marked
[ON THE DAY] are what the report covers; messages marked [EARLIER] are background, used only to explain the work.
Then continue in this shape, with no other text:
TOPIC: <project or theme, a few words>
NOTES:
- <one specific fact per line: what was asked or received, what the user did, replied, sent, shared, decided or
  promised, figures and amounts, products/funds/clients/files as topics, approvals, problems, deadlines>
- <as many lines as needed: be complete rather than short; a detail you leave out is lost from the report>
NEXT STEPS:
- <follow-ups or pending items stated in the conversation, or "none">

Write the notes as facts about the work. Say "the user" for {user}. Never invent anything."""


def _unsure(answer: str) -> str | None:
    """Why the model couldn't tell whether this is the user's work ('CLASS: UNSURE - <why>'), None if it could. The
    agent asks the user about these before sending the EOD."""
    first = answer.strip().splitlines()[0] if answer.strip() else ""
    m = re.match(r"\s*CLASS:\s*UNSURE\b\s*[-:–]?\s*(.*)", first, flags=re.I)
    return (m.group(1).strip() or "not sure it is the user's work") if m else None


def _body(answer: str) -> str:
    """The notes without the 'CLASS: ...' line."""
    return re.sub(r"^\s*CLASS:\s*(WORK|UNSURE)\b[^\n]*\n?", "", answer, flags=re.I).strip()


def _not_work(answer: str) -> bool:
    """The model's STEP 1 decision (first line 'CLASS: ...'); anything unclear counts as not work."""
    first = answer.strip().splitlines()[0].upper() if answer.strip() else ""
    if _unsure(answer) is not None:
        return False
    if "NOT WORK" in first:
        return True
    return not (first.startswith("CLASS: WORK") or first.startswith("TOPIC:"))


# ---------- Gmail ----------
def _executor(user_id: str):
    from auth import verified_accounts
    from composio_setup import client

    c = client()
    account = verified_accounts(user_id).get("gmail")
    extra = {"connected_account_id": account} if account else {}

    def run(slug: str, args: dict) -> dict:
        res = c.tools.execute(slug, args, user_id=user_id, dangerously_skip_version_check=True, **extra)
        data = res if isinstance(res, dict) else getattr(res, "__dict__", {})
        if data.get("successful") is False:
            raise RuntimeError(str(data.get("error") or f"{slug} failed"))
        return data.get("data") or {}

    return run


def _search(run, query: str) -> list[dict]:
    out, token = [], None
    for _ in range(MAX_PAGES):
        args = {"query": query, "max_results": 100, "ids_only": True}
        if token:
            args["page_token"] = token
        data = run("GMAIL_FETCH_EMAILS", args)
        out += data.get("messages") or []
        token = data.get("nextPageToken")
        if not token:
            break
    return out


def _thread(run, thread_id: str) -> list[dict]:
    msgs, token = [], None
    for _ in range(MAX_PAGES):
        args = {"thread_id": thread_id}
        if token:
            args["page_token"] = token
        data = run("GMAIL_FETCH_MESSAGE_BY_THREAD_ID", args)
        msgs += data.get("messages") or []
        token = data.get("nextPageToken")
        if not token:
            break
    return sorted(msgs, key=lambda m: m.get("messageTimestamp") or "")


# ---------- message text ----------
def _b64(data: str) -> str:
    try:
        return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8", errors="replace")
    except Exception:
        return ""


# Only real HTML tags are removed: plain-text mail is full of <name@company.com> and <https://...>, which must stay.
HTML_TAGS = ("a|abbr|b|blockquote|body|br|center|code|col|colgroup|dd|div|dl|dt|em|font|h[1-6]|head|hr|html|i|img|"
             "li|link|meta|o:p|ol|p|pre|s|small|span|strong|sub|sup|table|tbody|td|tfoot|th|thead|title|tr|u|ul|wbr")
_TAG = re.compile(rf"</?(?:{HTML_TAGS})(?:\s[^<>]*)?/?>", re.I)  # name then space, '/' or '>'


def _html_to_text(raw: str) -> str:
    raw = re.sub(r"(?is)<(script|style|head)\b.*?</\1>", " ", raw)
    raw = re.sub(r"(?i)<br\s*/?>|</(p|div|tr|li|h\d|blockquote)>", "\n", raw)
    raw = _TAG.sub(" ", raw)
    return html.unescape(raw)


def _payload_text(payload: dict | None) -> str:
    """Plain text from a Gmail MIME payload: text/plain parts, else text/html parts converted to text."""
    plain, rich = [], []

    def walk(part):
        if not isinstance(part, dict):
            return
        mime = (part.get("mimeType") or "").lower()
        data = (part.get("body") or {}).get("data")
        if data and mime == "text/plain":
            plain.append(_b64(data))
        elif data and mime == "text/html":
            rich.append(_html_to_text(_b64(data)))
        for p in part.get("parts") or []:
            walk(p)

    walk(payload)
    return "\n".join(plain) if any(t.strip() for t in plain) else "\n".join(rich)


def message_text(m: dict) -> str:
    text = m.get("messageText") or ""
    if len(text.strip()) < 40:  # empty or near-empty: decode the raw payload instead
        decoded = _payload_text(m.get("payload"))
        if len(decoded.strip()) > len(text.strip()):
            text = decoded
    if LOOKS_HTML.search(text):
        text = _html_to_text(text)
    text = re.sub(r"[ \t ]+", " ", text)
    return re.sub(r"\n\s*\n\s*\n+", "\n\n", text).strip()


LOOKS_HTML = re.compile(r"<(html|body|div|p|br|table)\b", re.I)


def _when(ts: str) -> datetime | None:
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(TZ)
    except (ValueError, AttributeError):
        return None


# Senders that are systems, not people: no-reply addresses, ticket/support systems, alerts, newsletters, billing...
_NO_REPLY = re.compile(r"no-?reply|do-?not-?reply|donotreply|mailer-daemon", re.I)
_SYSTEM_WORD = re.compile(
    r"(cloud|customer|tech)?(support|care|service)|customer|notifications?|notify|alerts?|help(desk)?|tickets?|"
    r"bounces?|news(letter)?s?|updates?|marketing|promo(tions)?|offers?|billing|invoices?|receipts?|accounts?|"
    r"security|verify|verification|info|hello|team|digest|automated|system|admin|mailer|jobs|careers|feedback|"
    r"reminders?",
    re.I)


def is_automated_sender(sender: str) -> bool:
    """A system, not a person: a no-reply address, or one made only of system words ('alerts', 'cloudsupport').
    'Google Cloud Support <cloudsupport@google.com>' -> True; 'Ravi <ravi.support@client.com>' -> False."""
    match = re.search(r"<?([^<>\s@]+)@[^<>\s]+?>?\s*$", sender or "")
    if not match:
        return False
    local = match.group(1)
    if _NO_REPLY.search(local):
        return True
    words = [w for w in re.split(r"[._+-]+", re.sub(r"\d+", "", local)) if w]
    return bool(words) and all(_SYSTEM_WORD.fullmatch(w) for w in words)


def format_thread(msgs: list[dict], lo: datetime, hi: datetime) -> tuple[str, dict]:
    """The whole thread as text for the model, oldest first, each message marked [ON THE DAY] or [EARLIER]."""
    blocks, on_day, sent_on_day, automated_on_day = [], 0, 0, 0
    for m in msgs:
        when = _when(m.get("messageTimestamp") or "")
        in_range = bool(when and lo <= when < hi)
        sent = "SENT" in (m.get("labelIds") or [])
        if "DRAFT" in (m.get("labelIds") or []):
            continue  # unsent drafts are not work that happened
        on_day += in_range
        sent_on_day += in_range and sent
        automated_on_day += in_range and not sent and is_automated_sender(m.get("sender") or "")
        files = ", ".join(a.get("filename", "") for a in m.get("attachmentList") or [] if a.get("filename"))
        head = (f"[{'ON THE DAY' if in_range else 'EARLIER'}] "
                f"{'SENT BY THE USER' if sent else 'RECEIVED'} | {when:%d %b %Y %H:%M} IST | " if when else
                f"[{'ON THE DAY' if in_range else 'EARLIER'}] {'SENT BY THE USER' if sent else 'RECEIVED'} | ")
        head += f"From: {m.get('sender', '')} | To: {m.get('to', '')} | Subject: {m.get('subject', '')}"
        if files:
            head += f" | Attachments: {files}"
        blocks.append([head, message_text(m)])

    # Too long for one model call: shorten the OLDEST bodies first; messages from the day stay complete.
    total = sum(len(h) + len(b) for h, b in blocks)
    trimmed = 0
    for blk in blocks:
        if total <= MAX_THREAD_CHARS:
            break
        if blk[0].startswith("[EARLIER]") and len(blk[1]) > 2000:
            total -= len(blk[1]) - 2000
            blk[1] = blk[1][:2000] + "\n[... older message shortened ...]"
            trimmed += 1
    text = "\n\n----------\n\n".join(f"{h}\n\n{b}" for h, b in blocks)
    meta = {"subject": next((m.get("subject") for m in msgs if m.get("subject")), "(no subject)"),
            "messages_read": len(blocks), "messages_on_day": on_day, "user_sent": sent_on_day > 0,
            # everything that arrived that day came from systems (no-reply, support, alerts...) and the user didn't reply
            "automated_only": on_day > 0 and sent_on_day == 0 and automated_on_day == on_day,
            "older_shortened": trimmed}
    return text, meta


# ---------- the day's meetings (Granola) ----------
MEETING_NOTES_PROMPT = """You read ONE meeting that the user ({user}) attended on {day}: Granola's notes, AI summary
and details for it. Prepare it for the user's EOD (end-of-day) work report.

STEP 1 - decide: is this meeting the user's WORK?
WORK means a meeting or call with clients, prospects, colleagues, partners or vendors about clients, portfolios,
products, projects, tasks, reports, approvals or decisions (internal team meetings count). NOT WORK: personal calls,
webinars or events the user only listened to, test recordings, or a meeting with no real content in the notes.
UNSURE: notes with real content where you can't tell whether it was work (e.g. it may be a client or may be a
friend, a vendor's pitch, or a personal call about money). The user is asked about these before the report is sent.

STEP 2 - reply. The FIRST line of your reply must be exactly one of:
CLASS: NOT WORK - <a few words why>
CLASS: UNSURE - <a few words why>
CLASS: WORK
After "CLASS: NOT WORK" write nothing else.

After "CLASS: WORK" or "CLASS: UNSURE", continue in this shape, with no other text:
TOPIC: <client, project or theme of the meeting, a few words>
NOTES:
- <one specific fact per line: the purpose of the meeting and who it was with (the client, company or team), what
  was discussed and presented, figures and amounts, funds/products/portfolios/clients as topics, decisions,
  approvals, concerns raised, and what the user agreed or promised to do>
- <as many lines as needed: be complete rather than short; a detail you leave out is lost from the report>
NEXT STEPS:
- <action items from the meeting: what, who (the user or the other side) and by when, or "none">

Use only what the notes say. Say "the user" for {user}. Never invent anything."""
MAX_MEETING_CHARS = 60_000


def _meeting_detail(user_id: str, m: dict) -> str:
    """Granola's notes + AI summary for one meeting (falls back to what the meeting list said about it)."""
    from upcoming import granola_call, text_of

    if m.get("granola_id"):
        for key in ("meeting_ids", "note_ids"):  # Granola ids can be meeting or note ids
            try:
                data = granola_call(user_id, "GRANOLA_MCP_GET_MEETINGS",
                                    {key: [m["granola_id"]], "intent": "Write the user's EOD report from today's meetings"})
                text = text_of(data)
                if text and "error" not in text[:200].lower():
                    return text[:MAX_MEETING_CHARS]
            except Exception:  # noqa: BLE001 - try the other id kind, then fall back
                continue
    return m.get("text") or ""


def _rm_summary(user_id: str, m: dict) -> str:
    """For a Relationship Manager: the meeting's summary as the Meetings tab has it (the saved client-meeting notes,
    or made now from the full transcript and saved), headed by the client it was with. "" when there is none yet
    (Granola has no transcript): the caller then uses Granola's own notes."""
    import meeting_notes

    r = meeting_notes.notes_for(user_id, {"granola_id": m["granola_id"], "title": m["title"], "start": m["start"],
                                          "end": m.get("end"), "people": m.get("people")})
    md = (r.get("markdown") or "").strip()
    if not md:
        return ""
    meeting = r.get("meeting") or {}
    c = meeting.get("client")
    lines = [f"Client: {c['name']}" + (f" ({c['status']})" if c.get("status") else "") if c
             else "Client: none identified (an internal or non-client meeting)"]
    if meeting.get("people"):
        lines.append("Attendees: " + ", ".join(meeting["people"][:12]))
    return "\n".join(lines) + "\n\nMeeting summary (made from the full transcript):\n" + md[:MAX_MEETING_CHARS]


RM_SUMMARY_RULE = """

This meeting comes with its summary and the client it was with (the "Client:" line). If there is a client: TOPIC
starts with the client's name and the kind of meeting (e.g. "Ramesh Gupta - portfolio review"), and the first NOTES
line names the client and whether they are a client or a prospect. Then the key points of the summary: what was
discussed, recommendations, decisions, amounts, funds and products, and the client's concerns. NEXT STEPS: the
user's commitments and the client's, with dates."""


def _calendar_detail(m: dict) -> str:
    """A Google Calendar event with no Granola notes: what the calendar entry itself says, plus what the RM put on
    it in the Client Tracker (client, type, agenda), if they did."""
    lines = ["(Only the calendar entry is available: there are no meeting notes.)"]
    t = m.get("tracker") or {}
    if t.get("client"):
        lines.append(f"Client (from the Client Tracker): {t['client']}")
    if t.get("type"):
        lines.append(f"Meeting type: {t['type']}" + (f", {t['mode']}" if t.get("mode") else ""))
    if t.get("agenda") and t["agenda"] != m.get("title"):
        lines.append(f"Agenda: {t['agenda']}")
    if m.get("organizer"):
        lines.append(f"Organizer: {m['organizer']}")
    if m.get("people"):
        lines.append("Attendees: " + ", ".join(m["people"]))
    if m.get("location"):
        lines.append(f"Location: {m['location']}")
    if m.get("description"):
        lines.append(f"Description:\n{m['description']}")
    return "\n".join(lines)


CALENDAR_ONLY_RULE = """

This meeting has only its calendar entry (no notes). A meeting on the user's calendar (with clients, prospects,
colleagues or partners, or a meeting the user blocked for a client) counts as WORK: the user attended it. Write NOTES only from what the entry
says (purpose from the title and description, who it was with); never invent what was discussed or decided. If the
entry says nothing more than the title, one or two lines are enough. NEXT STEPS: only if the entry states them."""


def read_day_meetings(user_id: str, llm, lo: datetime, hi: datetime, label: str, role_notes: str,
                      tracked: dict | None = None, rm: bool = False) -> dict:
    """The user's meetings between lo and hi, each turned into EOD notes like an email conversation: Granola's
    meetings (notes and AI summary), plus, for users with Google Calendar (RMs), the calendar's meetings that
    Granola didn't record and that have already ended: ones with other people, a video link or a meeting-like
    title, or that the RM keeps in the Client Tracker (`tracked`: calendarId -> tracker meeting). A meeting the RM
    cancelled in the tracker is left out. `calendar_ids` in the answer: the calendar meetings included.
    For an RM (`rm`), a Granola meeting is read from its summary and client (`_rm_summary`), not Granola's notes."""
    from datetime import timedelta

    from upcoming import _is_meeting, _now, _same, calendar_list, granola_list, has_calendar

    tracked = tracked or {}

    if lo.tzinfo is None:
        lo, hi = lo.replace(tzinfo=TZ), hi.replace(tzinfo=TZ)
    sources, problems = [], []
    try:
        listed = granola_list(user_id, {
            "time_range": "custom", "from_date": lo.date().isoformat(),
            "to_date": (hi - timedelta(seconds=1)).date().isoformat(), "limit": 50, "max_participants": 10,
            "intent": "Write the user's EOD report from the day's meetings"})
        if listed is not None:
            sources.append("Granola")
    except Exception as e:  # noqa: BLE001 - the email part of the EOD still works
        listed, problems = None, [f"Granola: {e}"[:200]]
    day_meetings = [m for m in listed or [] if lo <= m["start"] < hi]

    if has_calendar(user_id):
        try:
            cal = calendar_list(user_id, lo, hi)
            if cal is not None:
                sources.append("Google Calendar")
            now = _now()
            for c in cal or []:
                finished = (c.get("end") or c["start"] + timedelta(hours=1)) <= now
                t = tracked.get(c.get("calendar_id")) or {}
                if t.get("status") == "Cancelled":
                    continue  # the RM cancelled it in the Client Tracker
                if (lo <= c["start"] < hi and not c["all_day"] and finished and (c["people"] or _is_meeting(c) or t)
                        and not any(_same(m, c) for m in day_meetings)):
                    day_meetings.append({**c, "calendar_only": True, "tracker": t})
        except Exception as e:  # noqa: BLE001
            problems.append(f"Google Calendar: {e}"[:200])
    if not sources:
        status = f"error: {'; '.join(problems)}" if problems else "not_connected"
        return {"status": status, "sources": [], "meetings": [], "not_work": [], "failed": [], "calendar_ids": []}

    def one(m: dict) -> dict:
        when = m["start"].strftime("%H:%M") + (f"-{m['end'].strftime('%H:%M')}" if m.get("end") else "")
        last_err = None
        for _ in range(2):
            try:
                detail, rule = "", ""
                if m.get("calendar_only"):
                    detail, rule = _calendar_detail(m), CALENDAR_ONLY_RULE
                elif rm and m.get("granola_id"):
                    try:
                        detail = _rm_summary(user_id, m)
                        rule = RM_SUMMARY_RULE if detail else ""
                    except Exception as e:  # noqa: BLE001 - Granola's own notes still work
                        print(f"EOD meeting summary for {m['granola_id']} failed: {type(e).__name__}: {e}")
                if not detail:
                    detail = _meeting_detail(user_id, m) if not m.get("calendar_only") else ""
                if not detail.strip():
                    return {"title": m["title"], "time": when, "notes": "CLASS: NOT WORK - no notes in Granola"}
                prompt = MEETING_NOTES_PROMPT.format(user=user_id, day=label) + rule + role_notes
                text = f"Meeting: {m['title']}\nTime: {when} (IST)\n\n{detail}"
                return {"title": m["title"], "time": when,
                        "notes": llm.invoke([SystemMessage(prompt), HumanMessage(text)]).text.strip()}
            except Exception as e:  # noqa: BLE001
                last_err = e
        return {"title": m["title"], "time": when, "error": str(last_err)}

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        results = list(pool.map(one, sorted(day_meetings, key=lambda m: m["start"])))
    work, not_work, failed = [], [], []
    for r in results:
        if "error" in r:
            failed.append(r["title"])
        elif _not_work(r["notes"]):
            not_work.append(r["title"])
        else:
            why = _unsure(r["notes"])
            work.append({"title": r["title"], "time": r["time"], "notes": _body(r["notes"])} | ({"unsure": why} if why else {}))
    return {"status": "ok", "sources": sources, "problems": problems, "meetings": work, "not_work": not_work,
            "failed": failed, "calendar_ids": [m.get("calendar_id") for m in day_meetings if m.get("calendar_only")]}


# ---------- events announced earlier for the day ----------
EVENT_LOOKBACK_DAYS = 21  # how far back to look for a notice of an event on the report's day
MAX_EVENT_THREADS = 15    # per day
EVENT_PROMPT = """You read ONE email conversation the user ({user}) received before {day}. Decide whether it
announces or schedules a WORK event that takes place ON {day} itself (check the day, month and year): a meeting,
call, training, session, workshop, review, visit or presentation that the user is meant to attend or take part in
(sent to them, their team or all employees).
It is NOT such an event if the date is mentioned for another reason (a deadline, a NAV or report date, a holiday, a
payment or settlement date), if it is a company's marketing webinar or newsletter, or if the mail says it was
cancelled or moved to another day.
Reply with exactly one line, nothing else:
NONE
or
EVENT: <what it is, a few words, e.g. "Axis AMC training session"> | TIME: <HH:MM-HH:MM in 24h, or "-"> | PLACE: <venue, or "online", or "-"> | BY: <who organised it, or "-"> | DETAILS: <one line: purpose and topics, anything the user had to bring or do>
Never invent anything."""


def _date_terms(d: date) -> list[str]:
    """How an email may write the date: "24th December", "24 Dec", "December 24", "24/12/2026"..."""
    n = d.day
    suffix = "th" if 11 <= n % 100 <= 13 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    full, short = d.strftime("%B"), d.strftime("%b")
    return list(dict.fromkeys([
        f"{n}{suffix} {full}", f"{n} {full}", f"{n}{suffix} {short}", f"{n} {short}", f"{full} {n}", f"{short} {n}",
        f"{full} {n}{suffix}", f"{d:%d/%m/%Y}", f"{d:%d-%m-%Y}", f"{d:%d.%m.%Y}", f"{n}/{d.month}/{d.year}"]))


def _event_line(text: str) -> dict | None:
    m = re.search(r"EVENT:\s*(.+)", text or "")
    if not m:
        return None
    parts = dict(p.split(":", 1) if ":" in p else ("EVENT", p) for p in ("EVENT:" + m.group(1)).split(" | "))
    get = lambda k: (parts.get(k) or "").strip().strip("-").strip()  # noqa: E731
    return {"event": get("EVENT"), "time": get("TIME"), "place": get("PLACE"), "by": get("BY"),
            "details": get("DETAILS")} if get("EVENT") else None


def day_events(run, llm, user_id: str, days: list[date], skip: set) -> list[dict]:
    """Work events that emails received in the EVENT_LOOKBACK_DAYS before each day announced for that day (e.g. a
    training on 24 Dec announced on 23 Dec), so the event is in that day's EOD. Days still ahead are skipped.
    `skip`: threads already read as the day's own mail."""
    today = datetime.now(TZ).date()
    out = []
    for d in days:
        if d > today:
            continue
        lo = datetime.combine(d, datetime.min.time(), TZ)
        since = lo - timedelta(days=EVENT_LOOKBACK_DAYS)
        terms = " OR ".join(f'"{t}"' for t in _date_terms(d))
        found = _search(run, f"({terms}) after:{int(since.timestamp())} before:{int(lo.timestamp())} "
                             "-in:sent -in:chats -in:drafts -category:promotions -category:social")
        tids = [t for t in dict.fromkeys(m.get("threadId") for m in found if m.get("threadId")) if t not in skip]
        label = d.strftime("%a, %d %b %Y").replace(" 0", " ")

        def one(tid: str) -> dict | None:
            try:
                text, meta = format_thread(_thread(run, tid), lo, lo + timedelta(days=1))
                if meta.get("automated_only"):
                    return None
                reply = llm.invoke([SystemMessage(EVENT_PROMPT.format(user=user_id, day=label)),
                                    HumanMessage(text)]).text.strip()
                ev = _event_line(reply)
                return {**ev, "date": d.isoformat(), "subject": meta["subject"]} if ev else None
            except Exception:  # noqa: BLE001 - one unreadable notice never stops the EOD
                return None

        with ThreadPoolExecutor(max_workers=WORKERS) as pool:
            got = [e for e in pool.map(one, tids[:MAX_EVENT_THREADS]) if e]
        seen = set()
        for e in got:  # the same event announced in two mails (a notice and a reminder): once
            k = re.sub(r"[^a-z0-9]", "", e["event"].lower())[:30]
            if k not in seen:
                seen.add(k)
                out.append(e)
    return out


# ---------- the whole day ----------
def read_day(user_id: str, llm, start: str = "today", end: str | None = None) -> dict:
    rng = resolve_date_range.invoke({"start": start, "end": end} if end else {"start": start})
    if len(rng["days"]) > MAX_DAYS:
        return {"error": f"Pick at most {MAX_DAYS} days at a time."}
    lo, hi = datetime.fromisoformat(rng["start_local"]), datetime.fromisoformat(rng["end_local_exclusive"])
    from auth import get_role
    from role_formats import notes_instructions

    role = get_role(user_id)
    extra = notes_instructions(role)  # e.g. Back Office: client, transaction, folio, amount, status
    role_notes = f"\n\n{extra}" if extra else ""
    import claude_code

    with_claude = role == claude_code.ROLE  # Tech & Automation: their Claude Code sessions are part of the day
    rm = role == RM_ROLE  # Relationship Managers: their Client Tracker is part of the day
    first, last = lo.date().isoformat(), (hi - timedelta(seconds=1)).date().isoformat()
    tracker_day, tracker_problem = {"items": [], "calendar": {}}, None
    if rm:
        try:
            import tracker
            tracker_day = tracker.day_activity(user_id, first, last)
        except Exception as e:  # noqa: BLE001 - the rest of the EOD still works
            tracker_problem = f"{e}"[:200]

    # Gmail's own Promotions and Social tabs are never work: skip them before anything is read. If Gmail can't be
    # searched (connection expired, Composio down), the day is still written from meetings and Claude Code.
    email_problem = None
    try:
        run = _executor(user_id)
        received = _search(run, f"{rng['gmail_query']} -in:sent -in:chats -in:drafts -category:promotions -category:social")
        sent = _search(run, f"{rng['gmail_query']} in:sent")
    except Exception as e:  # noqa: BLE001
        run, received, sent, email_problem = None, [], [], f"{e}"[:200]
    thread_ids = list(dict.fromkeys(m.get("threadId") for m in received + sent if m.get("threadId")))

    def one(tid: str) -> dict:
        last_err = None
        for _ in range(2):  # one retry for a flaky fetch or model call
            try:
                text, meta = format_thread(_thread(run, tid), lo, hi)
                if not meta["messages_on_day"]:
                    return {**meta, "skip": "nothing on the day"}
                if meta["automated_only"]:  # e.g. a support-case reminder nobody answered: not work done that day
                    return {**meta, "notes": "CLASS: NOT WORK - automated message, the user didn't reply that day"}
                prompt = NOTES_PROMPT.format(user=user_id, day=rng["label"]) + role_notes
                notes = llm.invoke([SystemMessage(prompt), HumanMessage(text)]).text.strip()
                return {**meta, "notes": notes}
            except Exception as e:
                last_err = e
        return {"thread_id": tid, "error": str(last_err)}

    with ThreadPoolExecutor(max_workers=2) as side:  # meetings (and Claude Code), read while the email is read
        meetings_job = side.submit(read_day_meetings, user_id, llm, lo, hi, rng["label"], role_notes,
                                   tracker_day["calendar"], rm)
        claude_job = side.submit(claude_code.read_day_sessions, user_id, llm, lo, hi, rng["label"], role_notes) \
            if with_claude else None
        with ThreadPoolExecutor(max_workers=WORKERS) as pool:
            results = list(pool.map(one, thread_ids))
        meetings = meetings_job.result()
        try:
            claude = claude_job.result() if claude_job else None
        except Exception as e:  # noqa: BLE001 - the email part of the EOD still works
            claude = {"status": f"error: {e}"[:200], "sessions": [], "not_work": [], "failed": [], "last_upload_at": None}

    work, not_work, failed = [], [], []
    for r in results:
        if "error" in r:
            failed.append(r)
        elif r.get("skip"):
            continue
        elif _not_work(r["notes"]):
            not_work.append(r["subject"])
        else:
            why = _unsure(r["notes"])
            r["notes"] = _body(r["notes"])
            work.append({k: r[k] for k in ("subject", "user_sent", "messages_read", "messages_on_day", "notes")}
                        | ({"older_messages_shortened": r["older_shortened"]} if r["older_shortened"] else {})
                        | ({"unsure": why} if why else {}))
    messages = sum(r.get("messages_read", 0) for r in results)
    events = []
    if run is not None:
        try:
            events = day_events(run, llm, user_id, [date.fromisoformat(x["date"]) for x in rng["days"]],
                                set(thread_ids))
        except Exception as e:  # noqa: BLE001 - the rest of the EOD still works
            print(f"EOD day events for {user_id} failed: {type(e).__name__}: {e}")
    out = {
        "period": rng["label"],
        "found": {"received_messages": len(received), "sent_messages": len(sent), "threads": len(thread_ids)},
        "coverage": f"Read {len(thread_ids) - len(failed)} of {len(thread_ids)} conversations in full "
                    f"({messages} messages, including quoted and forwarded parts)."
                    + (f" Read {len(meetings['meetings']) + len(meetings['not_work'])} meetings from "
                       f"{' and '.join(meetings['sources'])}." if meetings["status"] == "ok" else ""),
        "work_threads": work,
        # work events announced earlier (e.g. a training notice received the day before) that happen on the day
        "day_events": events,
        "not_work": not_work,
        "could_not_read": [f["thread_id"] for f in failed],
        "email_source": f"Email couldn't be read ({email_problem}): email not included" if email_problem else "Gmail",
        # Granola meetings that day, as notes in the same shape as work_threads
        "meetings": meetings["meetings"],
        "meetings_not_work": meetings["not_work"],
        "meetings_could_not_read": meetings["failed"],
        "meetings_source": (
            " and ".join(meetings["sources"]) + (f" (couldn't read: {'; '.join(meetings['problems'])})"
                                                 if meetings.get("problems") else "")
            if meetings["status"] == "ok" else
            "No meeting app is connected (Granola or Google Calendar): no meetings included"
            if meetings["status"] == "not_connected" else
            f"Meetings couldn't be read ({meetings['status']}): meetings not included"),
    }
    if rm:  # Relationship Managers: the Client Tracker
        joined = set(meetings.get("calendar_ids") or [])  # tracker meetings already in `meetings` (same calendar entry)
        out["client_tracker"] = [i for i in tracker_day["items"]
                                 if not (i["kind"] == "meeting done" and i.get("calendar_id") in joined)]
        for i in out["client_tracker"]:
            i.pop("calendar_id", None)
        out["client_tracker_source"] = (f"Client Tracker couldn't be read ({tracker_problem})" if tracker_problem
                                        else "Client Tracker")
        out["coverage"] += f" Read {len(out['client_tracker'])} Client Tracker entries."
    if claude:  # Tech & Automation only: the day's Claude Code sessions, as notes in the same shape
        last = claude.get("last_upload_at")
        out |= {
            "claude_code_sessions": [{k: s[k] for k in ("title", "project", "time", "notes")} for s in claude["sessions"]],
            "claude_code_not_work": claude["not_work"],
            "claude_code_could_not_read": claude["failed"],
            "claude_code_source": (
                "Claude Code isn't connected: coding work not included" if claude["status"] == "not_connected" else
                f"Claude Code sessions couldn't be read ({claude['status']}): coding work not included"
                if claude["status"] != "ok" else
                f"Claude Code (last upload {last} UTC)" if last else "Claude Code is connected but nothing was uploaded yet"),
        }
        if claude["status"] == "ok":
            out["coverage"] += f" Read {len(claude['sessions']) + len(claude['not_work'])} Claude Code sessions."
    return out


def day_mail_tools(user_id: str, llm) -> list:
    @tool
    def read_day_emails(start: str = "today", end: str | None = None) -> dict:
        """Read ALL the email of a day (received AND sent) in full and return detailed notes per conversation.
        Use this for every EOD report (and any report on a day's work) instead of searching Gmail yourself.

        It reads every conversation completely: every message, every line, including quoted replies and forwarded
        emails inside a message. `work_threads` has the notes for each work conversation; every one of them must
        be reflected in the report. `not_work` lists skipped promotions, newsletters, notifications and personal
        mail: never put any of them in the report. A work thread or meeting with an `unsure` reason may not be the
        user's work: ask the user about it before sending (see "Asking about doubtful items"). `could_not_read` lists
        conversations that failed (call again once if it is not empty).

        It also reads the user's meetings that day: Granola's notes and AI summary of each and, for users with
        Google Calendar, calendar meetings Granola didn't record (from the calendar entry only): `meetings` has
        notes per work meeting in the same TOPIC / NOTES / NEXT STEPS shape, and every one of them must be in the
        report too. `meetings_source` says whether Granola could be read.

        `day_events` has work events that emails received in the weeks BEFORE the day announced for that day (a
        training, session or meeting notice): {event, time, place, by, details, date}. They are part of that day's
        work (see the EOD instructions).

        For Relationship Managers it also returns `client_tracker` (conversations logged, meetings done, reminders
        done, references and reviews recorded in their Client Tracker that day): every one of them must be in the
        report too.

        For Tech & Automation users it also reads the day's Claude Code sessions: `claude_code_sessions` has notes
        per work session in the same shape, and every one of them must be in the report too. `claude_code_source`
        says whether they could be read.

        Args:
            start: The day, e.g. 'today', 'yesterday', '24 nov'.
            end: Optional last day for a short multi-day report (at most 7 days).
        """
        try:
            return read_day(user_id, llm, start, end)
        except Exception as e:
            return {"error": f"Couldn't read the email: {e}"}

    return [read_day_emails]
