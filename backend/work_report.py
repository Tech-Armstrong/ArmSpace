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
# Interns have their own company sheet (EOD Report: Client Name, RM Who Assigned the Task, Activity Type, Start and
# End Time, ...), kept in the repo so the server always has it.
INTERN_TEMPLATE = os.getenv("INTERN_WORK_REPORT_TEMPLATE",
                            os.path.join(os.path.dirname(os.path.abspath(__file__)), "templates", "Intern_EOD_Report.xlsx"))
# Relationship Managers have their own Daily Work Report (Date, Activity List, Client Name, Brief Description,
# Execution Time Taken, Activity Status, Next plan of action), kept in the repo; they can upload their own instead.
RM_TEMPLATE = os.getenv("RM_WORK_REPORT_TEMPLATE",
                        os.path.join(os.path.dirname(os.path.abspath(__file__)), "templates", "RM_EOD_Report.xlsx"))
# Back Office keep one running EOD sheet (Date | Activity | RM | Client Name | Brief Description of Activity | Status):
# a row with the day's date, then one row per task under it. The repo has it blank; they upload their own.
BACK_OFFICE_TEMPLATE = os.getenv("BACK_OFFICE_WORK_REPORT_TEMPLATE",
                                 os.path.join(os.path.dirname(os.path.abspath(__file__)), "templates",
                                              "Back_Office_EOD_Report.xlsx"))
# Research & Analytics: Date | Activity List | Brief Description of Activity | Activity Status, the date only on a
# day's first task, one short line per task. Kept in the repo blank; a person's own running sheet is in work_reports.
RESEARCH_TEMPLATE = os.getenv("RESEARCH_WORK_REPORT_TEMPLATE",
                              os.path.join(os.path.dirname(os.path.abspath(__file__)), "templates",
                                           "Research_Analytics_EOD_Report.xlsx"))
ROLE_TEMPLATES = {"Tech & Automation": TEMPLATE, "Intern": INTERN_TEMPLATE, "Relationship Manager": RM_TEMPLATE,
                  "Back Office": BACK_OFFICE_TEMPLATE, "Research & Analytics": RESEARCH_TEMPLATE}
GROUPED = {"Back Office"}  # sheets with a date row per day and the tasks under it (no date on the task rows)
DATED_ONCE = {"Research & Analytics"}  # the date only on each day's first task (also when the sheet is still empty)
ROLES = tuple(ROLE_TEMPLATES)  # whose EODs always carry their workbook
TIMES_ONLY = {"Relationship Manager"}  # in the approval card only Start / End change; the rest comes from the report
DAY_START = 10 * 60  # a sheet without Working Hours: the day starts at 10:00 (for Start / End in the approval card)
TEMPLATE_FILENAME = "Daily_Work_Report.xlsx"
MAX_BYTES = 1_500_000  # stored base64 in one database row
MAX_ROWS = 25  # per EOD
# key -> words that identify its header cell (lower case, whole words), most specific first. Keys pick in this
# order and a column serves one key, so "Activity Type" is taken before "Task / Activity" looks for "activity".
COLUMNS = {
    "sr": ("sr.", "sr", "sr. no", "sr no", "s. no", "s.no", "sl no", "sl. no", "#"),  # the whole header only
    "date": ("date",),
    "client": ("client name", "client"),
    "assigned_by": ("who assigned", "assigned by", "assigned", "rm"),
    "type": ("activity type", "category"),
    "activity": ("activity list", "task / activity", "task", "activity"),
    "description": ("description",),
    "start": ("start time", "start"),
    "end": ("end time", "end"),
    "time": ("time taken", "execution time", "time"),
    "status": ("status",),
    "next": ("next plan", "next", "follow-up", "follow up"),
}
EXACT = {"sr"}
CONTENT = ("date", "client", "activity", "description")  # a row counts as filled when one of these has a value
LIST_HEADERS = {  # the dropdowns' lists on a Lists sheet, by its column headers
    "type": ("activity type", "category"),
    "assigned_by": ("rm name", "rm", "assigned"),
    "status": ("status",),
}
DEFAULT_STATUSES = ["Completed", "WIP(Work in Progress)"]


def template_path(user_id: str) -> str:
    """The company template for this user's role (Tech & Automation's, or the Interns' EOD Report)."""
    import auth

    return ROLE_TEMPLATES.get(auth.get_role(user_id) or "", TEMPLATE)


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
        for key, words in COLUMNS.items():  # the most specific word first; a column serves one key
            for w in words:
                c = next((c for c, t in texts.items() if t and c not in cols.values() and _header_has(t, w, key)), None)
                if c:
                    cols[key] = c
                    break
        if {"date", "activity", "description"} <= cols.keys():
            return r, cols
    raise ValueError("Couldn't find the work report table (a header row with Date, Activity and Description).")


