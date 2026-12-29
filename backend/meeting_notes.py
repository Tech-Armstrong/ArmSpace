"""Meeting notes for the Meetings tab, in the Meeting Transcriber's format (ported from that project).

For one Granola meeting or Google Meet call this makes, from its FULL transcript:
- notes in Markdown, one `## ` section per template section (templates/*.json, editable):
  wealth_meeting_template.json for a Relationship Manager's meeting with a client or prospect,
  standard_meeting.json for every other meeting;
- the people, organisations and places mentioned (used to ground the notes and shown as chips);
- time spent per topic (approximate, from the transcript's timestamps);
- sentiment and tone, overall and per topic.

Where it is kept: RM client meetings go to the meeting history graph (meeting_graph.py, Neo4j) and are made once;
other meetings are kept in memory for CACHE_SECONDS and made again after that.

The transcript itself is never stored here: the Transcript tab reads it from Granola (or Google Meet, for
ids starting with MEET_PREFIX) when it is opened.
"""
import json
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from datetime_tools import TZ  # India time (IST)
from pathlib import Path

TEMPLATE_DIR = Path(__file__).resolve().parent / "templates"
CLIENT_TEMPLATE = "wealth_meeting_template.json"
GENERAL_TEMPLATE = "standard_meeting.json"
NOTES_VERSION = "transcriber-1"
MEET_PREFIX = "meet-"  # meeting ids of Google Meet calls ("meet-" + the Meet API's conference record id)

# Long transcripts are written up in parts and then merged (map-reduce), like the Meeting Transcriber.
CHUNK_SIZE = 150_000           # ~2.5 hours of talk in one pass; longer meetings are written in parts
CHUNK_OVERLAP = 3_000
TOPIC_LINE_CHARS = 280         # per transcript line in the topic / sentiment prompts (they need the flow, not every word)
TOPIC_PROMPT_CHARS = 120_000
MIN_TRANSCRIPT_CHARS = 200
MIN_MEET_CHARS = 20            # Meet transcripts carry no empty-recording noise: even a short call gets notes
CACHE_SECONDS = 6 * 3600
CACHE_MAX = 300
TONES = {"positive", "neutral", "mixed", "tense", "negative"}

_cache: dict[tuple[str, str], tuple[float, dict]] = {}
_cache_lock = threading.Lock()
_running: dict[tuple[str, str], threading.Lock] = {}  # one analysis per meeting at a time (double clicks, two tabs)


# ---------- transcript ----------
TS_LINE = re.compile(r"^\s*\[?((?:\d{1,2}:)?\d{1,2}:\d{2})\]?\s*[-–—]?\s*(.*)$")
SPEAKER = re.compile(r"^([A-Za-z][\w .'-]{0,40}?(?:\s*\([^)]{1,60}\))?):\s+(.*)$")


def _seconds(ts: str) -> int:
    parts = [int(p) for p in ts.split(":")]
    while len(parts) < 3:
        parts.insert(0, 0)
    return parts[0] * 3600 + parts[1] * 60 + parts[2]


