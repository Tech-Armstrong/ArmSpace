"""Client Tracker: each user's follow-up & review tracker, stored in the database (one JSON document per user).

The tracker page (frontend/public/tracker/index.html, from the standalone Client-Tracker project) loads the signed-in
user's document from GET /api/tracker and saves the whole document with PUT /api/tracker after every change.
Users only ever reach their own document: the user id comes from the sign-in cookie, never from the request.

`rev` goes up by one on every save. A save must name the rev it started from; if another tab or device saved in
between, the save is refused (409) and the page reloads the newer data instead of silently overwriting it.

Bring in an existing export (e.g. Client-Tracker/data/tracker-data.json):
- in the app: Client Tracker -> "Restore backup" (goes into the signed-in user's own tracker), or
- from the backend:  python backend/tracker.py import ashish@armstrong-cap.com "D:/Projects/Client-Tracker/data/tracker-data.json"
"""
import json
from datetime import datetime, time, timedelta, timezone

from sqlalchemy import select

import db

COLLECTIONS = ["clients", "details", "interactions", "meetings", "reminders", "references"]
MAX_BYTES = 8 * 1024 * 1024


class Conflict(Exception):
    def __init__(self, current: dict):
        super().__init__("The tracker was changed in another tab or device.")
        self.current = current


def _clean(data) -> dict:
    if not isinstance(data, dict):
        raise ValueError("The tracker data must be a JSON object.")
    out = {k: v for k, v in data.items() if k not in COLLECTIONS}
    for c in COLLECTIONS:
        v = data.get(c)
        if v is not None and not isinstance(v, list):
            raise ValueError(f"'{c}' must be a list.")
        out[c] = v or []
    if len(json.dumps(out, ensure_ascii=False).encode()) > MAX_BYTES:
        raise ValueError("The tracker is larger than 8 MB.")
    return out


def get(user_id: str) -> dict:
    t = db.tracker_data
    with db.engine().connect() as c:
        row = c.execute(select(t.c.data, t.c.rev, t.c.updated_at).where(t.c.user_id == user_id)).first()
    if not row:
        return {"data": {c: [] for c in COLLECTIONS}, "rev": 0, "updated_at": None}
    return {"data": json.loads(row.data), "rev": row.rev, "updated_at": row.updated_at.isoformat() + "Z"}


def _local_day(stamp) -> str:
    """An ISO time the page saved (UTC, e.g. closedAt) as the IST date, "" if there is none."""
    from datetime_tools import TZ

    try:
        return datetime.fromisoformat(str(stamp).replace("Z", "+00:00")).astimezone(TZ).date().isoformat()
    except ValueError:
        return ""


def day_activity(user_id: str, first: str, last: str) -> dict:
    """What the RM did in their Client Tracker between two dates (YYYY-MM-DD, both included), for the EOD:
    {items: [{kind, client, ...}], calendar: {calendarId: tracker meeting}}.
    items: conversations logged, meetings marked done, reminders marked done (not the ones the page closed because
    Google said so: those come from Google itself), references recorded, portfolio reviews done.
    calendar: tracker meetings made from Google Calendar entries, so the EOD can join them to the calendar meeting
    (and leave out a meeting cancelled here)."""
    data = get(user_id)["data"]
    on = lambda d: bool(d) and first <= str(d)[:10] <= last  # noqa: E731
    items = []
    for r in data.get("interactions") or []:
        # a Granola meeting the tracker logged by itself is already in the EOD as that meeting
        if on(r.get("date")) and not r.get("granolaId"):
            items.append({"kind": "conversation logged", "client": r.get("client"), "date": r.get("date"),
                          "mode": r.get("mode"), "outcome": r.get("outcome"), "discussed": r.get("discussion"),
                          "next_step": r.get("nextStep"), "follow_up_date": r.get("followUp")})
    calendar = {}
    for m in data.get("meetings") or []:
        if m.get("calendarId"):
            calendar[m["calendarId"]] = {k: m.get(k) for k in ("client", "type", "mode", "agenda", "status")}
        if (m.get("status") or "Scheduled") == "Done" and on(m.get("date")):
            items.append({"kind": "meeting done", "client": m.get("client"), "date": m.get("date"),
                          "time": m.get("time"), "type": m.get("type"), "mode": m.get("mode"),
                          "agenda": m.get("agenda"), "calendar_id": m.get("calendarId")})
    for r in data.get("reminders") or []:
        if (r.get("status") == "Done" and on(_local_day(r.get("closedAt")))
                and r.get("note") != "Done or removed in Google"):
            items.append({"kind": "reminder done", "client": r.get("client"), "task": r.get("task"),
                          "source": r.get("source") or "Client Tracker"})
    for r in data.get("references") or []:
        if on(r.get("date")):
            items.append({"kind": "reference recorded", "client": r.get("client"), "referred": r.get("referredName"),
                          "status": r.get("status"), "count": r.get("count"), "note": r.get("note")})
    for r in data.get("details") or []:
        if on(r.get("lastReview")):
            items.append({"kind": "portfolio review done", "client": r.get("client")})
    try:
        items += day_updates(user_id, first, last)
    except Exception:  # noqa: BLE001 - the rest of the tracker still goes into the EOD
        pass
    return {"items": [{k: v for k, v in i.items() if v not in (None, "")} for i in items], "calendar": calendar}


