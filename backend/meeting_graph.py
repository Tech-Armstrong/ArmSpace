"""Meeting history graph (Neo4j): a growing record of every Relationship Manager's client meetings.

Each RM's Granola meetings with a client or prospect are summarized once and stored as a graph:

    (:User {id})-[:HAS_MEETING]->(:Meeting {id, title, start, end, summary, ...})-[:WITH_CLIENT]->(:Client {key})
    (:Person {key})-[:ATTENDED]->(:Meeting)
    (:Person {key})-[:MEMBER_OF]->(:Client {key})

- User: the RM (id = their sign-in email). Only RMs have meetings here.
- Meeting: one Granola meeting (id = Granola note id). Re-running updates it; it is never duplicated.
- Client: the investor or prospect the meeting was with (key = "family:<FAMILY ID>" from the client master list, or
  "name:<normalized name>"), so every meeting with the same client hangs off one node, also when they joined from an
  unknown email or were only named in the title.
- Person: each attendee (key = lower-case email, or "name:<normalized name>" when there is no email). The RM is the
  User node, not a Person.
- MEMBER_OF: an attendee who belongs to a client: their email is on the client master list under that client (for a
  family: the family's node), or, when their email isn't on the list, their name is the meeting's client's name (a
  single-person client or prospect). A client is the relationship (often a family or company), a person is one
  individual: the client's CA, a product specialist or a second RM attend meetings without being members.

Which meetings count, and the client of each, come from meeting_metadata.client_meetings (the same matching as the
client folders); internal meetings (only colleagues) and meetings without a transcript are left out.

Privacy: summaries are only for the RM who had the meeting. The assistant's meeting_history tool (RMs only) always
filters on the signed-in RM's own User node; the generic database tools can't reach Neo4j.

Settings (.env / App Service): NEO4J_URI (neo4j+s://xxxx.databases.neo4j.io), NEO4J_USERNAME, NEO4J_PASSWORD,
optional NEO4J_DATABASE. Without them the feature is off and nothing else changes.

It runs by itself every 30 minutes (server.py scheduler) for meetings of the last LOOKBACK_DAYS days, or by hand:

    python backend/meeting_graph.py schema                         # create the constraints and index, show counts
    python backend/meeting_graph.py backfill --days 90             # every RM with Granola
    python backend/meeting_graph.py backfill --days 90 --user ashish@armstrong-cap.com [--redo]
    python backend/meeting_graph.py run                            # what the scheduler does (last 3 days)
    python backend/meeting_graph.py list --user ...                # stored meetings: date, client, title
    python backend/meeting_graph.py shorten                        # short Client Tracker entries for older meetings
    python backend/meeting_graph.py members                        # link people to clients again (after importing
                                                                   # a new client master list)
"""
import json
import os
import re
import threading
import time
from datetime import date, datetime, timedelta, timezone

from datetime_tools import TZ  # India time (IST)

from dotenv import load_dotenv

load_dotenv()

LOOKBACK_DAYS = 3
WINDOW_DAYS = 7           # Granola returns at most 100 meetings per request: longer ranges are asked week by week
NO_TRANSCRIPT_RETRY = 6 * 3600  # a meeting without a transcript yet is checked again after this many seconds
MIN_TRANSCRIPT_CHARS = 200
SUMMARY_VERSION = "transcriber-1"
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")

_driver = None
_schema_ready = False
_lock = threading.Lock()
_no_transcript: dict[tuple[str, str], float] = {}  # (user, meeting id) -> when it last had no transcript
_not_client: set[tuple[str, str]] = set()  # (user, meeting id) the transcript showed wasn't with a client


def _model_name():
    from agent import model_name  # lazy: agent pulls in deepagents

    return model_name()


# ---------- connection ----------
def enabled() -> bool:
    return all(os.getenv(k) for k in ("NEO4J_URI", "NEO4J_USERNAME", "NEO4J_PASSWORD"))


def driver():
    global _driver
    with _lock:
        if _driver is None:
            from neo4j import GraphDatabase

            _driver = GraphDatabase.driver(os.environ["NEO4J_URI"],
                                           auth=(os.environ["NEO4J_USERNAME"], os.environ["NEO4J_PASSWORD"]),
                                           # no "property doesn't exist yet" warnings in the log while the graph is new
                                           notifications_min_severity="OFF")
        return _driver


