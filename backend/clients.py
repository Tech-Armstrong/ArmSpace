"""Client folders for Relationship Managers (Meetings workspace).

The client master list (Excel, CSV or PDF; e.g. the investor master with "Investor Name", "RM Name", "Email ID",
"AUM", "First Investment Date", "Mapping", "FAMILY ID" ... columns) is imported in the backend every month:

    python backend/clients.py import "Investor-Report.xlsx"
    python backend/clients.py status        # clients per RM

Each RM's meetings are then sorted into folders:

    existing/<client>    someone on the list
    prospects/<client>   someone met who isn't on the list (or a row the list itself marks as a prospect)

Meetings come from Granola and Google Calendar (the last 30 days) and the Upcoming list (Google Calendar, calendar
invites, meeting emails, Granola).
A meeting is matched to a client by email first, then by the client's name in the meeting title or attendees. For
meetings that still don't match, the model names the outside person or company in one batch, and that name is matched
against the list again before it becomes a prospect.

Storage: one company-wide master list in backend/data/clients/master.json (git-ignored); each RM sees only the rows
whose "RM Name" starts with their first name (taken from their sign-in email). Only the fields needed for matching and
display are kept: name, email, family ID, branch, city, AUM, first investment date, status. PAN, mobile numbers,
dates of birth and addresses in the file are never stored. Swap load()/import_list() for a database later.
"""
import csv
import hashlib
import io
import json
import os
import re
import threading
import time
from datetime import date, datetime

from datetime_tools import TZ  # India time (IST)
from pathlib import Path

import upcoming

FOLDER = Path(os.getenv("CLIENTS_DIR", Path(__file__).resolve().parent / "data" / "clients"))
ALLOWED = {".xlsx", ".csv", ".pdf"}
MAX_BYTES = 15 * 1024 * 1024
PAST_DAYS = 30
CACHE_SECONDS = 300

# header text (lower-case, spaces collapsed) -> our field
COLUMNS = {
    "name": ["investor name", "client name", "customer name", "name of investor", "name of client", "investor",
             "client", "name"],
    "email": ["email id", "email", "e-mail", "email address", "mail id"],
    "status": ["status", "client status", "client type", "type", "category", "mapping", "prospect"],
    "aum": ["aum", "current aum", "aum (rs)", "aum (inr)"],
    "first_investment": ["first investment date", "first investment", "date of first investment"],
    "family_id": ["family id", "family", "family code"],
    "branch": ["branch"],
    "city": ["city"],
    "rm": ["rm name", "rm", "relationship manager"],
}
PAN = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")
EMAIL = upcoming.EMAIL
TITLES = re.compile(r"^(mr|mrs|ms|miss|dr|shri|smt|sri|m/s)\.?\s+", re.I)

_cache: dict[str, tuple[float, dict]] = {}
_named: dict[str, str | None] = {}   # meeting key -> outside party named by the model (meetings don't change)
_lock = threading.Lock()


# ---------- reading the file ----------
def norm(name: str) -> str:
    name = TITLES.sub("", (name or "").strip())
    return re.sub(r"[^a-z0-9]+", " ", name.lower()).strip()


def _head(text) -> str:
    """'Investor_Name ', 'INVESTOR  NAME.', 'Investor\nName' -> 'investor name'."""
    return re.sub(r"[^a-z0-9/()]+", " ", str(text or "").lower()).strip()


def _header_map(cells: list[str]) -> dict[str, int]:
    found: dict[str, int] = {}
    heads = [_head(c) for c in cells]
    for field, names in COLUMNS.items():
        for wanted in names:  # most specific header first
            idx = next((i for i, h in enumerate(heads) if h == _head(wanted) and i not in found.values()), None)
            if idx is not None:
                found[field] = idx
                break
    if "name" not in found:  # e.g. "Name of the Investor", "Investor Full Name"
        idx = next((i for i, h in enumerate(heads) if "name" in h.split() and re.search(r"investor|client|customer", h)
                    and i not in found.values()), None)
        if idx is not None:
            found["name"] = idx
    return found