# ---------- what changed in a save (for the EOD) ----------
FIGURES = {"aum": "AUM", "sip": "SIP", "addSip": "additional SIP"}
LABELS = {"stage": "stage", "priority": "priority"}


def _by_id(items, key="id") -> dict:
    out = {}
    for i in items or []:
        if isinstance(i, dict):
            k = i.get(key) or i.get("client")
            if k:
                out[str(k)] = i
    return out


def _from_google(item: dict) -> bool:
    """Made or changed by the Google Calendar sync in the page (or the old Google Tasks one), not by the RM."""
    return bool(item.get("calendarId")) or str(item.get("source") or "").lower().startswith("google")


def changes(old: dict, new: dict) -> list[dict]:
    """The RM's own changes between two saves: [{kind, client, detail}]. Conversations, references, reviews and
    meetings or reminders marked done are left out here: day_activity reads those from the data by their date."""
    out = []

    def add(kind, client, **detail):
        out.append({"kind": kind, "client": client, "detail": {k: v for k, v in detail.items() if v not in (None, "")}})

    # the client list: new clients and prospects
    before = _by_id(old.get("clients"))
    added = set()
    for k, c in _by_id(new.get("clients")).items():
        if k not in before:
            added.add(c.get("client"))
            add("prospect added" if c.get("prospect") else "client added", c.get("client"))
    # a client's details: onboarding, AUM / SIP, stage and priority
    before = _by_id(old.get("details"), "client")
    for k, d in _by_id(new.get("details"), "client").items():
        b = before.get(k) or {}
        client = d.get("client") or k
        if (d.get("onboarded") and not b.get("onboarded")) or (b.get("category") == "prospect" and d.get("category") == "existing"):
            add("prospect onboarded", client, onboarded=d.get("onboarded"))
        if d.get("category") == "prospect" and not b and client not in added:
            add("prospect added", client)
        figures = {FIGURES[f]: [b.get(f) or 0, d.get(f) or 0] for f in FIGURES
                   if b and str(b.get(f) or 0) != str(d.get(f) or 0)}
        if figures:
            add("client figures updated", client, changed=figures)
        labels = {LABELS[f]: [b.get(f) or "", d.get(f) or ""] for f in LABELS if b and (b.get(f) or "") != (d.get(f) or "")}
        if labels:
            add("client details updated", client, changed=labels)
    # meetings the RM scheduled, moved or cancelled (Calendar's own are already in the EOD as calendar meetings)
    before = _by_id(old.get("meetings"))
    for k, m in _by_id(new.get("meetings")).items():
        if _from_google(m):
            continue
        b = before.get(k)
        when = dict(date=m.get("date"), time=m.get("time"), type=m.get("type"), mode=m.get("mode"), agenda=m.get("agenda"))
        if b is None:
            if (m.get("status") or "Scheduled") == "Scheduled":
                add("meeting scheduled", m.get("client"), **when)
        elif m.get("status") == "Cancelled" and b.get("status") != "Cancelled":
            add("meeting cancelled", m.get("client"), date=m.get("date"), type=m.get("type"))
        elif (m.get("status") or "Scheduled") == "Scheduled" and (b.get("date"), b.get("time")) != (m.get("date"), m.get("time")):
            add("meeting rescheduled", m.get("client"), was=f"{b.get('date') or ''} {b.get('time') or ''}".strip(), **when)
    # follow-up reminders the RM set or moved
    before = _by_id(old.get("reminders"))
    for k, r in _by_id(new.get("reminders")).items():
        if _from_google(r) or r.get("status") == "Done":
            continue
        b = before.get(k)
        if b is None:
            add("follow-up set", r.get("client"), date=r.get("date"), task=r.get("task"))
        elif b.get("date") != r.get("date"):
            add("follow-up moved", r.get("client"), date=r.get("date"), was=b.get("date"), task=r.get("task"))
    return out