def _database() -> str | None:
    return os.getenv("NEO4J_DATABASE") or None


def plain(value):
    """`value` with every date-time given a fixed UTC offset (+05:30 instead of the Asia/Kolkata zone): the Neo4j
    driver crashes the whole process on Windows when it is handed a zoneinfo time zone."""
    if isinstance(value, datetime) and value.tzinfo is not None:
        return value.astimezone(timezone(value.utcoffset()))
    if isinstance(value, dict):
        return {k: plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain(v) for v in value]
    return value


def query(cypher: str, **params) -> list[dict]:
    records, _, _ = driver().execute_query(cypher, plain(params), database_=_database())
    return [r.data() for r in records]


SCHEMA = [
    "CREATE CONSTRAINT user_id IF NOT EXISTS FOR (u:User) REQUIRE u.id IS UNIQUE",
    "CREATE CONSTRAINT meeting_id IF NOT EXISTS FOR (m:Meeting) REQUIRE m.id IS UNIQUE",
    "CREATE CONSTRAINT client_key IF NOT EXISTS FOR (c:Client) REQUIRE c.key IS UNIQUE",
    "CREATE CONSTRAINT person_key IF NOT EXISTS FOR (p:Person) REQUIRE p.key IS UNIQUE",
    "CREATE INDEX meeting_start IF NOT EXISTS FOR (m:Meeting) ON (m.start)",
]


def ensure_schema() -> None:
    global _schema_ready
    if _schema_ready:
        return
    for statement in SCHEMA:
        query(statement)
    _schema_ready = True


# ---------- keys ----------
def norm(name: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9 ]+", " ", (name or "").lower()).split())


def client_key(m: dict) -> str:
    return f"family:{m['family_id'].strip()}" if m.get("family_id", "").strip() else f"name:{norm(m['client_name'])}"


def _same_name(a: str, b: str) -> bool:
    """'Rajat Rao' / 'Rajath Rao122' / 'Rajat Kumar Rao': the same person (first and last name alike, ignoring
    digits and a letter or two of spelling)."""
    from difflib import SequenceMatcher

    x, y = (re.sub(r"\d+", "", norm(v)).split() for v in (a, b))
    if len(x) < 2 or len(y) < 2:
        return False
    return SequenceMatcher(None, f"{x[0]} {x[-1]}", f"{y[0]} {y[-1]}").ratio() >= 0.85


def members(user_id: str, m: dict, persons: list[dict], doc: dict | None = None) -> list[dict]:
    """Which of the meeting's attendees (people()) belong to which client: [{person, key, name, status, family_id}].
    By email on this RM's client master list (any of their clients, a family through its family ID), else by name
    when it is the meeting's own client's name."""
    import clients

    if doc is None:
        doc = clients.load(user_id)
    by_email = {c["email"].lower(): c for c in (doc or {}).get("clients", []) if c.get("email")}
    out = []
    for p in persons:
        c = by_email.get(p.get("email") or "")
        if c:
            fid = (c.get("family_id") or "").strip()
            out.append({"person": p["key"], "key": f"family:{fid}" if fid else f"name:{norm(c['name'])}",
                        "name": c["name"], "status": c.get("status"), "family_id": fid or None})
        elif (m.get("client_name") and p.get("name") and _same_name(p["name"], m["client_name"])
              and not (p.get("email") or "").endswith("@" + user_id.split("@")[-1])):  # never a colleague
            out.append({"person": p["key"], "key": client_key(m), "name": m["client_name"],
                        "status": m.get("client_status"), "family_id": (m.get("family_id") or "").strip() or None})
    return out


MEMBERS = """UNWIND $members AS x
             MATCH (p:Person {key: x.person})
             MERGE (c:Client {key: x.key})
             ON CREATE SET c.name = x.name, c.status = x.status, c.family_id = x.family_id
             MERGE (p)-[:MEMBER_OF]->(c)"""


def people(raw: list[str], rm_email: str) -> list[dict]:
    """'Name <email>' / 'email' / 'Name' strings -> [{key, email, name}], without the RM and without repeats."""
    out, seen = [], set()
    for s in raw or []:
        s = (s or "").strip()
        emails = EMAIL.findall(s)
        email = emails[0].lower() if emails else None
        if email and email == rm_email.lower():
            continue
        name = s.split("<")[0].strip().strip('"').strip() if "<" in s else ("" if email else s)
        if name and EMAIL.fullmatch(name):
            name = ""
        key = email or (f"name:{norm(name)}" if norm(name) else None)
        if key and key not in seen:
            seen.add(key)
            out.append({"key": key, "email": email, "name": name})
    return out