def _number(value) -> float | None:
    if value is None or str(value).strip() == "":
        return None
    try:
        return float(re.sub(r"[^\d.\-]", "", str(value)) or "nan")
    except ValueError:
        return None


def _cell(value) -> str:
    if isinstance(value, (date, datetime)):
        return value.strftime("%Y-%m-%d")
    return "" if value is None else str(value).strip()


def _row_client(row: list, cols: dict[str, int], sheet_status: str | None) -> dict | None:
    get = lambda f: _cell(row[cols[f]]) if f in cols and cols[f] < len(row) else ""  # noqa: E731
    name = get("name")
    if not name or len(norm(name)) < 2 or norm(name) in {"investor name", "client name", "name", "total"}:
        return None
    status_text = get("status").lower()
    aum = _number(get("aum"))
    if sheet_status:
        status = sheet_status
    elif "prospect" in status_text:
        status = "prospect"
    elif "aum" in cols and "first_investment" in cols and not aum and not get("first_investment"):
        status = "prospect"  # on the list but never invested
    else:
        status = "existing"
    email = get("email").lower()
    return {
        "name": re.sub(r"\s+", " ", name).strip(),
        "email": email if EMAIL.fullmatch(email or "") else "",
        "status": status,
        "aum": aum,
        "first_investment": get("first_investment"),
        "family_id": get("family_id"),
        "branch": get("branch"),
        "city": get("city"),
        "rm": get("rm"),
    }


def _from_rows(sheets: list[tuple[str, list[list]]]) -> list[dict]:
    clients = []
    for sheet_name, rows in sheets:
        sheet_status = "prospect" if "prospect" in sheet_name.lower() else (
            "existing" if "existing" in sheet_name.lower() else None)
        cols: dict[str, int] = {}
        for row in rows:
            if not cols:
                cols = _header_map([_cell(c) for c in row])
                if "name" not in cols:
                    cols = {}
                continue
            c = _row_client(list(row), cols, sheet_status)
            if c:
                clients.append(c)
    return clients


def _from_pdf(data: bytes) -> list[dict]:
    """PDF tables lose their columns, so anchor on what is reliable: the PAN (name comes before it) and emails."""
    from pypdf import PdfReader

    clients = []
    for page in PdfReader(io.BytesIO(data)).pages:
        for line in (page.extract_text() or "").splitlines():
            pan = PAN.search(line)
            email = EMAIL.search(line)
            cut = pan.start() if pan else (email.start() if email else -1)
            if cut <= 0:
                continue
            name = re.sub(r"^\s*\d+[.)]?\s+", "", line[:cut]).strip(" ,|-")
            if len(norm(name)) < 3:
                continue
            clients.append({"name": re.sub(r"\s+", " ", name), "email": email.group(0).lower() if email else "",
                            "status": "prospect" if "prospect" in line.lower() else "existing", "aum": None,
                            "first_investment": "", "family_id": "", "branch": "", "city": "", "rm": ""})
    return clients


def _what_we_saw(sheets: list[tuple[str, list]]) -> str:
    """For the error message: each sheet's size and the first row that looks like headers (no client data)."""
    parts = []
    for title, rows in sheets[:3]:
        filled = [r for r in rows if any(str(c or "").strip() for c in r)]
        head = next((r for r in filled[:15] if sum(isinstance(c, str) and c.strip() != "" for c in r) >= 3), None)
        cols = ", ".join(str(c).strip() for c in (head or []) if str(c or "").strip())[:300]
        parts.append(f"{title or 'file'}: {len(filled)} rows" + (f", columns: {cols}" if cols else ", no header row"))
    return (" What I read: " + "; ".join(parts) + ".") if parts else ""