def _header_has(text: str, word: str, key: str) -> bool:
    if key in EXACT:
        return text == word
    return re.search(r"(?<![a-z])" + re.escape(word) + r"(?![a-z])", text) is not None


def _last_row(ws, header: int, cols: dict) -> int:
    """The last row with work in it (row numbers and formulas waiting in empty rows don't count)."""
    content = [cols[k] for k in CONTENT if k in cols]
    last = header
    for r in range(header + 1, ws.max_row + 1):
        if any(ws.cell(r, c).value not in (None, "") for c in content):
            last = r
    return last


def _value_cell(ws, r: int, c: int):
    """The cell where a header label's value goes: right of the label, past the label's merged cells."""
    def merged_end(col):  # the last column of the merged range starting at (r, col), or None
        return next((g.max_col for g in ws.merged_cells.ranges
                     if g.min_row <= r <= g.max_row and g.min_col == col), None)

    c = merged_end(c) or c
    nxt = ws.cell(r, c + 1)
    # an unmerged blank cell between the label and a merged value box ("Working Hours" in A7, its value in C7:D7)
    if nxt.value in (None, "") and not merged_end(c + 1) and (merged_end(c + 2) or ws.cell(r, c + 2).value not in (None, "")):
        return ws.cell(r, c + 2)
    return nxt


def _label(ws, header: int, *words: str):
    """The value cell of the first header-block label containing one of `words` (e.g. "name"), or None."""
    for r in range(1, header):
        for c in range(1, 6):
            text = str(ws.cell(r, c).value or "").lower()
            if text and any(w in text for w in words):
                return _value_cell(ws, r, c)
    return None


def _lists(wb, ws) -> dict:
    """{key: (choices, "'Lists'!$B$2:$B$9")} from a list sheet (headers in its first row), for the dropdowns."""
    from openpyxl.utils import get_column_letter

    found = {}
    for other in wb.worksheets:
        if other is ws:
            continue
        for c in range(1, min(other.max_column, 30) + 1):
            head = str(other.cell(1, c).value or "").strip().lower()
            key = next((k for k, words in LIST_HEADERS.items() if k not in found
                        and any(_header_has(head, w, k) for w in words)), None) if head else None
            if not key:
                continue
            last, values = 1, []
            for r in range(2, other.max_row + 1):
                v = other.cell(r, c).value
                if v not in (None, ""):
                    values.append(str(v).strip())
                    last = r
            if values:
                letter = get_column_letter(c)
                found[key] = (values, f"'{other.title}'!${letter}$2:${letter}${last}")
    return found


def _as_date(v) -> date | None:
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    if isinstance(v, str):  # a date typed as text, as the Back Office sheet does ("17-12-2026")
        for fmt in ("%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y", "%d-%b-%Y", "%d %b %Y", "%Y-%m-%d", "%d-%m-%y"):
            try:
                return datetime.strptime(v.strip(), fmt).date()
            except ValueError:
                continue
    return None


def _dropdown(wb, ws, key: str, col: int) -> tuple[list[str], object | None]:
    """A column's dropdown: its choices and its DataValidation. A dropdown Excel kept as an extension (dropped when
    the file is opened here) is made again from the list sheet. ([], None) when the column has no list."""
    from openpyxl.utils import get_column_letter, range_boundaries
    from openpyxl.worksheet.datavalidation import DataValidation

    for dv in ws.data_validations.dataValidation:
        if dv.type != "list" or not any(rng.min_col <= col <= rng.max_col for rng in dv.sqref.ranges):
            continue
        f = (dv.formula1 or "").strip()
        if f.startswith('"'):
            return [x.strip() for x in f.strip('"').split(",") if x.strip()], dv
        sheet_name, _, ref = f.replace("$", "").rpartition("!")
        sheet_name = sheet_name.strip("'")
        src = wb[sheet_name] if sheet_name in wb.sheetnames else ws
        try:
            c1, r1, c2, r2 = range_boundaries(ref)
        except ValueError:
            continue
        values = [src.cell(r, c).value for r in range(r1, r2 + 1) for c in range(c1, c2 + 1)]
        values = [str(v).strip() for v in values if v not in (None, "")]
        if values:
            return values, dv
    listed = _lists(wb, ws).get(key)
    if not listed:
        return [], None
    header, _ = _layout(ws)
    letter = get_column_letter(col)
    dv = DataValidation(type="list", formula1=listed[1], allow_blank=True, showErrorMessage=True,
                        errorTitle="Select from list", error="Please pick a value from the dropdown.")
    dv.add(f"{letter}{header + 1}:{letter}{max(ws.max_row, header + 100)}")
    ws.add_data_validation(dv)
    return listed[0], dv