# ---------- storing ----------
def _store_tx(tx, user_id: str, user_name: str, m: dict, notes: dict, chars: int, complete: bool) -> None:
    from meeting_notes import action_lines, section

    md = notes["markdown"]
    props = {
        "title": m["title"][:500], "start": m["start"], "end": m.get("end"), "source": "granola",
        "client_name": m["client_name"], "client_status": m.get("client_status"),
        "summary": md, "template": notes.get("template"), "template_file": notes.get("template_file"),
        "executive_summary": section(md, "executive summary", "summary"),
        "next_review": section(md, "next review"), "action_items": action_lines(md),
        "entities_json": json.dumps(notes.get("entities") or {}, ensure_ascii=False),
        "topics_json": json.dumps(notes.get("topics") or [], ensure_ascii=False),
        "sentiment_json": json.dumps(notes.get("sentiment") or {}, ensure_ascii=False),
        "sentiment_overall": (notes.get("sentiment") or {}).get("overall"),
        "duration_seconds": notes.get("duration_seconds"),
        "transcript_chars": chars, "transcript_complete": complete,
        "tracker_note": (notes.get("short") or {}).get("note") or None,
        "tracker_next": (notes.get("short") or {}).get("next_step") or None,
        "summary_version": notes.get("version") or SUMMARY_VERSION, "llm_model": _model_name(),
        "summarized_at": datetime.now(TZ),
    }
    tx.run("""MERGE (u:User {id: $user_id}) SET u.name = $user_name
              MERGE (m:Meeting {id: $id}) SET m += $props
              MERGE (u)-[:HAS_MEETING]->(m)""", user_id=user_id, user_name=user_name, id=m["source_id"], props=plain(props))
    # a re-run replaces the meeting's client and attendees instead of adding to them
    tx.run("MATCH (m:Meeting {id: $id})-[r:WITH_CLIENT]->() DELETE r", id=m["source_id"])
    tx.run("MATCH ()-[r:ATTENDED]->(m:Meeting {id: $id}) DELETE r", id=m["source_id"])
    tx.run("""MATCH (m:Meeting {id: $id})
              MERGE (c:Client {key: $key})
              SET c.name = $name, c.status = $status, c.family_id = $family_id
              MERGE (m)-[:WITH_CLIENT]->(c)""",
           id=m["source_id"], key=client_key(m), name=m["client_name"], status=m.get("client_status"),
           family_id=(m.get("family_id") or "").strip() or None)
    tx.run("""MATCH (m:Meeting {id: $id})
              UNWIND $people AS p
              MERGE (x:Person {key: p.key})
              SET x.email = coalesce(p.email, x.email),
                  x.name = CASE WHEN p.name <> '' THEN p.name ELSE x.name END
              MERGE (x)-[:ATTENDED]->(m)""", id=m["source_id"], people=people(m["people"], user_id))
    tx.run(MEMBERS, members=members(user_id, m, people(m["people"], user_id)))


def store(user_id: str, user_name: str, m: dict, notes: dict, chars: int, complete: bool) -> None:
    """Save one client meeting and its notes (meeting_notes.analyse) for this RM, with the short entry the Client
    Tracker logs for it (tracker_note, tracker_next)."""
    from meeting_notes import short_note

    if "short" not in notes:
        notes = {**notes, "short": short_note(notes["markdown"], m.get("client_name"))}
    ensure_schema()
    with driver().session(database=_database()) as s:
        s.execute_write(_store_tx, user_id, user_name, m, notes, chars, complete)


