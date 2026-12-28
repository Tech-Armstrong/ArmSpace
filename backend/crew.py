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
import csv
import io
import json
import re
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
    ("preferred_name", "Preferred name", "personal", "text"),
    ("date_of_birth", "Date of birth", "personal", "date"),
    ("gender", "Gender", "personal", "select:Female|Male|Other|Prefer not to say"),
    ("blood_group", "Blood group", "personal", "select:A+|A-|B+|B-|AB+|AB-|O+|O-"),
    ("marital_status", "Marital status", "personal", "select:Single|Married|Other"),
    ("phone", "Mobile number", "contact", "phone"),
    ("personal_email", "Personal email", "contact", "email"),
    ("current_address", "Current address", "contact", "long"),
    ("permanent_address", "Permanent address", "contact", "long"),
    ("emergency_name", "Contact name", "emergency", "text"),
    ("emergency_relation", "Relationship", "emergency", "text"),
    ("emergency_phone", "Contact number", "emergency", "phone"),
    ("education_level", "Highest qualification", "education",
     "select:10th|12th|Diploma|Bachelor's degree|Master's degree|Doctorate|Other"),
    ("education_degree", "Degree / course", "education", "text"),
    ("education_institution", "College / university", "education", "text"),
    ("education_year", "Year of passing", "education", "text"),
    ("education_score", "Grade / percentage", "education", "text"),
    ("certifications", "Certifications", "education", "long"),
    ("insurance_provider", "Insurance provider", "insurance", "text"),
    ("insurance_policy", "Policy number", "insurance", "text"),
    ("insurance_sum", "Sum insured", "insurance", "text"),
    ("insurance_valid_till", "Valid till", "insurance", "date"),
    ("insurance_nominee", "Nominee", "insurance", "text"),
    ("insurance_nominee_relation", "Nominee's relationship", "insurance", "text"),
    ("pan", "PAN", "bank", "secret"),
    ("aadhaar", "Aadhaar number", "bank", "secret"),
    ("bank_name", "Bank name", "bank", "text"),
    ("bank_account", "Account number", "bank", "secret"),
    ("bank_ifsc", "IFSC code", "bank", "text"),
]
HR_FIELDS = [
    ("employee_id", "Employee ID", "job", "text"),
    ("designation", "Designation", "job", "text"),
    ("department", "Department", "job", "text"),
    ("date_of_joining", "Date of joining", "job", "date"),
    ("work_location", "Work location", "job", "text"),
    ("employment_type", "Employment type", "job", "select:Full-time|Part-time|Intern|Contract|Consultant"),
]
SECTIONS = [("personal", "Personal"), ("contact", "Contact"), ("emergency", "Emergency contact"),
            ("education", "Education"), ("insurance", "Insurance"), ("job", "Job"), ("bank", "Bank and ID")]
SELF_KEYS = {k for k, *_ in SELF_FIELDS}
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
def is_hr(user_id: str | None) -> bool:
    return bool(user_id) and auth.get_role(user_id) == HR_ROLE


def hr_people() -> list[str]:
    with db.engine().connect() as c:
        return [r.id for r in c.execute(select(db.users.c.id).where(db.users.c.role == HR_ROLE).order_by(db.users.c.id))]


def manager_of(user_id: str) -> str | None:
    """The person's reporting manager (the one who gets their EOD), if they have one."""
    m = auth.get_manager(user_id)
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
    with db.engine().connect() as c:
        # "== True", not ".is_(True)": SQL Server has no "IS 1".
        return [r.id for r in c.execute(select(u.c.id).where(u.c.has_manager == True, u.c.manager_email == user_id))]  # noqa: E712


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
    t = db.crew_settings
    with db.engine().connect() as c:
        rows = {r.key: r.value for r in c.execute(select(t))}
    out = {}
    for key, default in DEFAULTS.items():
        try:
            out[key] = json.loads(rows[key]) if key in rows else json.loads(json.dumps(default))
        except ValueError:
            out[key] = default
    return out


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40] or "leave"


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
    with db.engine().connect() as c:
        return _load(c, user_id)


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
    if key == "education_year":
        if not re.fullmatch(r"(19[5-9]\d|20\d\d)", v):
            raise ValueError("Year of passing: a year, like 2019.")
    if key == "bank_account" and not re.fullmatch(r"\d{6,20}", v.replace(" ", "")):
        raise ValueError("Account number: digits only.")
    return v


def _label(key: str) -> str:
    return next((label for k, label, *_ in SELF_FIELDS + HR_FIELDS if k == key), key)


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
            if key not in allowed:
                if key in HR_KEYS:
                    raise PermissionError(f"{_label(key)} is kept by HR.")
                continue
            v = _clean_value(key, value)
            if v is None:
                data.pop(key, None)
            else:
                data[key] = v
        payload = json.dumps(data, ensure_ascii=False)
        t = db.crew_profiles
        if c.execute(select(t.c.user_id).where(t.c.user_id == user_id)).first():
            c.execute(update(t).where(t.c.user_id == user_id).values(data=payload, updated_at=db.utcnow(), updated_by=by))
        else:
            c.execute(t.insert().values(user_id=user_id, data=payload, updated_at=db.utcnow(), updated_by=by))
    if data.get("full_name") and "full_name" in (changes or {}):
        auth.set_display_name(user_id, data["full_name"])  # the name on their EODs and emails, too
    return data


