"""Sending EOD reports: the recipients are fixed by the app, never chosen by the model.

    To: the user's reporting manager (if they have one), then EOD_TO (always; .env EOD_TO, comma separated)
    Cc: EOD_CC (always; .env EOD_CC, comma separated), plus anyone the user explicitly asked to copy in

The agent writes the report and calls `send_eod_report(subject, body_html)`. That call always stops for the user's
approval (see agent.py): the web app shows the email exactly as it will go out, with To and Cc, and the user can
Approve, Decline, or "Add points" (the agent rewrites the report with them and asks again).
"""
import hashlib
import os
import re
import shutil
import uuid
from pathlib import Path

from langchain_core.tools import tool

import auth

def _emails(value: str) -> list[str]:
    return [e.strip().lower() for e in value.split(",") if e.strip()]


EOD_TO = _emails(os.getenv("EOD_TO", "manju@armstrong-cap.com"))  # always in To, after the reporting manager
EOD_CC = _emails(os.getenv("EOD_CC", "ranjitha@armstrong-cap.com"))  # always in Cc
TOOL_NAME = "send_eod_report"
PICK_TOOL = "confirm_eod_items"  # "Should these go in?": the user ticks the doubtful items to keep, in a card

# ---------- attachments the user adds to their next EOD (in the approval card) ----------
# Stored on disk per user until the EOD is sent (then removed). Only these files are ever uploaded with the email;
# Composio's general auto-upload stays off, so the model can't attach arbitrary files from this computer.
UPLOAD_DIR = Path(os.getenv("EOD_UPLOAD_DIR", Path(__file__).parent / "uploads"))
MAX_FILES = 10
MAX_TOTAL = 20 * 1024 * 1024  # Gmail's limit is ~25 MB after encoding
BLOCKED = {".exe", ".bat", ".cmd", ".com", ".scr", ".msi", ".js", ".vbs", ".ps1", ".jar", ".dll", ".lnk"}  # Gmail blocks these


def _user_dir(user_id: str) -> Path:
    return UPLOAD_DIR / hashlib.sha256(user_id.encode()).hexdigest()[:20]


def _safe_name(name: str) -> str:
    base = Path(name or "file").name
    stem = re.sub(r"[^\w .()\-]+", "_", Path(base).stem).strip(" ._") or "file"
    return f"{stem[:100]}{Path(base).suffix.lower()[:10]}"


def list_attachments(user_id: str) -> list[dict]:
    d = _user_dir(user_id)
    if not d.exists():
        return []
    out = []
    for item in sorted(d.iterdir(), key=lambda p: p.stat().st_mtime):
        files = [f for f in item.iterdir() if f.is_file()] if item.is_dir() else []
        if files:
            out.append({"id": item.name, "name": files[0].name, "size": files[0].stat().st_size, "path": files[0]})
    return out


def add_attachment(user_id: str, filename: str, data: bytes) -> dict:
    name = _safe_name(filename)
    if Path(name).suffix in BLOCKED:
        raise ValueError(f"Gmail doesn't allow {Path(name).suffix} files as attachments.")
    if not data:
        raise ValueError("That file is empty.")
    current = list_attachments(user_id)
    if len(current) >= MAX_FILES:
        raise ValueError(f"You can attach up to {MAX_FILES} files.")
    if sum(a["size"] for a in current) + len(data) > MAX_TOTAL:
        raise ValueError("Attachments can add up to 20 MB in total (Gmail's limit).")
    item = _user_dir(user_id) / uuid.uuid4().hex[:12]
    item.mkdir(parents=True)
    (item / name).write_bytes(data)
    return {"id": item.name, "name": name, "size": len(data)}


def remove_attachment(user_id: str, attachment_id: str) -> None:
    if re.fullmatch(r"[0-9a-f]{12}", attachment_id or ""):
        shutil.rmtree(_user_dir(user_id) / attachment_id, ignore_errors=True)


