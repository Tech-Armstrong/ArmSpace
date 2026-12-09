"""The CEO's dashboard (auth.leaders(), CEO_EMAILS): a read-only view of the Tech & Automation team.

Everything comes from what the team already keeps in ArmSpace: the Workbench (projects, status, each person's
deliverables and their history; see workbench.py), their EODs (daily_summaries), leave days and Claude Code activity.
The page works out the week's numbers itself, from the same data the Sprints view reads.
"""
from datetime import date, datetime, time, timedelta

from sqlalchemy import select

import claude_code
import db
import summaries
import workbench
from datetime_tools import TZ

EOD_DAYS = 14  # how far back the team's EODs go on the dashboard


def _eods(ids: list[str], since: date) -> dict[str, list[dict]]:
    t = db.daily_summaries
    out: dict[str, list[dict]] = {i: [] for i in ids}
    if not ids:
        return out
    with db.engine().connect() as c:
        rows = c.execute(select(t.c.user_id, t.c.summary_date, t.c.summary).where(
            t.c.user_id.in_(ids), t.c.summary_date >= since).order_by(t.c.summary_date.desc())).all()
    for r in rows:
        out[r.user_id].append({"date": r.summary_date.isoformat(), "summary": r.summary})
    return out


def tech_team() -> dict:
    """{today, statuses, projects, team: [{id, name, connected, last_upload_at, sessions_week, on_leave_today,
    leave_this_week, eods: [{date, summary}]}]}."""
    today = datetime.now(TZ).date()
    monday = today - timedelta(days=today.weekday())
    b = workbench.board()
    ids = [m["id"] for m in b["team"]]
    eods = _eods(ids, today - timedelta(days=EOD_DAYS))
    week_lo = datetime.combine(monday, time.min, TZ)
    week_hi = datetime.combine(today + timedelta(days=1), time.min, TZ)
    people = []
    for m in b["team"]:
        cc = claude_code.status(m["id"], week_lo, week_hi)
        leave = summaries.get_leave(m["id"], monday, monday + timedelta(days=6))
        people.append({
            **m,
            "connected": cc["connected"],
            "last_upload_at": cc["last_upload_at"],
            "sessions_week": cc["sessions_today"],  # counted over this week (Monday to now)
            "on_leave_today": today in leave,
            "leave_this_week": [d.isoformat() for d in leave],
            "eods": eods.get(m["id"], []),
        })
    return {"today": today.isoformat(), "statuses": b["statuses"], "projects": b["projects"], "team": people}
