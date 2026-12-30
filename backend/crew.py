"""Crew: the people side of ArmSpace (personal details, leave requests and approvals, who's out, the directory).

- Profiles: each person's details as one JSON document (table crew_profiles). The person edits their own personal,
  contact, emergency and bank/ID fields; HR also edits the job fields (employee id, designation, department, date of
  joining, location, employment type) and per-person leave quotas. Only the person and HR read a whole profile; the
  directory shows everyone a few work fields.
- Leave: every request goes to HR, the person's reporting manager and the CEO together (never to the person
  themselves). Any one of them approves or declines it, and the first decision settles it; the person and the other
  approvers then get a pop-up saying who decided. Approved leave marks those working days as leave days, so
  summaries and EODs skip them as before. Balances: each leave type's yearly quota (HR's settings, or the person's
  own quota) minus approved days in the leave year; pending days are shown apart and held against the balance.
- Working days: weekly offs (HR's setting, Saturday and Sunday by default) and company holidays don't count.
"""
import base64
import binascii
import copy
import csv
import io
import json
import re
import threading
import time
import uuid
from datetime import date, datetime, timedelta

from sqlalchemy import select, update

import auth
import company_holidays
import db
import summaries
from datetime_tools import TZ, parse_day

HR_ROLE = "Human Resources"

# ---------- profile fields ----------
# (key, label, section, kind). kind: text | date | email | phone | select:<a|b|c> | long | secret
SELF_FIELDS = [
    ("full_name", "Full name", "personal", "text"),
    ("date_of_birth", "Date of birth", "personal", "date"),
    ("gender", "Gender", "personal", "select:Female|Male|Other|Prefer not to say"),
    ("blood_group", "Blood group", "personal", "select:A+|A-|B+|B-|AB+|AB-|O+|O-"),
    ("languages", "Languages known", "personal", "text"),
    ("personal_email", "Personal email", "contact", "email"),
    ("phone", "Personal phone number", "contact", "phone"),
    ("current_address", "Current address", "contact", "long"),
    ("permanent_address", "Permanent address", "contact", "long"),
    ("father_name", "Father's name", "family", "text"),
    ("mother_name", "Mother's name", "family", "text"),
    ("spouse_name", "Spouse's name", "family", "text"),
    ("children", "Children (names and ages)", "family", "long"),
    ("siblings", "Siblings", "family", "long"),
    ("pan", "PAN", "identity", "secret"),
    ("aadhaar", "Aadhaar number", "identity", "secret"),
    ("emergency_name", "Contact name", "emergency", "text"),
    ("emergency_relation", "Relationship", "emergency", "text"),
    ("emergency_phone", "Contact number", "emergency", "phone"),
    ("bank_name", "Bank name", "bank", "text"),
    ("bank_account", "Account number", "bank", "secret"),
    ("bank_ifsc", "IFSC code", "bank", "text"),
    ("ug_degree", "Degree", "ug", "select:B.Com|BBA|BMS|BAF|BA|B.Sc|B.Tech / B.E.|BCA|Other"),
    ("ug_specialisation", "Specialisation", "ug", "text"),
    ("ug_college", "College / institute", "ug", "text"),
    ("ug_university", "University", "ug", "text"),
    ("ug_mode", "Mode", "ug", "select:Full-time|Part-time|Distance / online"),
    ("ug_start_year", "Year started", "ug", "text"),
    ("ug_year", "Year of passing", "ug", "text"),
    ("ug_score", "Grade (% or CGPA)", "ug", "text"),
    ("pg_degree", "Degree", "pg", "select:MBA|PGDM|M.Com|MA|M.Sc|M.Tech / M.E.|MCA|Other"),
    ("pg_specialisation", "Specialisation", "pg", "text"),
    ("pg_college", "College / institute", "pg", "text"),
    ("pg_university", "University", "pg", "text"),
    ("pg_mode", "Mode", "pg", "select:Full-time|Part-time|Distance / online"),
    ("pg_start_year", "Year started", "pg", "text"),
    ("pg_year", "Year of passing", "pg", "text"),
    ("pg_score", "Grade (% or CGPA)", "pg", "text"),
    ("certifications", "Certifications and professional courses (CA, CFA, NISM, …)", "certs", "long"),
    ("uan", "UAN (Universal Account Number)", "pf", "text"),
    ("pf_number", "PF account number", "pf", "text"),
    ("insurance_policy", "Policy number", "insurance", "text"),
    ("insurance_provider", "Insurance company", "insurance", "text"),
    ("insurance_type", "Type of cover", "insurance",
     "select:Group health|Individual health|Family floater|Term life|Personal accident|Other"),
    ("insurance_sum", "Sum insured", "insurance", "text"),
    ("insurance_start", "Cover starts", "insurance", "date"),
    ("insurance_valid_till", "Valid till", "insurance", "date"),
    ("insurance_tpa", "TPA / claims helpline", "insurance", "text"),
    ("insurance_nominee", "Nominee", "insurance", "text"),
    ("insurance_nominee_relation", "Nominee's relationship", "insurance", "text"),
]
HR_FIELDS = [
    ("employee_id", "Employee ID", "job", "text"),
    ("paygroup", "Paygroup", "job", "text"),
    ("date_of_joining", "Date of joining", "job", "date"),
    ("department", "Department", "job", "text"),
    ("designation", "Designation", "job", "text"),
    ("work_location", "Location", "job", "text"),
    ("official_email", "Official email", "official", "email"),
    ("official_phone", "Official mobile number", "official", "phone"),
    # leaving: HR's alone, never shown to the person (see public / fields)
    ("resignation_date", "Resignation date", "exit", "date"),
    ("exit_reason", "Reason for leaving", "exit", "long"),
    ("notice_period", "Notice period", "exit", "select:Immediate|15 days|30 days|45 days|60 days|90 days"),
    ("last_working_date", "Last working day", "exit", "date"),
    ("exit_interview_date", "Exit interview date", "exit", "date"),
    ("fnf_date", "Full & final settlement date", "exit", "date"),
]
SECTIONS = [("job", "Employment"), ("official", "Official contact"),
            ("personal", "About you"), ("contact", "Contact"), ("family", "Family"), ("identity", "PAN and Aadhaar"),
            ("emergency", "Emergency contact"), ("bank", "Bank account"),
            ("ug", "Graduation (UG)"), ("pg", "Post-graduation (PG)"), ("certs", "Certifications"),
            ("pf", "Provident fund (PF)"), ("insurance", "Insurance"), ("exit", "Separation")]
YEAR_KEYS = {"ug_start_year", "ug_year", "pg_start_year", "pg_year"}
# Assets the company has issued someone: a list in their profile, kept by HR (save_profile key "assets")
ASSET_TYPES = ["Laptop", "Desktop", "Monitor", "Mobile phone", "SIM card", "Tablet", "Headset", "Keyboard / mouse",
               "ID card", "Access card", "Data card / dongle", "Other"]
ASSET_CONDITIONS = ["Brand new", "Refurbished"]
MAX_ASSETS = 40
# Previous employment: the last few jobs, in the profile (save_profile key "previous_jobs"). Each has an id, for the
# documents (experience letter...) that will hang off it once there is somewhere to keep files.
MAX_JOBS = 3
# Dependents covered by insurance: a list in the profile (save_profile key "dependents"), the person's own to keep
RELATIONS = ["Spouse", "Son", "Daughter", "Father", "Mother", "Father-in-law", "Mother-in-law", "Other"]
MAX_DEPENDENTS = 8
# Learning & development: trainings and courses the person has done (save_profile key "trainings"), their own to keep
TRAINING_MODES = ["Online", "Offline"]
TRAINING_FEES = ["Paid", "Free"]
MAX_TRAININGS = 60
JOB_KEYS = ("company", "designation", "department", "from", "to", "reason", "ctc",
            "ref_name", "ref_designation", "ref_email", "ref_phone")
SELF_KEYS = {k for k, *_ in SELF_FIELDS}
EXIT_KEYS = {k for k, _, sec, _ in HR_FIELDS if sec == "exit"}
HR_KEYS = {k for k, *_ in HR_FIELDS}
FIELD_KIND = {k: kind for k, _, _, kind in SELF_FIELDS + HR_FIELDS}
DIRECTORY_KEYS = ("designation", "department", "work_location", "date_of_joining")  # what everyone may see
MAX_FIELD = 500

# ---------- settings ----------
DEFAULT_LEAVE_TYPES = [
    {"id": "casual", "name": "Casual leave", "quota": 12, "half_day": True},
    {"id": "sick", "name": "Sick leave", "quota": 6, "half_day": True},
    {"id": "earned", "name": "Earned leave", "quota": 15, "half_day": False},
    {"id": "religious", "name": "Religious leave", "quota": 3, "half_day": False},  # quota None would mean no limit
]
DEFAULTS = {"leave_types": DEFAULT_LEAVE_TYPES, "weekly_off": [5, 6], "year_start_month": 1}  # weekday(): Sat=5, Sun=6
WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
MAX_DAYS = 92  # one request covers at most about 3 months


def today() -> date:
    return datetime.now(TZ).date()


def _iso(d) -> str | None:
    return d.isoformat() if d else None


