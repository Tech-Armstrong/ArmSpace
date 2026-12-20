"""Machine-readable analysis of Relationship Managers' client meetings (schema: schemas/wealth_meeting_v2.json).

For every RM, each past Granola meeting with a client or prospect is analysed once:
1. Is it a client meeting? The same matching as the client folders (clients.py): a client on the RM's list (email or
   name), else a client in the RM's own Client Tracker (name, email, or "Mr. Arjun" when only one client is an Arjun),
   else the outside party the model names; meetings with only colleagues are recorded as "skipped".
   The RM's own say in the Meetings tab ("Client meeting" switch) beats all of that, and a client only guessed by the
   model is checked against the transcript first (meeting_notes.confirm_client), as for the meeting history.
   A meeting whose transcript isn't in Granola yet is "skipped" too, but checked again every NO_TRANSCRIPT_RETRY.
2. The FULL transcript is read from Granola (every page, with timestamps).
3. The model fills the schema, following the schema's own llm_instruction.
4. The answer is checked against the schema: unknown enum values become null, booleans/integers/dates are coerced,
   missing fields are added (null / []), extra fields are dropped. The backend fills the SYSTEM_GENERATED fields.
5. The JSON is stored in the meeting_metadata table.

BACKEND ONLY: the result is never shown to advisors. There is no API endpoint for it, the assistant's database tools
can't reach the table (db_tools.TABLES), and the app's UI doesn't know it exists. It's input for the LAKUMI coaching
and behavioural-analysis pipeline.

It runs by itself every 30 minutes (server.py scheduler) for meetings that ended a while ago, or by hand:

    python backend/meeting_metadata.py run                       # every RM, meetings of the last 3 days
    python backend/meeting_metadata.py run --user ashish@armstrong-cap.com --days 7
    python backend/meeting_metadata.py run --user ... --redo     # analyse again, replacing earlier results
    python backend/meeting_metadata.py list --user ...           # what's stored (titles, status; no content)
    python backend/meeting_metadata.py show <meeting_id>         # one stored JSON (admins only)
"""
import json
import os
import re
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import and_, select

import db

SCHEMA_PATH = Path(__file__).resolve().parent / "schemas" / "wealth_meeting_v2.json"
RM_ROLE = "Relationship Manager"
LOOKBACK_DAYS = 3
SETTLE_MINUTES = 45            # wait this long after a meeting starts, so its transcript is complete
NO_TRANSCRIPT_RETRY = timedelta(hours=2)  # a meeting skipped for "no transcript" is checked again after this long
NO_TRANSCRIPT = "no transcript"
MAX_TRANSCRIPT_CHARS = 300_000  # ~5 hours of talk; beyond this the analysis notes an incomplete transcript
SYSTEM = "SYSTEM_GENERATED"


# ---------- schema ----------
def load_schema() -> dict:
    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


def _is_field(spec) -> bool:
    return isinstance(spec, dict) and ("type" in spec or "value" in spec)


def _item_type(text: str) -> dict:
    """item_schema values written as text ('integer', 'YYYY-MM-DD or null', 'string — ...') -> a field spec."""
    t = text.strip().lower()
    if t.startswith("integer"):
        return {"type": "integer"}
    if t.startswith("boolean"):
        return {"type": "boolean"}
    if t.startswith("yyyy-mm-dd"):
        return {"type": "string", "format": "YYYY-MM-DD"}
    return {"type": "string"}