def clear_attachments(user_id: str) -> None:
    shutil.rmtree(_user_dir(user_id), ignore_errors=True)


def public_attachments(user_id: str) -> list[dict]:
    return [{k: a[k] for k in ("id", "name", "size")} for a in list_attachments(user_id)]


_NAME_IN_HEADER = re.compile(r'^\s*"?([^"<>@]+?)"?\s*<[^>]+>\s*$')


def name_from_sent_mail(user_id: str) -> str | None:
    """The name on the user's own sent mail, e.g. 'Aishwarya Singh' from 'Aishwarya Singh <a@b.com>'."""
    from day_mail import _executor

    data = _executor(user_id)("GMAIL_FETCH_EMAILS", {"query": "in:sent", "max_results": 10,
                                                     "include_payload": False, "verbose": False})
    names = []
    for m in data.get("messages") or []:
        match = _NAME_IN_HEADER.match(m.get("sender") or "")
        if match and user_id in (m.get("sender") or "").lower():
            names.append(match.group(1).strip())
    return max(set(names), key=names.count) if names else None  # the most used one


def user_name(user_id: str) -> str | None:
    """Saved display name, or read once from the user's sent mail and saved. None if it can't be found."""
    name = auth.get_display_name(user_id)
    if name:
        return name
    try:
        name = name_from_sent_mail(user_id)
    except Exception:  # Gmail not reachable: the agent will ask once and save the answer
        return None
    return auth.set_display_name(user_id, name) if name else None


def recipients(user_id: str, extra_cc: list[str] | None = None) -> dict:
    """{to: [...], cc: [...]} for this user's EOD.
    To: reporting manager (if any) + EOD_TO.  Cc: EOD_CC + anything the user asked to copy in. No duplicates, never
    the user themself."""
    to, cc = [], []
    manager = auth.get_manager(user_id)
    for e in [manager["manager_email"], *EOD_TO]:
        e = auth.normalize_email(e or "")
        if e and e != user_id and e not in to:
            to.append(e)
    for e in [*EOD_CC, *(extra_cc or [])]:
        e = auth.normalize_email(e or "")
        if e and e != user_id and e not in to and e not in cc:
            cc.append(e)
    return {"to": to, "cc": cc}


def fixed_recipients() -> dict:
    """The addresses every EOD goes to, whatever the manager: shown on the sign-in screen and in the sidebar."""
    return {"eod_to": EOD_TO, "eod_cc": EOD_CC}


def preview(user_id: str, args: dict) -> list[dict]:
    """The approval card for a send_eod_report call: the email as Gmail will send it."""
    r = recipients(user_id, args.get("extra_cc"))
    return [{
        "tool": "GMAIL_SEND_EMAIL",
        "kind": "eod",  # the web app offers "Add points" on this card
        "arguments": {"to": r["to"], **({"cc": r["cc"]} if r["cc"] else {}), "subject": args.get("subject", ""),
                      **_work_report_preview(user_id, args),
                      "body": final_body(args.get("body_html", "")), "is_html": True},
    }]


def _report_day(value, subject: str = "") -> "date | None":
    """The EOD's day: report_date (YYYY-MM-DD), else a date in the subject ("EOD Report – 04 Dec 2026"), else today."""
    from datetime import date, datetime

    from datetime_tools import TZ

    try:
        return date.fromisoformat(str(value or "")[:10])
    except ValueError:
        pass
    m = re.search(r"(\d{1,2})\s+([A-Za-z]{3,9})\s+(\d{4})", subject or "")
    if m:
        try:  # "Dec" and "December" both start with the 3-letter month
            return datetime.strptime(f"{m.group(1)} {m.group(2)[:3]} {m.group(3)}", "%d %b %Y").date()
        except ValueError:
            pass
    return datetime.now(TZ).date()