def parse_date(value) -> date:
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value).strip()[:10])
    except ValueError:
        return parse_day(str(value))  # '28-12-2026', 'tomorrow', '3 jan' (raises ValueError)


# ---------- roles ----------
# ---------- a short-lived cache ----------
# Every Crew page asks for the settings, the people and "is this person HR" several times over, and each ask is a
# round trip to the database. They change rarely: keep them a few seconds, and drop them all on any Crew write here
# (another server process sees a change within the TTL).
_memo: dict = {}
_memo_lock = threading.Lock()


def _cached(key, ttl: float, fn):
    now = time.monotonic()
    with _memo_lock:
        hit = _memo.get(key)
    if hit and now - hit[0] < ttl:
        return copy.deepcopy(hit[1])  # callers may change what they get
    value = fn()
    with _memo_lock:
        _memo[key] = (now, value)
    return copy.deepcopy(value)


def invalidate() -> None:
    with _memo_lock:
        _memo.clear()


auth.on_change.append(invalidate)


def pulse() -> str:
    """A stamp that changes whenever a leave request is sent, decided or cancelled, or HR posts an announcement or
    a policy: pages ask for it every few seconds and fetch their notices only when it moves. One small query."""
    from sqlalchemy import func

    def read():
        t, s = db.leave_requests, db.crew_settings
        with db.engine().connect() as c:
            a = c.execute(select(func.max(t.c.created_at), func.max(t.c.decided_at), func.count())).first()
            b = c.execute(select(func.max(s.c.updated_at)).where(s.c.key.in_(["announcements", "policies"]))).scalar()
        return "|".join(str(x or "") for x in (*a, b))
    return _cached("pulse", 2, read)  # many pages ask at once: one query every 2 s at most


def _display(user_id: str) -> str | None:
    return _cached(("display", user_id), 20, lambda: auth.get_display_name(user_id))


def _writes(fn):
    """For a function that changes Crew data: the cache is dropped once it has committed."""
    import functools

    @functools.wraps(fn)
    def run(*a, **k):
        try:
            return fn(*a, **k)
        finally:
            invalidate()
    return run


def is_hr(user_id: str | None) -> bool:
    return bool(user_id) and _cached(("role", user_id), 20, lambda: auth.get_role(user_id)) == HR_ROLE


def hr_people() -> list[str]:
    def read():
        with db.engine().connect() as c:
            return [r.id for r in c.execute(select(db.users.c.id).where(db.users.c.role == HR_ROLE).order_by(db.users.c.id))]
    return _cached("hr", 20, read)


def manager_of(user_id: str) -> str | None:
    """The person's reporting manager (the one who gets their EOD), if they have one."""
    m = _cached(("manager", user_id), 20, lambda: auth.get_manager(user_id))
    return m["manager_email"] if m.get("has_manager") and m.get("manager_email") and m["manager_email"] != user_id else None


def approvers_for(user_id: str) -> list[str]:
    """Who a request goes to: everyone in HR, the reporting manager and the CEO, without repeats or the person
    themselves. Any one of them can decide."""
    out = []
    for x in hr_people() + [manager_of(user_id)] + list(auth.leaders()):
        if x and x != user_id and x not in out:
            out.append(x)
    return out


def reports_of(user_id: str) -> list[str]:
    """People whose reporting manager is this user."""
    u = db.users

    def read():
        with db.engine().connect() as c:
            # "== True", not ".is_(True)": SQL Server has no "IS 1".
            return [r.id for r in c.execute(select(u.c.id).where(u.c.has_manager == True, u.c.manager_email == user_id))]  # noqa: E712
    return _cached(("reports", user_id), 20, read)


def can_decide(user_id: str, req: dict, power: bool | None = None) -> bool:
    """One of the request's approvers (HR, the reporting manager, the CEO) or anyone in HR, never the person. power: the user is HR (pass it when
    checking many requests, to ask the database once)."""
    if req["user_id"] == user_id:
        return False
    if power is None:
        power = is_hr(user_id)
    return user_id in req.get("approvers", []) or power


def waiting_for(user_id: str) -> list[dict]:
    """Pending requests this user may decide on."""
    power = is_hr(user_id)
    return [r for r in requests(None, ["pending"]) if can_decide(user_id, r, power)]


# ---------- settings ----------
def settings() -> dict:
    return _cached("settings", 30, _read_settings)


def _read_settings() -> dict:
    t = db.crew_settings
    with db.engine().connect() as c:
        rows = {r.key: r.value for r in c.execute(select(t).where(t.c.key.in_(list(DEFAULTS))))}  # not the policy files
    out = {}
    for key, default in DEFAULTS.items():
        try:
            out[key] = json.loads(rows[key]) if key in rows else json.loads(json.dumps(default))
        except ValueError:
            out[key] = default
    return out


# ---------- policies: HR uploads them, everyone reads them ----------
# Kept in crew_settings: "policies" is the list (no file contents), "policy_file:<id>" one file, base64. Who has read
# a policy is in their own profile ("policies_read": {policy id: date}).
POLICY_CATEGORIES = ["HR & leave", "Code of conduct", "IT & data security", "Compliance", "Finance & expenses",
                     "Travel", "Other"]
POLICY_FILES = {".pdf": ("application/pdf", b"%PDF"),
                ".docx": ("application/vnd.openxmlformats-officedocument.wordprocessingml.document", b"PK\x03\x04"),
                ".doc": ("application/msword", b"\xd0\xcf\x11\xe0")}
MAX_POLICY_FILE = 4 * 1024 * 1024
MAX_POLICIES = 100


def _get_setting(c, key: str, default=None):
    t = db.crew_settings
    r = c.execute(select(t.c.value).where(t.c.key == key)).first()
    try:
        return json.loads(r.value) if r else default
    except ValueError:
        return default


def _put_setting(c, key: str, value, by: str) -> None:
    t = db.crew_settings
    raw = json.dumps(value, ensure_ascii=False)
    if c.execute(select(t.c.key).where(t.c.key == key)).first():
        c.execute(update(t).where(t.c.key == key).values(value=raw, updated_at=db.utcnow(), updated_by=by))
    else:
        c.execute(t.insert().values(key=key, value=raw, updated_at=db.utcnow(), updated_by=by))


def policies(viewer: str) -> dict:
    """The policies, newest first, with whether the viewer has read each; for HR also how many people have."""
    with db.engine().connect() as c:
        items = _get_setting(c, "policies", []) or []
    mine = (profile(viewer).get("policies_read") or {})
    hr = is_hr(viewer)
    everyone = people() if hr else []
    out = []
    for p in items:
        row = {**p, "read_on": mine.get(p["id"])}
        if hr:
            readers = [x["name"] for x in everyone if (x["profile"].get("policies_read") or {}).get(p["id"])]
            row["read_by"], row["readers"] = len(readers), readers
        out.append(row)
    return {"policies": out, "categories": POLICY_CATEGORIES, "is_hr": hr, "people": len(everyone) if hr else None}


@_writes
def add_policy(by: str, title: str, category: str, effective: str, note: str, filename: str, data: bytes) -> dict:
    if not is_hr(by):
        raise PermissionError("Only HR can add policies.")
    title = " ".join((title or "").split())[:160]
    if not title:
        raise ValueError("Give the policy a title.")
    if category not in POLICY_CATEGORIES:
        raise ValueError("Choose the policy's category.")
    eff = parse_date(effective).isoformat() if (effective or "").strip() else ""
    name = re.sub(r"[\\/\x00-\x1f]", "", (filename or "").strip())[-160:] or "policy.pdf"
    ext = ("." + name.rsplit(".", 1)[-1].lower()) if "." in name else ""
    if ext not in POLICY_FILES:
        raise ValueError("Upload the policy as a PDF or a Word file.")
    mime, magic = POLICY_FILES[ext]
    if not data:
        raise ValueError("That file is empty.")
    if len(data) > MAX_POLICY_FILE:
        raise ValueError("That file is over 4 MB: save it smaller (a PDF usually is) and upload again.")
    if not data.startswith(magic):
        raise ValueError("That file is not what its name says it is.")
    pid = uuid.uuid4().hex[:12]
    item = {"id": pid, "title": title, "category": category, "effective": eff, "note": " ".join((note or "").split())[:300],
            "filename": name, "mime": mime, "size": len(data), "uploaded_at": db.utcnow().isoformat() + "Z", "uploaded_by": by}
    with db.engine().begin() as c:
        items = _get_setting(c, "policies", []) or []
        if len(items) >= MAX_POLICIES:
            raise ValueError(f"At most {MAX_POLICIES} policies: remove an old one first.")
        _put_setting(c, f"policy_file:{pid}", {"data": base64.b64encode(data).decode()}, by)
        _put_setting(c, "policies", [item] + items, by)
    return item


@_writes
def delete_policy(by: str, pid: str) -> None:
    if not is_hr(by):
        raise PermissionError("Only HR can remove policies.")
    t = db.crew_settings
    with db.engine().begin() as c:
        items = _get_setting(c, "policies", []) or []
        if not any(p["id"] == pid for p in items):
            raise LookupError("No such policy.")
        _put_setting(c, "policies", [p for p in items if p["id"] != pid], by)
        c.execute(t.delete().where(t.c.key == f"policy_file:{pid}"))