def _as_int(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return int(round(v))
    if isinstance(v, str):
        m = re.search(r"-?\d+(\.\d+)?", v)
        return int(round(float(m.group(0)))) if m else None
    return None


def _as_bool(v):
    if isinstance(v, bool):
        return v
    if isinstance(v, str) and v.strip().lower() in {"true", "yes"}:
        return True
    if isinstance(v, str) and v.strip().lower() in {"false", "no"}:
        return False
    return None


def _as_enum(v, allowed: list[str]):
    if not isinstance(v, str):
        return None
    k = re.sub(r"[\s\-]+", "_", v.strip().lower())
    return k if k in allowed else None


def _as_str(v, fmt: str | None = None):
    if v is None or isinstance(v, (dict, list)):
        return None
    s = str(v).strip()
    if not s or s.lower() in {"null", "none", "n/a"}:
        return None
    if fmt == "YYYY-MM-DD":
        m = re.search(r"\d{4}-\d{2}-\d{2}", s)
        return m.group(0) if m else None
    return s


def normalize(spec, value):
    """Make `value` fit `spec` exactly (see module docstring, step 4)."""
    if _is_field(spec):
        if spec.get("value") is not None:  # constant or SYSTEM_GENERATED: the backend sets it
            return spec["value"]
        t = spec.get("type")
        if t == "integer":
            return _as_int(value)
        if t == "boolean":
            return _as_bool(value)
        if t == "enum":
            return _as_enum(value, spec.get("allowed_values") or [])
        if t == "list":
            items = value if isinstance(value, list) else []
            if spec.get("allowed_values"):  # multi-select enum
                out = []
                for i in items:
                    e = _as_enum(i, spec["allowed_values"])
                    if e and e not in out:
                        out.append(e)
                return out
            if spec.get("item_schema"):
                item_spec = {k: (_item_type(v) if isinstance(v, str) else v) for k, v in spec["item_schema"].items()}
                return [normalize(item_spec, i) for i in items if isinstance(i, dict)]
            return [s for s in (_as_str(i) for i in items) if s]
        return _as_str(value, spec.get("format"))
    # a section: every key that is a field (or sub-section); plain "description" strings are documentation
    value = value if isinstance(value, dict) else {}
    return {k: normalize(s, value.get(k)) for k, s in spec.items() if isinstance(s, dict)}


# ---------- Granola ----------
def _payload(value):
    """The transcript tool's JSON answer, wherever Composio put it (parsed dict or JSON text)."""
    if isinstance(value, dict):
        if "transcript" in value:
            return value
        for v in value.values():
            found = _payload(v)
            if found:
                return found
    elif isinstance(value, list):
        for v in value:
            found = _payload(v)
            if found:
                return found
    elif isinstance(value, str) and value.lstrip().startswith("{") and '"transcript"' in value:
        try:
            return _payload(json.loads(value))
        except ValueError:
            return None
    return None


def fetch_transcript(user_id: str, source_id: str) -> tuple[str, bool]:
    """The whole transcript (all pages, with [HH:MM:SS] timestamps) and whether it is complete."""
    from upcoming import granola_call

    key = "note_id" if source_id.startswith("not_") else "meeting_id"
    parts, offset = [], 0
    for _ in range(60):
        data = granola_call(user_id, "GRANOLA_MCP_GET_MEETING_TRANSCRIPT", {
            key: source_id, "include_timestamps": True, "offset": offset,
            "intent": "Analyse this client meeting for the firm's internal advisory analytics"})
        page = _payload(data)
        if not page:
            break
        parts.append(page.get("transcript") or "")
        if not page.get("truncated") or not page.get("next_offset") or sum(map(len, parts)) >= MAX_TRANSCRIPT_CHARS:
            return "".join(parts)[:MAX_TRANSCRIPT_CHARS], not page.get("truncated")
        offset = int(page["next_offset"])
    return "".join(parts)[:MAX_TRANSCRIPT_CHARS], False


# ---------- analysis ----------
CONTEXT = """Context for this transcript (from the app, not from the meeting):
- Advisor (Relationship Manager): {advisor}. Client: {client} ({status} client of the firm). Meeting: "{title}" on
  {date} at {time} IST.
- Speaker labels are AUDIO SOURCES, not people: "Microphone" is the recording device of the advisor (usually the
  advisor, possibly others in the same room); "System audio" is the call audio (usually the client and any other
  remote participants). So speaker diarization is NOT available: set speaker_diarization_available to false, mark
  talk_ratio_low_confidence true, and estimate talk ratios and roles from these labels and the content.
- Each segment starts with a [HH:MM:SS] timestamp: use them for duration_mins and, where they allow it, for
  topic_distribution (method "timestamp_measured" only if you measured durations from the timestamps).
- {completeness}
- Leave meeting_id, llm_model_used and processed_at as "SYSTEM_GENERATED"; the backend fills them."""


def _llm():
    from agent import default_llm

    llm = default_llm()
    try:  # ask for a JSON object where the API supports it
        return llm.bind(response_format={"type": "json_object"})
    except Exception:  # noqa: BLE001
        return llm


def _parse_json(text: str) -> dict:
    text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
    start, end = text.find("{"), text.rfind("}")
    return json.loads(text[start:end + 1])


def analyse(meeting: dict, transcript: str, complete: bool, advisor: str) -> dict:
    """Run the schema extraction on one transcript. Returns the normalised metadata dict."""
    from langchain_core.messages import HumanMessage, SystemMessage

    doc = load_schema()
    start = meeting["start"]
    context = CONTEXT.format(
        advisor=advisor, client=meeting.get("client_name") or "unknown", status=meeting.get("client_status") or "a",
        title=meeting["title"], date=start.strftime("%Y-%m-%d"), time=start.strftime("%H:%M"),
        completeness="The transcript is complete." if complete else
        "The transcript was cut off (too long or not fully available): set incomplete_transcript to true.")
    system = doc["llm_instruction"] + "\n\n" + context
    user = ("SCHEMA (fill every field; respond with one JSON object in exactly this shape, with values instead of "
            "the type descriptions):\n" + json.dumps(doc["schema"], ensure_ascii=False) +
            "\n\nTRANSCRIPT:\n" + transcript)
    llm = _llm()
    answer = llm.invoke([SystemMessage(system), HumanMessage(user)]).text
    try:
        raw = _parse_json(answer)
    except ValueError:  # one repair attempt
        answer = llm.invoke([SystemMessage("Return the same content as one valid JSON object only."),
                             HumanMessage(answer)]).text
        raw = _parse_json(answer)
    data = normalize(doc["schema"], raw)
    data["meeting_id"] = meeting["id"]
    data["llm_model_used"] = os.getenv("AZURE_OPENAI_DEPLOYMENT", "unknown")
    data["processed_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    data["schema_version"] = doc["version"]
    if not complete:
        data.setdefault("confidence_flags", {})["incomplete_transcript"] = True
    if not data.get("meeting", {}).get("date"):
        data.setdefault("meeting", {})["date"] = start.strftime("%Y-%m-%d")
    return data


# ---------- which meetings ----------
def _past_meetings(user_id: str, days: int) -> list[dict]:
    """The RM's Granola meetings in the last `days` days that ended a while ago, with the client they were with."""
    import upcoming

    today = upcoming._now().date()
    return client_meetings(user_id, today - timedelta(days=days), today)


def client_meetings(user_id: str, from_date: date, to_date: date,
                    intent: str = "Find the user's client meetings for the firm's internal advisory analytics"
                    ) -> list[dict]:
    """The RM's Granola meetings between two dates (inclusive) that started at least SETTLE_MINUTES ago, each with
    the client or prospect it was with (client_name, client_status, family_id; no client_name = internal meeting).
    Granola returns at most 100 meetings per request: callers covering many weeks ask in smaller windows.
    Also used by meeting_graph.py."""
    import clients
    import upcoming

    now = upcoming._now()
    listed = upcoming.granola_list(user_id, {
        "time_range": "custom", "from_date": from_date.isoformat(), "to_date": to_date.isoformat(),
        "limit": 100, "max_participants": 10, "intent": intent}) or []
    meetings = [{"source_id": m["granola_id"], "title": m["title"], "start": m["start"], "end": m.get("end"),
                 "people": upcoming.people_of(m)}
                for m in listed if m.get("granola_id") and m["start"] <= now - timedelta(minutes=SETTLE_MINUTES)]
    return match_clients(user_id, meetings)


def match_clients(user_id: str, meetings: list[dict]) -> list[dict]:
    """Adds client_name, client_status and family_id to each meeting ({title, start, people}) that is with a client
    on the RM's list or in their Client Tracker, or with a prospect the model names; internal meetings get no
    client_name. client_source says how: list | tracker | named (a guess, to confirm from the transcript). Changes the dicts in
    place and returns the list. Also used by meeting_notes.py for a single meeting."""
    import clients

    doc = clients.load(user_id)
    index = clients.Index(doc["clients"]) if doc else clients.Index([])
    mine = clients.TrackerIndex(clients.tracker_clients(user_id) if meetings else [])
    as_dicts = [{"title": m["title"], "start": m["start"].isoformat(), "people": m["people"]} for m in meetings]
    unmatched = []
    for m, d in zip(meetings, as_dicts):
        emails = [e for p in m["people"] for e in clients.EMAIL.findall(p)]
        text = f"{m['title']} {' '.join(m['people'])}"
        c = index.find(text, emails)
        if c:
            m["client_name"], m["client_status"], m["family_id"] = c["name"], c["status"], c.get("family_id") or ""
            m["client_source"] = "list"  # on the RM's client list: certain
            continue
        c = mine.find(text, emails)
        if c:  # in the RM's own Client Tracker (full name, email, or "Mr. Arjun" when only one client is an Arjun)
            m["client_name"], m["client_status"], m["family_id"] = c["name"], c["status"], ""
            m["client_source"] = "tracker"
        else:
            unmatched.append(d)
    clients._name_outsiders(user_id, unmatched)
    for m, d in zip(meetings, as_dicts):
        if m.get("client_name"):
            continue
        name = clients._named.get(clients._key(d))
        if name:
            c = index.by_exact_name(name)
            t = None if c else mine.by_exact_name(name)
            hit = c or t
            m["client_name"], m["client_status"] = (hit["name"], hit["status"]) if hit else (name, "prospect")
            m["family_id"] = (c or {}).get("family_id") or ""
            # named by the model from the title and attendees only: a prospect to confirm from the transcript
            # (meeting_notes.confirm_client) before it gets the client template or goes into the history
            m["client_source"] = "list" if c else "tracker" if t else "named"
    return meetings


INTERNAL = "internal meeting (no client or prospect)"
NOT_CLIENT = "not a client meeting (checked with the transcript)"
MARKED_NOT_CLIENT = "marked as not a client meeting by the RM"


def _seen(user_id: str) -> dict[str, tuple]:
    """Meetings looked at before: source id -> (status, error, processed_at, client_name). Failed ones are left out,
    so they are tried again."""
    t = db.meeting_metadata
    with db.engine().connect() as c:
        rows = c.execute(select(t.c.source_meeting_id, t.c.status, t.c.error, t.c.processed_at, t.c.client_name).where(
            and_(t.c.user_id == user_id, t.c.status.in_(["ok", "skipped"])))).all()
    return {r[0]: (r[1], r[2], r[3], r[4]) for r in rows}


def _again(prev: tuple, override: dict | None, m: dict) -> bool:
    """Whether a meeting looked at before is looked at again:
    - the RM marked it a client meeting (Meetings tab) after it was skipped, or changed which client it was with;
    - the RM marked it not a client meeting after it was analysed (the analysis is taken back);
    - it was skipped only because Granola had no transcript yet, and NO_TRANSCRIPT_RETRY has passed."""
    status, error, at, name = prev
    if override is not None:
        if override["client_meeting"]:
            if status == "skipped" and error != NO_TRANSCRIPT:
                return True
            if status == "ok" and (name or "") != (m.get("client_name") or "")[:255]:
                return True
        elif status == "ok":
            return True
    return status == "skipped" and error == NO_TRANSCRIPT and at <= db.utcnow() - NO_TRANSCRIPT_RETRY


def _store(user_id: str, m: dict, status: str, data: dict | None = None, error: str | None = None,
           chars: int | None = None) -> None:
    t = db.meeting_metadata
    row = {
        "id": m["id"], "user_id": user_id, "source_meeting_id": m["source_id"],
        "meeting_at": m["start"].astimezone(timezone.utc).replace(tzinfo=None), "meeting_title": m["title"][:500],
        "client_name": (m.get("client_name") or None) and m["client_name"][:255], "client_status": m.get("client_status"),
        "schema_version": load_schema()["version"], "llm_model_used": os.getenv("AZURE_OPENAI_DEPLOYMENT"),
        "transcript_chars": chars, "status": status, "error": error,
        "data": json.dumps(data, ensure_ascii=False) if data else None, "processed_at": db.utcnow(),
    }
    with db.engine().begin() as c:
        db.ensure_user(c, user_id)
        c.execute(t.delete().where(and_(t.c.user_id == user_id, t.c.source_meeting_id == m["source_id"])))
        c.execute(t.insert().values(**row))


def process_user(user_id: str, days: int = LOOKBACK_DAYS, redo: bool = False, log=print) -> dict:
    """Analyse this RM's new client meetings. Returns counts. Decides "client meeting or not" the same way as the
    Meetings tab and the meeting history: the RM's own say first, and a client only guessed by the model is checked
    against the transcript before it is analysed."""
    import meeting_notes
    from auth import get_display_name, get_role

    counts = {"ok": 0, "skipped": 0, "failed": 0, "already": 0}
    if get_role(user_id) != RM_ROLE:
        return counts
    advisor = get_display_name(user_id) or user_id.split("@")[0].replace(".", " ").title()
    said = meeting_notes.overrides(user_id)  # the RM's own "client meeting or not" (Meetings tab) beats matching
    seen = {} if redo else _seen(user_id)
    for m in _past_meetings(user_id, days):
        override = said.get(m["source_id"])
        if override is not None:
            meeting_notes.apply_override(user_id, m, override)
        prev = seen.get(m["source_id"])
        if prev and not _again(prev, override, m):
            counts["already"] += 1
            continue
        m["id"] = str(uuid.uuid4())
        if not m.get("client_name"):
            _store(user_id, m, "skipped", error=MARKED_NOT_CLIENT if override is not None else INTERNAL)
            counts["skipped"] += 1
            continue
        try:
            transcript, complete = fetch_transcript(user_id, m["source_id"])
            if len(transcript.strip()) < 200:
                _store(user_id, m, "skipped", error=NO_TRANSCRIPT, chars=len(transcript))
                counts["skipped"] += 1
                continue
            if override is None and m.get("client_source") == "named":  # a guess: check it with the transcript
                meeting_notes.confirm_client(m, transcript, advisor, user_id)
                if not m.get("client_name"):
                    _store(user_id, m, "skipped", error=NOT_CLIENT, chars=len(transcript))
                    counts["skipped"] += 1
                    log(f"  not a client meeting: {m['title']}")
                    continue
            data = analyse(m, transcript, complete, advisor)
            _store(user_id, m, "ok", data=data, chars=len(transcript))
            counts["ok"] += 1
            log(f"  analysed: {m['title']} ({m['client_name']}, {len(transcript)} chars)")
        except Exception as e:  # noqa: BLE001 - recorded as failed, tried again next run
            _store(user_id, m, "failed", error=str(e)[:2000])
            counts["failed"] += 1
            log(f"  failed: {m['title']}: {e}")
    return counts


def rm_users_with_granola() -> list[str]:
    u, ca = db.users, db.connected_accounts
    with db.engine().connect() as c:
        rows = c.execute(select(u.c.id).join(ca, ca.c.user_id == u.c.id).where(
            and_(u.c.role == RM_ROLE, ca.c.toolkit == "granola_mcp"))).all()
    return sorted({r[0] for r in rows})


def run_due(log=print) -> dict:
    """Scheduler entry point: every RM with Granola, meetings of the last LOOKBACK_DAYS days."""
    total = {"ok": 0, "skipped": 0, "failed": 0, "already": 0}
    for user_id in rm_users_with_granola():
        try:
            for k, v in process_user(user_id, log=log).items():
                total[k] += v
        except Exception as e:  # noqa: BLE001 - one user's problem never stops the others
            log(f"Meeting analysis for {user_id} failed: {e}")
            total["failed"] += 1
    return total


# ---------- command line ----------
def main() -> None:
    import argparse
    import sys

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description="RM client meeting analysis (backend only).")
    sub = p.add_subparsers(dest="cmd", required=True)
    pr = sub.add_parser("run", help="analyse new client meetings")
    pr.add_argument("--user", help="one RM's email (default: every RM with Granola connected)")
    pr.add_argument("--days", type=int, default=LOOKBACK_DAYS)
    pr.add_argument("--redo", action="store_true", help="analyse again even if already stored")
    pl = sub.add_parser("list", help="stored analyses (no content)")
    pl.add_argument("--user")
    ps = sub.add_parser("show", help="print one stored analysis as JSON")
    ps.add_argument("meeting_id")
    a = p.parse_args()

    db.engine()  # creates the table if it's missing
    if a.cmd == "run":
        users = [a.user.lower()] if a.user else rm_users_with_granola()
        if not users:
            sys.exit("No Relationship Manager has Granola connected yet.")
        for u in users:
            print(f"{u}:")
            print("  ", process_user(u, days=a.days, redo=a.redo))
    elif a.cmd == "list":
        t = db.meeting_metadata
        q = select(t.c.id, t.c.user_id, t.c.meeting_at, t.c.meeting_title, t.c.client_name, t.c.client_status,
                   t.c.status, t.c.error).order_by(t.c.meeting_at.desc())
        if a.user:
            q = q.where(t.c.user_id == a.user.lower())
        with db.engine().connect() as c:
            for r in c.execute(q).all():
                print(f"{r.id}  {r.meeting_at:%Y-%m-%d %H:%M}Z  {r.status:<7}  {r.user_id:<28}  "
                      f"{(r.client_name or '-')[:24]:<24} ({r.client_status or '-'})  {r.meeting_title[:50]}"
                      + (f"  [{r.error[:60]}]" if r.error and r.status != "ok" else ""))
    elif a.cmd == "show":
        t = db.meeting_metadata
        with db.engine().connect() as c:
            row = c.execute(select(t.c.data).where(t.c.id == a.meeting_id)).first()
        if not row or not row[0]:
            sys.exit("No stored analysis with that id.")
        print(json.dumps(json.loads(row[0]), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