def _record(c, user_id: str, events: list[dict]) -> None:
    now = db.utcnow()
    for e in events[:200]:  # an import or restore is not a day's work: see put()
        c.execute(db.tracker_events.insert().values(
            user_id=user_id, at=now, kind=e["kind"][:40], client=(str(e["client"])[:255] if e.get("client") else None),
            detail=json.dumps(e["detail"], ensure_ascii=False, default=str) if e["detail"] else None))


def day_updates(user_id: str, first: str, last: str) -> list[dict]:
    """The RM's tracker changes on those IST days: [{kind, client, ...detail, logged_at}], oldest first. The same change
    made twice (e.g. a figure edited and edited again) is kept once, with its last value."""
    from datetime_tools import TZ

    lo = datetime.combine(datetime.fromisoformat(first).date(), time.min, TZ).astimezone(timezone.utc).replace(tzinfo=None)
    hi = datetime.combine(datetime.fromisoformat(last).date() + timedelta(days=1), time.min, TZ) \
        .astimezone(timezone.utc).replace(tzinfo=None)
    t = db.tracker_events
    with db.engine().connect() as c:
        rows = c.execute(select(t.c.at, t.c.kind, t.c.client, t.c.detail).where(
            t.c.user_id == user_id, t.c.at >= lo, t.c.at < hi).order_by(t.c.at)).all()
    out = {}
    for r in rows:
        try:
            detail = json.loads(r.detail) if r.detail else {}
        except ValueError:
            detail = {}
        when = r.at.replace(tzinfo=timezone.utc).astimezone(TZ).strftime("%H:%M")
        key = (r.kind, r.client, json.dumps(detail.get("task") or detail.get("type") or ""))
        if key in out and "changed" in detail:  # first value from the earliest change, last from the latest
            for f, (_, now) in detail["changed"].items():
                out[key]["changed"][f] = [out[key]["changed"].get(f, [None])[0], now]
            continue
        out[key] = {"kind": r.kind, "client": r.client, **detail, "logged_at": when}
    return list(out.values())


def put(user_id: str, data, rev: int | None) -> dict:
    """Save the whole document. `rev` = the rev the page loaded (None = overwrite, used by the import command)."""
    data = _clean(data)
    t = db.tracker_data
    with db.engine().begin() as c:
        db.ensure_user(c, user_id)
        row = c.execute(select(t.c.rev, t.c.data).where(t.c.user_id == user_id)).first()
        current = row.rev if row else 0
        if rev is not None and rev != current:
            raise Conflict(get(user_id))
        if row and rev is not None:  # a save from the page (not the import command): note what the RM changed
            try:
                events = changes(json.loads(row.data), data)
            except (ValueError, TypeError, AttributeError):
                events = []
            if len(events) <= 50:  # more at once is a restore or import, not the day's work
                _record(c, user_id, events)
        values = {"data": json.dumps(data, ensure_ascii=False), "rev": current + 1, "updated_at": db.utcnow()}
        if row:
            c.execute(t.update().where(t.c.user_id == user_id).values(**values))
        else:
            c.execute(t.insert().values(user_id=user_id, **values))
    return {"rev": current + 1, "updated_at": values["updated_at"].isoformat() + "Z"}


def main() -> None:
    import argparse
    import sys
    from pathlib import Path

    p = argparse.ArgumentParser(description="Client Tracker data (per user).")
    sub = p.add_subparsers(dest="cmd", required=True)
    pi = sub.add_parser("import", help="load a tracker backup / export JSON into one user's tracker (replaces it)")
    pi.add_argument("user")
    pi.add_argument("file")
    ps = sub.add_parser("status", help="how much is in one user's tracker")
    ps.add_argument("user")
    a = p.parse_args()
    user = a.user.strip().lower()
    db.engine()
    if a.cmd == "import":
        path = Path(a.file)
        if not path.is_file():
            sys.exit(f"No such file: {path}")
        try:
            res = put(user, json.loads(path.read_text(encoding="utf-8")), None)
        except (ValueError, json.JSONDecodeError) as e:
            sys.exit(f"Not a tracker export: {e}")
        print(f"Imported {path.name} into {user}'s Client Tracker (rev {res['rev']}).")
        from auth import get_role

        role = get_role(user)
        if role != "Relationship Manager":
            print(f"Note: {user} is {'not signed up yet' if role is None else 'a ' + role}. The Client Tracker is only "
                  "for Relationship Managers, so they won't see it unless their role is Relationship Manager.")
    doc = get(user)
    counts = ", ".join(f"{len(doc['data'].get(c) or [])} {c}" for c in COLLECTIONS)
    print(f"{user}: {counts} (rev {doc['rev']}, updated {doc['updated_at'] or 'never'})")


if __name__ == "__main__":
    main()