def _status(value: str, choices: list[str]) -> str:
    choices = choices or DEFAULT_STATUSES
    v = (value or "").strip().lower()
    done = next((c for c in choices if c.lower().startswith("complet")), choices[0])
    wip = next((c for c in choices if "wip" in c.lower() or "progress" in c.lower()), choices[-1])
    exact = next((c for c in choices if c.lower() == v), None)
    if exact:
        return exact
    other = next((c for c in choices if v and len(v) > 3 and c.lower().startswith(v[:4])), None)  # "Pending", "On Hold"
    if other and not v.startswith(("complet", "wip", "in progress")):
        return other
    return done if v.startswith("complet") or v == "done" else wip


def _choice(value: str, choices: list[str], fallback: str | None = None) -> str:
    """The dropdown entry `value` means ("research" -> "Research / Analysis", "rahul s" -> "Rahul"); else `fallback`
    (e.g. "Other") when the list has it; else the value as given."""
    v = re.sub(r"\s+", " ", (value or "").strip())
    low = v.lower()
    if not v or not choices:
        return v
    exact = next((c for c in choices if c.lower() == low), None)
    if exact:
        return exact
    words = lambda s: set(re.findall(r"[a-z]+", s.lower()))
    best = max(choices, key=lambda c: len(words(c) & words(v)))
    if words(best) & words(v):
        return best
    if fallback and any(c.lower() == fallback.lower() for c in choices):
        return next(c for c in choices if c.lower() == fallback.lower())
    return v


def _duration(value) -> time | None:
    m = re.fullmatch(r"\s*(\d{1,2})\s*[:.h]\s*(\d{1,2})\s*m?\s*", str(value or ""))
    if not m:
        return None
    h, mins = int(m.group(1)), int(m.group(2))
    return time(h, mins) if h < 24 and mins < 60 and (h or mins) else None


def _clock(value) -> time | None:
    """'10:00', '9.30', '17:05' -> time; anything else -> None."""
    m = re.fullmatch(r"\s*(\d{1,2})[:.](\d{2})\s*", str(value or ""))
    if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
        return None
    return time(int(m.group(1)), int(m.group(2)))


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
    cell = _label(ws, header, "name")
    name = str(cell.value).strip() if cell is not None and cell.value else None
    return {"sheet": ws.title, "rows": sum(1 for r in range(header + 1, last + 1)
                                           if any(ws.cell(r, cols[k]).value not in (None, "") for k in CONTENT if k in cols and k != "date")),
            "last_date": max(dates).isoformat() if dates else None, "employee": name, "columns": sorted(cols)}


def working_hours(data: bytes) -> tuple[int, int] | None:
    """(start minute, length in minutes) from the sheet's "Working Hours" (e.g. "10:00 am to 06:00 pm"), or None."""
    from openpyxl import load_workbook

    try:
        wb = load_workbook(BytesIO(data))
        ws = _sheet(wb)
        header, _ = _layout(ws)
    except Exception:  # noqa: BLE001
        return None
    cell = _label(ws, header, "working hours", "work hours", "timing")
    times = re.findall(r"(\d{1,2})(?:[:.](\d{2}))?\s*([ap]\.?m\.?)?", str(cell.value or "") if cell is not None else "")
    mins = []
    for h, m, ampm in times[:2]:
        h, m = int(h), int(m or 0)
        if ampm.startswith("p") and h < 12:
            h += 12
        if ampm.startswith("a") and h == 12:
            h = 0
        mins.append(h * 60 + m)
    if len(mins) == 2 and mins[1] > mins[0]:
        return mins[0], mins[1] - mins[0]
    return None


def dropdown_lists(data: bytes) -> dict:
    """{"type"|"assigned_by"|"status": [choices]} of the workbook's dropdown columns (for the assistant)."""
    from openpyxl import load_workbook

    wb = load_workbook(BytesIO(data))
    ws = _sheet(wb)
    _, cols = _layout(ws)
    return {k: values for k in ("type", "assigned_by", "status") if k in cols
            and (values := _dropdown(wb, ws, k, cols[k])[0])}