def _store_sent(user_id: str, subject: str, body_html: str, report_date: str | None) -> None:
    """Keep a sent EOD as that day's row in daily_summaries (plain text, subject first; replaces an earlier send)."""
    import html as htmllib

    import summaries

    text = re.sub(r"(?is)<(script|style|head)\b.*?</\1>", " ", final_body(body_html))
    text = re.sub(r"(?i)<br\s*/?>|</(p|div|tr|li|h\d|blockquote|table)>", "\n", text)
    text = htmllib.unescape(re.sub(r"<[^>]+>", " ", text))
    text = "\n".join(" ".join(line.split()) for line in text.splitlines())
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    summaries.save_daily(user_id, _report_day(report_date, subject), f"{subject.strip()}\n\n{text}".strip(), "eod")


def _uses_work_report(user_id: str) -> bool:
    """Tech & Automation, Intern, Relationship Manager and Back Office EODs always carry their work report sheet."""
    import work_report

    return auth.get_role(user_id) in work_report.ROLES


def _work_rows(user_id: str, args: dict) -> list[dict]:
    import work_report

    role = auth.get_role(user_id)
    if role in work_report.GROUPED:  # Back Office: the email's task table is the sheet's rows, edits included
        return work_report.rows_from_table(final_body(args.get("body_html", ""))) \
            or work_report.clean_rows(args.get("work_rows"))
    times_only = role in work_report.TIMES_ONLY
    if args.get("final_rows") and not times_only:  # the rows as the user edited them in the approval card, as they are
        return work_report.user_rows(args["final_rows"])
    if args.get("final_rows"):  # RMs: only their Start / End times; everything else is worked out as before
        return work_report.with_times(_work_rows(user_id, {**args, "final_rows": None}), args["final_rows"])
    if not _uses_work_report(user_id):
        return work_report.clean_rows(args.get("work_rows"))
    # RMs and Research & Analytics keep their sheet's own short style: the model's Activity and one-line Description
    short = times_only or role in work_report.DATED_ONCE
    rows = work_report.rows_for_report(final_body(args.get("body_html", "")), args.get("work_rows"), sheet_words=short)
    doc = work_report.get(user_id) if rows else None
    hours = work_report.working_hours(doc["data"]) if doc and "start" in work_report.describe(doc["data"])["columns"] else None
    if times_only and not hours:  # RMs set Start / End in the card even when their sheet only has Execution Time
        hours = (work_report.working_hours(doc["data"]) if doc else None) or (work_report.DAY_START, work_report.WORKING_MINUTES)
    if hours:  # a sheet with Start / End Time (the Interns'): the working day laid out task after task
        return work_report.schedule(rows, *hours)
    return work_report.allocate_times(rows)  # the 8:30 working day split by each task's weight


def _work_report_preview(user_id: str, args: dict) -> dict:
    """The approval card line for the Daily Work Report workbook (Tech & Automation, or a report with work_rows)."""
    import work_report

    rows = _work_rows(user_id, args)
    if not rows:
        return {"work_report": "Not attached: the report has no tasks to fill in."} if _uses_work_report(user_id) else {}
    day = _report_day(args.get("report_date"), args.get("subject", ""))
    if not work_report.get(user_id):
        return {"work_report": f"Not attached: the Daily Work Report template isn't at {work_report.template_path(user_id)}."}
    # shown in the card's attachment list (as a file), with the rows it adds
    timed = any(r.get("start") for r in rows)  # the Interns' sheet: Start / End Time, editable in the card
    out = {"name": work_report.attachment_name(day), "day": f"{day:%d %b %Y}",
           "rows": [{"activity": r["activity"], "status": r["status"],
                     "time_taken": f"{r['start']}–{r['end']}" if r.get("start") else r["time_taken"]} for r in rows]}
    if timed:
        doc = work_report.get(user_id)
        listed = work_report.dropdown_lists(doc["data"]).get("status") if doc else None
        for r in rows:  # the sheet's own words, so the dropdown shows the right entry
            r["status"] = work_report.sheet_status(r["status"], listed)
        out["editable"] = {"rows": rows, "statuses": work_report.status_choices(listed),
                           "times_only": auth.get_role(user_id) in work_report.TIMES_ONLY}
    return {"work_report_file": out}