def get_notes(user_id: str, meeting_id: str) -> dict | None:
    """The stored notes of one of THIS RM's meetings, in the Meetings tab's shape; None if it isn't stored."""
    rows = query("""MATCH (:User {id: $user_id})-[:HAS_MEETING]->(m:Meeting {id: $id})
                    WHERE m.summary IS NOT NULL AND m.entities_json IS NOT NULL
                    OPTIONAL MATCH (m)-[:WITH_CLIENT]->(c:Client)
                    OPTIONAL MATCH (p:Person)-[:ATTENDED]->(m)
                    RETURN m, c, collect(CASE WHEN p.email IS NULL THEN p.name
                                              WHEN coalesce(p.name, '') = '' THEN p.email
                                              ELSE p.name + ' <' + p.email + '>' END) AS people""",
                 user_id=user_id, id=meeting_id)
    if not rows:
        return None
    m, c = rows[0]["m"], rows[0]["c"]
    iso = lambda v: v.to_native().isoformat() if v is not None else None  # noqa: E731
    return {
        "meeting": {"id": m["id"], "title": m.get("title"), "start": iso(m.get("start")), "end": iso(m.get("end")),
                    "people": [p for p in rows[0]["people"] if p],
                    "client": {"name": c["name"], "status": c.get("status"), "family_id": c.get("family_id")} if c else None},
        "template": m.get("template"), "template_file": m.get("template_file"), "markdown": m["summary"],
        "entities": json.loads(m.get("entities_json") or "{}"), "topics": json.loads(m.get("topics_json") or "[]"),
        "sentiment": json.loads(m.get("sentiment_json") or "{}"), "duration_seconds": m.get("duration_seconds"),
        "transcript_complete": m.get("transcript_complete"), "version": m.get("summary_version"),
        "generated_at": iso(m.get("summarized_at")), "saved": True,
    }


def remove(user_id: str, meeting_id: str) -> None:
    """Take one of this RM's meetings out of the history (e.g. marked "not a client meeting"), with any client or
    person left with no meeting at all."""
    query("""MATCH (:User {id: $user_id})-[:HAS_MEETING]->(m:Meeting {id: $id})
             OPTIONAL MATCH (m)-[:WITH_CLIENT]->(c:Client)
             OPTIONAL MATCH (p:Person)-[:ATTENDED]->(m)
             WITH m, collect(DISTINCT c) + collect(DISTINCT p) AS linked
             DETACH DELETE m
             WITH linked UNWIND linked AS x
             WITH x WHERE NOT (x)--()
             DELETE x""", user_id=user_id, id=meeting_id)


def relink_members(log=print) -> int:
    """Work out MEMBER_OF again for every stored meeting (e.g. after a new client master list). Only adds links."""
    import clients

    rows = query("""MATCH (u:User)-[:HAS_MEETING]->(m:Meeting)-[:WITH_CLIENT]->(c:Client)
                    OPTIONAL MATCH (p:Person)-[:ATTENDED]->(m)
                    RETURN u.id AS user, m.id AS id, c.name AS client, c.status AS status, c.family_id AS family_id,
                           collect(p {.key, .email, .name}) AS persons""")
    docs, n = {}, 0
    for r in rows:
        if r["user"] not in docs:
            docs[r["user"]] = clients.load(r["user"])
        m = {"client_name": r["client"], "client_status": r["status"], "family_id": r["family_id"] or ""}
        links = members(r["user"], m, [p for p in r["persons"] if p.get("key")], docs[r["user"]])
        if links:
            query(MEMBERS, members=links)
            n += len(links)
    log(f"{len(rows)} meetings checked, {n} person-client links made (or already there)")
    return n


def stored_ids(user_id: str) -> set[str]:
    rows = query("""MATCH (:User {id: $user_id})-[:HAS_MEETING]->(m:Meeting)
                    WHERE m.entities_json IS NOT NULL RETURN m.id AS id""", user_id=user_id)
    return {r["id"] for r in rows}


TRACKER_DAYS = 180


def _trim(text: str, n: int) -> str:
    text = re.sub(r"\s+", " ", text or "").strip()
    return text if len(text) <= n else text[:n].rsplit(" ", 1)[0].rstrip(",;:") + "…"


def _first_sentence(text: str) -> str:
    first = re.split(r"(?<=[.!?])\s+", re.sub(r"\s+", " ", text or "").strip(), maxsplit=1)[0]
    return _trim(first, 240)


def shorten(log=print) -> int:
    """Give saved meetings without one their short Client Tracker entry (meetings saved before it existed)."""
    from meeting_notes import short_note

    rows = query("""MATCH (m:Meeting)-[:WITH_CLIENT]->(c:Client)
                    WHERE m.summary IS NOT NULL AND m.tracker_note IS NULL
                    RETURN m.id AS id, m.title AS title, m.summary AS md, c.name AS client""")
    done = 0
    for r in rows:
        short = short_note(r["md"], r["client"])
        if short["note"]:
            query("MATCH (m:Meeting {id: $id}) SET m.tracker_note = $note, m.tracker_next = $next",
                  id=r["id"], note=short["note"], next=short["next_step"] or None)
            done += 1
            log(f"  {r['title']}: {short['note']}")
    return done