def name_of(user_id: str, prof: dict | None = None, display: str | None = None) -> str:
    prof = prof if prof is not None else {}
    if prof.get("preferred_name"):
        return prof["preferred_name"]
    if prof.get("full_name"):
        return prof["full_name"]
    if display:
        return display
    local = user_id.split("@")[0].split("+")[-1]
    return " ".join(w.capitalize() for w in re.split(r"[._\-]+", local) if w and not w.isdigit()) or user_id


def people() -> list[dict]:
    """Everyone with an ArmSpace account and a role: id, name, role, manager, profile."""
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


def balances(user_id: str, on: date | None = None, conf: dict | None = None, prof: dict | None = None) -> list[dict]:
    """Per leave type in the leave year containing `on`: quota, used (approved), pending, left (None = no limit)."""
    conf = conf or settings()
    prof = prof if prof is not None else profile(user_id)
    y0, y1 = leave_year(conf, on or today())
    mine = requests([user_id], ["approved", "pending"], y0, y1)
    out = []
    for t in conf["leave_types"]:
        quota = (prof.get("leave_quota") or {}).get(t["id"], t["quota"])
        used = sum(r["days"] for r in mine if r["type"] == t["id"] and r["status"] == "approved")
        pending = sum(r["days"] for r in mine if r["type"] == t["id"] and r["status"] == "pending")
        out.append({"id": t["id"], "name": t["name"], "quota": quota, "used": used, "pending": pending,
                    "left": None if quota is None else quota - used - pending, "half_day": t["half_day"]})
    return out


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
    return [{"id": p["id"], "name": p["name"], "role": p["role"],
             "manager": p["manager"], "manager_name": names.get(p["manager"]) if p["manager"] else None,
             **{k: p["profile"].get(k) for k in DIRECTORY_KEYS},
             "away": bool(out_today.get(p["id"])), "away_half": (out_today.get(p["id"]) or {}).get("half_day")}
            for p in rows]


def fields() -> dict:
    return {"sections": [{"id": s, "label": label} for s, label in SECTIONS],
            "fields": [{"key": k, "label": label, "section": sec, "kind": kind, "hr_only": k in HR_KEYS}
                       for k, label, sec, kind in SELF_FIELDS + HR_FIELDS]}


def me(user_id: str) -> dict:
    conf = settings()
    prof = profile(user_id)
    approvers = approvers_for(user_id)
    manager = manager_of(user_id)
    names = {p["id"]: p["name"] for p in people()}
    mine = requests([user_id])
    pending_for_me = waiting_for(user_id)
    return {
        "user_id": user_id, "name": name_of(user_id, prof, auth.get_display_name(user_id)), "role": auth.get_role(user_id),
        "profile": prof, **fields(), "settings": conf, "weekdays": WEEKDAYS,
        "balances": balances(user_id, conf=conf, prof=prof), "year": [_iso(d) for d in leave_year(conf, today())],
        "requests": mine, "approvers": approvers, "approver": approvers[0] if approvers else None,
        "approver_name": and_list([names.get(x, x) for x in approvers]) or None,
        "manager": manager, "manager_name": names.get(manager, manager) if manager else None,
        "is_hr": is_hr(user_id), "is_manager": bool(reports_of(user_id)) or bool(pending_for_me),
        "pending_for_me": len(pending_for_me), "names": names,
    }


def summary(user_id: str) -> dict:
    """The Home strip and the sidebar badge: leave left, next holiday, out today, requests waiting."""
    conf = settings()
    on = today()
    bal = balances(user_id, on, conf)
    nxt = company_holidays.get(on, on + timedelta(days=366))
    out_today = [o for o in who_is_out(on, on, user_id) if o["status"] == "approved"]
    pending_for_me = waiting_for(user_id)
    mine_pending = requests([user_id], ["pending"])
    upcoming = [r for r in requests([user_id], ["approved"], on, on + timedelta(days=60)) if r["start"] > on.isoformat()]
    return {
        "balances": [{"name": b["name"], "left": b["left"]} for b in bal if b["quota"] is not None],
        "next_holiday": {"date": nxt[0]["date"].isoformat(), "name": nxt[0]["name"]} if nxt else None,
        "out_today": [{"name": o["name"], "half_day": o["half_day"]} for o in out_today if o["user_id"] != user_id],
        "on_leave_today": any(o["user_id"] == user_id for o in out_today),
        "pending_for_me": len(pending_for_me), "my_pending": len(mine_pending),
        "is_hr": is_hr(user_id), "is_manager": bool(reports_of(user_id)) or bool(pending_for_me),
        "name": name_of(user_id, profile(user_id), auth.get_display_name(user_id)),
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
    return {"waiting": sorted(waiting, key=lambda r: r["start"]), "with_hr": sorted(with_hr, key=lambda r: r["start"]),
            "recent": recent[:40], "is_hr": hr,
            "members": [{"id": p["id"], "name": p["name"], "role": p["role"],
                         "balances": balances(p["id"], conf=conf, prof=p["profile"])} for p in members]}


def admin_people() -> list[dict]:
    conf = settings()
    return [{**p, "balances": balances(p["id"], conf=conf, prof=p["profile"])} for p in people()]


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
    for p in admin_people():
        row = [p["name"], p["id"], p["profile"].get("employee_id", ""), p["profile"].get("department", ""), p["role"]]
        for b in balances(p["id"], on, conf, p["profile"]):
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
