"""EOD formats per role (the role is chosen at sign-in and stored in users.role).

Each role can have:
- "eod": instructions added to the assistant's prompt; they replace the general EOD shape for that user;
- "notes": extra things to pull out of every email conversation when reading the day's mail (day_mail.py).

Roles without an entry use the general EOD format in agent.py.
"""
import html
import re
from pathlib import Path

# Back Office EOD: a task table with the columns of their EOD sheet (the date is in the intro and the sheet's day row).
BACK_OFFICE_COLUMNS = ["Activity", "RM", "Client Name", "Brief Description of Activity", "Status"]

# Every role's EOD is a skill file now: backend/skills/eod/<role>/SKILL.md (see skill() below). A role added
# without one gets the general EOD shape; a format can still be put here as {"eod": ..., "notes": ...}.
ROLE_FORMATS: dict[str, dict[str, str]] = {}


# ---------- Back Office: make the summary line match the table, whatever the model wrote ----------
_CATEGORY_ALIASES = {
    "redemption": "Redemption", "redemptions": "Redemption",
    "purchase": "Purchase / Lumpsum", "lumpsum": "Purchase / Lumpsum", "purchase / lumpsum": "Purchase / Lumpsum",
    "sip": "SIP registration", "sip registration": "SIP registration", "sip cancellation": "SIP cancellation",
    "switch": "Switch", "stp": "STP", "swp": "SWP",
    "kyc": "KYC / Documentation", "kyc / documentation": "KYC / Documentation", "documentation": "KYC / Documentation",
    "folio update": "Folio / Mandate update", "folio / mandate update": "Folio / Mandate update",
    "mandate update": "Folio / Mandate update",
    "portfolio report": "Portfolio report", "portfolio reports": "Portfolio report", "portfolio review": "Portfolio report",
    "research": "Research / Analysis", "analysis": "Research / Analysis", "research / analysis": "Research / Analysis",
    "operations": "Operations", "other": "Other",
}