def final_body(body_html: str) -> str:
    """The body exactly as it will be sent. A Back Office task table gets its Summary line recounted from the rows."""
    from role_formats import fix_back_office_summary

    return fix_back_office_summary(body_html)


def filled_work_report(user_id: str, args: dict) -> "tuple[object, list[dict], bytes] | None":
    """(day, rows, workbook bytes): the user's workbook with the day's rows written in, exactly as it would be
    attached. None when the report has no rows or there is no workbook."""
    import work_report

    rows = _work_rows(user_id, args)
    day = _report_day(args.get("report_date"), args.get("subject", ""))
    doc = work_report.get(user_id) if rows else None
    if not doc:
        return None
    role = auth.get_role(user_id)
    grouped = True if role in work_report.GROUPED else None
    dated_first = True if role in work_report.DATED_ONCE else None
    return day, rows, work_report.fill(doc["data"], day, rows, grouped=grouped, dated_first=dated_first)[0]


def _work_report_file(user_id: str, args: dict) -> "tuple[Path, bytes] | None":
    """The day's rows written into the user's workbook, saved to a temporary file for the email (None if not used)."""
    import work_report

    filled = filled_work_report(user_id, args)
    if not filled:
        return None
    day, _, data = filled
    folder = UPLOAD_DIR / "_generated" / _user_dir(user_id).name
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / work_report.attachment_name(day)
    path.write_bytes(data)
    return path, data


def send(user_id: str, subject: str, body_html: str, extra_cc: list[str] | None = None,
         report_date: str | None = None, work_rows: list | None = None, final_rows: list | None = None) -> dict:
    from composio.core.models._files import FileUploadable

    from composio_setup import client

    r = recipients(user_id, extra_cc)
    args = {"user_id": "me", "recipient_email": r["to"][0], "extra_recipients": r["to"][1:], "cc": r["cc"],
            "subject": subject, "body": final_body(body_html), "is_html": True}
    c = client()
    files = list_attachments(user_id)
    workbook = _work_report_file(user_id, {"subject": subject, "body_html": body_html,
                                           "report_date": report_date, "work_rows": work_rows,
                                           "final_rows": final_rows})
    if workbook:
        files = [*files, {"name": workbook[0].name, "path": workbook[0]}]
    if files:  # upload exactly the user's files to Composio, then hand Gmail their {name, mimetype, s3key}
        args["attachment"] = [
            FileUploadable.from_path(client=c.tools._client, file=a["path"], tool="GMAIL_SEND_EMAIL", toolkit="gmail")
            .model_dump()
            for a in files
        ]
    account = auth.verified_accounts(user_id).get("gmail")  # the mailbox confirmed at sign-in
    res = c.tools.execute(
        "GMAIL_SEND_EMAIL", args, user_id=user_id, dangerously_skip_version_check=True,
        **({"connected_account_id": account} if account else {}),
    )
    data = res if isinstance(res, dict) else getattr(res, "__dict__", {})
    if workbook:
        shutil.rmtree(workbook[0].parent, ignore_errors=True)
    if data.get("successful") is False or data.get("error"):
        return {"sent": False, "error": str(data.get("error") or "Gmail did not accept the email.")}
    clear_attachments(user_id)  # sent: the next EOD starts without attachments
    try:  # the EOD is stored only now that it was sent (the dashboard and monthly summaries read it)
        _store_sent(user_id, subject, body_html, report_date)
    except Exception as e:  # noqa: BLE001 - it was sent; storing it must not turn that into an error
        print(f"Couldn't store the sent EOD for {user_id}: {type(e).__name__}: {e}")
    if workbook:  # the filled-in workbook is the starting point for the next EOD
        import work_report

        doc = work_report.get(user_id)
        work_report.put(user_id, doc["filename"] if doc else workbook[0].name, workbook[1])
    return {"sent": True, "to": r["to"], "cc": r["cc"], "attachments": [a["name"] for a in files]}