# ---------- filling in a day ----------
def _date_rows(ws, header: int, last: int, cols: dict) -> list[int]:
    """Rows that only carry a date (the day rows of a sheet grouped by day)."""
    others = [c for k, c in cols.items() if k not in ("date", "sr")]
    return [r for r in range(header + 1, last + 1) if _as_date(ws.cell(r, cols["date"]).value)
            and all(ws.cell(r, c).value in (None, "") for c in others)]


def is_grouped(ws, header: int, cols: dict) -> bool:
    """A sheet grouped by day: day rows with only the date, task rows with no date."""
    last = _last_row(ws, header, cols)
    days = _date_rows(ws, header, last, cols)
    undated = sum(1 for r in range(header + 1, last + 1) if ws.cell(r, cols["date"]).value in (None, "")
                  and ws.cell(r, cols["activity"]).value not in (None, ""))
    return bool(days) and undated >= len(days)


def dated_once(ws, header: int, cols: dict, last: int | None = None) -> bool:
    """A sheet where only a day's FIRST task carries the date and the day's other tasks have none (Research &
    Analytics). Unlike a grouped sheet there's no row with only the date."""
    last = _last_row(ws, header, cols) if last is None else last
    dated = undated = 0
    for r in range(header + 1, last + 1):
        if ws.cell(r, cols["activity"]).value in (None, "") and ws.cell(r, cols["description"]).value in (None, ""):
            continue
        if ws.cell(r, cols["date"]).value in (None, ""):
            undated += 1
        else:
            dated += 1
    return dated > 0 and undated > 0


def _words(ws, header: int, last: int, col: int) -> list[str]:
    """A column's values in the sheet, most used first (its own spelling: 'SIP Start', 'Khushboo')."""
    from collections import Counter

    seen: Counter = Counter()
    spelling: dict[str, Counter] = {}
    for r in range(header + 1, last + 1):
        v = str(ws.cell(r, col).value or "").strip()
        if v and v != "-":
            seen[v.lower()] += 1
            spelling.setdefault(v.lower(), Counter())[v] += 1
    return [spelling[k].most_common(1)[0][0] for k, _ in seen.most_common()]


def sheet_words(data: bytes, limit: int = 40) -> dict:
    """{activity, assigned_by, status}: the words already used in a grouped sheet's columns, most used first."""
    from openpyxl import load_workbook

    ws = _sheet(load_workbook(BytesIO(data)))
    header, cols = _layout(ws)
    last = _last_row(ws, header, cols)
    return {k: _words(ws, header, last, cols[k])[:limit] for k in ("activity", "assigned_by", "status") if k in cols}


def _same_word(value: str, known: list[str], fallback: str) -> str:
    v = " ".join(str(value or "").split())
    if not v or v == "-":
        return fallback
    return next((k for k in known if k.lower() == v.lower()), v)


_FILLS = {"completed": ("FFE2EFDA", "FF375623"), "wip": ("FFFFF2CC", "FF7F6000")}  # the sheet's green and yellow