def _cell_text(cell_html: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", cell_html)).split())


_CAPS_CLIENT = re.compile(r"\bclient\s+([A-Z][A-Z.']+(?:\s+[A-Z][A-Z.']+){0,3})\b")  # "client SANDEEP CHOUDHARY"
_CLIENT_CODE = re.compile(r"\bclient\s+code[:\s]+([A-Z]{2,}\d{3,}[A-Z0-9]*)", re.I)   # "Client Code ARM102953B"


def _client_name(client: str, description: str) -> str:
    """Safety net for the Client column: a client named or coded in the description replaces 'Internal', and
    ALL-CAPS names are written in normal case."""
    value = client.strip()
    if value.lower() in {"internal", "", "-"}:
        m = _CAPS_CLIENT.search(description) or _CLIENT_CODE.search(description)
        if m:
            value = m.group(1)
    if value.isupper() and not re.search(r"\d", value) and len(value) > 3:
        value = value.title()
    return value or "Internal"


def clock(value: str) -> str | None:
    """'9:30', '09.30', '930', '0930' -> '09:30'; anything else -> None."""
    m = re.fullmatch(r"\s*(\d{1,2})[:.]?(\d{2})\s*", value or "")
    if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
        return None
    return f"{int(m.group(1)):02d}:{m.group(2)}"


def duration(start: str, end: str) -> str:
    """'10:00', '15:30' -> '5:30' (an end before the start means it ran past midnight)."""
    (sh, sm), (eh, em) = (map(int, start.split(":")), map(int, end.split(":")))
    minutes = (eh * 60 + em) - (sh * 60 + sm)
    if minutes < 0:
        minutes += 24 * 60
    return f"{minutes // 60}:{minutes % 60:02d}"


def _times(start: str, end: str, taken: str) -> tuple[str, str, str]:
    """Normalised Start / End / Time taken. Both times 00:00 = no times given: keep a typed duration, else 0:00."""
    s, e = clock(start) or "00:00", clock(end) or "00:00"
    if s == "00:00" and e == "00:00":
        t = re.fullmatch(r"\s*(\d{1,2}):(\d{2})\s*", taken or "")
        return s, e, f"{int(t.group(1))}:{t.group(2)}" if t else "0:00"
    return s, e, duration(s, e)


def _status_bucket(status: str) -> str:
    s = status.lower()
    if s.startswith("complete") or s.startswith("done"):
        return "completed"
    if s.startswith("pending"):
        return "pending"
    return "in progress"


def fix_back_office_summary(body_html: str) -> str:
    """If the body has the Back Office task table: normalise the Category cells and rewrite the Summary line from
    the rows, so the counts always match. Anything else is returned unchanged."""
    import re
    from collections import Counter, defaultdict

    table = re.search(r"<table\b.*?</table>", body_html or "", re.S | re.I)
    if not table:
        return body_html
    rows = re.findall(r"<tr\b.*?</tr>", table.group(0), re.S | re.I)
    if not rows:
        return body_html
    headers = [_cell_text(c) for c in re.findall(r"<th\b.*?</th>", rows[0], re.S | re.I)]
    sheet = "Category" not in headers and "Activity" in headers and "RM" in headers  # the sheet's own columns
    if not (("Category" in headers or sheet) and "Status" in headers):
        return body_html
    ci, si = headers.index("Activity" if sheet else "Category"), headers.index("Status")
    find = lambda *names: next((headers.index(n) for n in names if n in headers), None)
    cli = find("Client", "Client Name")
    di = find("Description", "Brief Description of Activity")
    ti = [headers.index(h) for h in ("Start", "End", "Time taken")] if {"Start", "End", "Time taken"} <= set(headers) \
        else None

    counts: Counter = Counter()
    split: dict[str, Counter] = defaultdict(Counter)
    new_rows = [rows[0]]
    for row in rows[1:]:
        cells = re.findall(r"(<td\b[^>]*>)(.*?)(</td>)", row, re.S | re.I)
        if len(cells) <= max(ci, si):
            new_rows.append(row)
            continue
        raw = _cell_text(cells[ci][1])
        # the sheet's Activity words are kept as written ("SIP Start", "NIGO"); the old categories are normalised
        category = (raw or "Other") if sheet else _CATEGORY_ALIASES.get(raw.lower(), raw or "Other")
        counts[category] += 1
        split[category][_status_bucket(_cell_text(cells[si][1]))] += 1
        fixed = list(cells)
        fixed[ci] = (cells[ci][0], category, cells[ci][2])
        if cli is not None and di is not None and len(cells) > max(cli, di):
            client = _client_name(_cell_text(cells[cli][1]), _cell_text(cells[di][1]))
            if client != _cell_text(cells[cli][1]):
                fixed[cli] = (cells[cli][0], html.escape(client), cells[cli][2])
        if ti and len(cells) > max(ti):
            values = _times(*(_cell_text(cells[i][1]) for i in ti))
            for i, v in zip(ti, values):
                fixed[i] = (cells[i][0], v, cells[i][2])
        rebuilt, pos = row, 0
        for old, new in zip(cells, fixed):  # replace cells in order
            old_s, new_s = "".join(old), "".join(new)
            i = rebuilt.find(old_s, pos)
            rebuilt = rebuilt[:i] + new_s + rebuilt[i + len(old_s):]
            pos = i + len(new_s)
        new_rows.append(rebuilt)

    total = sum(counts.values())
    if not total:
        return body_html
    parts = []
    for category, n in counts.most_common():
        s = split[category]
        detail = ", ".join(f"{s[k]} {k}" for k in ("completed", "in progress", "pending") if s[k])
        if len(s) == 1:
            detail = next(iter(s))
        parts.append(f"{category}: {n} ({detail})")
    summary = "<p><strong>Summary:</strong> " + " · ".join(parts) + f" · Total tasks: {total}</p>"

    new_table = table.group(0)
    for old, new in zip(rows, new_rows):
        new_table = new_table.replace(old, new, 1)
    body = body_html[:table.start()] + new_table + body_html[table.end():]
    existing = re.search(r"<p>\s*<(strong|b)>\s*Summary:?\s*</\1>.*?</p>", body[:table.start()], re.S | re.I)
    if existing:
        return body[:existing.start()] + summary + body[existing.end():]
    return body[:table.start()] + summary + body[table.start():]


# ---------- per-role EOD skills ----------
# A role's EOD can live in a skill file, backend/skills/eod/<role>/SKILL.md (e.g. relationship-manager): plain text
# anyone can edit. "## Writing the report" is how the report is written (the assistant always gets it for that role);
# "## Reading each email and meeting" is used when each email thread and meeting is turned into notes. Roles with no
# skill file use ROLE_FORMATS above.
SKILLS_DIR = Path(__file__).resolve().parent / "skills" / "eod"
_REPORT, _READING = "## Writing the report", "## Reading each email and meeting"


def _slug(role: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", role.lower()).strip("-")


def skill(role: str | None) -> dict | None:
    """{report, reading} from the role's skill file, or None if it has none. Read each time, so an edit applies to
    the next EOD without a restart."""
    if not role:
        return None
    path = SKILLS_DIR / _slug(role) / "SKILL.md"
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return None
    text = re.sub(r"\A---\n.*?\n---\n", "", text, flags=re.S)  # frontmatter
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)  # notes for whoever edits the file
    parts = {}
    for name, head in (("report", _REPORT), ("reading", _READING)):
        at = text.find(head)
        if at < 0:
            continue
        body = text[at + len(head):]
        nxt = min((body.find(h) for h in (_REPORT, _READING) if body.find(h) >= 0), default=-1)
        parts[name] = (body[:nxt] if nxt >= 0 else body).strip()
    return parts


def eod_instructions(role: str | None) -> str:
    found = skill(role)
    if found is not None:
        return found.get("report", "")
    return ROLE_FORMATS.get(role or "", {}).get("eod", "")


def notes_instructions(role: str | None) -> str:
    found = skill(role)
    if found is not None:
        return found.get("reading", "")
    return ROLE_FORMATS.get(role or "", {}).get("notes", "")