TECH_ROWS_DOC = """
            work_rows: REQUIRED for this user (Tech & Automation): exactly one row per numbered heading, in order,
                {activity, description, weight, status ("Completed" or "WIP"), next_plan}. weight is that task's
                share of the day as a percentage (all rows together about 100), judged from how much work it was:
                its size and difficulty, how long its Claude Code sessions, meetings and email threads ran, and how
                much of the report it fills. Give every row a weight. The app splits the 8:30 working day by these
                weights into Time Taken (always adding up to 8:30), writes the rows into the user's Daily Work
                Report workbook and attaches it; never mention it or any times in the body."""


INTERN_ROWS_DOC = """
            work_rows: REQUIRED for this user ({who}): exactly one row per numbered heading, in order,
                {{activity, description, client, assigned_by, activity_type, weight, status, next_plan, start, end}}.
                client: the client the task was for, or "Internal". assigned_by: {assigned}{rms}; "-" if not
                known. activity_type: exactly one of {types}.
                status: {statuses}. weight: that task's share of the day as a percentage (all rows together about
                100), judged from how much work it was. start / end: "HH:MM" ONLY when the user gave the times;
                otherwise leave them out and the app lays the working day out task by task from the weights.
                The app writes the rows into the user's EOD Report workbook and attaches it; never mention it or
                any times in the body."""


def _intern_rows_doc(user_id: str, role: str = "Intern") -> str:
    """The Intern's (or RM's) work_rows contract, with the dropdown lists of their own workbook."""
    import work_report

    lists = {}
    doc = work_report.get(user_id)
    if doc:
        try:
            lists = work_report.dropdown_lists(doc["data"])
        except ValueError:
            pass
    quote = lambda xs: ", ".join(f'"{x}"' for x in xs)
    rms = lists.get("assigned_by")
    rm = role == "Relationship Manager"
    return INTERN_ROWS_DOC.format(
        who=role,
        assigned=("the user's own first name for their own client work, or the colleague who asked for it"
                  if rm else "who gave the task (an RM or colleague, first name)"),
        rms=f" (the sheet's list: {quote(rms)})" if rms else "",
        types=quote(lists.get("type") or ["Research / Analysis", "Portfolio Analysis", "Portfolio Reallocation",
                                          "Data Collection", "Client Report", "Documentation", "Training / Learning", "Other"]),
        statuses=" or ".join(f'"{x}"' for x in (lists.get("status") or ["Completed", "WIP (Work in Progress)"])))


RM_ROWS_DOC = """
            work_rows: REQUIRED for this user (Relationship Manager): exactly one row per numbered heading, in order,
                {{activity, description, client, weight, status, next_plan}}. activity: the kind of work in a few
                words, as RMs write it in their sheet's Activity List, e.g. "SIP start", "Review", "Additional
                Lumpsum", "Follow up", "Meeting", "Onboarding", "Redemption". description: a short line of what was
                done and where it stands, e.g. "Coordinated the 50K SIP start; nominee details to be updated".
                client: the client's name as in the email, meeting or Client Tracker, or "Internal" for internal
                work.{extra} status: {statuses}. next_plan: that task's next step (the matching Next Plan of Action
                line), or "-". weight: that task's share of the day as a percentage (all rows together about 100),
                judged from how much work it was. The app turns the weights into Start / End times (the user can
                correct only those before sending) and Execution Time, writes the rows into the user's Daily Work
                Report workbook and attaches it; never mention it or any times in the body."""


