"""The user's "Daily Work Report" workbook (Excel), filled in and attached to every EOD.

One company template, the same for everyone: WORK_REPORT_TEMPLATE in .env (default
E:/MyDownloads/Daily_Work_Report_24_26_Nov_2026_Updated.xlsx, on the server computer). Anyone can upload their own
workbook instead (EOD rail -> Daily work report -> Upload Excel): it replaces their copy and every EOD from then on
adds its rows to it; "Use company template" goes back to the template.
Each person has their OWN running copy in the database (table work_reports). Their first EOD starts it from the
template: the person named in the template's "Emp Name" keeps the rows already in it; for anyone else the copy starts
empty (their name in Emp Name, only the Daily Work Report sheet). The template file itself is never changed.
It is the company sheet: a header block (company, Emp Name, Working Hours), then a table

    Date | Activity List | Brief Description of Activity | Execution Time Taken (hh:mm) | Activity Status | Next plan of action details

with one row per activity per day. The columns are found by their header text, so moved or extra columns are fine.

When an EOD is sent with `work_rows` (one row per numbered heading of the report, see role_formats.py), the app:
1. adds those rows for the EOD's date under the last filled row, copying that row's formatting (fonts, borders,
   wrap, date and time formats) and extending the Activity Status dropdown to them; sending the same day again
   replaces that day's rows instead of adding them twice;
2. attaches the result to the EOD email as Daily_Work_Report_<DD_Mon_YYYY>.xlsx;
3. after Gmail accepts the email, keeps the result as the user's workbook, so the next EOD continues from it.
Other sheets in the person's copy are left exactly as they are.

Backend commands:
    python backend/work_report.py import <email> "E:/MyDownloads/Daily_Work_Report.xlsx"   (replace someone's copy)
    python backend/work_report.py status <email>
    python backend/work_report.py export <email> out.xlsx
"""
import base64
import copy
import os
import re
from datetime import date, datetime, time
from io import BytesIO

from sqlalchemy import select

import db

SHEET_HINT = "daily work report"
TEMPLATE = os.getenv("WORK_REPORT_TEMPLATE", "E:/MyDownloads/Daily_Work_Report_24_26_Nov_2026_Updated.xlsx")
TEMPLATE_FILENAME = "Daily_Work_Report.xlsx"
MAX_BYTES = 1_500_000  # stored base64 in one database row
MAX_ROWS = 25  # per EOD
COLUMNS = {  # key -> words that identify its header cell (lower case)
    "date": ("date",),
    "activity": ("activity list", "activity", "task"),
    "description": ("description",),
    "time": ("time taken", "execution time", "time"),
    "status": ("status",),
    "next": ("next plan", "next"),
}
DEFAULT_STATUSES = ["Completed", "WIP(Work in Progress)"]


# ---------- reading the layout ----------
def _sheet(wb):
    for ws in wb.worksheets:
        if SHEET_HINT in ws.title.lower():
            return ws
    for ws in wb.worksheets:  # otherwise the first sheet that has the table
        try:
            _layout(ws)
            return ws
        except ValueError:
            continue
    raise ValueError("Couldn't find the work report table (a header row with Date, Activity and Description).")


def _layout(ws) -> tuple[int, dict]:
    """(header row, {key: column number}) from the first 30 rows."""
    for r in range(1, min(ws.max_row, 30) + 1):
        texts = {c: str(ws.cell(r, c).value or "").strip().lower().lstrip("*") for c in range(1, min(ws.max_column, 30) + 1)}
        if not any(t == "date" for t in texts.values()):
            continue
        cols = {}
        for key, words in COLUMNS.items():  # first matching header wins; a column serves one key
            for c, t in texts.items():
                if t and c not in cols.values() and any(w in t for w in words):
                    cols[key] = c
                    break
        if {"date", "activity", "description"} <= cols.keys():
            return r, cols
    raise ValueError("Couldn't find the work report table (a header row with Date, Activity and Description).")


def _last_row(ws, header: int, cols: dict) -> int:
    last = header
    for r in range(header + 1, ws.max_row + 1):
        if any(ws.cell(r, c).value not in (None, "") for c in cols.values()):
            last = r
    return last