def tracker_feed(user_id: str, days: int = TRACKER_DAYS) -> list[dict]:
    """This RM's saved client meetings of the last `days` days, for the Client Tracker to log as conversations
    (frontend/public/tracker/armspace.js logs each one once, by its id): oldest first."""
    from datetime_tools import TZ
    from meeting_notes import action_lines, section

    since = datetime.now(TZ) - timedelta(days=days)
    rows = query("""MATCH (:User {id: $user_id})-[:HAS_MEETING]->(m:Meeting)-[:WITH_CLIENT]->(c:Client)
                    WHERE m.start >= $since AND m.summary IS NOT NULL
                    OPTIONAL MATCH (p:Person)-[:ATTENDED]->(m)
                    RETURN m.id AS id, m.title AS title, m.start AS start, m.executive_summary AS summary,
                           m.tracker_note AS note, m.tracker_next AS next, m.summary AS md, c.name AS client, c.status AS status, c.family_id AS family_id,
                           collect(CASE WHEN coalesce(p.name, '') = '' THEN p.email ELSE p.name END) AS people
                    ORDER BY m.start""", user_id=user_id, since=since)
    out = []
    for r in rows:
        start = r["start"].to_native().astimezone(TZ)
        # the RM's own next steps: the advisor's commitments (client meetings), else the action items
        actions = [re.sub(r"^Advisor:\s*", "", a) for a in
                   action_lines("## Advisor Commitments\n" + section(r["md"], "advisor commitments"))
                   or action_lines("## Action Items\n" + section(r["md"], "action items"))]
        out.append({"id": r["id"], "title": r["title"], "date": start.date().isoformat(), "time": start.strftime("%H:%M"),
                    "client": r["client"], "status": r["status"], "family_id": r["family_id"],
                    "people": [p for p in r["people"] if p],
                    # the short entry made when it was saved; older meetings: the summary's first sentence
                    "summary": r["note"] or _first_sentence(r["summary"] or ""),
                    "next_step": r["next"] or _trim(re.sub(r"\s*\((deliverable|commitment)\)\.?$", "", actions[0], flags=re.I)
                                                    if actions else "", 120)})
    return out


# ---------- processing ----------
def _windows(start: date, end: date):
    while start <= end:
        stop = min(start + timedelta(days=WINDOW_DAYS - 1), end)
        yield start, stop
        start = stop + timedelta(days=1)


def process_user(user_id: str, days: int = LOOKBACK_DAYS, redo: bool = False, log=print) -> dict:
    """Summarize and store this RM's client meetings of the last `days` days. Returns counts."""
    from auth import get_display_name, get_role
    import meeting_notes
    from meeting_metadata import RM_ROLE, client_meetings, fetch_transcript
    from upcoming import _now

    counts = {"stored": 0, "already": 0, "internal": 0, "no_transcript": 0, "failed": 0}
    if get_role(user_id) != RM_ROLE:
        return counts
    advisor = get_display_name(user_id) or user_id.split("@")[0].replace(".", " ").title()
    ensure_schema()
    done = set() if redo else stored_ids(user_id)
    said = meeting_notes.overrides(user_id)  # the RM's own "client meeting or not" (Meetings tab) beats matching
    today, seen = _now().date(), set()
    for start, stop in _windows(today - timedelta(days=days), today):
        for m in client_meetings(user_id, start, stop, intent="Keep the user's own record of their client meetings"):
            if m["source_id"] in seen:
                continue
            seen.add(m["source_id"])
            override = said.get(m["source_id"])
            if override is not None:
                meeting_notes.apply_override(user_id, m, override)
            memo = (user_id, m["source_id"])
            if not m.get("client_name") or (override is None and memo in _not_client and not redo):
                counts["internal"] += 1
                continue
            if m["source_id"] in done:
                counts["already"] += 1
                continue
            if not redo and time.time() - _no_transcript.get(memo, 0) < NO_TRANSCRIPT_RETRY:
                counts["no_transcript"] += 1
                continue
            try:
                transcript, complete = fetch_transcript(user_id, m["source_id"])
                if len(transcript.strip()) < MIN_TRANSCRIPT_CHARS:
                    _no_transcript[memo] = time.time()
                    counts["no_transcript"] += 1
                    continue
                m["people"] = meeting_notes.merge_people(
                    m.get("people"), meeting_notes.known_participants(user_id, m["source_id"]))
                if override is None and m.get("client_source") == "named":  # a guess: check it with the transcript
                    meeting_notes.confirm_client(m, transcript, advisor, user_id)
                    if not m.get("client_name"):
                        _not_client.add(memo)
                        counts["internal"] += 1
                        log(f"  not a client meeting: {m['start']:%d-%m-%Y} {m['title']}")
                        continue
                notes = meeting_notes.analyse(transcript, {**m, "advisor": advisor}, client_meeting=True)
                store(user_id, advisor, m, notes, len(transcript), complete)
                counts["stored"] += 1
                log(f"  stored: {m['start']:%d-%m-%Y} {m['title']} ({m['client_name']})")
            except Exception as e:  # noqa: BLE001 - not stored, so it is tried again next run
                counts["failed"] += 1
                log(f"  failed: {m['title']}: {type(e).__name__}: {e}")
    return counts