def _fill_grouped(wb, ws, header: int, cols: dict, day: date, rows: list[dict]) -> int:
    """A sheet grouped by day (Back Office): a date row for `day`, then one row per task under it, styled like the
    sheet's last day; the status cells get the sheet's green (Completed) / yellow (WIP) rules. Sending the same day
    again replaces that day's block. Returns the number of task rows."""
    from openpyxl.formatting.rule import Rule
    from openpyxl.styles import Font, PatternFill
    from openpyxl.styles.differential import DifferentialStyle

    last = _last_row(ws, header, cols)
    days = _date_rows(ws, header, last, cols)
    start = last + 1
    if days and _as_date(ws.cell(days[-1], cols["date"]).value) == day:  # this day was written before: replace it
        start = days[-1]
    date_style = days[-1] if days and days[-1] < start else header + 1  # the template's own styled rows otherwise
    tasks = [r for r in range(header + 1, start) if r not in days and ws.cell(r, cols["activity"]).value not in (None, "")]
    task_style = tasks[-1] if tasks else header + 2
    words = {k: _words(ws, header, last, cols[k]) for k in ("activity", "assigned_by", "status") if k in cols}
    completed = _same_word("Completed", words.get("status", []), "Completed")
    wip = next((w for w in words.get("status", []) if w.lower().startswith("wip")), "WIP")
    span = range(1, max(cols.values()) + 1)

    def styled(r, src):
        for c in span:
            if ws.cell(src, c).has_style:
                ws.cell(r, c)._style = copy.copy(ws.cell(src, c)._style)

    kept_date = ws.cell(days[-1], cols["date"]).value if days else None  # how the sheet types its dates
    for r in range(start, max(last, start + len(rows)) + 1):  # clear the old block (and leftovers)
        for c in span:
            ws.cell(r, c).value = None
    styled(start, date_style)
    if isinstance(kept_date, str):  # the sheet types its dates as text: same here
        ws.cell(start, cols["date"]).value = day.strftime("%d-%m-%Y")
    else:
        ws.cell(start, cols["date"]).value = datetime(day.year, day.month, day.day)
        if not ws.cell(start, cols["date"]).number_format.startswith(("d", "m", "y")):
            ws.cell(start, cols["date"]).number_format = "dd-mm-yyyy"
    for i, row in enumerate(rows):
        r = start + 1 + i
        styled(r, task_style)
        status = completed if _status_bucket_of(row.get("status")) == "completed" else wip
        values = {"activity": _same_word(row.get("activity"), words.get("activity", []), "Other"),
                  "assigned_by": _same_word(row.get("assigned_by"), words.get("assigned_by", []), "Others"),
                  "client": " ".join(str(row.get("client") or "").split()) or "-",
                  "description": row.get("description"), "status": status}
        for key, value in values.items():
            if key in cols:
                ws.cell(r, cols[key]).value = value
        cell = ws.cell(r, cols["description"])
        cell.alignment = cell.alignment.copy(wrap_text=True, vertical="top")
    if rows and "status" in cols:  # the status colours, as the sheet does it for every day
        from openpyxl.utils import get_column_letter

        letter = get_column_letter(cols["status"])
        first, end = start + 1, start + len(rows)
        area = f"{letter}{first}:{letter}{end}"
        for word, (bg, fg) in (("WIP", _FILLS["wip"]), ("Completed", _FILLS["completed"])):
            dxf = DifferentialStyle(font=Font(color=fg), fill=PatternFill(bgColor=bg, fill_type="solid"))
            rule = Rule(type="containsText", operator="containsText", text=word, dxf=dxf)
            rule.formula = [f'NOT(ISERROR(SEARCH("{word}",{letter}{first})))']
            ws.conditional_formatting.add(area, rule)
    return len(rows)


def _status_bucket_of(value) -> str:
    v = str(value or "").strip().lower()
    return "completed" if v.startswith(("complete", "done")) else "wip"