def _as_date(v) -> date | None:
    if isinstance(v, datetime):
        return v.date()
    return v if isinstance(v, date) else None


def _status_list(ws, col: int, header: int) -> tuple[list[str], object | None]:
    """The Activity Status dropdown's choices and its DataValidation (if the sheet has one)."""
    from openpyxl.utils import range_boundaries

    for dv in ws.data_validations.dataValidation:
        if dv.type != "list" or not any(rng.min_col <= col <= rng.max_col for rng in dv.sqref.ranges):
            continue
        f = (dv.formula1 or "").strip()
        if f.startswith('"'):
            return [x.strip() for x in f.strip('"').split(",") if x.strip()], dv
        try:
            c1, r1, c2, r2 = range_boundaries(f.replace("$", "").split("!")[-1])
            values = [ws.cell(r, c).value for r in range(r1, r2 + 1) for c in range(c1, c2 + 1)]
            values = [str(v).strip() for v in values if v not in (None, "")]
            if values:
                return values, dv
        except ValueError:
            continue
    return DEFAULT_STATUSES, None


def _status(value: str, choices: list[str]) -> str:
    v = (value or "").strip().lower()
    done = next((c for c in choices if c.lower().startswith("complet")), choices[0])
    wip = next((c for c in choices if "wip" in c.lower() or "progress" in c.lower()), choices[-1])
    exact = next((c for c in choices if c.lower() == v), None)
    if exact:
        return exact
    return done if v.startswith("complet") or v == "done" else wip


def _duration(value) -> time | None:
    m = re.fullmatch(r"\s*(\d{1,2})\s*[:.h]\s*(\d{1,2})\s*m?\s*", str(value or ""))
    if not m:
        return None
    h, mins = int(m.group(1)), int(m.group(2))
    return time(h, mins) if h < 24 and mins < 60 and (h or mins) else None


def describe(data: bytes) -> dict:
    """What's in a workbook (raises ValueError if it isn't a work report)."""
    from openpyxl import load_workbook

    try:
        wb = load_workbook(BytesIO(data))
    except Exception as e:  # noqa: BLE001 - zip/XML errors of every kind
        raise ValueError("That isn't an Excel workbook (.xlsx) that can be opened.") from e
    ws = _sheet(wb)
    header, cols = _layout(ws)
    last = _last_row(ws, header, cols)
    dates = [d for r in range(header + 1, last + 1) if (d := _as_date(ws.cell(r, cols["date"]).value))]
    name = None
    for r in range(1, header):
        for c in range(1, 6):
            if "name" in str(ws.cell(r, c).value or "").lower() and ws.cell(r, c + 1).value:
                name = str(ws.cell(r, c + 1).value).strip()
    return {"sheet": ws.title, "rows": last - header, "last_date": max(dates).isoformat() if dates else None,
            "employee": name, "columns": sorted(cols)}