def policy_file(pid: str) -> tuple[bytes, str, str]:
    """(bytes, mime, filename) of a policy, for anyone signed in."""
    with db.engine().connect() as c:
        items = _get_setting(c, "policies", []) or []
        p = next((x for x in items if x["id"] == pid), None)
        f = _get_setting(c, f"policy_file:{pid}") if p else None
    if not p or not f:
        raise LookupError("No such policy.")
    return base64.b64decode(f["data"]), p["mime"], p["filename"]


@_writes
def mark_policy_read(user_id: str, pid: str) -> str:
    with db.engine().begin() as c:
        if not any(p["id"] == pid for p in (_get_setting(c, "policies", []) or [])):
            raise LookupError("No such policy.")
        db.ensure_user(c, user_id)
        data = _load(c, user_id)
        seen = data.get("policies_read") or {}
        seen.setdefault(pid, today().isoformat())
        data["policies_read"] = seen
        _write_profile(c, user_id, data, user_id)
    return seen[pid]


# ---------- announcements: HR posts them, everyone sees them on the dashboard ----------
# Also in crew_settings: "announcements" is the list, "announcement_file:<id>" an attached picture or PDF (base64).
ANNOUNCE_FILES = {".pdf": ("application/pdf", b"%PDF"), ".jpg": ("image/jpeg", b"\xff\xd8\xff"),
                  ".jpeg": ("image/jpeg", b"\xff\xd8\xff"), ".png": ("image/png", b"\x89PNG\r\n\x1a\n")}
MAX_ANNOUNCEMENTS = 200


def announcements(viewer: str) -> dict:
    """What's on: pinned first, then newest; ones past their 'show until' date drop off (HR still sees them)."""
    hr = is_hr(viewer)
    with db.engine().connect() as c:
        items = _get_setting(c, "announcements", []) or []
    on = today().isoformat()
    live = [a for a in items if hr or not a.get("until") or a["until"] >= on]
    for a in live:
        a["expired"] = bool(a.get("until") and a["until"] < on)
    live.sort(key=lambda a: a["posted_at"], reverse=True)  # newest first...
    live.sort(key=lambda a: (not a.get("pinned"), a["expired"]))  # ...within pinned, then current, then ended
    return {"announcements": live, "is_hr": hr}


@_writes
def post_announcement(by: str, title: str, body: str, until: str = "", pinned: bool = False,
                      filename: str = "", data: bytes = b"") -> dict:
    if not is_hr(by):
        raise PermissionError("Only HR can post announcements.")
    title = " ".join((title or "").split())[:160]
    body = (body or "").strip()[:4000]
    if not title:
        raise ValueError("Give the announcement a title.")
    end = parse_date(until).isoformat() if (until or "").strip() else ""
    if end and end < today().isoformat():
        raise ValueError("'Show until' is in the past.")
    aid = uuid.uuid4().hex[:12]
    item = {"id": aid, "title": title, "body": body, "until": end, "pinned": bool(pinned), "by": by,
            "by_name": name_of(by, profile(by), _display(by)), "posted_at": db.utcnow().isoformat() + "Z"}
    if data:
        name = re.sub(r"[\\/\x00-\x1f]", "", (filename or "").strip())[-160:] or "attachment"
        ext = ("." + name.rsplit(".", 1)[-1].lower()) if "." in name else ""
        if ext not in ANNOUNCE_FILES:
            raise ValueError("Attach a picture (JPG, PNG) or a PDF.")
        mime, magic = ANNOUNCE_FILES[ext]
        if len(data) > MAX_POLICY_FILE:
            raise ValueError("That file is over 4 MB.")
        if not data.startswith(magic):
            raise ValueError("That file is not what its name says it is.")
        item.update({"filename": name, "mime": mime, "size": len(data)})
    with db.engine().begin() as c:
        items = _get_setting(c, "announcements", []) or []
        if data:
            _put_setting(c, f"announcement_file:{aid}", {"data": base64.b64encode(data).decode()}, by)
        dropped = items[MAX_ANNOUNCEMENTS - 1:]  # the oldest go when the list is full
        for old in dropped:
            c.execute(db.crew_settings.delete().where(db.crew_settings.c.key == f"announcement_file:{old['id']}"))
        _put_setting(c, "announcements", [item] + items[:MAX_ANNOUNCEMENTS - 1], by)
    return item


@_writes
def delete_announcement(by: str, aid: str) -> None:
    if not is_hr(by):
        raise PermissionError("Only HR can remove announcements.")
    with db.engine().begin() as c:
        items = _get_setting(c, "announcements", []) or []
        if not any(a["id"] == aid for a in items):
            raise LookupError("No such announcement.")
        _put_setting(c, "announcements", [a for a in items if a["id"] != aid], by)
        c.execute(db.crew_settings.delete().where(db.crew_settings.c.key == f"announcement_file:{aid}"))


def announcement_file(aid: str) -> tuple[bytes, str, str]:
    with db.engine().connect() as c:
        a = next((x for x in (_get_setting(c, "announcements", []) or []) if x["id"] == aid), None)
        f = _get_setting(c, f"announcement_file:{aid}") if a and a.get("filename") else None
    if not f:
        raise LookupError("No such file.")
    return base64.b64decode(f["data"]), a["mime"], a["filename"]


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40] or "leave"


@_writes
def save_settings(user_id: str, new: dict) -> dict:
    """HR: leave types [{id?, name, quota (None = no limit), half_day}], weekly_off [0-6], year_start_month 1-12."""
    clean = {}
    if "leave_types" in new:
        types, seen = [], set()
        for t in new["leave_types"] or []:
            name = " ".join(str(t.get("name") or "").split())[:60]
            if not name:
                continue
            tid = _slug(str(t.get("id") or name))
            if tid in seen:
                raise ValueError(f"Two leave types are called “{name}”.")
            seen.add(tid)
            quota = t.get("quota")
            if quota in ("", None):
                quota = None
            else:
                try:
                    quota = float(quota)
                except (TypeError, ValueError) as e:
                    raise ValueError(f"The yearly days for {name} must be a number (or empty for no limit).") from e
                if quota < 0 or quota > 366 or (quota * 2) % 1:
                    raise ValueError(f"The yearly days for {name} must be between 0 and 366, in half days.")
                quota = int(quota) if quota.is_integer() else quota
            types.append({"id": tid, "name": name, "quota": quota, "half_day": bool(t.get("half_day", True))})
        if not types:
            raise ValueError("Keep at least one leave type.")
        clean["leave_types"] = types
    if "weekly_off" in new:
        offs = sorted({int(d) for d in new["weekly_off"] or [] if str(d).isdigit() and 0 <= int(d) <= 6})
        if len(offs) > 3:
            raise ValueError("At most three weekly offs.")
        clean["weekly_off"] = offs
    if "year_start_month" in new:
        m = int(new["year_start_month"] or 1)
        if not 1 <= m <= 12:
            raise ValueError("The leave year starts in a month from 1 to 12.")
        clean["year_start_month"] = m
    t = db.crew_settings
    with db.engine().begin() as c:
        for key, value in clean.items():
            if c.execute(select(t.c.key).where(t.c.key == key)).first():
                c.execute(update(t).where(t.c.key == key).values(value=json.dumps(value), updated_at=db.utcnow(),
                                                                 updated_by=user_id))
            else:
                c.execute(t.insert().values(key=key, value=json.dumps(value), updated_at=db.utcnow(), updated_by=user_id))
    return settings()


def leave_type(conf: dict, tid: str) -> dict | None:
    tid = (tid or "").strip().lower()
    return next((t for t in conf["leave_types"] if t["id"] == tid or t["name"].lower() == tid
                 or t["name"].lower().split()[0] == tid), None)


def type_name(tid: str) -> str:
    return (leave_type(settings(), tid) or {}).get("name", tid)


def leave_year(conf: dict, d: date) -> tuple[date, date]:
    """The leave year that contains d (Jan-Dec by default, or e.g. Apr-Mar)."""
    m = conf["year_start_month"]
    start = date(d.year if d.month >= m else d.year - 1, m, 1)
    end = date(start.year + 1, m, 1) - timedelta(days=1)
    return start, end


# ---------- working days ----------
def working_days(start: date, end: date, conf: dict | None = None) -> list[date]:
    conf = conf or settings()
    off = set(conf["weekly_off"])
    holidays = {h["date"] for h in company_holidays.get(start, end)}
    return [d for d in (start + timedelta(days=i) for i in range((end - start).days + 1))
            if d.weekday() not in off and d not in holidays]


def count(start: date, end: date, half_day: str | None, conf: dict | None = None) -> dict:
    """{halves, days, working_days: [iso], skipped: [{date, why}]} for a request."""
    conf = conf or settings()
    days = working_days(start, end, conf)
    holidays = {h["date"]: h["name"] for h in company_holidays.get(start, end)}
    skipped = []
    for d in (start + timedelta(days=i) for i in range((end - start).days + 1)):
        if d in holidays:
            skipped.append({"date": d.isoformat(), "why": holidays[d]})
        elif d.weekday() in conf["weekly_off"]:
            skipped.append({"date": d.isoformat(), "why": WEEKDAYS[d.weekday()]})
    halves = 1 if half_day and days else len(days) * 2
    return {"halves": halves, "days": halves / 2, "working_days": [d.isoformat() for d in days], "skipped": skipped}