def parse_file(filename: str, data: bytes) -> list[dict]:
    if len(data) > MAX_BYTES:
        raise ValueError("That file is larger than 15 MB.")
    ext = Path(filename).suffix.lower()
    sheets: list[tuple[str, list]] = []
    if ext == ".xlsx":
        from openpyxl import load_workbook

        # Not read_only: exported files often record a wrong sheet size ("A1"), and read-only mode trusts it and
        # returns only the first row. A normal load reads every cell that's really there.
        wb = load_workbook(io.BytesIO(data), data_only=True)
        sheets = [(ws.title, [list(r) for r in ws.iter_rows(values_only=True)]) for ws in wb.worksheets]
        clients = _from_rows(sheets)
    elif ext == ".csv":
        text = data.decode("utf-8-sig", errors="replace")
        sheets = [("", list(csv.reader(io.StringIO(text))))]
        clients = _from_rows(sheets)
    elif ext == ".pdf":
        clients = _from_pdf(data)
    else:
        raise ValueError("Use an Excel (.xlsx), CSV or PDF file.")
    seen, out = set(), []
    for c in clients:
        key = (norm(c["name"]), c["email"])
        if key not in seen:
            seen.add(key)
            out.append(c)
    if not out:
        raise ValueError("No clients found. The file needs a column like \"Investor Name\" or \"Client Name\" "
                         "(a PDF needs the PAN or email next to each name)." + _what_we_saw(sheets))
    return out


# ---------- storage (swap for a database later) ----------
# One master list for the whole company (it has every RM's clients, in the "RM Name" column). Each RM only ever
# gets their own rows: the RM whose first name matches the first part of their sign-in email
# (ashish@armstrong-cap.com -> "Ashish" -> "Ashish Lal").
MASTER = FOLDER / "master.json"