# ---------- filling in a day ----------
def fill(data: bytes, day: date, rows: list[dict]) -> tuple[bytes, int]:
    """The workbook with `rows` as the work of `day` (replacing rows already there for that day at the end)."""
    from openpyxl import load_workbook

    wb = load_workbook(BytesIO(data))
    ws = _sheet(wb)
    header, cols = _layout(ws)
    last = _last_row(ws, header, cols)

    start = last + 1  # sending the same day again: overwrite its rows at the end of the table
    while start - 1 > header and _as_date(ws.cell(start - 1, cols["date"]).value) == day:
        start -= 1
    old_end = last
    # formatting comes from the row above; for an empty table, from the first (blank but formatted) table row
    template = start - 1 if start - 1 > header else header + 1
    choices, dv = _status_list(ws, cols["status"], header) if "status" in cols else (DEFAULT_STATUSES, None)
    span = range(1, max(cols.values()) + 1)

    for i, row in enumerate(rows):
        r = start + i
        if template:
            for c in span:
                src, dst = ws.cell(template, c), ws.cell(r, c)
                if src.has_style:
                    dst._style = copy.copy(src._style)
            if ws.row_dimensions[template].height:
                ws.row_dimensions[r].height = ws.row_dimensions[template].height
        values = {
            "date": datetime(day.year, day.month, day.day),
            "activity": row.get("activity"),
            "description": row.get("description"),
            "time": _duration(row.get("time_taken")),
            "status": _status(row.get("status") or "", choices),
            "next": row.get("next_plan") or "-",
        }
        for key, value in values.items():
            if key in cols:
                ws.cell(r, cols[key]).value = value
        if not template or not ws.cell(r, cols["date"]).number_format.startswith(("d", "m", "y")):
            ws.cell(r, cols["date"]).number_format = "dd-mmm-yyyy"
        if "time" in cols:
            ws.cell(r, cols["time"]).number_format = "h:mm"
        for c in cols.values():  # long text must wrap inside its cell, like the recent rows of the sheet
            cell = ws.cell(r, c)
            if not cell.alignment.wrap_text or cell.alignment.vertical != "top":
                cell.alignment = cell.alignment.copy(wrap_text=True, vertical="top")
    end = start + len(rows) - 1
    for r in range(end + 1, old_end + 1):  # this day had more rows before: clear the leftovers
        for c in cols.values():
            ws.cell(r, c).value = None
    if dv is not None and "status" in cols and rows:
        from openpyxl.utils import get_column_letter

        letter = get_column_letter(cols["status"])
        dv.add(f"{letter}{start}:{letter}{end}")
    out = BytesIO()
    wb.save(out)
    return out.getvalue(), len(rows)


# The working day every EOD's times add up to (.env WORKING_MINUTES, default 8:30 = 510 minutes).
WORKING_MINUTES = int(os.getenv("WORKING_MINUTES", "510"))
ROUND_TO = 5  # minutes


def _weight(value) -> float | None:
    """A task's share of the day as the model gave it: a number (e.g. 3, 40, "40%"); None if missing or invalid."""
    try:
        w = float(str(value).strip().rstrip("%"))
    except (TypeError, ValueError):
        return None
    return w if w > 0 else None


def _minutes(value) -> int | None:
    t = _duration(value)
    return t.hour * 60 + t.minute if t else None


def allocate_times(rows: list[dict], total: int = WORKING_MINUTES) -> list[dict]:
    """Split the working day (8:30 by default) between the day's tasks by weight, so Time Taken always adds up to
    exactly `total`. Weight: the model's `weight` for each task; tasks without one count as the average of the
    others (or the model's own time_taken if it gave times but no weights; equal shares if it gave neither).
    Times are rounded to 5 minutes, at least 5 each; the rounding difference is spread over the biggest tasks."""
    if not rows:
        return rows
    weights = [r.get("weight") for r in rows]
    if not any(weights):  # no weights: use the model's own times as weights, if it gave any
        weights = [_minutes(r.get("time_taken")) for r in rows]
    known = [w for w in weights if w]
    fill = sum(known) / len(known) if known else 1.0
    weights = [w or fill for w in weights]
    whole = sum(weights)
    mins = [max(ROUND_TO, round(total * w / whole / ROUND_TO) * ROUND_TO) for w in weights]
    order = sorted(range(len(rows)), key=lambda i: -weights[i])  # rounding difference: 5 min at a time, biggest first
    step, i = (ROUND_TO if total > sum(mins) else -ROUND_TO), 0
    while sum(mins) != total and i < 10_000:
        k = order[i % len(order)]
        if mins[k] + step >= ROUND_TO:
            mins[k] += step
        i += 1
    for r, m in zip(rows, mins):
        r["time_taken"] = f"{m // 60}:{m % 60:02d}"
    return rows


def clean_rows(rows) -> list[dict]:
    out = []
    for r in rows if isinstance(rows, list) else []:
        if not isinstance(r, dict):
            continue
        activity = str(r.get("activity") or "").strip()
        description = str(r.get("description") or "").strip()
        if activity and description:
            out.append({"activity": activity[:500], "description": description[:4000],
                        "time_taken": str(r.get("time_taken") or "").strip()[:10],
                        "weight": _weight(r.get("weight")),
                        "status": str(r.get("status") or "").strip()[:60],
                        "next_plan": str(r.get("next_plan") or "").strip()[:1000]})
    return out[:MAX_ROWS]