# ---------- profiles ----------
def _load(c, user_id: str) -> dict:
    row = c.execute(select(db.crew_profiles.c.data).where(db.crew_profiles.c.user_id == user_id)).first()
    try:
        return json.loads(row.data) if row else {}
    except ValueError:
        return {}


def profile(user_id: str) -> dict:
    def read():
        with db.engine().connect() as c:
            return _load(c, user_id)
    return _cached(("profile", user_id), 10, read)


def _clean_value(key: str, value) -> str | None:
    v = " ".join(str(value or "").split()) if FIELD_KIND.get(key) != "long" else str(value or "").strip()
    v = v[:MAX_FIELD]
    if not v:
        return None
    kind = FIELD_KIND.get(key, "text")
    if kind == "date":
        try:
            return parse_date(v).isoformat()
        except ValueError as e:
            raise ValueError(f"{_label(key)}: enter a date.") from e
    if kind == "email" and not auth.EMAIL_RE.match(v):
        raise ValueError(f"{_label(key)}: enter a valid email address.")
    if kind == "phone" and not re.fullmatch(r"[+()\-\s\d]{7,20}", v):
        raise ValueError(f"{_label(key)}: enter a phone number.")
    if kind.startswith("select:") and v not in kind[7:].split("|"):
        raise ValueError(f"{_label(key)}: choose one of the options.")
    if key == "pan":
        v = v.upper().replace(" ", "")
        if not re.fullmatch(r"[A-Z]{5}\d{4}[A-Z]", v):
            raise ValueError("PAN: 10 characters, like ABCDE1234F.")
    if key == "aadhaar":
        digits = re.sub(r"\D", "", v)
        if len(digits) != 12:
            raise ValueError("Aadhaar number: 12 digits.")
        v = f"{digits[:4]} {digits[4:8]} {digits[8:]}"
    if key == "bank_ifsc":
        v = v.upper().replace(" ", "")
        if not re.fullmatch(r"[A-Z]{4}0[A-Z0-9]{6}", v):
            raise ValueError("IFSC code: 11 characters, like HDFC0001234.")
    if key == "uan":
        v = re.sub(r"\D", "", v)
        if len(v) != 12:
            raise ValueError("UAN: 12 digits.")
    if key == "pf_number":
        v = v.upper().replace(" ", "")
        if not re.fullmatch(r"[A-Z0-9/\-]{5,30}", v):
            raise ValueError("PF account number: letters, digits and /, like MH/BAN/0012345/000/0001234.")
    if key in YEAR_KEYS and not re.fullmatch(r"(19[5-9]\d|20\d\d)", v):
        raise ValueError(f"{_label(key)}: a year, like 2019.")
    if key == "bank_account" and not re.fullmatch(r"\d{6,20}", v.replace(" ", "")):
        raise ValueError("Account number: digits only.")
    return v


def _clean_assets(items) -> list[dict]:
    """[{name, type, serial, issued, condition}], checked: a name and a type each, a real date, a known condition."""
    if not isinstance(items, list) or len(items) > MAX_ASSETS:
        raise ValueError(f"Assets: at most {MAX_ASSETS}.")
    out = []
    for i, a in enumerate(items, 1):
        a = a if isinstance(a, dict) else {}
        row = {k: " ".join(str(a.get(k) or "").split())[:120] for k in ("name", "type", "serial", "issued", "condition")}
        if not any(row.values()):
            continue  # an empty row the form left behind
        if not row["name"]:
            raise ValueError(f"Asset {i}: give it a name, like 'Dell Latitude 5440'.")
        if row["type"] not in ASSET_TYPES:
            raise ValueError(f"Asset {i}: choose its type.")
        if row["condition"] and row["condition"] not in ASSET_CONDITIONS:
            raise ValueError(f"Asset {i}: condition is brand new or refurbished.")
        if row["issued"]:
            try:
                row["issued"] = parse_date(row["issued"]).isoformat()
            except ValueError as e:
                raise ValueError(f"Asset {i}: enter the date of issue.") from e
        out.append(row)
    return out


def _clean_jobs(items) -> list[dict]:
    """The previous jobs, newest first: a company each, real dates (to after from), a valid reference email / phone."""
    if not isinstance(items, list):
        raise ValueError("Previous employment: a list of jobs.")
    out = []
    for a in items:
        a = a if isinstance(a, dict) else {}
        row = {k: (str(a.get(k) or "").strip() if k == "reason" else " ".join(str(a.get(k) or "").split()))[:500 if k == "reason" else 160]
               for k in JOB_KEYS}
        if not any(row.values()):
            continue
        i = len(out) + 1
        if not row["company"]:
            raise ValueError(f"Job {i}: enter the company's name.")
        for k, word in (("from", "start"), ("to", "end")):
            if row[k]:
                try:
                    row[k] = parse_date(row[k]).isoformat()
                except ValueError as e:
                    raise ValueError(f"Job {i}: enter the {word} date.") from e
        if row["from"] and row["to"] and row["to"] < row["from"]:
            raise ValueError(f"Job {i}: the end date is before the start date.")
        if row["ref_email"] and not auth.EMAIL_RE.match(row["ref_email"]):
            raise ValueError(f"Job {i}: the reference's email doesn't look right.")
        if row["ref_phone"] and not re.fullmatch(r"[+()\-\s\d]{7,20}", row["ref_phone"]):
            raise ValueError(f"Job {i}: the reference's phone number doesn't look right.")
        jid = str(a.get("id") or "")
        row["id"] = jid if re.fullmatch(r"[a-z0-9]{6,16}", jid) else uuid.uuid4().hex[:10]
        out.append(row)
    if len(out) > MAX_JOBS:
        raise ValueError(f"Previous employment: your last {MAX_JOBS} companies.")
    return sorted(out, key=lambda j: j["from"] or "", reverse=True)


def _check_exit_dates(data: dict) -> None:
    """Separation dates in order: resigned, then last working day, then the full & final settlement."""
    order = [("resignation_date", "resignation"), ("last_working_date", "last working day"), ("fnf_date", "full & final settlement")]
    for i, (a, an) in enumerate(order):
        for b, bn in order[i + 1:]:
            if data.get(a) and data.get(b) and data[b] < data[a]:
                raise ValueError(f"The {bn} date is before the {an} date.")
    if data.get("exit_interview_date") and data.get("resignation_date") and data["exit_interview_date"] < data["resignation_date"]:
        raise ValueError("The exit interview date is before the resignation date.")


def _clean_trainings(items) -> list[dict]:
    """[{id, name, platform, from, to, mode, fee, amount}], newest first: a name each, real dates in order, an amount
    (whole rupees) only when it was paid for."""
    if not isinstance(items, list):
        raise ValueError("Trainings: a list.")
    out = []
    for a in items:
        a = a if isinstance(a, dict) else {}
        row = {k: " ".join(str(a.get(k) or "").split())[:160] for k in ("name", "platform", "from", "to", "mode", "fee", "amount")}
        if not any(row.values()):
            continue
        i = len(out) + 1
        if not row["name"]:
            raise ValueError(f"Training {i}: enter the training's name.")
        for k, word in (("from", "start"), ("to", "end")):
            if row[k]:
                try:
                    row[k] = parse_date(row[k]).isoformat()
                except ValueError as e:
                    raise ValueError(f"{row['name']}: enter the {word} date.") from e
        if row["from"] and row["to"] and row["to"] < row["from"]:
            raise ValueError(f"{row['name']}: the end date is before the start date.")
        if row["mode"] and row["mode"] not in TRAINING_MODES:
            raise ValueError(f"{row['name']}: mode is online or offline.")
        if row["fee"] and row["fee"] not in TRAINING_FEES:
            raise ValueError(f"{row['name']}: choose paid or free.")
        if row["fee"] == "Paid":
            amount = re.sub(r"[₹,\s]|rs\.?|inr", "", row["amount"], flags=re.I)
            if not re.fullmatch(r"\d{1,9}(\.\d{1,2})?", amount):
                raise ValueError(f"{row['name']}: enter the amount paid, in rupees.")
            row["amount"] = amount
        else:
            row["amount"] = ""
        tid = str(a.get("id") or "")
        row["id"] = tid if re.fullmatch(r"[a-z0-9]{6,16}", tid) else uuid.uuid4().hex[:10]
        out.append(row)
    if len(out) > MAX_TRAININGS:
        raise ValueError(f"Trainings: at most {MAX_TRAININGS}.")
    return sorted(out, key=lambda t: t["from"] or "", reverse=True)


def _clean_dependents(items) -> list[dict]:
    """[{name, relation, dob, gender}]: a name and a relation each, a real date of birth."""
    if not isinstance(items, list):
        raise ValueError("Dependents: a list.")
    out = []
    for a in items:
        a = a if isinstance(a, dict) else {}
        row = {k: " ".join(str(a.get(k) or "").split())[:120] for k in ("name", "relation", "dob", "gender")}
        if not any(row.values()):
            continue
        i = len(out) + 1
        if not row["name"]:
            raise ValueError(f"Dependent {i}: enter their name.")
        if row["relation"] not in RELATIONS:
            raise ValueError(f"Dependent {i}: choose how they are related to you.")
        if row["gender"] and row["gender"] not in ("Female", "Male", "Other"):
            row["gender"] = ""
        if row["dob"]:
            try:
                row["dob"] = parse_date(row["dob"]).isoformat()
            except ValueError as e:
                raise ValueError(f"Dependent {i}: enter their date of birth.") from e
        out.append(row)
    if len(out) > MAX_DEPENDENTS:
        raise ValueError(f"Dependents: at most {MAX_DEPENDENTS}.")
    return out