def _read_master() -> dict | None:
    try:
        return json.loads(MASTER.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def first_name(user_id: str) -> str:
    """'ashish.lal@company.com' / 'ashish@company.com' / 'ashish2@...' -> 'ashish'."""
    local = user_id.split("@")[0].lower()
    return re.split(r"[._\-+0-9]", local)[0]


def _rm_names(clients: list[dict]) -> list[str]:
    return sorted({c["rm"].strip() for c in clients if (c.get("rm") or "").strip()}, key=str.lower)


# RM column values that aren't a person: their clients are shown to nobody.
NOT_AN_RM = re.compile(r"^(dormant|employee|employees|suspense( account)?|house|direct|na|n a|none|unmapped)$"
                       r"|\b(pvt|ltd|limited|llp|capital|financial|services)\b")
JOINT_SEP = re.compile(r"\s*[-–/&]\s*|\s+and\s+", re.I)


def owner(rm_value: str, rm_first_names: set[str]) -> tuple[str, str] | None:
    """Who a value in the RM column belongs to, as (first name, comparable full name); None if it's not a person.
      'Ashish Lal'                      -> ashish, 'ashishlal'
      'Manju - Binto', 'Ratheesh-Arun'  -> binto / arun      (joint: the SECOND person owns the client)
      'Ratheesh Binto'                  -> binto             (second word is another RM's first name, so joint)
      'Ratheesh Nambiar'                -> ratheesh          (Nambiar isn't an RM: a full name)
      'Dormant', 'Employee', 'ARMSTRONG CAPITAL ... PVT. LTD' -> None"""
    n = norm(rm_value)
    if not n or NOT_AN_RM.search(n):
        return None
    parts = [norm(p) for p in JOINT_SEP.split(rm_value) if norm(p)]
    if len(parts) >= 2:  # "Manju - Binto": the second person
        second = parts[-1]
        return second.split()[0], second.replace(" ", "")
    words = n.split()
    if len(words) == 2 and words[1] in rm_first_names and words[1] != words[0]:
        return words[1], words[1]
    return words[0], n.replace(" ", "")


def _owners(clients: list[dict]) -> dict[str, tuple[str, str] | None]:
    """RM column value -> owner, for every distinct value in the list."""
    values = _rm_names(clients)
    firsts = set()
    for v in values:  # first names of real RMs: the first word of single, undashed names
        n = norm(v)
        if n and not NOT_AN_RM.search(n) and len(JOINT_SEP.split(v)) == 1:
            firsts.add(n.split()[0])
    for v in values:  # ... and the second person of dashed joint values ("Manju - Suhas" -> suhas)
        parts = [norm(p) for p in JOINT_SEP.split(v) if norm(p)]
        if len(parts) >= 2:
            firsts.add(parts[-1].split()[0])
    return {v: owner(v, firsts) for v in values}


def rms_for(user_id: str, clients: list[dict]) -> list[str]:
    """The RM column values whose clients belong to this user (first name from their sign-in email). If two different
    people share that first name, the user's saved sign-off name (e.g. 'Ashish Lal') decides; if it can't, both are
    kept and the sidebar says so. Spelling variants of one person ('Rahul M V' / 'Rahul MV') stay together."""
    first = first_name(user_id)
    owners = _owners(clients)
    mine = [v for v, o in owners.items() if o and o[0] == first]
    people = {owners[v][1] for v in mine} - {first}  # joint values carry only the first name: not another person
    if len(people) > 1:
        try:
            from auth import get_display_name

            full = norm(get_display_name(user_id) or "").replace(" ", "")
        except Exception:  # noqa: BLE001
            full = ""
        # a joint value only carries the first name ("binto"): it stays with whoever has that first name
        exact = [v for v in mine if full and (owners[v][1] == full or owners[v][1] == first)]
        if exact and len({owners[v][1] for v in exact} - {first}) <= 1:
            mine = exact
    return mine


def distinct_people(user_id: str, clients: list[dict], values: list[str]) -> int:
    owners = _owners(clients)
    return len({owners[v][1] for v in values if owners.get(v)} - {first_name(user_id)}) or 1


def load(user_id: str) -> dict | None:
    """The master list narrowed to this user's clients, or None when no list has been uploaded."""
    master = _read_master()
    if not master:
        return None
    all_clients = master["clients"]
    has_rm = any((c.get("rm") or "").strip() for c in all_clients)
    rms = rms_for(user_id, all_clients) if has_rm else []
    wanted = set(rms)
    mine = [c for c in all_clients if (c.get("rm") or "").strip() in wanted] if has_rm else all_clients
    return {**master, "clients": mine, "rm_names": rms, "has_rm": has_rm, "total": len(all_clients),
            "first_name": first_name(user_id),
            "people": distinct_people(user_id, all_clients, rms) if rms else 0}


def import_list(path: Path) -> int:
    """Read a client list file and make it the master list (monthly, from the command line). Returns the count."""
    found = parse_file(path.name, path.read_bytes())
    FOLDER.mkdir(parents=True, exist_ok=True)
    doc = {"file": path.name, "uploaded_at": datetime.now(TZ).isoformat(timespec="seconds"),
           "uploaded_by": "backend import", "clients": found}
    tmp = MASTER.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    tmp.replace(MASTER)  # all at once: a running server never reads a half-written list
    forget_all()
    return len(found)


def forget(user_id: str) -> None:
    with _lock:
        _cache.pop(user_id, None)


def forget_all() -> None:
    """A new master list changes everyone's folders."""
    with _lock:
        _cache.clear()


def summary(doc: dict | None) -> dict:
    if not doc:
        return {"loaded": False}
    cl = doc["clients"]
    return {"loaded": True, "file": doc["file"], "uploaded_at": doc["uploaded_at"], "uploaded_by": doc.get("uploaded_by"),
            "count": len(cl), "total": doc.get("total", len(cl)), "rm_names": doc.get("rm_names", []),
            "has_rm": doc.get("has_rm", False), "first_name": doc.get("first_name", ""), "people": doc.get("people", 0),
            "existing": sum(c["status"] == "existing" for c in cl), "prospects": sum(c["status"] == "prospect" for c in cl)}


# ---------- matching meetings to clients ----------
class Index:
    def __init__(self, clients: list[dict]):
        self.by_email = {c["email"]: c for c in clients if c["email"]}
        self.by_name: dict[str, dict] = {}
        for c in clients:
            n = norm(c["name"])
            parts = n.split()
            if len(parts) >= 2 and len(n) >= 6:
                self.by_name.setdefault(n, c)
                if len(parts) >= 3:  # "rajesh kumar sharma" is often just "rajesh sharma" in a meeting
                    self.by_name.setdefault(f"{parts[0]} {parts[-1]}", c)

    def find(self, text: str, emails: list[str]) -> dict | None:
        for e in emails:
            if e.lower() in self.by_email:
                return self.by_email[e.lower()]
        hay = f" {norm(text)} "
        best = None
        for n, c in self.by_name.items():
            if f" {n} " in hay and (not best or len(n) > len(best[0])):  # longest (most specific) name wins
                best = (n, c)
        return best[1] if best else None

    def by_exact_name(self, name: str) -> dict | None:
        n = norm(name)
        parts = n.split()
        return self.by_name.get(n) or (self.by_name.get(f"{parts[0]} {parts[-1]}") if len(parts) >= 2 else None)


# "Portfolio Review- Mr. Arjun": the name right after a Mr. / Mrs. / Ms. ...
HONORIFIC_NAME = re.compile(r"\b(?:mr|mrs|ms|miss|dr|shri|smt|sri)\.?\s+([a-z][a-z'-]{2,})", re.I)


def tracker_clients(user_id: str) -> list[dict]:
    """The clients and prospects in this RM's own Client Tracker, shaped like master-list clients. Used for matching
    meetings next to the master list: it is the RM's own, so it knows clients the master list may not have."""
    try:
        import tracker

        data = tracker.get(user_id)["data"]
    except Exception:  # noqa: BLE001 - no tracker (or the database is down): match without it
        return []
    category = {d.get("client"): d.get("category") for d in data.get("details") or []}
    out = []
    for c in data.get("clients") or []:
        name = (c.get("client") or "").strip()
        if name:
            out.append({"name": name, "email": (c.get("email") or "").strip().lower(), "family_id": "",
                        "status": "prospect" if category.get(name) == "prospect" else "existing"})
    return out


def client_names(user_id: str) -> list[dict]:
    """Names to suggest when an RM says who a meeting was with: their part of the master list and their Client
    Tracker, once each (master list first): [{name, status}]."""
    doc = load(user_id)
    out: dict[str, dict] = {}
    for c in (doc["clients"] if doc else []) + tracker_clients(user_id):
        k = norm(c["name"])
        if k and k not in out:
            out[k] = {"name": c["name"], "status": c.get("status") or "existing"}
    return sorted(out.values(), key=lambda c: c["name"].lower())


class TrackerIndex(Index):
    """Index over the RM's Client Tracker. Besides full names and emails it matches a title like "Review - Mr. Arjun"
    to the one client with "Arjun" in their name; when two clients share that name it matches nobody."""

    def __init__(self, clients: list[dict]):
        super().__init__(clients)
        owners: dict[str, list[dict]] = {}
        for c in clients:
            for t in set(norm(c["name"]).split()):
                if len(t) >= 3:
                    owners.setdefault(t, []).append(c)
        self.by_token = {t: cs[0] for t, cs in owners.items() if len(cs) == 1}
        self.exact = {norm(c["name"]): c for c in clients if norm(c["name"])}

    def by_exact_name(self, name: str) -> dict | None:
        return self.exact.get(norm(name)) or super().by_exact_name(name)

    def find(self, text: str, emails: list[str]) -> dict | None:
        found = super().find(text, emails)
        if found:
            return found
        hits = {c["name"]: c for c in (self.by_token.get(norm(m.group(1))) for m in HONORIFIC_NAME.finditer(text or ""))
                if c}
        return next(iter(hits.values())) if len(hits) == 1 else None


NAME_PROMPT = """These are meetings of {user}, a Relationship Manager at a wealth / investment firm whose own email
domain is @{domain}. For each meeting, name the CLIENT or PROSPECT the meeting is with: the outside person, family
or company (not colleagues at @{domain}, not tools like Zoom or Granola). Use the person's proper name as written
(e.g. "Ravi Shah", "Mehta Family", "ABC Pvt Ltd").
A client or prospect is someone whose OWN money, investments or financial plan the firm advises on or offers to
manage. Use null for everything else:
- internal meetings: only colleagues, or only first names with no outside email (e.g. "Check-in with Rahul",
  "Portfolio logic with Manju" are colleagues unless the title says it is a client review);
- vendors, software or data providers, product demos, partners, agencies, recruiters, interviews, trainings,
  webinars, events;
- when you can't tell.

Reply with JSON only: {{"names": {{"<meeting key>": "<name or null>", ...}}}}"""


def _key(m: dict) -> str:
    return hashlib.sha1(f"{m['title']}|{m['start']}".encode()).hexdigest()[:12]


def _name_outsiders(user_id: str, meetings: list[dict]) -> None:
    """Ask the model, once per meeting, who the outside party is (fills _named)."""
    todo = [m for m in meetings if _key(m) not in _named]
    if not todo:
        return
    from langchain_core.messages import HumanMessage, SystemMessage

    lines = [f"[{_key(m)}] {m['title']} | {m['start'][:16]} | with: {', '.join(m.get('people') or []) or 'unknown'}"
             for m in todo[:80]]
    prompt = NAME_PROMPT.format(user=user_id, domain=user_id.split("@")[-1])
    try:
        answer = upcoming._llm().invoke([SystemMessage(prompt), HumanMessage("\n".join(lines))]).text.strip()
        names = json.loads(re.sub(r"^```(?:json)?|```$", "", answer, flags=re.M).strip()).get("names") or {}
    except Exception:  # noqa: BLE001 - leave them unnamed; they're tried again next time
        return
    with _lock:
        for m in todo[:80]:
            v = names.get(_key(m))
            _named[_key(m)] = v.strip() if isinstance(v, str) and v.strip() and v.lower() != "null" else None


def _meetings(user_id: str) -> tuple[list[dict], dict]:
    """Past Granola meetings (PAST_DAYS) + the Upcoming list, as one list of plain dicts."""
    from datetime import timedelta

    now = upcoming._now()
    status = {}
    try:
        past = upcoming.granola_list(user_id, {
            "time_range": "custom", "from_date": (now.date() - timedelta(days=PAST_DAYS)).isoformat(),
            "to_date": now.date().isoformat(), "limit": 100, "max_participants": 10,
            "intent": "Sort the user's recent meetings into client folders"})
        status["granola"] = "ok" if past is not None else "not_connected"
        past = past or []
    except Exception as e:  # noqa: BLE001
        past, status["granola"] = [], f"error: {e}"[:200]
    past = [p for p in past if p["start"] <= now]
    out = [{"title": p["title"], "start": p["start"].isoformat(), "kind": "past", "granola_id": p.get("granola_id"),
            "link": None, "sources": ["granola"], "people": upcoming.people_of(p)}
           for p in past]
    if upcoming.has_calendar(user_id):  # RMs with Google Calendar: its past meetings with other people too
        try:
            cal = upcoming.calendar_list(user_id, now - timedelta(days=PAST_DAYS), now)
            status["calendar"] = "ok" if cal is not None else "not_connected"
            for c in cal or []:
                if c["start"] > now or not c["people"]:
                    continue
                i = next((i for i, p in enumerate(past) if upcoming._same(p, c)), None)
                if i is not None:  # Granola recorded it: same meeting, now with the calendar's attendee list
                    out[i]["sources"].append("calendar")
                    out[i]["people"] += [x for x in c["people"] if x not in out[i]["people"]]
                    continue
                out.append({"title": c["title"], "start": c["start"].isoformat(), "kind": "past", "granola_id": None,
                            "link": c["link"], "sources": ["calendar"], "people": c["people"]})
        except Exception as e:  # noqa: BLE001 - Granola and the Upcoming list still work
            status["calendar"] = f"error: {e}"[:200]
    up = upcoming.upcoming_meetings(user_id)
    status.update({k: v for k, v in up["sources"].items() if k not in status or status[k] != "ok"})
    for m in up["meetings"]:
        out.append({**m, "kind": "upcoming"})
    return out, status


def folders(user_id: str, refresh: bool = False) -> dict:
    doc = load(user_id)
    if not doc:
        return {"loaded": False}
    with _lock:
        hit = _cache.get(user_id)
    if hit and not refresh and time.time() - hit[0] < CACHE_SECONDS:
        return hit[1]
    if doc["has_rm"] and not doc["rm_names"]:  # this user isn't an RM in the list: nothing to sort
        return {**summary(doc), "no_match": True, "folders": {"existing": [], "prospects": []}, "sources": {}}
    if refresh:
        upcoming.forget(user_id)

    index = Index(doc["clients"])
    meetings, status = _meetings(user_id)
    groups: dict[tuple[str, str], dict] = {}

    def file_under(m: dict, client: dict | None, name: str):
        status_ = client["status"] if client else "prospect"
        label = client["name"] if client else name
        g = groups.setdefault((status_, norm(label)), {
            "name": label, "status": status_, "in_list": bool(client), "email": (client or {}).get("email", ""),
            "aum": (client or {}).get("aum"), "family_id": (client or {}).get("family_id", ""), "meetings": []})
        g["meetings"].append({k: m.get(k) for k in ("title", "start", "end", "all_day", "kind", "granola_id",
                                                    "link", "sources", "organizer")})

    unmatched = []
    for m in meetings:
        emails = [e for p in m.get("people") or [] for e in EMAIL.findall(p)]
        client = index.find(f"{m['title']} {' '.join(m.get('people') or [])}", emails)
        if client:
            file_under(m, client, client["name"])
        else:
            unmatched.append(m)
    _name_outsiders(user_id, unmatched)
    for m in unmatched:
        name = _named.get(_key(m))
        if name:
            file_under(m, index.by_exact_name(name), name)

    def order(g):
        starts = sorted(x["start"] for x in g["meetings"])
        nxt = next((s for s in starts if s >= upcoming._now().isoformat()), None)
        return (nxt is None, nxt or "", -max(datetime.fromisoformat(s).timestamp() for s in starts))

    result = {**summary(doc), "sources": status, "past_days": PAST_DAYS, "folders": {"existing": [], "prospects": []}}
    for (st, _), g in groups.items():
        g["meetings"].sort(key=lambda x: x["start"], reverse=True)
        result["folders"]["existing" if st == "existing" else "prospects"].append(g)
    for k in result["folders"]:
        result["folders"][k].sort(key=order)
    with _lock:
        _cache[user_id] = (time.time(), result)
    return result


def main() -> None:
    """Monthly import from the command line (there is no upload in the app):

        python backend/clients.py import "Investor-Report.xlsx"   # replace the master list (every RM)
        python backend/clients.py status                         # what's loaded, and each RM's client count
    """
    import argparse
    import collections
    import sys

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description="Client master list for the RM client folders.")
    sub = p.add_subparsers(dest="cmd", required=True)
    pi = sub.add_parser("import", help="read an Excel / CSV / PDF client list and make it the master list")
    pi.add_argument("file")
    sub.add_parser("status", help="show the loaded list and how many clients each RM gets")
    a = p.parse_args()

    if a.cmd == "import":
        path = Path(a.file)
        if not path.is_file():
            sys.exit(f"No such file: {path}")
        try:
            count = import_list(path)
        except ValueError as e:
            sys.exit(str(e))
        print(f"Imported {count} clients from {path.name} into {MASTER}.")
        print("A running server picks it up within 5 minutes (or at once with the refresh button in the sidebar).")
    master = _read_master()
    if not master:
        sys.exit("No client list loaded yet. Run:  python backend/clients.py import <file>")
    cl = master["clients"]
    print()
    print(f"Loaded: {master['file']} ({len(cl)} clients, {master['uploaded_at']})")
    owners = _owners(cl)
    per = collections.Counter()
    for c in cl:
        o = owners.get((c.get("rm") or "").strip())
        per[o[0] if o else "(nobody: " + ((c.get("rm") or "no RM").strip() or "no RM") + ")"] += 1
    print("Clients per RM (by first name; signs in as <first name>@...):")
    for k, n in sorted(per.items(), key=lambda kv: (kv[0].startswith("("), kv[0])):
        print(f"  {k:<40} {n}")


if __name__ == "__main__":
    main()