_HEADING = re.compile(r"^\s*(\d{1,2})[.)]\s+(.+?)\s*$")
_STATUS_SPLIT = re.compile(r"\s+[–—-]\s+(?=[^–—-]*$)")


def _html_lines(body_html: str) -> list[str]:
    import html as html_lib

    text = re.sub(r"(?i)<br\s*/?>|</(p|div|li|h\d|tr)>", "\n", body_html or "")
    text = html_lib.unescape(re.sub(r"<[^>]+>", "", text))
    return [re.sub(r"\s+", " ", line).strip() for line in text.splitlines() if line.strip()]


def _overlap(a: str, b: str) -> int:
    words = lambda s: {w for w in re.findall(r"[a-z0-9]+", s.lower()) if len(w) > 3}
    return len(words(a) & words(b))


def rows_from_body(body_html: str) -> list[dict]:
    """One row per numbered heading of the EOD ("1. Topic – Status" then its lines), so the workbook always matches
    the report even when the model sent no rows. Next plan: the Next Plan of Action line sharing most words."""
    sections, plans, current, in_plan = [], [], None, False
    for line in _html_lines(body_html):
        low = line.lower().rstrip(":")
        if low.startswith("next plan of action"):
            in_plan, current = True, None
            continue
        if low.startswith(("regards", "thanks", "best regards")):
            break
        if in_plan:
            plans.append(line.lstrip("-•* ").strip())
            continue
        m = _HEADING.match(line)
        if m:
            parts = _STATUS_SPLIT.split(m.group(2), maxsplit=1)
            current = {"activity": parts[0].strip(" *"), "status": parts[1].strip(" *") if len(parts) > 1 else "",
                       "lines": []}
            sections.append(current)
        elif current is not None:
            current["lines"].append(line)
    rows = []
    for s in sections:
        description = " ".join(s["lines"]).strip()
        if not description:
            continue
        best = max(plans, key=lambda p: _overlap(p, s["activity"] + " " + description), default="")
        rows.append({"activity": s["activity"], "description": description, "time_taken": "",
                     "status": s["status"] or "Completed",
                     "next_plan": best if best and _overlap(best, s["activity"] + " " + description) >= 2 else "-"})
    return clean_rows(rows)


def rows_for_report(body_html: str, model_rows) -> list[dict]:
    """The rows to write: one per heading of the report as it will be sent. The model's own rows (if any) fill in
    time taken, status and next plan for the heading they match; anything they don't cover comes from the body."""
    rows = rows_from_body(body_html)
    given = clean_rows(model_rows)
    if not rows:
        return given
    for r in rows:
        match = max(given, key=lambda g: _overlap(g["activity"], r["activity"]) * 3 + _overlap(g["description"], r["description"]),
                    default=None)
        if match and (_overlap(match["activity"], r["activity"]) or _overlap(match["description"], r["description"]) >= 3):
            r["time_taken"] = match["time_taken"] or r["time_taken"]
            r["weight"] = match["weight"] or r.get("weight")
            r["status"] = match["status"] or r["status"]
            r["next_plan"] = match["next_plan"] if match["next_plan"] not in ("", "-") else r["next_plan"]
    return rows


def attachment_name(day: date) -> str:
    return f"Daily_Work_Report_{day:%d_%b_%Y}.xlsx"


# ---------- the template ----------
def _template_bytes() -> bytes:
    from pathlib import Path

    path = Path(TEMPLATE)
    if not path.is_file():
        raise ValueError(f"The Daily Work Report template isn't at {TEMPLATE} (set WORK_REPORT_TEMPLATE in .env).")
    return path.read_bytes()


def _same_person(user_id: str, employee: str | None) -> bool:
    """Is this user the person named in the template's Emp Name (so the rows in it are theirs)?"""
    import auth

    if not employee:
        return False
    name = (auth.get_display_name(user_id) or "").strip().lower()
    if name and name == employee.strip().lower():
        return True
    first = employee.strip().split()[0].lower()
    return len(first) >= 3 and first in user_id.split("@")[0].lower()