# ---------- reading an insurance policy (the file is read, never kept) ----------
POLICY_KEYS = ("insurance_policy", "insurance_provider", "insurance_type", "insurance_sum", "insurance_start",
               "insurance_valid_till", "insurance_tpa", "insurance_nominee", "insurance_nominee_relation")
MAX_POLICY = 10 * 1024 * 1024
POLICY_PROMPT = """You read an Indian insurance policy document (an e-card, policy schedule or certificate) for one
employee and pull out the details below. Answer with one JSON object and nothing else:
{"insurance_policy": policy number, "insurance_provider": insurance company, "insurance_type": one of
"Group health", "Individual health", "Family floater", "Term life", "Personal accident", "Other",
"insurance_sum": sum insured as written (e.g. "₹5,00,000"), "insurance_start": cover start date YYYY-MM-DD,
"insurance_valid_till": cover end date YYYY-MM-DD, "insurance_tpa": the TPA's name and/or claims helpline,
"insurance_nominee": nominee's name, "insurance_nominee_relation": nominee's relationship,
"dependents": [{"name", "relation": one of "Spouse", "Son", "Daughter", "Father", "Mother", "Father-in-law",
"Mother-in-law", "Other", "dob": YYYY-MM-DD, "gender": "Female", "Male" or ""}] for each insured person other than
the employee}
Use "" (or [] for dependents) for anything the document does not say. Never guess. The employee is: """