def fill(data: bytes, day: date, rows: list[dict], grouped: bool | None = None,
         dated_first: bool | None = None) -> tuple[bytes, int]:
    """The workbook with `rows` as the work of `day` (replacing rows already there for that day at the end).
    grouped: a sheet with a date row per day and the tasks under it (Back Office); None = tell from the sheet.
    dated_first: the date only on the day's first row (Research & Analytics); None = tell from the sheet."""
    from openpyxl import load_workbook
    from openpyxl.formula.translate import Translator

    wb = load_workbook(BytesIO(data))
    ws = _sheet(wb)
    header, cols = _layout(ws)
    if grouped or (grouped is None and is_grouped(ws, header, cols)):
        n = _fill_grouped(wb, ws, header, cols, day, rows)
        out = BytesIO()
        wb.save(out)
        return out.getvalue(), n
    last = _last_row(ws, header, cols)
    once = dated_first if dated_first is not None else dated_once(ws, header, cols, last)  # date on the first row only

    start = last + 1  # sending the same day again: overwrite its rows at the end of the table
    if once:  # the day's block: back over the undated rows to the row with the date
        r = last
        while r > header and ws.cell(r, cols["date"]).value in (None, ""):
            r -= 1
        if r > header and _as_date(ws.cell(r, cols["date"]).value) == day:
            start = r
    while not once and start - 1 > header and _as_date(ws.cell(start - 1, cols["date"]).value) == day:
        start -= 1
    old_end = last
    # formatting comes from the row above; for an empty table, from the first (blank but formatted) table row
    template = start - 1 if start - 1 > header else header + 1
    dropdowns = {k: _dropdown(wb, ws, k, cols[k]) for k in ("status", "type", "assigned_by") if k in cols}
    statuses = dropdowns.get("status", (DEFAULT_STATUSES, None))[0] or DEFAULT_STATUSES
    span = range(1, max(cols.values()) + 1)
    clock_times = "start" in cols and "end" in cols  # Start / End Time columns: Time Taken is worked out from them
    time_formula = None
    if clock_times and "time" in cols:
        for r in (template, header + 1):
            v = ws.cell(r, cols["time"]).value
            if isinstance(v, str) and v.startswith("="):
                time_formula = (v, ws.cell(r, cols["time"]).coordinate)
                break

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
            "date": datetime(day.year, day.month, day.day) if i == 0 or not once else None,
            "client": row.get("client") or "Internal",
            "assigned_by": _choice(row.get("assigned_by") or "", dropdowns.get("assigned_by", ([], None))[0]) or "-",
            "type": _choice(row.get("activity_type") or "", dropdowns.get("type", ([], None))[0], "Other") or "Other",
            "activity": row.get("activity"),
            "description": row.get("description"),
            "start": _clock(row.get("start")),
            "end": _clock(row.get("end")),
            "time": _duration(row.get("time_taken")),
            "status": _status(row.get("status") or "", statuses),
            "next": row.get("next_plan") or "-",
        }
        if time_formula:
            target = ws.cell(r, cols["time"]).coordinate
            values["time"] = Translator(time_formula[0], origin=time_formula[1]).translate_formula(target)
        if "sr" in cols and ws.cell(r, cols["sr"]).value in (None, ""):
            values["sr"] = r - header
        for key, value in values.items():
            if key in cols:
                ws.cell(r, cols[key]).value = value
        if values["date"] and (not template or not ws.cell(r, cols["date"]).number_format.startswith(("d", "m", "y"))):
            ws.cell(r, cols["date"]).number_format = "dd-mmm-yyyy"
        for key in ("time", "start", "end"):
            if key in cols:
                fmt = ws.cell(r, cols[key]).number_format or ""
                if not re.search(r"h", fmt, re.I):
                    ws.cell(r, cols[key]).number_format = "h:mm" if key == "time" else "hh:mm"
        for c in cols.values():  # long text must wrap inside its cell, like the recent rows of the sheet
            cell = ws.cell(r, c)
            if not cell.alignment.wrap_text or cell.alignment.vertical != "top":
                cell.alignment = cell.alignment.copy(wrap_text=True, vertical="top")
    end = start + len(rows) - 1
    for r in range(end + 1, old_end + 1):  # this day had more rows before: clear the leftovers
        for key, c in cols.items():
            if key == "sr" or (key == "time" and time_formula):
                continue  # row numbers and the Time Taken formula stay, like the sheet's other empty rows
            ws.cell(r, c).value = None
    if rows:  # the new rows get the column's dropdown too
        from openpyxl.utils import get_column_letter

        for key, (_, dv) in dropdowns.items():
            letter = get_column_letter(cols[key])
            if dv is not None and not any(rng.min_row <= start and end <= rng.max_row and rng.min_col <= cols[key] <= rng.max_col
                                          for rng in dv.sqref.ranges):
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
                        "next_plan": str(r.get("next_plan") or "").strip()[:1000],
                        # the Interns' sheet also has these columns
                        "client": str(r.get("client") or "").strip()[:200],
                        "assigned_by": str(r.get("assigned_by") or "").strip()[:100],
                        "activity_type": str(r.get("activity_type") or "").strip()[:100],
                        "start": _hhmm(r.get("start")), "end": _hhmm(r.get("end"))})
    return out[:MAX_ROWS]


def status_choices(listed: list[str] | None) -> list[str]:
    """The card's status dropdown: the sheet's own words for Completed and WIP."""
    listed = listed or DEFAULT_STATUSES
    out = []
    for word in ("Completed", "WIP"):
        if (c := _status(word, listed)) not in out:
            out.append(c)
    return out


def sheet_status(value: str, listed: list[str] | None) -> str:
    return _status(value, listed or DEFAULT_STATUSES)


def execution_time(start: str, end: str) -> str:
    """'10:00', '12:30' -> '2:30'; '' when either is missing or End isn't after Start."""
    a, b = _clock(start), _clock(end)
    if not a or not b:
        return ""
    m = (b.hour * 60 + b.minute) - (a.hour * 60 + a.minute)
    return f"{m // 60}:{m % 60:02d}" if m > 0 else ""


def user_rows(rows) -> list[dict]:
    """Rows the user edited in the approval card: kept as given, Time Taken worked out from Start and End."""
    out = clean_rows(rows)
    for r in out:
        r["time_taken"] = execution_time(r["start"], r["end"]) or r["time_taken"]
    return out