def _fresh_copy(user_id: str, data: bytes) -> bytes:
    """The template for someone else: their name in Emp Name, no rows, only the Daily Work Report sheet."""
    import auth
    from openpyxl import load_workbook

    wb = load_workbook(BytesIO(data))
    ws = _sheet(wb)
    header, cols = _layout(ws)
    for other in [w for w in wb.worksheets if w is not ws]:
        wb.remove(other)
    for r in range(1, header):  # the Emp Name cell
        for c in range(1, 6):
            if "name" in str(ws.cell(r, c).value or "").lower():
                ws.cell(r, c + 1).value = auth.get_display_name(user_id) or user_id
    for r in range(header + 1, _last_row(ws, header, cols) + 1):  # keep the formatting, drop the values
        for c in cols.values():
            ws.cell(r, c).value = None
    out = BytesIO()
    wb.save(out)
    return out.getvalue()


# ---------- storage ----------
def get(user_id: str) -> dict | None:
    """The user's own running workbook; before their first sent EOD, a copy started from the template.
    None if there is neither (the template file is missing)."""
    t = db.work_reports
    with db.engine().connect() as c:
        row = c.execute(select(t.c.filename, t.c.data, t.c.updated_at).where(t.c.user_id == user_id)).first()
    if row:
        return {"filename": row.filename, "data": base64.b64decode(row.data), "updated_at": row.updated_at,
                "started": False}
    try:
        data = _template_bytes()
        if not _same_person(user_id, describe(data).get("employee")):
            data = _fresh_copy(user_id, data)
    except ValueError:
        return None
    return {"filename": TEMPLATE_FILENAME, "data": data, "updated_at": None, "started": True}


def put(user_id: str, filename: str, data: bytes) -> dict:
    if len(data) > MAX_BYTES:
        raise ValueError("The workbook is larger than 1.5 MB.")
    info = describe(data)  # refuses anything that isn't a work report
    t = db.work_reports
    values = {"filename": (filename or "Daily_Work_Report.xlsx")[:255],
              "data": base64.b64encode(data).decode(), "updated_at": db.utcnow()}
    with db.engine().begin() as c:
        db.ensure_user(c, user_id)
        if c.execute(select(t.c.user_id).where(t.c.user_id == user_id)).first():
            c.execute(t.update().where(t.c.user_id == user_id).values(**values))
        else:
            c.execute(t.insert().values(user_id=user_id, **values))
    return info


def reset(user_id: str) -> None:
    """Drop the user's own workbook: their next EOD starts again from the company template."""
    t = db.work_reports
    with db.engine().begin() as c:
        c.execute(t.delete().where(t.c.user_id == user_id))


def status(user_id: str) -> dict:
    doc = get(user_id)
    if not doc:
        return {"loaded": False, "error": f"The Daily Work Report template isn't at {TEMPLATE}."}
    try:
        info = describe(doc["data"])
    except ValueError as e:
        return {"loaded": True, "filename": doc["filename"], "error": str(e)}
    return {"loaded": True, "filename": doc["filename"], "new": doc["started"],
            "updated_at": doc["updated_at"].isoformat() + "Z" if doc["updated_at"] else None, **info}


def main() -> None:
    import argparse
    import sys
    from pathlib import Path

    p = argparse.ArgumentParser(description="Daily Work Report workbooks (per user).")
    sub = p.add_subparsers(dest="cmd", required=True)
    pi = sub.add_parser("import", help="load a user's workbook (replaces the stored one)")
    pi.add_argument("user")
    pi.add_argument("file")
    ps = sub.add_parser("status")
    ps.add_argument("user")
    pe = sub.add_parser("export", help="save the stored workbook to a file")
    pe.add_argument("user")
    pe.add_argument("file")
    a = p.parse_args()
    user = a.user.strip().lower()
    if a.cmd == "import":
        path = Path(a.file)
        if not path.is_file():
            sys.exit(f"No such file: {path}")
        try:
            info = put(user, path.name, path.read_bytes())
        except ValueError as e:
            sys.exit(str(e))
        print(f"Loaded {path.name} for {user}: {info}")
    elif a.cmd == "status":
        print(status(user))
    else:
        doc = get(user)
        if not doc:
            sys.exit(f"{user} has no workbook.")
        Path(a.file).write_bytes(doc["data"])
        print(f"Saved {a.file}")


if __name__ == "__main__":
    main()
