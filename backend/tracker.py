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
from datetime import datetime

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


def put(user_id: str, data, rev: int | None) -> dict:
    """Save the whole document. `rev` = the rev the page loaded (None = overwrite, used by the import command)."""
    data = _clean(data)
    t = db.tracker_data
    with db.engine().begin() as c:
        db.ensure_user(c, user_id)
        row = c.execute(select(t.c.rev).where(t.c.user_id == user_id)).first()
        current = row.rev if row else 0
        if rev is not None and rev != current:
            raise Conflict(get(user_id))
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