def segments(transcript: str) -> list[dict]:
    """Granola's transcript ("[HH:MM:SS] Speaker: text" per line; timestamps and labels may be missing) as
    [{seconds, ts, speaker, text}]. Lines without a timestamp continue the previous segment."""
    out: list[dict] = []
    for raw in (transcript or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        m = TS_LINE.match(line)
        seconds, rest = (_seconds(m.group(1)), m.group(2)) if m else (None, line)
        if seconds is None and out:
            out[-1]["text"] += " " + rest
            continue
        sp = SPEAKER.match(rest)
        speaker, text = (sp.group(1).strip(), sp.group(2).strip()) if sp else ("", rest.strip())
        out.append({"seconds": seconds, "speaker": speaker, "text": text})
    # Granola stamps lines with the time of day ([13:01:34]): count from the first line instead (across midnight too)
    first = next((s["seconds"] for s in out if s["seconds"] is not None), None)
    for s in out:
        if s["seconds"] is not None and first is not None:
            s["seconds"] = (s["seconds"] - first) % 86400
        sec = s["seconds"]
        s["ts"] = None if sec is None else (f"{sec // 3600}:{sec % 3600 // 60:02d}:{sec % 60:02d}" if sec >= 3600
                                            else f"{sec // 60}:{sec % 60:02d}")
    return out


def duration_seconds(segs: list[dict]) -> int:
    times = [s["seconds"] for s in segs if s["seconds"] is not None]
    return max(times) if times else 0


def _timed_text(segs: list[dict]) -> str:
    """Compact "[m:ss] Speaker: text" lines for the topic and sentiment prompts."""
    lines = [f"[{s['ts'] or '?'}] {s['speaker'] + ': ' if s['speaker'] else ''}{s['text'][:TOPIC_LINE_CHARS]}"
             for s in segs]
    text = "\n".join(lines)
    if len(text) > TOPIC_PROMPT_CHARS:  # very long meetings: keep every other line, so the whole meeting is covered
        step = len(text) // TOPIC_PROMPT_CHARS + 1
        text = "\n".join(lines[::step])
    return text


# ---------- model ----------
def _llm(json_mode: bool = False):
    from agent import default_llm, json_mode as as_json

    llm = default_llm()
    return as_json(llm) if json_mode else llm


def _ask(prompt: str) -> str:
    from langchain_core.messages import HumanMessage

    last = None
    for attempt in range(2):
        try:
            return _strip_fences(_llm().invoke([HumanMessage(prompt)]).text)
        except Exception as e:  # noqa: BLE001 - one retry for a flaky connection
            last = e
            time.sleep(2)
    raise last


def _ask_json(prompt: str) -> dict:
    from langchain_core.messages import HumanMessage

    last = None
    for attempt in range(2):
        try:
            from agent import json_object

            data = json_object(_llm(json_mode=True).invoke([HumanMessage(prompt)]).text)
            return data if isinstance(data, dict) else {}
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(2)
    raise last


def _strip_fences(text: str) -> str:
    t = (text or "").strip()
    if t.startswith("```"):
        t = t.split("\n", 1)[1] if "\n" in t else ""
        if t.rstrip().endswith("```"):
            t = t.rstrip()[:-3]
    return t.strip()


# ---------- template notes ----------
def load_template(name: str) -> dict:
    return json.loads((TEMPLATE_DIR / name).read_text(encoding="utf-8"))


def _section_specs(template: dict) -> str:
    blocks = []
    for i, sec in enumerate(template.get("sections", []), 1):
        block = [f"### {sec.get('title', f'Section {i}')}", f"- Instruction: {sec.get('instruction', '')}"]
        fmt = sec.get("format", "paragraph")
        if fmt == "table":
            block += ["- Output as a Markdown table using EXACTLY this header:", f"```\n{sec.get('item_format', '')}\n```"]
        elif fmt == "list":
            block.append("- Output as a Markdown bullet list.")
        else:
            block.append("- Output as a short Markdown paragraph.")
        blocks.append("\n".join(block))
    return "\n\n".join(blocks)


def _entities_block(entities: dict | None) -> str:
    values = {k: v for k, v in (entities or {}).items() if v}
    if not values:
        return ""
    lines = ["Entities detected in the transcript. Treat these as the ONLY real people, organizations and places: "
             "prefer these exact spellings, use them to assign owners, and do NOT introduce names that are not "
             "grounded here or in the transcript:"]
    lines += [f"- {label}: {', '.join(v)}" for label, v in values.items()]
    return "\n".join(lines)


def _meeting_block(meta: dict) -> str:
    lines = ["Known facts about this meeting (from the calendar and the app, not from the transcript):",
             f"- Title: {meta.get('title') or 'unknown'}"]
    if meta.get("start"):
        lines.append(f"- Date and time: {meta['start'].strftime('%Y-%m-%d, %I:%M %p')} IST")
    if meta.get("duration_minutes"):
        lines.append(f"- Recorded length: about {meta['duration_minutes']} minutes")
    if meta.get("advisor"):
        lines.append(f"- The user (advisor / Relationship Manager): {meta['advisor']}")
    if meta.get("client_name"):
        lines.append(f"- Client: {meta['client_name']} ({meta.get('client_status') or 'client'})")
    if meta.get("people"):
        lines.append(f"- Invited / attending: {', '.join(meta['people'][:20])}")
    if meta.get("source") == "meet":
        lines.append("The transcript is Google Meet's own: each line is labelled with the speaker's name as Meet "
                     "showed it (people who joined from a shared room may share one label).")
    else:
        lines.append("The transcript labels speakers by audio source: \"Microphone\" is the user's own device, \"System "
                     "audio\" the other side of a call, sometimes with the speaker's name in brackets, e.g. "
                     "\"System audio (Ravi Shah)\".")
    return "\n".join(lines)


def _notes_prompt(template: dict, transcript: str, meta: dict, entities: dict | None) -> str:
    titles = [s.get("title") for s in template.get("sections", [])]
    grounding = _entities_block(entities)
    return f"""You are an expert meeting analyst producing detailed, information-dense notes for a professional \
record. You are given the transcript of a meeting produced by automatic speech recognition, so it may contain small \
errors and imperfect punctuation. Silently correct obvious transcription errors (especially names, numbers, and \
fund/product names) as you write.

Respond in ENGLISH, even if the transcript is in another language.

Produce meeting notes in **Markdown** with these sections, in this order, each under a `## ` heading exactly \
matching the title:
{', '.join(titles)}

Follow the per-section instructions and formats precisely:

{_section_specs(template)}

{_meeting_block(meta)}
{grounding}

How to write (maximize useful information):
- Be SPECIFIC. Capture concrete figures, amounts (with currency), percentages, fund/product names, dates, timelines,
  and named people EXACTLY as stated. Prefer "reduce the mid-cap SIP from Rs 50,000 to Rs 30,000 by April" over
  "adjust the SIP".
- Preserve NUANCE. Record the reasoning and the "why" behind each decision, any caveats, conditions, disagreements,
  or objections raised, and who wanted what. Note when something was agreed vs. merely discussed vs. deferred vs.
  rejected.
- Attribute statements to the speaker when the transcript makes it clear, otherwise state it neutrally. Don't use
  he/she for someone unless the transcript makes it clear.
- Keep each point self-contained and factual; avoid vague filler ("various topics were discussed") — say which
  topics and what was concluded.

Rules:
- Use ONLY information supported by the transcript and the known facts above. Do not invent owners, dates, figures,
  or decisions that were not stated. When a detail is implied but not stated, say so rather than fabricating it.
- If a section has no content, write "_None identified._" under its heading.
- Return ONLY the Markdown notes, no preamble or explanation.

Meeting transcript:
\"\"\"
{transcript}
\"\"\"
"""


def _chunks(text: str) -> list[str]:
    if len(text) <= CHUNK_SIZE:
        return [text]
    step = CHUNK_SIZE - CHUNK_OVERLAP
    return [text[i:i + CHUNK_SIZE] for i in range(0, len(text), step)]


def write_notes(transcript: str, template: dict, meta: dict, entities: dict | None) -> str:
    parts = _chunks(transcript)
    if len(parts) == 1:
        return _ask(_notes_prompt(template, parts[0], meta, entities))
    with ThreadPoolExecutor(max_workers=min(4, len(parts))) as pool:  # the parts at the same time
        partials = list(pool.map(lambda p: _ask(_notes_prompt(template, p, meta, entities)), parts))
    titles = ", ".join(s.get("title") for s in template.get("sections", []))
    combined = "\n\n---\n\n".join(partials)
    return _ask("You are given several partial meeting-note fragments produced from consecutive parts of the SAME "
                "meeting. Merge them into ONE coherent set of Markdown meeting notes with the same section headings, "
                "removing duplicates and combining related points. Return only the Markdown.\n\n"
                f"Keep these section headings, each as a `## ` heading, in order: {titles}.\n\n"
                f"Partial notes:\n\n{combined}")


# ---------- entities, topics, sentiment ----------
def entities(timed: str) -> dict:
    data = _ask_json(f"""List the people, organizations and places mentioned in this meeting transcript, spelled \
correctly (fix obvious speech-recognition errors). People: real names only (not "Microphone" or "System audio").
Organizations: companies, fund houses, banks, funds and products named. Places: cities, countries, addresses.
No duplicates; at most 20 per group.

Return ONLY valid JSON: {{"people": ["..."], "organizations": ["..."], "places": ["..."]}}

Transcript:
\"\"\"
{timed}
\"\"\"""")
    out = {}
    for label, key in (("People", "people"), ("Organizations", "organizations"), ("Places", "places")):
        seen, values = set(), []
        for v in data.get(key) or []:
            v = str(v).strip()
            if v and v.lower() not in seen and v.lower() not in {"microphone", "system audio"}:
                seen.add(v.lower())
                values.append(v)
        out[label] = values[:20]
    return out


def topic_breakdown(timed: str, total_seconds: int) -> list[dict]:
    """How the meeting's time was split across topics (approximate): [{topic, seconds, percent}], longest first."""
    if not timed.strip() or not total_seconds:
        return []
    data = _ask_json(f"""You are given a meeting transcript where each line starts with a timestamp in [m:ss] or \
[h:mm:ss] format. Group the meeting into its main discussion topics (aim for 3-7 topics; merge tiny tangents into \
the nearest topic).

Give each topic a SPECIFIC, informative label naming the actual subject — e.g. "Mid-cap fund exit & reallocation" \
or "Retirement corpus & SIP top-up", NOT vague labels like "Investments" or "General discussion". Keep labels \
concise (2-6 words).

For each topic, estimate the time range(s) it was discussed, in SECONDS from the start. A topic may have more than \
one range if it was revisited. The meeting is about {total_seconds} seconds long. Ranges must stay within \
0..{total_seconds} and should roughly cover the whole meeting without large overlaps.

Return ONLY valid JSON of this shape:
{{"topics": [{{"topic": "short label", "ranges": [[start_sec, end_sec], ...]}}]}}

Transcript:
\"\"\"
{timed}
\"\"\"""")
    rows = []
    for t in data.get("topics") or []:
        label = str(t.get("topic") or "").strip() if isinstance(t, dict) else ""
        if not label:
            continue
        secs = 0.0
        for r in t.get("ranges") or []:
            try:
                a, b = max(0.0, min(float(r[0]), total_seconds)), max(0.0, min(float(r[1]), total_seconds))
            except (TypeError, ValueError, IndexError):
                continue
            secs += max(0.0, b - a)
        if secs > 0:
            rows.append({"topic": label, "seconds": secs})
    total = sum(r["seconds"] for r in rows)
    if total <= 0:
        return []
    for r in rows:  # normalized to the attributed time (robust to gaps and overlaps)
        r["percent"] = round(r["seconds"] / total * 100, 1)
        r["seconds"] = int(round(r["seconds"]))
    return sorted(rows, key=lambda r: r["seconds"], reverse=True)


def sentiment(timed: str, topics: list[dict]) -> dict:
    """{overall, note, topics: [{topic, sentiment, score}]} (score -1..1); {} for an empty transcript."""
    if not timed.strip():
        return {}
    labels = [t["topic"] for t in topics or [] if t.get("topic")]
    hint = (f"Use these exact topic labels: {labels}.\n" if labels
            else "Identify 3-6 topics yourself and label them briefly.\n")
    data = _ask_json(f"""You are an expert conversation analyst. You are given a meeting transcript (each line may \
start with a timestamp — ignore the timestamps for sentiment). Assess the EMOTIONAL TONE of the discussion — \
positive/collaborative, neutral, mixed, or tense/negative — based on word choice, agreement vs. disagreement, \
enthusiasm, hesitation, and mood, NOT on the subject matter itself (a calm talk about losses is still calm).

For the overall "note", be specific and evidence-based: name what drove the tone (e.g. "collaborative throughout; \
the client raised concern about mid-cap volatility around the midpoint but was reassured"). Reference concrete \
moments, not generic adjectives.

{hint}
Return ONLY valid JSON of this exact shape:
{{"overall": "positive | neutral | mixed | tense | negative",
  "note": "one specific, evidence-based sentence naming what drove the tone",
  "topics": [{{"topic": "label", "sentiment": "positive | neutral | mixed | tense | negative", "score": -1.0}}]}}
score is a number from -1.0 (very negative) to 1.0 (very positive). Use the full range — reserve values near 0 for \
genuinely neutral topics.

Transcript:
\"\"\"
{timed}
\"\"\"""")
    overall = str(data.get("overall") or "neutral").strip().lower()
    rows = []
    for t in data.get("topics") or []:
        if not isinstance(t, dict) or not str(t.get("topic") or "").strip():
            continue
        tone = str(t.get("sentiment") or "neutral").strip().lower()
        try:
            score = max(-1.0, min(1.0, float(t.get("score", 0.0))))
        except (TypeError, ValueError):
            score = 0.0
        rows.append({"topic": str(t["topic"]).strip(), "sentiment": tone if tone in TONES else "neutral",
                     "score": round(score, 2)})
    return {"overall": overall if overall in TONES else "neutral", "note": str(data.get("note") or "").strip(),
            "topics": rows}


# ---------- one meeting ----------
def analyse(transcript: str, meta: dict, client_meeting: bool) -> dict:
    """Notes + entities + topics + sentiment for one transcript. `meta`: title, start (aware datetime), people,
    advisor, client_name, client_status. Runs the model calls in parallel where they don't depend on each other."""
    segs = segments(transcript)
    total = duration_seconds(segs)
    timed = _timed_text(segs)
    template_file = CLIENT_TEMPLATE if client_meeting else GENERAL_TEMPLATE
    template = load_template(template_file)
    meta = {**meta, "duration_minutes": round(total / 60) if total else None}

    found = entities(timed)
    with ThreadPoolExecutor(max_workers=2) as pool:
        notes = pool.submit(write_notes, transcript, template, meta, found)
        topics = topic_breakdown(timed, total)
        tone = sentiment(timed, topics)
        markdown = notes.result()
    return {
        "template": template.get("name", template_file), "template_file": template_file, "markdown": markdown,
        "entities": found, "topics": topics, "sentiment": tone, "duration_seconds": total,
        "version": NOTES_VERSION, "generated_at": datetime.now(TZ).isoformat(timespec="seconds"),
    }


# ---------- reading parts of the notes (for the graph and the assistant) ----------
def section(markdown: str, *titles: str) -> str:
    """The text under the first `## ` heading whose title contains one of `titles` (case-insensitive)."""
    want = [t.lower() for t in titles]
    out, on = [], False
    for line in (markdown or "").splitlines():
        h = re.match(r"^#{1,3}\s+(.*)$", line.strip())
        if h:
            if on:
                break
            on = any(w in h.group(1).lower() for w in want)
            continue
        if on:
            out.append(line)
    text = "\n".join(out).strip()
    return "" if text in {"_None identified._", "None identified."} else text


SHORT_PROMPT = """Write the conversation log entry a Relationship Manager keeps in their client tracker for this
client meeting (client: {client}). It is read at a glance, so it must be precise and short.

Reply with JSON only: {{"note": "...", "next_step": "..."}}
- note: at most 2 short sentences and {words} words. What the meeting was and what was decided, with the key funds,
  amounts and dates. Facts only: no "The meeting was…", no advisor name, no filler, nothing not in the notes.
- next_step: the advisor's single most important next action, at most 12 words, or "" if there is none.

The meeting notes:
{notes}"""
SHORT_WORDS = 35


def short_note(markdown: str, client: str) -> dict:
    """{"note", "next_step"}: the short entry the Client Tracker logs for a saved client meeting, from its notes (the
    executive summary, decisions and commitments). Empty strings when the model can't be reached."""
    parts = [f"## {t.title()}\n{section(markdown, t)}" for t in
             ("executive summary", "key decisions", "portfolio actions", "advisor commitments", "next review")]
    notes = "\n\n".join(p for p in parts if p.split("\n", 1)[1].strip()) or (markdown or "")[:6000]
    try:
        data = _ask_json(SHORT_PROMPT.format(client=client or "the client", words=SHORT_WORDS, notes=notes[:8000]))
    except Exception as e:  # noqa: BLE001 - the tracker falls back to the first sentence of the summary
        print(f"Short note failed: {type(e).__name__}: {e}")
        data = {}
    clean = lambda v, n: re.sub(r"\s+", " ", v).strip()[:n] if isinstance(v, str) else ""  # noqa: E731
    return {"note": clean(data.get("note"), 400), "next_step": clean(data.get("next_step"), 150)}


def action_lines(markdown: str) -> list[str]:
    """Commitments / action items as one line each (from bullets or table rows)."""
    lines = []
    for title in ("advisor commitments", "client commitments", "action items"):
        body = section(markdown, title)
        who = "Advisor" if title.startswith("advisor") else "Client" if title.startswith("client") else ""
        for line in body.splitlines():
            s = line.strip()
            if s.startswith("|") and not re.match(r"^\|[\s:|-]+\|$", s):
                cells = [c.strip().strip("*") for c in s.strip("|").split("|")]
                if any(c.lower() in {"owner", "task", "commitment", "advisor", "client"} for c in cells):
                    continue  # header row
                lines.append(" — ".join(c for c in cells if c))
            elif re.match(r"^[-*]\s+|^\d+\.\s+", s):
                item = re.sub(r"^[-*]\s+|^\d+\.\s+", "", s)
                if item and "none" not in item.lower()[:20]:
                    lines.append(f"{who}: {item}" if who else item)
    return lines


# ---------- the Meetings tab ----------
def _cached(key) -> dict | None:
    with _cache_lock:
        hit = _cache.get(key)
        if hit and time.time() - hit[0] < CACHE_SECONDS:
            return hit[1]
        _cache.pop(key, None)
    return None


def _remember(key, value: dict) -> None:
    with _cache_lock:
        if len(_cache) >= CACHE_MAX:
            _cache.pop(min(_cache, key=lambda k: _cache[k][0]), None)
        _cache[key] = (time.time(), value)


PARTICIPANTS = re.compile(r"<known_participants>(.*?)</known_participants>", re.S)
PARTICIPANT = re.compile(r"^(.*?)(?:\s*\(note creator\))?(?:\s+from\s+.+?)?\s*\(([^()\s]+@[^()\s]+)\)\s*$")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
SEPARATOR = re.compile(r"\n|,\s*(?![^()]*\))")


def known_participants(user_id: str, granola_id: str) -> list[str]:
    """Who Granola lists for the meeting (its calendar invitees and the note creator), as 'Name <email>' strings,
    without the user themselves. Empty when Granola knows nobody else or can't be asked."""
    from upcoming import granola_call, text_of

    try:
        data = granola_call(user_id, "GRANOLA_MCP_GET_MEETINGS", {
            "meeting_ids": [granola_id], "intent": "Show who attended this meeting"})
    except Exception as e:  # noqa: BLE001 - the notes don't depend on it
        print(f"Granola participants for {granola_id} failed: {type(e).__name__}: {e}")
        return []
    block = PARTICIPANTS.search(text_of(data) if data else "")
    out = []
    # one per line, or several on a line separated by commas (outside the brackets):
    # "Asha Rao (note creator) from Acme (asha@acme.com), Ravi Shah (ravi@gmail.com)"
    for line in (SEPARATOR.split(block.group(1)) if block else []):
        line = line.strip()
        if not line:
            continue
        found = PARTICIPANT.match(line)
        name, email = (found.group(1).strip(), found.group(2).lower()) if found else ("", "")
        if not found:
            emails = EMAIL.findall(line)
            email = emails[0].lower() if emails else ""
            name = "" if email else line
        if email and email == user_id.lower():
            continue
        out.append(f"{name} <{email}>" if name and email else (email or name))
    return out


def merge_people(*lists: list[str]) -> list[str]:
    """Attendee strings from several sources, once each (by email, else by name); the fuller form wins."""
    out: dict[str, str] = {}
    for s in (p for lst in lists for p in (lst or [])):
        s = (s or "").strip()
        if not s:
            continue
        emails = EMAIL.findall(s)
        key = emails[0].lower() if emails else s.lower()
        if key not in out or len(s) > len(out[key]):
            out[key] = s
    return list(out.values())


def notes_for(user_id: str, meeting: dict, refresh: bool = False) -> dict:
    """The Meetings tab's view of one Granola meeting. `meeting`: granola_id, title, start (aware datetime), end,
    people. Stored notes are returned as they are; otherwise they are made from the transcript (30-90 seconds)."""
    import meeting_graph
    from auth import get_display_name, get_role
    from meeting_metadata import RM_ROLE, fetch_transcript, match_clients

    mid = meeting["granola_id"]
    key = (user_id, mid)
    is_rm = get_role(user_id) == RM_ROLE
    graph = is_rm and meeting_graph.enabled()

    def stored() -> dict | None:
        if refresh:
            return None
        if graph:
            found = meeting_graph.get_notes(user_id, mid)
            if found:
                return found
        return _cached(key)

    hit = stored()
    if hit:
        return hit
    with _cache_lock:
        lock = _running.setdefault(key, threading.Lock())
    with lock:  # a second request for the same meeting waits for the first instead of doing it again
        hit = stored()
        if hit:
            return hit
        meet_id = meeting.get("meet_id")
        if meet_id:  # a Google Meet call: transcript and who joined come from the Meet API
            import google_meet
            got = google_meet.transcript_text(user_id, meet_id)
            people = merge_people(meeting.get("people"), got["people"])
        else:
            people = merge_people(meeting.get("people"), known_participants(user_id, mid))
        m = {"source_id": mid, "title": meeting.get("title") or "(no title)", "start": meeting["start"],
             "end": meeting.get("end"), "people": people, "source": "meet" if meet_id else "granola"}
        override = get_override(user_id, mid)
        if override is not None:
            apply_override(user_id, m, override)
        elif is_rm:
            match_clients(user_id, [m])
        if meet_id:
            transcript, complete = got["text"], got["complete"]
        else:
            transcript, complete = fetch_transcript(user_id, mid)
        if len(transcript.strip()) < (MIN_MEET_CHARS if meet_id else MIN_TRANSCRIPT_CHARS):
            if not meet_id:
                message = "Granola has no transcript for this meeting (yet)."
            elif got["transcribing"] or (m.get("end") is None):
                message = ("Google is still making the transcript. It's ready a few minutes after transcripts are "
                           "turned off or the call ends. Try again then.")
            elif got["lines"]:
                message = "The transcript of this call is too short to write notes from."
            else:
                message = ("Google Meet has no transcript for this call. It only makes one when someone turns on "
                           "Transcripts (Activities → Transcripts) during the call.")
            return {"meeting": _public_meeting(m), "error": "no_transcript", "message": message}
        advisor = get_display_name(user_id) or user_id.split("@")[0].replace(".", " ").title()
        if override is None and m.get("client_source") == "named":
            confirm_client(m, transcript, advisor, user_id)
        client = bool(m.get("client_name")) and (is_rm or override is not None)
        notes = analyse(transcript, {**m, "advisor": advisor}, client)
        notes["transcript_complete"] = complete
        result = {"meeting": _public_meeting(m), **notes, "saved": False}
        if client and graph:
            meeting_graph.store(user_id, advisor, m, notes, len(transcript), complete)
            result["saved"] = True
        else:
            if graph:  # e.g. marked "not a client meeting": take it out of the history if it was in it
                meeting_graph.remove(user_id, mid)
            _remember(key, result)
        return result


# ---------- is it a client meeting? ----------
CONFIRM_PROMPT = """{advisor} is a Relationship Manager at a wealth management firm (colleagues' email: @{domain}).
Decide if this recorded meeting was WITH A CLIENT OR PROSPECT of the firm: someone whose OWN money, investments,
insurance or financial plan the firm advises on or is offering to manage.
NOT a client meeting: colleagues only (internal planning, tech, operations, hiring), vendors, software or data
providers, product demos, partners, agencies, recruiters, interviews, trainings, webinars.

Title: {title}
Attendees: {people}
The client it was matched to by name: {name}

Opening of the transcript:
{excerpt}

Return ONLY valid JSON: {{"client_meeting": true or false, "client_name": "the client's or prospect's name as said, \
or null", "reason": "one short sentence"}}"""
CONFIRM_CHARS = 8_000


def confirm_client(m: dict, transcript: str, advisor: str, user_id: str) -> None:
    """For a meeting matched to a client only by the model's guess (not on the RM's client list): check with the
    transcript that it really was with a client or prospect; if not, it becomes a normal meeting (client fields
    cleared, in place). On a model error it is treated as not a client meeting (it can be switched by hand)."""
    try:
        data = _ask_json(CONFIRM_PROMPT.format(
            advisor=advisor, domain=user_id.split("@")[-1], title=m.get("title") or "",
            people=", ".join(m.get("people") or []) or "unknown", name=m.get("client_name") or "unknown",
            excerpt=transcript[:CONFIRM_CHARS]))
    except Exception as e:  # noqa: BLE001
        print(f"Client check for {m.get('source_id')} failed: {type(e).__name__}: {e}")
        data = {}
    if data.get("client_meeting") is True:
        said = data.get("client_name")
        if isinstance(said, str) and said.strip() and said.strip().lower() != "null":
            m["client_name"] = said.strip()[:255]
        m["client_source"] = "confirmed"
        return
    for k in ("client_name", "client_status", "family_id"):
        m.pop(k, None)
    m["client_source"] = "not_client"


def get_override(user_id: str, meeting_id: str) -> dict | None:
    """The user's own say for this meeting: {"client_meeting": bool, "client_name": str|None}, or None."""
    import db
    from sqlalchemy import and_, select

    t = db.meeting_overrides
    with db.engine().connect() as c:
        row = c.execute(select(t.c.client_meeting, t.c.client_name).where(
            and_(t.c.user_id == user_id, t.c.meeting_id == meeting_id))).first()
    return {"client_meeting": bool(row.client_meeting), "client_name": row.client_name} if row else None


def overrides(user_id: str) -> dict[str, dict]:
    """All of this user's overrides: meeting id -> {"client_meeting", "client_name"}."""
    import db
    from sqlalchemy import select

    t = db.meeting_overrides
    with db.engine().connect() as c:
        rows = c.execute(select(t.c.meeting_id, t.c.client_meeting, t.c.client_name).where(t.c.user_id == user_id))
        return {r.meeting_id: {"client_meeting": bool(r.client_meeting), "client_name": r.client_name} for r in rows}


def set_override(user_id: str, meeting_id: str, client_meeting: bool, client_name: str | None) -> None:
    import db
    from sqlalchemy import and_, select

    t = db.meeting_overrides
    values = {"client_meeting": client_meeting, "client_name": (client_name or "").strip()[:255] or None,
              "updated_at": db.utcnow()}
    where = and_(t.c.user_id == user_id, t.c.meeting_id == meeting_id)
    with db.engine().begin() as c:
        db.ensure_user(c, user_id)
        if c.execute(select(t.c.meeting_id).where(where)).first():
            c.execute(t.update().where(where).values(**values))
        else:
            c.execute(t.insert().values(user_id=user_id, meeting_id=meeting_id, **values))


def apply_override(user_id: str, m: dict, override: dict) -> None:
    """Set the meeting's client fields (in place) from the user's own say. The name is looked up on the RM's client
    list, then in their Client Tracker (so it gets the stored spelling and status); a name in neither is a prospect."""
    for k in ("client_name", "client_status", "family_id"):
        m.pop(k, None)
    m["client_source"] = "user"
    name = (override.get("client_name") or "").strip()
    if not override.get("client_meeting") or not name:
        return
    import clients

    doc = clients.load(user_id)
    c = clients.Index(doc["clients"]).by_exact_name(name) if doc else None
    if not c:  # the RM's own Client Tracker: a client there is an existing client, not a prospect
        c = clients.TrackerIndex(clients.tracker_clients(user_id)).by_exact_name(name)
    m["client_name"], m["client_status"] = (c["name"], c["status"]) if c else (name, "prospect")
    m["family_id"] = (c or {}).get("family_id") or ""


# ---------- background jobs (a web request never waits for the model) ----------
_jobs: dict[tuple[str, str], dict] = {}


def request_notes(user_id: str, meeting: dict, refresh: bool = False) -> dict:
    """What the Meetings tab asks for: the notes when they're ready, else {"status": "working", "seconds": n} after
    starting (or while running) the job. The page asks again every few seconds. refresh=True makes them again."""
    key = (user_id, meeting["granola_id"])
    with _cache_lock:
        job = _jobs.get(key)
        if job and job["done"]:
            _jobs.pop(key, None)
            if not refresh:
                return job["result"]
            job = None
        if job:
            if refresh:  # e.g. switched to / from "client meeting" while being written: write them again after
                job["again"] = True
            return {"status": "working", "seconds": int(time.time() - job["started"])}
    if not refresh:
        import meeting_graph
        from auth import get_role
        from meeting_metadata import RM_ROLE

        if meeting_graph.enabled() and get_role(user_id) == RM_ROLE:
            found = meeting_graph.get_notes(user_id, meeting["granola_id"])
            if found:
                return found
        hit = _cached(key)
        if hit:
            return hit
    with _cache_lock:
        if key in _jobs:  # started by another request in the meantime
            return {"status": "working", "seconds": int(time.time() - _jobs[key]["started"])}
        job = _jobs[key] = {"started": time.time(), "done": False, "result": None}

    def work():
        again = refresh
        while True:
            try:
                job["result"] = notes_for(user_id, meeting, again)
            except Exception as e:  # noqa: BLE001 - shown on the page, which can try again
                print(f"Meeting notes for {meeting['granola_id']} failed: {type(e).__name__}: {e}")
                said = type(e).__name__ in ("NotConnected", "MeetError")  # Google Meet's own, safe-to-show messages
                job["result"] = {"error": "failed",
                                 "message": str(e) if said else f"Couldn't write the notes ({type(e).__name__}). Try again."}
            with _cache_lock:
                if not job.pop("again", False):
                    job["done"] = True
                    return
            again = True

    threading.Thread(target=work, daemon=True, name=f"notes-{meeting['granola_id']}").start()
    return {"status": "working", "seconds": 0}


def _public_meeting(m: dict) -> dict:
    return {"id": m["source_id"], "title": m["title"],
            "start": m["start"].isoformat() if m.get("start") else None,
            "end": m["end"].isoformat() if m.get("end") else None,
            "people": m.get("people") or [],
            # how it was decided: list (on the client list), confirmed (checked with the transcript), user (switched
            # by hand), not_client (the transcript showed it wasn't), named (model's guess) or None (no client found)
            "classified_by": m.get("client_source"),
            "client": {"name": m["client_name"], "status": m.get("client_status"),
                       "family_id": m.get("family_id") or None} if m.get("client_name") else None}


def transcript_for(user_id: str, granola_id: str) -> dict:
    """The Transcript tab: the meeting's whole transcript as segments, read from Granola (never stored)."""
    from meeting_metadata import fetch_transcript

    if granola_id.startswith(MEET_PREFIX):  # a Google Meet call (see google_meet.py)
        import google_meet
        got = google_meet.transcript_text(user_id, granola_id[len(MEET_PREFIX):])
        return {"segments": segments(got["text"]), "complete": got["complete"]}
    transcript, complete = fetch_transcript(user_id, granola_id)
    return {"segments": segments(transcript), "complete": complete}