def run_due(log=print) -> dict:
    """Scheduler entry point: every RM with Granola, meetings of the last LOOKBACK_DAYS days."""
    from meeting_metadata import rm_users_with_granola

    total = {"stored": 0, "already": 0, "internal": 0, "no_transcript": 0, "failed": 0}
    if not enabled():
        return total
    for user_id in rm_users_with_granola():
        try:
            for k, v in process_user(user_id, log=log).items():
                total[k] += v
        except Exception as e:  # noqa: BLE001 - one user's problem never stops the others
            log(f"Meeting graph for {user_id} failed: {type(e).__name__}: {e}")
            total["failed"] += 1
    return total


# ---------- reading (the assistant's tool) ----------
HISTORY = """
MATCH (:User {id: $user_id})-[:HAS_MEETING]->(m:Meeting)
OPTIONAL MATCH (m)-[:WITH_CLIENT]->(c:Client)
WITH m, c
WHERE ($client = '' OR toLower(c.name) CONTAINS $client OR toLower(coalesce(c.family_id, '')) = $client)
  AND ($since IS NULL OR m.start >= $since)
  AND ($person = '' OR EXISTS {
        MATCH (p:Person)-[:ATTENDED]->(m)
        WHERE toLower(coalesce(p.name, '')) CONTAINS $person OR p.email = $person })
OPTIONAL MATCH (p:Person)-[:ATTENDED]->(m)
WITH m, c, [x IN collect(CASE WHEN coalesce(p.name, '') = '' THEN p.email ELSE p.name END) WHERE x IS NOT NULL] AS attendees
RETURN m.id AS id, m.title AS title, m.start AS start, c.name AS client, c.status AS client_status,
       c.family_id AS family_id, attendees, m.summary AS notes, m.action_items AS action_items,
       m.next_review AS next_review, m.sentiment_overall AS tone, m.transcript_complete AS transcript_complete
ORDER BY m.start DESC
LIMIT $limit
"""


def history(user_id: str, client: str = "", person: str = "", since: datetime | None = None,
            limit: int = 10) -> list[dict]:
    rows = query(HISTORY, user_id=user_id, client=client.strip().lower(), person=person.strip().lower(),
                 since=since, limit=max(1, min(int(limit or 10), 30)))
    for r in rows:
        start = r.pop("start")
        r["date"] = start.to_native().strftime("%d-%m-%Y %I:%M %p") if start else None
    return rows


def my_clients(user_id: str) -> list[dict]:
    return query("""MATCH (:User {id: $user_id})-[:HAS_MEETING]->(m:Meeting)-[:WITH_CLIENT]->(c:Client)
                    RETURN c.name AS client, c.status AS status, count(m) AS meetings, max(m.start) AS last
                    ORDER BY last DESC LIMIT 200""", user_id=user_id)