def with_times(rows: list[dict], edited) -> list[dict]:
    """The report's own rows with only Start and End taken from the card (TIMES_ONLY roles); Time Taken follows."""
    times = clean_rows(edited)
    for r, e in zip(rows, times):
        if e.get("start") and e.get("end") and execution_time(e["start"], e["end"]):
            r["start"], r["end"] = e["start"], e["end"]
            r["time_taken"] = execution_time(r["start"], r["end"])
    return rows


def _hhmm(value) -> str:
    t = _clock(value)
    return f"{t.hour:02d}:{t.minute:02d}" if t else ""


def schedule(rows: list[dict], day_start: int, total: int) -> list[dict]:
    """Start and End times for a sheet with those columns. When the user gave both for every task, they are kept and
    Time Taken follows from them; otherwise the working day (from the sheet's Working Hours) is split by weight, as
    for Time Taken, and the tasks are laid end to end from the start of the day."""
    if not rows:
        return rows
    if all(r.get("start") and r.get("end") and _clock(r["end"]) > _clock(r["start"]) for r in rows):
        for r in rows:
            a, b = _clock(r["start"]), _clock(r["end"])
            m = (b.hour * 60 + b.minute) - (a.hour * 60 + a.minute)
            r["time_taken"] = f"{m // 60}:{m % 60:02d}"
        return rows
    allocate_times(rows, total)
    at = day_start
    for r in rows:
        m = _minutes(r["time_taken"]) or ROUND_TO
        r["start"] = f"{at // 60:02d}:{at % 60:02d}"
        at = min(at + m, 23 * 60 + 59)
        r["end"] = f"{at // 60:02d}:{at % 60:02d}"
    return rows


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


# email table header -> row key (the Back Office task table: Activity | RM | Client Name | Brief Description | Status)
_TABLE_KEYS = (("description", ("description",)), ("client", ("client",)), ("assigned_by", ("rm", "requested by")),
               ("status", ("status",)), ("activity", ("activity", "category", "task")))


def rows_from_table(body_html: str) -> list[dict]:
    """One row per row of the report's task table (the email as it will be sent, with the user's edits), so the
    workbook always matches the email. Empty if the body has no such table."""
    import html as html_lib

    table = re.search(r"<table\b.*?</table>", body_html or "", re.S | re.I)
    if not table:
        return []
    trs = re.findall(r"<tr\b.*?</tr>", table.group(0), re.S | re.I)
    text = lambda cell: " ".join(html_lib.unescape(re.sub(r"<[^>]+>", " ", cell)).split())
    if len(trs) < 2:
        return []
    headers = [text(c).lower() for c in re.findall(r"<t[hd]\b.*?</t[hd]>", trs[0], re.S | re.I)]
    at = {}
    for key, words in _TABLE_KEYS:  # most specific first; a column serves one key
        for i, h in enumerate(headers):
            if i not in at.values() and any(re.search(r"(?<![a-z])" + re.escape(w) + r"(?![a-z])", h) for w in words):
                at[key] = i
                break
    if not {"activity", "description"} <= at.keys():
        return []
    rows = []
    for tr in trs[1:]:
        cells = [text(c) for c in re.findall(r"<td\b.*?</td>", tr, re.S | re.I)]
        if len(cells) <= max(at.values()):
            continue
        rows.append({k: cells[i] for k, i in at.items()})
    return clean_rows(rows)


def rows_for_report(body_html: str, model_rows, sheet_words: bool = False) -> list[dict]:
    """The rows to write: one per heading of the report as it will be sent. The model's own rows (if any) fill in
    time taken, status and next plan for the heading they match; anything they don't cover comes from the body.
    sheet_words (RMs and Research & Analytics, whose sheets have their own short style, e.g. "Review" / "SIP start",
    one-line descriptions): one model row per heading
    in order, and the row's Activity and Description are the model's, not the email's heading and paragraph."""
    rows = rows_from_body(body_html)
    given = clean_rows(model_rows)
    if not rows:
        return given
    if sheet_words and len(given) == len(rows):
        for r, g in zip(rows, given):
            for k in ("activity", "description", "client", "assigned_by", "activity_type", "start", "end",
                      "time_taken", "status"):
                r[k] = g.get(k) or r.get(k, "")
            r["weight"] = g.get("weight") or r.get("weight")
            r["next_plan"] = g["next_plan"] if g.get("next_plan") not in ("", "-", None) else r["next_plan"]
        return rows
    for r in rows:
        match = max(given, key=lambda g: _overlap(g["activity"], r["activity"]) * 3 + _overlap(g["description"], r["description"]),
                    default=None)
        if match and (_overlap(match["activity"], r["activity"]) or _overlap(match["description"], r["description"]) >= 3):
            r["time_taken"] = match["time_taken"] or r["time_taken"]
            r["weight"] = match["weight"] or r.get("weight")
            r["status"] = match["status"] or r["status"]
            r["next_plan"] = match["next_plan"] if match["next_plan"] not in ("", "-") else r["next_plan"]
            for k in ("client", "assigned_by", "activity_type", "start", "end"):
                r[k] = match[k] or r.get(k, "")
    return rows