def read_policy(user_id: str, filename: str, data: bytes) -> dict:
    """The insurance details found in a policy PDF or picture: {fields: {key: value}, dependents: [...]}. Nothing is
    saved: the page shows what was found and the person saves it."""
    name = (filename or "").lower()
    if not data:
        raise ValueError("That file is empty.")
    if len(data) > MAX_POLICY:
        raise ValueError("That file is over 10 MB.")
    from langchain_core.messages import HumanMessage

    from agent import default_llm, json_mode, json_object

    who = name_of(user_id, profile(user_id), auth.get_display_name(user_id))
    if name.endswith(".pdf") and data.startswith(b"%PDF"):
        from pypdf import PdfReader

        try:
            text = "\n".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(data)).pages[:15]).strip()
        except Exception as e:  # noqa: BLE001 - a damaged or locked PDF
            raise ValueError("That PDF could not be read. If it has a password, upload one without it.") from e
        if len(text) < 40:
            raise ValueError("That PDF is a scan with no text in it: upload a photo of it (JPG or PNG) instead.")
        content = POLICY_PROMPT + who + "\n\nThe document:\n" + text[:40000]
    elif (name.endswith((".jpg", ".jpeg")) and data.startswith(b"\xff\xd8\xff")) or (name.endswith(".png") and data.startswith(b"\x89PNG")):
        mime = "image/png" if name.endswith(".png") else "image/jpeg"
        content = [{"type": "text", "text": POLICY_PROMPT + who},
                   {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{base64.b64encode(data).decode()}"}}]
    else:
        raise ValueError("Upload the policy as a PDF, JPG or PNG.")
    try:
        reply = json_mode(default_llm()).invoke([HumanMessage(content=content)])
        found = json_object(reply.content if isinstance(reply.content, str)
                            else "".join(b.get("text", "") for b in reply.content if isinstance(b, dict)))
    except ValueError as e:
        raise ValueError("Couldn't make sense of that document. Fill the details in by hand.") from e
    fields_found = {}
    for k in POLICY_KEYS:
        try:
            v = _clean_value(k, found.get(k))
        except ValueError:
            v = None  # a date or option it got wrong: leave that one out
        if v:
            fields_found[k] = v
    deps = []
    for d in found.get("dependents") or []:  # one by one: a person it read badly doesn't lose the rest
        if isinstance(d, dict) and d.get("relation") not in RELATIONS:
            d = {**d, "relation": "Other"}
        try:
            deps += _clean_dependents([d])
        except ValueError:
            d = {**d, "dob": ""} if isinstance(d, dict) else d  # most often a date it misread
            try:
                deps += _clean_dependents([d])
            except ValueError:
                pass
    deps = deps[:MAX_DEPENDENTS]
    return {"fields": fields_found, "dependents": deps}


def _label(key: str) -> str:
    return next((label for k, label, *_ in SELF_FIELDS + HR_FIELDS if k == key), key)


@_writes
def save_profile(user_id: str, changes: dict, by: str) -> dict:
    """Save changed fields. The person: their own fields; HR: every field, and leave_quota {type id: days}."""
    hr = is_hr(by)
    if by != user_id and not hr:
        raise PermissionError("Only HR can change someone else's details.")
    allowed = SELF_KEYS | (HR_KEYS if hr else set())
    with db.engine().begin() as c:
        db.ensure_user(c, user_id)
        data = _load(c, user_id)
        for key, value in (changes or {}).items():
            if key == "leave_quota" and hr:
                quota = {}
                for tid, n in (value or {}).items():
                    if n in ("", None):
                        continue
                    n = float(n)
                    if n < 0 or n > 366 or (n * 2) % 1:
                        raise ValueError("A leave quota is between 0 and 366 days, in half days.")
                    quota[_slug(tid)] = int(n) if n.is_integer() else n
                data["leave_quota"] = quota
                continue
            if key == "previous_jobs":
                data["previous_jobs"] = _clean_jobs(value)
                if not data["previous_jobs"]:
                    data.pop("previous_jobs")
                continue
            if key == "trainings":
                data["trainings"] = _clean_trainings(value)
                if not data["trainings"]:
                    data.pop("trainings")
                continue
            if key == "dependents":
                data["dependents"] = _clean_dependents(value)
                if not data["dependents"]:
                    data.pop("dependents")
                continue
            if key == "assets":
                if not hr:
                    raise PermissionError("Assets are kept by HR.")
                data["assets"] = _clean_assets(value)
                if not data["assets"]:
                    data.pop("assets")
                continue
            if key not in allowed:
                if key in HR_KEYS:
                    raise PermissionError(f"{_label(key)} is kept by HR.")
                continue
            v = _clean_value(key, value)
            if v is None:
                data.pop(key, None)
            else:
                data[key] = v
        _check_exit_dates(data)
        _write_profile(c, user_id, data, by)
    if data.get("full_name") and "full_name" in (changes or {}):
        auth.set_display_name(user_id, data["full_name"])  # the name on their EODs and emails, too
    return public(data, hr)


# ---------- profile photo ----------
# Kept in the profile itself (key "photo": {mime, data: base64, at: version}), small: the page sends a square of
# PHOTO_PX. public() takes it out of every profile sent to a page; the picture has its own link.
MAX_PHOTO = 120_000  # bytes
PHOTO_TYPES = {"image/jpeg": b"\xff\xd8\xff", "image/png": b"\x89PNG\r\n\x1a\n", "image/webp": b"RIFF"}


def public(prof: dict, hr: bool = True) -> dict:
    """A profile as a page gets it: no photo bytes, and the separation fields only for HR."""
    return {k: v for k, v in prof.items() if k != "photo" and (hr or k not in EXIT_KEYS)}


def photo_version(prof: dict) -> int | None:
    ph = prof.get("photo")
    return ph.get("at") if isinstance(ph, dict) else None


def _write_profile(c, user_id: str, data: dict, by: str) -> None:
    payload = json.dumps(data, ensure_ascii=False)
    t = db.crew_profiles
    if c.execute(select(t.c.user_id).where(t.c.user_id == user_id)).first():
        c.execute(update(t).where(t.c.user_id == user_id).values(data=payload, updated_at=db.utcnow(), updated_by=by))
    else:
        c.execute(t.insert().values(user_id=user_id, data=payload, updated_at=db.utcnow(), updated_by=by))


@_writes
def save_photo(user_id: str, data_url: str, by: str) -> int:
    """Save a photo sent as a data: URL (the person, or HR for anyone). Returns its version."""
    if by != user_id and not is_hr(by):
        raise PermissionError("Only HR can change someone else's photo.")
    m = re.fullmatch(r"data:(image/[a-z]+);base64,([A-Za-z0-9+/=\s]+)", (data_url or "").strip())
    if not m or m.group(1) not in PHOTO_TYPES:
        raise ValueError("Choose a JPEG, PNG or WebP picture.")
    try:
        raw = base64.b64decode(m.group(2))
    except (binascii.Error, ValueError) as e:
        raise ValueError("That picture could not be read.") from e
    if not raw.startswith(PHOTO_TYPES[m.group(1)]) or (m.group(1) == "image/webp" and raw[8:12] != b"WEBP"):
        raise ValueError("That file is not the picture it says it is.")
    if len(raw) > MAX_PHOTO:
        raise ValueError("That picture is too large: choose a smaller one.")
    version = int(db.utcnow().timestamp())
    with db.engine().begin() as c:
        db.ensure_user(c, user_id)
        data = _load(c, user_id)
        data["photo"] = {"mime": m.group(1), "data": base64.b64encode(raw).decode(), "at": version}
        _write_profile(c, user_id, data, by)
    return version


@_writes
def delete_photo(user_id: str, by: str) -> None:
    if by != user_id and not is_hr(by):
        raise PermissionError("Only HR can change someone else's photo.")
    with db.engine().begin() as c:
        data = _load(c, user_id)
        if data.pop("photo", None) is not None:
            _write_profile(c, user_id, data, by)


def photo(user_id: str) -> tuple[bytes, str] | None:
    """(bytes, mime) of someone's photo, or None."""
    ph = profile(user_id).get("photo")
    if not isinstance(ph, dict) or ph.get("mime") not in PHOTO_TYPES:
        return None
    return base64.b64decode(ph["data"]), ph["mime"]


def name_of(user_id: str, prof: dict | None = None, display: str | None = None) -> str:
    prof = prof if prof is not None else {}
    if prof.get("full_name"):  # the name on the form; an older "preferred name" only when there is none
        return prof["full_name"]
    if prof.get("preferred_name"):
        return prof["preferred_name"]
    if display:
        return display
    local = user_id.split("@")[0].split("+")[-1]
    return " ".join(w.capitalize() for w in re.split(r"[._\-]+", local) if w and not w.isdigit()) or user_id


def people() -> list[dict]:
    """Everyone with an ArmSpace account and a role: id, name, role, manager, profile."""
    return _cached("people", 10, _read_people)


def _read_people() -> list[dict]:
    u, p = db.users, db.crew_profiles
    with db.engine().connect() as c:
        rows = c.execute(select(u.c.id, u.c.role, u.c.display_name, u.c.manager_email, u.c.has_manager, p.c.data)
                         .select_from(u.outerjoin(p, p.c.user_id == u.c.id)).where(u.c.role.is_not(None))).all()
    shared = set(auth.shared_logins())
    out = []
    for r in rows:
        if r.id in shared:  # the team login itself; its people have profiles of their own
            continue
        try:
            prof = json.loads(r.data) if r.data else {}
        except ValueError:
            prof = {}
        out.append({"id": r.id, "name": name_of(r.id, prof, r.display_name), "role": r.role,
                    "manager": r.manager_email if r.has_manager else None, "profile": prof})
    return sorted(out, key=lambda x: x["name"].lower())


# ---------- leave requests ----------
def _row(r) -> dict:
    return {"id": r.id, "user_id": r.user_id, "type": r.leave_type, "start": _iso(r.start_date), "end": _iso(r.end_date),
            "half_day": r.half_day, "days": r.halves / 2, "reason": r.reason or "", "status": r.status,
            "approver": (r.approver or "").split(",")[0] or None,
            "approvers": [x for x in (r.approver or "").split(",") if x], "decided_by": r.decided_by, "decided_at": r.decided_at.isoformat() + "Z" if r.decided_at else None,
            "note": r.note or "", "created_at": r.created_at.isoformat() + "Z" if r.created_at else None}


def requests(user_ids: list[str] | None = None, status: list[str] | None = None, start: date | None = None,
             end: date | None = None, approver: str | None = None) -> list[dict]:
    t = db.leave_requests
    q = select(t)
    if user_ids is not None:
        if not user_ids:
            return []
        q = q.where(t.c.user_id.in_(user_ids))
    if status:
        q = q.where(t.c.status.in_(status))
    if start:
        q = q.where(t.c.end_date >= start)
    if end:
        q = q.where(t.c.start_date <= end)
    if approver:
        q = q.where(t.c.approver == approver)
    with db.engine().connect() as c:
        return [_row(r) for r in c.execute(q.order_by(t.c.start_date.desc(), t.c.created_at.desc()))]


def get_request(req_id: str) -> dict | None:
    t = db.leave_requests
    with db.engine().connect() as c:
        r = c.execute(select(t).where(t.c.id == req_id)).first()
    return _row(r) if r else None


def balances(user_id: str, on: date | None = None, conf: dict | None = None, prof: dict | None = None,
             mine: list[dict] | None = None) -> list[dict]:
    """Per leave type in the leave year containing `on`: quota, used (approved), pending, left (None = no limit).
    mine: their approved and pending requests in that year, when the caller already has them (balances_of)."""
    conf = conf or settings()
    prof = prof if prof is not None else profile(user_id)
    y0, y1 = leave_year(conf, on or today())
    if mine is None:
        mine = requests([user_id], ["approved", "pending"], y0, y1)
    out = []
    for t in conf["leave_types"]:
        quota = (prof.get("leave_quota") or {}).get(t["id"], t["quota"])
        used = sum(r["days"] for r in mine if r["type"] == t["id"] and r["status"] == "approved")
        pending = sum(r["days"] for r in mine if r["type"] == t["id"] and r["status"] == "pending")
        out.append({"id": t["id"], "name": t["name"], "quota": quota, "used": used, "pending": pending,
                    "left": None if quota is None else quota - used - pending, "half_day": t["half_day"]})
    return out


def balances_of(persons: list[dict], on: date | None = None, conf: dict | None = None) -> dict[str, list[dict]]:
    """{id: balances} for many people (dicts with id and profile) from one query instead of one each."""
    conf = conf or settings()
    y0, y1 = leave_year(conf, on or today())
    by = {}
    for r in requests([p["id"] for p in persons], ["approved", "pending"], y0, y1):
        by.setdefault(r["user_id"], []).append(r)
    return {p["id"]: balances(p["id"], on, conf, p["profile"], by.get(p["id"], [])) for p in persons}


def apply(user_id: str, type_id: str, start, end=None, half_day: str | None = None, reason: str = "") -> dict:
    """Send a leave request. Raises ValueError with a readable message when it can't be sent."""
    conf = settings()
    t = leave_type(conf, type_id)
    if not t:
        raise ValueError(f"Choose a leave type: {', '.join(x['name'] for x in conf['leave_types'])}.")
    if not " ".join(str(reason or "").split()):
        raise ValueError("Add a reason for the leave, e.g. 'Fever' or 'Family function'.")
    a = parse_date(start)
    b = parse_date(end) if end else a
    if b < a:
        raise ValueError("The leave ends before it starts.")
    if (b - a).days >= MAX_DAYS:
        raise ValueError("One request can cover at most 3 months.")
    if a < today() - timedelta(days=60):
        raise ValueError("That's more than 60 days ago. Ask HR to add it.")
    half_day = (half_day or "").strip().lower() or None
    if half_day in ("1", "true", "yes", "morning", "first half"):
        half_day = "first"
    if half_day in ("afternoon", "second half"):
        half_day = "second"
    if half_day and half_day not in ("first", "second"):
        raise ValueError("A half day is the first or the second half.")
    if half_day and a != b:
        raise ValueError("A half day is for one day only.")
    if half_day and not t["half_day"]:
        raise ValueError(f"{t['name']} can't be taken as a half day.")
    n = count(a, b, half_day, conf)
    if not n["halves"]:
        raise ValueError("Those days are all weekly offs or holidays, so there's nothing to request.")
    overlap = requests([user_id], ["pending", "approved"], a, b)
    if overlap:
        o = overlap[0]
        raise ValueError(f"You already have {o['status']} leave from {o['start']} to {o['end']} on those days.")
    bal = next(x for x in balances(user_id, a, conf) if x["id"] == t["id"])
    if bal["left"] is not None and n["days"] > bal["left"]:
        raise ValueError(f"That's {n['days']:g} days of {t['name'].lower()}, but only {bal['left']:g} are left "
                         f"this leave year (pending requests included).")
    approvers = approvers_for(user_id)
    req_id = str(uuid.uuid4())
    with db.engine().begin() as c:
        db.ensure_user(c, user_id)
        c.execute(db.leave_requests.insert().values(
            id=req_id, user_id=user_id, leave_type=t["id"], start_date=a, end_date=b, half_day=half_day,
            halves=n["halves"], reason=" ".join(str(reason or "").split())[:1000] or None, status="pending",
            approver=",".join(approvers)[:320] or None, created_at=db.utcnow()))
    return get_request(req_id)


def _mark_days(req: dict, on: bool) -> None:
    a, b = date.fromisoformat(req["start"]), date.fromisoformat(req["end"])
    for d in working_days(a, b):
        summaries.set_leave(req["user_id"], d, d, on)


def decide(by: str, req_id: str, approve: bool, note: str = "") -> dict:
    req = get_request(req_id)
    if not req:
        raise LookupError("That request isn't there any more.")
    if not can_decide(by, req):
        raise PermissionError("Only HR, the reporting manager or the CEO can decide on this request.")
    if req["status"] != "pending":
        raise ValueError(f"This request was already {req['status']}.")
    status = "approved" if approve else "rejected"
    t = db.leave_requests
    with db.engine().begin() as c:  # only the first decision counts: the row must still be pending
        done = c.execute(update(t).where(t.c.id == req_id, t.c.status == "pending").values(
            status=status, decided_by=by, decided_at=db.utcnow(), note=" ".join(str(note or "").split())[:1000] or None))
    req = get_request(req_id)
    if done.rowcount == 0:
        raise ValueError(f"{name_of(req['decided_by']) if req and req.get('decided_by') else 'Someone'} already "
                         f"{'approved' if req and req['status'] == 'approved' else 'decided on'} this request.")
    if approve:
        _mark_days(req, True)  # summaries and EODs skip these days, as with leave marked by hand
    return req


def cancel(by: str, req_id: str) -> dict:
    """The person cancels a pending request, or approved leave that hasn't started; HR cancels any."""
    req = get_request(req_id)
    if not req:
        raise LookupError("That request isn't there any more.")
    hr = is_hr(by)
    if req["user_id"] != by and not hr:
        raise PermissionError("You can only cancel your own leave.")
    if req["status"] not in ("pending", "approved"):
        raise ValueError(f"This request is already {req['status']}.")
    if req["status"] == "approved" and not hr and date.fromisoformat(req["start"]) <= today():
        raise ValueError("This leave has already started. Ask HR to change it.")
    t = db.leave_requests
    with db.engine().begin() as c:
        c.execute(update(t).where(t.c.id == req_id).values(status="cancelled", decided_by=by, decided_at=db.utcnow()))
    if req["status"] == "approved":
        _mark_days(req, False)
    return get_request(req_id)


# ---------- views ----------
def who_is_out(start: date, end: date, viewer: str) -> list[dict]:
    """Approved leave overlapping the range, for everyone; pending too for the viewer's own team (or all, for HR).
    The leave type and reason show only to HR, the approver and the person."""
    hr = is_hr(viewer) or auth.is_leader(viewer)
    team = set(reports_of(viewer))
    names = {p["id"]: p["name"] for p in people()}
    out = []
    for r in requests(None, ["approved", "pending"], start, end):
        mine = r["user_id"] == viewer
        close = hr or r["user_id"] in team or viewer in r.get("approvers", [])
        if r["status"] == "pending" and not (close or mine):
            continue
        out.append({"id": r["id"], "user_id": r["user_id"], "name": names.get(r["user_id"], name_of(r["user_id"])),
                    "start": r["start"], "end": r["end"], "half_day": r["half_day"], "status": r["status"],
                    "days": r["days"], "type": r["type"] if (close or mine) else None,
                    "reason": r["reason"] if (close or mine) else None})
    return sorted(out, key=lambda x: (x["start"], x["name"]))


def directory(viewer: str) -> list[dict]:
    on = today()
    out_today = {o["user_id"]: o for o in who_is_out(on, on, viewer) if o["status"] == "approved"}
    names = {}
    rows = people()
    for p in rows:
        names[p["id"]] = p["name"]
    return [{"id": p["id"], "name": p["name"], "role": p["role"], "photo": photo_version(p["profile"]),
             "manager": p["manager"], "manager_name": names.get(p["manager"]) if p["manager"] else None,
             **{k: p["profile"].get(k) for k in DIRECTORY_KEYS},
             "away": bool(out_today.get(p["id"])), "away_half": (out_today.get(p["id"]) or {}).get("half_day")}
            for p in rows]


def fields(hr: bool = True) -> dict:
    """The profile's sections and fields for a page; the separation ones only for HR."""
    return {"sections": [{"id": s, "label": label} for s, label in SECTIONS if hr or s != "exit"],
            "asset_types": ASSET_TYPES, "asset_conditions": ASSET_CONDITIONS, "relations": RELATIONS,
            "training_modes": TRAINING_MODES, "training_fees": TRAINING_FEES,
            "fields": [{"key": k, "label": label, "section": sec, "kind": kind, "hr_only": k in HR_KEYS}
                       for k, label, sec, kind in SELF_FIELDS + HR_FIELDS if hr or k not in EXIT_KEYS]}


def me(user_id: str) -> dict:
    conf = settings()
    prof = profile(user_id)
    approvers = approvers_for(user_id)
    manager = manager_of(user_id)
    names = {p["id"]: p["name"] for p in people()}
    mine = requests([user_id])
    pending_for_me = waiting_for(user_id)
    hr = is_hr(user_id)
    return {
        "user_id": user_id, "name": name_of(user_id, prof, _display(user_id)), "role": _cached(("role", user_id), 20, lambda: auth.get_role(user_id)),
        "photo": photo_version(prof),
        "profile": public(prof, hr), **fields(hr), "settings": conf, "weekdays": WEEKDAYS,
        "balances": balances(user_id, conf=conf, prof=prof), "year": [_iso(d) for d in leave_year(conf, today())],
        "requests": mine, "approvers": approvers, "approver": approvers[0] if approvers else None,
        "approver_name": and_list([names.get(x, x) for x in approvers]) or None,
        "manager": manager, "manager_name": names.get(manager, manager) if manager else None,
        "is_hr": hr, "is_manager": bool(reports_of(user_id)) or bool(pending_for_me),
        "pending_for_me": len(pending_for_me), "names": names,
    }


def summary(user_id: str) -> dict:
    """The Home strip and the sidebar badge: leave left, next holiday, out today, requests waiting."""
    conf = settings()
    on = today()
    own = profile(user_id)
    mine = requests([user_id], ["approved", "pending"])  # one query for their balances, pending and next leave
    y0, y1 = leave_year(conf, on)
    bal = balances(user_id, on, conf, own, [r for r in mine if r["end"] >= y0.isoformat() and r["start"] <= y1.isoformat()])
    nxt = company_holidays.get(on, on + timedelta(days=366))
    out_today = [o for o in who_is_out(on, on, user_id) if o["status"] == "approved"]
    pending_for_me = waiting_for(user_id)
    mine_pending = [r for r in mine if r["status"] == "pending"]
    soon = (on + timedelta(days=60)).isoformat()
    upcoming = sorted((r for r in mine if r["status"] == "approved" and on.isoformat() < r["start"] <= soon),
                      key=lambda r: r["start"], reverse=True)
    return {
        "balances": [{"name": b["name"], "left": b["left"]} for b in bal if b["quota"] is not None],
        "next_holiday": {"date": nxt[0]["date"].isoformat(), "name": nxt[0]["name"]} if nxt else None,
        "out_today": [{"name": o["name"], "half_day": o["half_day"]} for o in out_today if o["user_id"] != user_id],
        "on_leave_today": any(o["user_id"] == user_id for o in out_today),
        "pending_for_me": len(pending_for_me), "my_pending": len(mine_pending),
        "is_hr": is_hr(user_id), "is_manager": bool(reports_of(user_id)) or bool(pending_for_me),
        "name": name_of(user_id, own, _display(user_id)),
        "photo": photo_version(own),
        "next_leave": {"start": upcoming[-1]["start"], "end": upcoming[-1]["end"]} if upcoming else None,
    }


def team(user_id: str) -> dict:
    """For managers and HR: requests waiting for them, their team's requests waiting for HR (all a manager sees of
    pending leave), recently decided ones, and their people's balances."""
    hr = is_hr(user_id)
    everyone = people()
    names = {p["id"]: p["name"] for p in everyone}
    mine = set(reports_of(user_id))
    waiting = waiting_for(user_id)
    recent = [r for r in requests(None, ["approved", "rejected", "cancelled"], today() - timedelta(days=60))
              if r["user_id"] != user_id and (r["user_id"] in mine or user_id in r.get("approvers", []) or r.get("decided_by") == user_id)]
    conf = settings()
    members = [p for p in everyone if p["id"] in mine]
    deciding = {r["id"] for r in waiting}
    with_hr = [r for r in requests(sorted(mine), ["pending"]) if r["id"] not in deciding] if mine else []
    for r in waiting + recent + with_hr:
        r["name"] = names.get(r["user_id"], name_of(r["user_id"]))
    bal = balances_of(members, conf=conf)
    return {"waiting": sorted(waiting, key=lambda r: r["start"]), "with_hr": sorted(with_hr, key=lambda r: r["start"]),
            "recent": recent[:40], "is_hr": hr,
            "members": [{"id": p["id"], "name": p["name"], "role": p["role"], "balances": bal[p["id"]]} for p in members]}


def admin_people() -> list[dict]:
    conf = settings()
    everyone = people()
    bal = balances_of(everyone, conf=conf)
    return [{**p, "profile": public(p["profile"]), "photo": photo_version(p["profile"]), "balances": bal[p["id"]]}
            for p in everyone]


def report_csv(year_of: date | None = None) -> str:
    """Every person's leave in a leave year: one row per person, quota / used / pending per type."""
    conf = settings()
    on = year_of or today()
    y0, y1 = leave_year(conf, on)
    out = io.StringIO()
    w = csv.writer(out)
    head = ["Name", "Email", "Employee ID", "Department", "Role"]
    for t in conf["leave_types"]:
        head += [f"{t['name']} quota", f"{t['name']} used", f"{t['name']} pending"]
    w.writerow([f"Leave year {y0:%d %b %Y} to {y1:%d %b %Y}"])
    w.writerow(head)
    everyone = people()
    bal = balances_of(everyone, on, conf)  # the asked-for year (admin_people's are this year's)
    for p in everyone:
        row = [p["name"], p["id"], p["profile"].get("employee_id", ""), p["profile"].get("department", ""), p["role"]]
        for b in bal[p["id"]]:
            row += ["no limit" if b["quota"] is None else b["quota"], b["used"], b["pending"]]
        w.writerow(row)
    return out.getvalue()


# ---------- the assistant's tools ----------
def crew_tools(user_id: str) -> list:
    from langchain_core.tools import tool

    @tool
    def leave_balance() -> dict:
        """The user's leave balance this leave year (per leave type: yearly quota, used, pending, left; left None =
        no limit), their pending and upcoming leave requests, and who can approve them (HR, their reporting manager
        and the CEO; any one of them is enough)."""
        conf = settings()
        on = today()
        names = {p["id"]: p["name"] for p in people()}
        approvers = approvers_for(user_id)
        return {"balances": balances(user_id, on, conf), "leave_year": [_iso(d) for d in leave_year(conf, on)],
                "requests": [r for r in requests([user_id]) if r["status"] == "pending" or r["end"] >= on.isoformat()],
                "approvers (any one can approve)": [names.get(x, x) for x in approvers]}

    @tool
    def who_is_out_of_office(start: str, end: str | None = None) -> list[dict]:
        """Who is on leave (approved; pending too for the user's own team) on a day or between two days.

        Args:
            start: First day, e.g. 'today', '2026-12-29', '29 dec'.
            end: Last day (inclusive). Omit for one day.
        """
        a = parse_date(start)
        b = parse_date(end) if end else a
        return who_is_out(min(a, b), max(a, b), user_id)

    @tool
    def request_leave(leave_type: str, start: str, reason: str, end: str | None = None,
                      half_day: str | None = None) -> str:
        """Send a leave request for approval to HR, the user's reporting manager and the CEO (any one approves). The user sees the request
        and confirms it before it is sent. When it is approved, the days are marked as leave automatically.

        Args:
            leave_type: One of the company's leave types, e.g. 'casual', 'sick', 'earned', 'religious' (see
                leave_balance for the list).
            start: First day of leave, e.g. '2026-12-29', 'tomorrow'.
            end: Last day of leave (inclusive). Omit for one day.
            half_day: 'first' or 'second' half, for a one-day half-day request. Omit for full days.
            reason: Required. A short reason in the user's words, e.g. 'Fever', 'Family function'. If they
                haven't given one, ask before calling.
        """
        try:
            r = apply(user_id, leave_type, start, end, half_day, reason)
        except ValueError as e:
            return f"Not sent: {e}"
        names = {p["id"]: p["name"] for p in people()}
        kind = type_name(r["type"])
        who = and_list([names.get(x, x) for x in r["approvers"]], "or") or "HR"
        return (f"Sent: {r['days']:g} day(s) of {kind} from {r['start']} to {r['end']}, waiting for {who} to approve "
                f"(any one of them is enough). The user can follow it in Crew, under Leave.")

    return [leave_balance, who_is_out_of_office, request_leave]


REQUEST_TOOL = "request_leave"


def preview(user_id: str, args: dict) -> list[dict]:
    """The approval card for request_leave: the request as it will be sent, with the working days it takes."""
    conf = settings()
    t = leave_type(conf, args.get("leave_type") or "")
    fields_ = {"leave_type": t["name"] if t else args.get("leave_type")}
    try:
        a = parse_date(args.get("start"))
        b = parse_date(args.get("end")) if args.get("end") else a
        n = count(a, b, args.get("half_day"), conf)
        fields_["from"] = f"{a:%a %d %b %Y}"
        fields_["to"] = f"{b:%a %d %b %Y}"
        fields_["working_days"] = f"{n['days']:g}" + (f" ({args['half_day']} half)" if args.get("half_day") else "")
        if n["skipped"]:
            fields_["not_counted"] = ", ".join(f"{date.fromisoformat(s['date']):%d %b} ({s['why']})" for s in n["skipped"])
    except (ValueError, TypeError):
        fields_["from"], fields_["to"] = args.get("start"), args.get("end") or args.get("start")
    names = {p["id"]: p["name"] for p in people()}
    fields_["sent_to"] = (and_list([names.get(x, x) for x in approvers_for(user_id)]) or "HR") + " (any one can approve)"
    if args.get("reason"):
        fields_["reason"] = args["reason"]
    return [{"tool": "CREW_SEND_LEAVE_REQUEST", "arguments": fields_}]


# ---------- pop-up notices at sign-in ----------
def notices(user_id: str) -> list[dict]:
    """Friendly notes for when the person opens ArmSpace, each with a stable key so it shows once:
    - for a manager: someone in their team asked for leave (pending with HR), or is on leave today or will be in
      the next 3 days (approved);
    - for an approver (or HR): leave requests waiting for them, and requests another approver decided (last 7 days);
    - for the person: their own requests approved or declined in the last 7 days."""
    on = today()
    names = {p["id"]: p["name"] for p in people()}
    conf = settings()
    out = []
    team = reports_of(user_id)
    for r in sorted(requests(team, ["approved"], on, on + timedelta(days=3)), key=lambda r: r["start"]):
        who = names.get(r["user_id"], name_of(r["user_id"]))
        a, b = date.fromisoformat(r["start"]), date.fromisoformat(r["end"])
        now = a <= on
        if now:
            text = (f"{who} is away for the {r['half_day']} half today." if r["half_day"] else
                    f"{who} is on leave today" + (f", back on {back_on(b):%a %d %b}." if b > on else ", back tomorrow."
                                                if working_days(on + timedelta(days=1), on + timedelta(days=1)) else "."))
        else:
            when = f"{a:%a %d %b}" if a == b else f"{a:%a %d %b} to {b:%a %d %b}"
            text = f"{who} will be on leave {'on' if a == b else 'from'} {when}" + (f" ({r['half_day']} half)." if r["half_day"] else ".")
        out.append({"key": f"away:{r['id']}:{'now' if now else 'soon'}", "kind": "away", "name": who, "text": text,
                    "tab": "calendar"})
    waiting = waiting_for(user_id)
    deciding = {r["id"] for r in waiting}
    for r in sorted(requests(team, ["pending"]) if team else [], key=lambda r: r["start"]):
        if r["id"] in deciding:
            continue
        who = names.get(r["user_id"], name_of(r["user_id"]))
        kind = (leave_type(conf, r["type"]) or {}).get("name", r["type"]).lower()
        out.append({"key": f"asked:{r['id']}", "kind": "asked", "name": who,
                    "text": f"{who} applied for {r['days']:g} {'day' if r['days'] == 1 else 'days'} of {kind} "
                            f"({span_text(r)}). HR will review it; nothing for you to do.", "tab": "team"})
    for r in waiting:
        who = names.get(r["user_id"], name_of(r["user_id"]))
        kind = (leave_type(conf, r["type"]) or {}).get("name", r["type"]).lower()
        out.append({"key": f"wait:{r['id']}", "kind": "wait", "name": who,
                    "text": f"{who} asked for {r['days']:g} {'day' if r['days'] == 1 else 'days'} of {kind} "
                            f"({span_text(r)}). It's waiting for your approval.", "tab": "team"})
    since = db.utcnow() - timedelta(days=7)
    for r in requests(None, ["approved", "rejected"], on - timedelta(days=60)):
        if (r["user_id"] == user_id or user_id not in r.get("approvers", []) or r["decided_by"] == user_id
                or not r["decided_at"] or datetime.fromisoformat(r["decided_at"].rstrip("Z")) < since):
            continue
        who = names.get(r["user_id"], name_of(r["user_id"]))
        by = names.get(r["decided_by"], r["decided_by"] or "Someone")
        verb = "approved" if r["status"] == "approved" else "declined"
        out.append({"key": f"decided:{r['id']}", "kind": r["status"], "name": by,
                    "text": f"{by} {verb} {who}’s leave ({span_text(r)}).", "tab": "team"})
    for r in requests([user_id], ["approved", "rejected"]):
        if not r["decided_at"] or datetime.fromisoformat(r["decided_at"].rstrip("Z")) < since:
            continue
        by = names.get(r["decided_by"], r["decided_by"] or "HR")
        verb = "approved" if r["status"] == "approved" else "declined"
        text = f"Your leave ({span_text(r)}) was {verb} by {by}" + (f": “{r['note']}”" if r["note"] else ".")
        out.append({"key": f"done:{r['id']}", "kind": r["status"], "name": by, "text": text, "tab": "leave"})
    with db.engine().connect() as c:
        posts = _get_setting(c, "announcements", []) or []
    week = (db.utcnow() - timedelta(days=7)).isoformat()
    for a in posts:
        if a["by"] != user_id and a["posted_at"] >= week and (not a.get("until") or a["until"] >= on.isoformat()):
            out.append({"key": f"ann:{a['id']}", "kind": "announce", "name": a["by_name"], "text": a["title"],
                        "tab": "home", "at": a["posted_at"]})
    return out


def and_list(items: list[str], word: str = "and") -> str:
    """["a", "b", "c"] -> "a, b and c"."""
    items = [x for x in items if x]
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} {word} {items[-1]}" if items else ""


def back_on(last: date) -> date:
    """The first working day after a leave that ends on `last`."""
    ahead = working_days(last + timedelta(days=1), last + timedelta(days=21))
    return ahead[0] if ahead else last + timedelta(days=1)


def span_text(r: dict) -> str:
    a, b = date.fromisoformat(r["start"]), date.fromisoformat(r["end"])
    if a == b:
        return f"{a:%a %d %b}" + (f", {r['half_day']} half" if r.get("half_day") else "")
    return f"{a:%a %d %b} to {b:%a %d %b}"