def _rm_rows_doc(user_id: str) -> str:
    """The RM's work_rows contract, with the columns and lists of their own workbook (their upload or the RM sheet)."""
    import work_report

    cols, lists = set(), {}
    doc = work_report.get(user_id)
    if doc:
        try:
            cols = set(work_report.describe(doc["data"])["columns"])
            lists = work_report.dropdown_lists(doc["data"])
        except ValueError:
            pass
    quote = lambda xs: ", ".join(f'"{x}"' for x in xs)
    extra = ""
    if "type" in cols:
        extra += f" activity_type: exactly one of {quote(lists.get('type') or ['Other'])}."
    if "assigned_by" in cols:
        extra += " assigned_by: the user's own first name for their own client work, or the colleague who asked."
    return RM_ROWS_DOC.format(extra=extra, statuses=" or ".join(
        f'"{x}"' for x in (lists.get("status") or ["Completed", "WIP"])))


BACK_OFFICE_ROWS_DOC = """
            work_rows: not needed for this user (Back Office): the app writes each row of the report's task table
                (Activity | RM | Client Name | Brief Description of Activity | Status) into the user's EOD sheet,
                under a row with the day's date, and attaches it; never mention the sheet in the body.
                Activity: the request type in the sheet's own words{activities}. RM: the RM the task was for, first
                name as in the sheet{rms}; "Others" if none. Status: "Completed" or "WIP"."""


def _back_office_rows_doc(user_id: str) -> str:
    """The Back Office contract, with the Activity and RM words already used in their own sheet."""
    import work_report

    words = {}
    doc = work_report.get(user_id)
    if doc:
        try:
            words = work_report.sheet_words(doc["data"], limit=30)
        except ValueError:
            pass
    quote = lambda xs: ", ".join(f'"{x}"' for x in xs)
    return BACK_OFFICE_ROWS_DOC.format(
        activities=f" (used so far: {quote(words['activity'])}; a new kind of request may get a new short name)"
        if words.get("activity") else ', e.g. "SIP Start", "SIP Stop", "Purchase", "Redemption", "NIGO", "KYC Offline"',
        rms=f" ({quote(words['assigned_by'])})" if words.get("assigned_by") else "")


RESEARCH_ROWS_DOC = """
            work_rows: REQUIRED for this user (Research & Analytics): exactly one row per numbered heading, in order,
                {{activity, description, status}}. activity: the kind of work in one to three words, in the words of
                the user's own sheet{activities}; a new kind of work may get a new short name. description: ONE short
                line of about 6-12 words saying what was done and for whom, e.g. "Large & Mid cap fund rebalance for
                a client review" or "Home loan prepayment schedule versus investing comparison"; never the email paragraph.
                status: {statuses}. The app writes the rows into the user's Daily Work Report workbook (the date on
                the day's first row) and attaches it; never mention it in the body."""


def _research_rows_doc(user_id: str) -> str:
    """The Research & Analytics contract, with the Activity words and statuses of their own sheet."""
    import work_report

    words, lists = {}, {}
    doc = work_report.get(user_id)
    if doc:
        try:
            words = work_report.sheet_words(doc["data"], limit=25)
            lists = work_report.dropdown_lists(doc["data"])
        except ValueError:
            pass
    quote = lambda xs: ", ".join(f'"{x}"' for x in xs)
    return RESEARCH_ROWS_DOC.format(
        activities=f" (used so far: {quote(words['activity'])})" if words.get("activity")
        else ', e.g. "Research", "Market Development Updates", "Portfolio Review", "Portfolio Rebalance"',
        statuses=" or ".join(f'"{x}"' for x in (lists.get("status") or ["Completed", "WIP(Work in Progress)"])))