def preview_grid(data: bytes, day: date, rows: list[dict], max_rows: int = 300) -> dict:
    """The filled workbook as plain text for a preview: {sheet, top: [[cell texts]] (the block above the table),
    headers, rows: [{cells, new}]} (new = a row written for `day`). Time Taken comes from the rows' own times, since
    a formula has no value until Excel opens the file; other formulas show empty."""
    from datetime import datetime as dt, time as tm

    from openpyxl import load_workbook

    wb = load_workbook(BytesIO(data))
    ws = _sheet(wb)
    header, cols = _layout(ws)
    last = _last_row(ws, header, cols)
    width = max(cols.values())

    def text(v) -> str:
        if v is None:
            return ""
        if isinstance(v, dt):
            return v.strftime("%d %b %Y") if (v.hour, v.minute) == (0, 0) else v.strftime("%d %b %Y %H:%M")
        if isinstance(v, date):
            return v.strftime("%d %b %Y")
        if isinstance(v, tm):
            return v.strftime("%H:%M")
        if isinstance(v, float) and v.is_integer():
            return str(int(v))
        s = str(v)
        return "" if s.startswith("=") else s

    top = []
    for r in range(1, header):
        cells = [text(ws.cell(r, c).value) for c in range(1, width + 1)]
        if any(cells):
            top.append([c for c in cells if c])
    first_new = last - len(rows) + 1
    if rows and first_new - 1 > header and _as_date(ws.cell(first_new - 1, cols["date"]).value) == day \
            and all(ws.cell(first_new - 1, c).value in (None, "") for k, c in cols.items() if k not in ("date", "sr")):
        first_new -= 1  # a sheet grouped by day: the day's date row is part of what this EOD adds
    out = []
    for r in range(max(header + 1, last - max_rows + 1), last + 1):
        cells = [text(ws.cell(r, c).value) for c in range(1, width + 1)]
        new = r >= first_new
        if new and "time" in cols and 0 <= r - first_new < len(rows):
            cells[cols["time"] - 1] = rows[r - first_new].get("time_taken") or cells[cols["time"] - 1]
        out.append({"cells": cells, "new": new})
    return {"sheet": ws.title, "top": top, "day": f"{day:%d %b %Y}",
            "headers": [text(ws.cell(header, c).value) for c in range(1, width + 1)], "rows": out}


def attachment_name(day: date) -> str:
    return f"Daily_Work_Report_{day:%d_%b_%Y}.xlsx"


# ---------- the template ----------
def _template_bytes(user_id: str) -> bytes:
    from pathlib import Path

    path = Path(template_path(user_id))
    if not path.is_file():
        raise ValueError(f"The Daily Work Report template isn't at {path}.")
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
    """The template for someone else: their name (and manager) in the header, no rows. Other sheets go, except the
    lists the dropdowns read from."""
    import auth
    from openpyxl import load_workbook

    wb = load_workbook(BytesIO(data))
    ws = _sheet(wb)
    header, cols = _layout(ws)
    for other in [w for w in wb.worksheets if w is not ws and "list" not in w.title.lower()]:
        wb.remove(other)
    cell = _label(ws, header, "name")
    if cell is not None:
        cell.value = auth.get_display_name(user_id) or user_id
    manager = auth.get_manager(user_id).get("manager_email")
    cell = _label(ws, header, "reporting to", "reports to", "manager")
    if cell is not None and manager and not cell.value:
        cell.value = auth.get_display_name(manager) or manager
    for r in range(header + 1, _last_row(ws, header, cols) + 1):  # keep the formatting, drop the values
        for key, c in cols.items():
            v = ws.cell(r, c).value
            if key != "sr" and not (isinstance(v, str) and v.startswith("=")):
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
        data = _template_bytes(user_id)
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
        return {"loaded": False, "error": f"The Daily Work Report template isn't at {template_path(user_id)}."}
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