def graph_tools(user_id: str) -> list:
    """The assistant's read-only tool over the signed-in RM's own meeting history. user_id never comes from the
    model."""
    from langchain_core.tools import tool

    @tool
    def meeting_history(client: str = "", person: str = "", since: str = "", limit: int = 10) -> dict:
        """The user's stored history of client meetings: full meeting notes per past meeting with a client or
        prospect (executive summary, client financial context, portfolio actions, decisions, disclosures, advisor
        and client commitments, discussion highlights, next review), newest first. It covers the
        last 90 days and grows with every new meeting.

        Use this FIRST for anything about past meetings with a client or prospect: "what did we discuss with X",
        "summarize my relationship with X", "open action items with X", "when did I last meet X", meeting prep.
        Use Granola only for meetings missing here (e.g. one that ended in the last hour) or for a verbatim
        transcript. With no arguments it lists the latest meetings.

        Args:
            client: Part of the client's or prospect's name (e.g. "Mehta"), or their family ID. Empty = all.
            person: Part of an attendee's name, or their email. Empty = all.
            since: Only meetings on or after this day, e.g. '01-10-2026', '1 oct', 'last month'. Empty = all.
            limit: Max meetings (1-30, default 10).
        """
        when = None
        if since.strip():
            from datetime_tools import TZ, parse_day

            try:
                d = parse_day(since)
            except Exception:  # noqa: BLE001
                return {"error": f"Couldn't read the date '{since}'. Use e.g. 01-10-2026."}
            when = datetime(d.year, d.month, d.day, tzinfo=TZ)
        try:
            found = history(user_id, client, person, when, limit)
        except Exception as e:  # noqa: BLE001 - e.g. the database is paused or unreachable
            return {"error": f"The meeting history isn't available right now ({type(e).__name__}). Use Granola."}
        if found or not (client or person):
            return {"meetings": found, "count": len(found)}
        names = [f"{r['client']} ({r['status']}, {r['meetings']} meetings)" for r in my_clients(user_id)]
        return {"meetings": [], "count": 0, "note": "No stored meetings matched. Clients with stored history:",
                "clients_with_history": names[:100]}

    return [meeting_history]


# ---------- command line ----------
def main() -> None:
    import argparse

    p = argparse.ArgumentParser(description="Meeting history graph (Neo4j) for Relationship Managers")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("schema", help="create the constraints and index, show counts")
    b = sub.add_parser("backfill", help="summarize and store past client meetings")
    b.add_argument("--days", type=int, default=90)
    b.add_argument("--user", help="one RM's email (default: every RM with Granola)")
    b.add_argument("--redo", action="store_true", help="summarize again meetings that are already stored")
    sub.add_parser("run", help="what the scheduler does: the last 3 days, every RM")
    ls = sub.add_parser("list", help="stored meetings of one RM")
    ls.add_argument("--user", required=True)
    ls.add_argument("--limit", type=int, default=30)
    sub.add_parser("members", help="link attendees to their clients again (after a new client master list)")
    sub.add_parser("shorten", help="write the short Client Tracker entry for saved meetings that have none")
    a = p.parse_args()

    if not enabled():
        raise SystemExit("Set NEO4J_URI, NEO4J_USERNAME and NEO4J_PASSWORD in backend/.env first.")
    driver().verify_connectivity()
    if a.cmd == "schema":
        ensure_schema()
        for label in ("User", "Meeting", "Client", "Person"):
            print(f"{label}: {query(f'MATCH (n:{label}) RETURN count(n) AS n')[0]['n']}")
        for rel in ("HAS_MEETING", "WITH_CLIENT", "ATTENDED", "MEMBER_OF"):
            print(f"{rel}: {query(f'MATCH ()-[r:{rel}]->() RETURN count(r) AS n')[0]['n']}")
    elif a.cmd == "backfill":
        from meeting_metadata import rm_users_with_granola

        users = [a.user] if a.user else rm_users_with_granola()
        print(f"Backfilling {a.days} days for {len(users)} RM(s)")
        for u in users:
            print(f"{u}:")
            print(f"  {process_user(u, days=a.days, redo=a.redo)}")
    elif a.cmd == "run":
        print(run_due())
    elif a.cmd == "members":
        relink_members()
    elif a.cmd == "shorten":
        print(f"{shorten()} meeting(s) given a short Client Tracker entry")
    elif a.cmd == "list":
        for r in history(a.user, limit=a.limit):
            print(f"{r['date']}  {r['client']} ({r['client_status']})  {r['title']}  [{len(r['attendees'])} attendees]")


if __name__ == "__main__":
    main()