def eod_tools(user_id: str) -> list:
    @tool(TOOL_NAME)
    def send_eod_report(subject: str, body_html: str, extra_cc: list[str] | None = None,
                        report_date: str | None = None, work_rows: list[dict] | None = None,
                        final_rows: list[dict] | None = None) -> dict:
        """Send the user's EOD report by email. ALWAYS use this for EOD reports, never GMAIL_SEND_EMAIL.

        The app adds the recipients itself (the reporting manager and the fixed EOD list in To, the fixed Cc list in Cc), so never
        ask the user who it goes to. The user sees the email and approves it, declines it, or adds points first.
        Files the user attaches in that review are added to the email automatically: never ask for attachments,
        and don't name attachment files in the body.

        Args:
            subject: e.g. "EOD Report – 24 Nov 2026".
            body_html: The full report in simple HTML (<p>, <strong>, <br>), in the EOD shape from your instructions.
            extra_cc: Only if the user explicitly asks to copy someone else in; otherwise leave empty.
            report_date: The day the EOD covers, YYYY-MM-DD. Always give it.
            final_rows: Never set this: the app fills it in with the user's own edits.
            work_rows: Only when your instructions ask for Daily Work Report rows: one per numbered heading,
                {activity, description, time_taken ("H:MM"), status ("Completed" or "WIP"), next_plan}. The app
                writes them into the user's workbook and attaches it; never mention the workbook in the body.
        """
        try:
            return send(user_id, subject, body_html, extra_cc, report_date, work_rows, final_rows)
        except Exception as e:  # network, expired Google connection, ...
            return {"sent": False, "error": str(e)}

    @tool
    def save_my_name(name: str) -> str:
        """Save the name the user wants on their emails and EODs (the sign-off), e.g. 'Aishwarya Singh'.
        Call this when the user tells you their name or asks you to sign differently. It is used in every chat."""
        try:
            return f"Saved. Emails and EODs will be signed '{auth.set_display_name(user_id, name)}'."
        except ValueError as e:
            return str(e)

    if _uses_work_report(user_id):  # make the rows (with time taken) part of the tool's own contract
        doc = send_eod_report.description
        start = doc.find("work_rows:")
        if start != -1:
            role = auth.get_role(user_id)
            rows_doc = (_intern_rows_doc(user_id, role) if role == "Intern" else _rm_rows_doc(user_id)
                        if role == "Relationship Manager" else _back_office_rows_doc(user_id)
                        if role == "Back Office" else _research_rows_doc(user_id)
                        if role == "Research & Analytics" else TECH_ROWS_DOC)
            send_eod_report.description = doc[:start].rstrip() + rows_doc
    return [send_eod_report, save_my_name, pick_tool()]


def _pick_items(items) -> list[dict]:
    """The doubtful items as [{title, reason}], at most 6, empty titles dropped."""
    out = []
    for i in items or []:
        if isinstance(i, dict) and str(i.get("title") or "").strip():
            out.append({"title": str(i["title"]).strip()[:200], "reason": str(i.get("reason") or "").strip()[:200]})
    return out[:6]


def pick_tool():
    @tool(PICK_TOOL)
    def confirm_eod_items(items: list[dict], keep: list[int] | None = None) -> str:
        """Ask the user which doubtful conversations or meetings go in their EOD. The app shows them as a card with a
        tick box per item; the user ticks the ones to keep. Call it once, after read_day_emails and before
        send_eod_report, only when something is genuinely doubtful.

        Args:
            items: The doubtful items, the most doubtful first, at most 6: {title, reason}. title says what it is in a
                few words, as the heading of the email or meeting (e.g. "SIP renewal for the Mehta family"), and you
                may name the sender or client; reason says why you are unsure (e.g. "you were only in Cc").
            keep: Never set this: the app fills it in with what the user ticked.
        """
        listed = _pick_items(items)
        if not listed:
            return "Nothing to ask about."
        chosen = {n for n in keep or [] if isinstance(n, int)}
        kept = [f"- {i['title']}" for n, i in enumerate(listed) if n in chosen]
        left = [f"- {i['title']}" for n, i in enumerate(listed) if n not in chosen]
        return ("The user decided. Put these in the EOD:\n" + ("\n".join(kept) or "- none") +
                "\nLeave these out:\n" + ("\n".join(left) or "- none") +
                "\nNow write the report and call send_eod_report. Don't ask about these again.")

    return confirm_eod_items


def pick_preview(args: dict) -> list[dict]:
    """The card for confirm_eod_items: one tick box per doubtful item."""
    return [{"tool": PICK_TOOL, "kind": "eod_pick", "arguments": {"items": _pick_items(args.get("items"))}}]
