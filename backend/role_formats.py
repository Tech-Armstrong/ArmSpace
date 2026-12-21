"""EOD formats per role (the role is chosen at sign-in and stored in users.role).

Each role can have:
- "eod": instructions added to the assistant's prompt; they replace the general EOD shape for that user;
- "notes": extra things to pull out of every email conversation when reading the day's mail (day_mail.py).

Roles without an entry use the general EOD format in agent.py.
"""
import html
import re

# Back Office EOD: a task log table, one row per task (the team's existing sheet format).
BACK_OFFICE_COLUMNS = ["Date", "Client", "Requested by", "Category", "Task", "Description", "Start", "End",
                       "Time taken", "Status", "Next plan / Remarks"]

_TH = 'style="border:1px solid #cfcfcf;padding:6px 8px;background:#f2f2f2;text-align:left;vertical-align:top"'
_TD = 'style="border:1px solid #cfcfcf;padding:6px 8px;text-align:left;vertical-align:top"'
_TABLE_TEMPLATE = (
    '<table style="border-collapse:collapse;font-family:Arial,sans-serif;font-size:13px">'
    "<tr>" + "".join(f"<th {_TH}>{c}</th>" for c in BACK_OFFICE_COLUMNS) + "</tr>"
    "<tr>" + "".join(f"<td {_TD}>…</td>" for _ in BACK_OFFICE_COLUMNS) + "</tr>"
    "</table>"
)

ROLE_FORMATS: dict[str, dict[str, str]] = {
    "Tech & Automation": {
        "eod": """EOD format for this user (Tech & Automation) - use this INSTEAD of the general rule of 3-4 lines
per section; everything else in the general EOD shape stays (greeting, intro line, numbered bold headings
"<Topic> – <status>", Next Plan of Action, Regards):
- Under EVERY numbered heading write ONE short paragraph of 2-3 sentences (about 35-60 words in total), so it
  reads as 2-3 lines in the email. In HTML that is a single <p> right after the heading's <p><strong>…</strong></p>,
  with the sentences one after another in the same <p>: NEVER one <p> per sentence, no line breaks, no bullets.
  Sentences are past tense and plain: what was built, changed, fixed, tested or delivered, and the result. Name the
  system or feature; no file paths, code, tool names or jargon a manager wouldn't follow.
- One heading per project or feature. Small related items go into the same paragraph; if a paragraph would need more
  than 3 sentences, split the work into two headings instead.
- Headings are ONLY for work the user did. NEVER write a heading (or a line) about email triage, "no work emails",
  excluded notifications, security alerts, or a source that had nothing: if the email had no work, the report is
  simply the other headings. Each heading is "<Project or feature> – <Completed / In progress>".
- The same applies when the user adds points: each point goes into its heading's paragraph (or a new heading),
  keeping every paragraph at 2-3 sentences.
- Daily Work Report rows: the app writes one row per numbered heading into the user's workbook and attaches it to
  the email (Activity from the heading, Description from its lines). When you call send_eod_report, ALWAYS also pass
  report_date (the EOD's day, YYYY-MM-DD) and work_rows with exactly ONE row per numbered heading, in the same
  order, so the time taken and next plan are filled in too:
  * activity: the heading's topic without the status, e.g. "EOD Automation – Claude Code Integration"
  * description: that heading's paragraph
  * weight: the task's share of the working day as a percentage (all rows together about 100). Judge it from how
    much work it was: its size and difficulty, how long its Claude Code sessions, meetings and email threads ran,
    and how much of the report it fills. The app splits the fixed 8:30 working day by these weights into each row's
    Time Taken, so the day always adds up to 8:30; never write times yourself.
  * status: "Completed" or "WIP", matching the heading
  * next_plan: that heading's next step (the matching Next Plan of Action line), or "-"
  The app writes these rows into the user's Daily Work Report workbook and attaches it to the email. Never mention
  the workbook, the attachment or time taken in the email body.""",
    },
    "Intern": {
        "eod": """EOD format for this user (Intern) - use this INSTEAD of the general rule of 3-4 lines per section;
everything else in the general EOD shape stays (greeting, intro line, numbered bold headings "<Task> – <status>",
Next Plan of Action, Regards):
- Under EVERY numbered heading write ONE short paragraph of 2-3 sentences (about 35-60 words in total), in the first
  person and past tense: what was studied, analysed, prepared or delivered, for whom, and the result. Name the fund,
  client, report or model. In HTML that is a single <p> right after the heading's <p><strong>…</strong></p>: never
  one <p> per sentence, no bullets.
- One heading per task. Write the work, not the email: "Prepared the risk profile summary for Mr. Shah" - never
  "Received an email from Rahul asking for...". Leave out newsletters, notifications and threads with no work.
- Each heading is "<Task> – <Completed / In progress>". When the user adds points, put each into its heading's
  paragraph or a new heading.
- EOD Report rows: the app writes one row per numbered heading into the user's EOD Report workbook and attaches it to
  the email. When you call send_eod_report, ALWAYS also pass report_date (YYYY-MM-DD) and work_rows with exactly ONE
  row per numbered heading, in the same order:
  * activity: the heading's task without the status, e.g. "APEX Long Short Fund Analysis"
  * description: that heading's paragraph
  * client: the client the task was for (normal case), or "Internal" for research, learning and internal work
  * assigned_by: who gave the task (the RM or colleague who asked, first name), "-" if not known
  * activity_type: one of the sheet's Activity Types (listed in the send_eod_report tool), e.g. learning a topic is
    "Training / Learning", fund or market research is "Research / Analysis"
  * weight: the task's share of the working day as a percentage (all rows together about 100), from how much work
    it was. The app lays the working day out from these weights into Start and End times.
  * start / end: only when the user told you the times ("HH:MM"); otherwise leave them out
  * status: "Completed" or "WIP (Work in Progress)" (or another status from the tool's list), matching the heading
  * next_plan: that task's next step (the matching Next Plan of Action line), or "-"
  Never mention the workbook, the attachment or any times in the email body.""",
    },
    "Relationship Manager": {
        "eod": """EOD format for this user (Relationship Manager) - use this INSTEAD of the general rule of 3-4 lines
per section; everything else in the general EOD shape stays (greeting, intro line, numbered bold headings,
Next Plan of Action, Regards):
- ONE numbered heading per task: a client interaction or piece of work, e.g. "**1. Fund allocation discussion –
  Completed**", "**2. SIP top-up proposal – In progress**". Work for the same client on the same topic (an email, a
  meeting and a logged call about it) is ONE task: merge it under one heading.
- Under EVERY heading write ONE short paragraph of 2-3 sentences (about 30-55 words), so it reads as 2-3 lines in
  the email. In HTML that is a single <p> right after the heading's <p><strong>…</strong></p>, the sentences one
  after another in it: never one <p> per sentence, no bullets. Say what was done, the key specifics (funds,
  products, amounts, decisions) and where it stands.
- Write the WORK, never the email. Start with the action the user took: "Discussed the fund allocation with the
  client.", "Shared the SIP top-up proposal with the client.", "Followed up with the client on pending KYC
  documents.", "Explained the exit load on the debt fund switch." NEVER write "Received an email from the client
  about…", "Sent an email to…", "Replied to the mail…", "Got a call…", "As per the mail…". A request that came in
  and that the user is handling is written as the task: "Took up the client's request to restructure the
  portfolio." Say "the client" (or "a prospect", "the team"), not names.
- Include only what is worth a manager's attention: client conversations, meetings, reviews, proposals,
  transactions and follow-ups the user handled, references received, and work the user completed. Leave out mail
  that only informs (FYI, CC copies, circulars, fund house or AMC mailers, NAV, factsheet or MIS reports) unless the
  user acted on it, personal calendar blocks and tasks (bills, errands), and anything with nothing the user did.
- Sources, all in the same format: `work_threads`, `meetings`, `client_tracker` (conversations logged, meetings done,
  reminders done, references and reviews recorded that day) and `tasks_completed` (Google Tasks completed that day).
  Every work item in them must be in a heading. A logged conversation's next step or follow-up date and a meeting's
  next steps go to Next Plan of Action ("Follow up with the client on 22 Dec on the ELSS switch.").""",
        "notes": """This user is a Relationship Manager (wealth management). Be selective in STEP 1: also mark as NOT WORK
mail that only informs and asks nothing of the user when the user did not reply or act on it that day (FYI or CC
copies, internal circulars and announcements, fund house / AMC mailers, NAV, factsheet, MIS or other routine
reports). A client's or colleague's request the user needs to handle IS work, even without a reply yet.
In NOTES, write every line as the work itself, starting with the action, e.g. "- Discussed the fund allocation with
the client: 60% equity, 40% debt" - never "Received an email from the client about the fund allocation" or "Sent a
mail to the client". Keep the specifics: funds, schemes, amounts, SIPs, decisions, what the client asked for.""",
    },
    "Back Office": {
        "eod": f"""EOD format for this user (Back Office) - use this INSTEAD of the general EOD shape above
- The EOD is a task log: ONE TABLE ROW PER TASK, with these columns in this order:
  {" | ".join(BACK_OFFICE_COLUMNS)}
  * Date: the report's day as DD-Mon-YYYY (e.g. 12-Nov-2026).
  * Client: the client (investor) the task is ABOUT. If the task concerns any specific client's account - a
    client name, client code (e.g. ARM102953B), folio, PAN, SIP/XSIP registration, mandate, order or transaction for
    an investor - put that client's name here, even when the request came from a colleague (operations, RM,
    back office) or the category is Operations. The client is the ACCOUNT HOLDER (investor), never a nominee, joint
    holder, guardian, family member or bank named in the details: a nominee update for Vinod's folio is client
    "Vinod Muniyappa", not the nominee. Write names in normal case ("Sandeep Choudhary", not "SANDEEP
    CHOUDHARY"). If the emails only give a client code, write the code. A mistake, correction or follow-up on a
    client's transaction (wrong SIP link, failed order, NIGO) is part of that client's row, not an Internal row. Use "Internal" ONLY for work with no client
    at all (templates, internal models, research, team process). Copy the CLIENT from the notes.
  * Requested by: the person who asked for the task (first name is enough, e.g. "Rahul"); "Self" if the user
    started it. Colleagues' names are allowed in THIS column only.
  * Category, exactly one of: Redemption, Purchase / Lumpsum, SIP registration, SIP cancellation, Switch, STP, SWP,
    KYC / Documentation, Folio / Mandate update, Portfolio report, Research / Analysis, Operations, Other.
    Models, dashboards, spreadsheets, analysis and research are "Research / Analysis"; "KYC / Documentation" is only
    for client KYC and documents; portfolio reviews and performance reports for a client are "Portfolio report".
  * Task: a short title, e.g. "Client Risk Assessment Model" or "Redemption – HDFC Balanced Advantage".
  * Description: 2-4 full sentences in the first person on what was done, with every specific detail from the
    emails: scheme/fund, folio, amount or units, what the client asked for, what was submitted, approved or built.
  * Start / End: times as HH:MM (24h), ONLY if the user gave them (in their points or in an email they wrote).
    Never work them out from email send times; write "00:00" otherwise. Time taken: write "0:00"; the app
    calculates it from Start and End (the user can edit the times in the approval card).
  * Status: "Completed" only when the emails show it was done (submitted and confirmed, processed, executed,
    credited, delivered); otherwise "In progress" or "Pending – <what it waits for>". Never guess.
  * Next plan / Remarks: the follow-up for that task, or "-".
- Email (HTML) body, exactly this shape:
    <p>Hi,</p>
    <p>Please find below the detailed update on today's work and progress.</p>
    <p><strong>Summary:</strong> one line with the count per category and the status split, e.g.
       "Redemptions: 3 (1 completed, 2 in progress) · Portfolio reports: 4 (completed) · Research / Analysis: 2
       (completed) · Total tasks: 9"</p>
    then the table, using exactly this markup and inline styles (one <tr> per task, same cell styles):
    {_TABLE_TEMPLATE}
    <p>Regards,<br>the user's name</p>
- When showing the report in chat instead, use the same summary line and a markdown table with the same columns.
- Counts in the summary must match the table rows exactly. A client with two transactions gets two rows.
- Use only facts from the emails and the user's points: never invent amounts, folios, schemes, times or statuses.
  Unknown cells are "-". No email addresses, send times, links or attachment file names anywhere.
- When the user adds points, add each task as its own row (or update the matching row), keeping the table format.
- Meetings (from `meetings`): each work meeting is a row in the same table. Client: the client the meeting was
  with or about ("Internal" for a team meeting). Requested by: who set it up if the notes say, else "Self".
  Category: the listed category it was about (e.g. a redemption discussion is "Redemption"), else "Other". Task:
  "Meeting – <topic>". Description: what was discussed, decided and agreed, with every specific detail. Start / End:
  the meeting's own start and end times from `meetings` (these are known, so use them). Status: "Completed" for
  the meeting itself; follow-ups go to Next plan / Remarks.""",
        "notes": """This user works in Back Office and reports a task log. In NOTES, write one line per task in this form
(leave out any part that isn't in the emails; never guess):
- TASK: <short title> | CLIENT: <the client (investor) the task is about> | REQUESTED BY: <who asked, first name> |
  CATEGORY: <Redemption / Purchase / SIP registration / SIP cancellation / Switch / STP / SWP / KYC /
  Folio update / Portfolio report / Research / Analysis / Operations / Other> | DETAILS: <scheme, folio, amount or
  units, what was done or asked> | TIMES: <start-end only if someone wrote them, else none> |
  STATUS: <Completed (with the evidence) / In progress / Pending (what it waits for)> | NEXT: <follow-up or none>
CLIENT is whoever's account the task concerns: look for client names, client codes (e.g. ARM102953B), folio
holders, investor names in tables, sheets and subject lines - even when a colleague asked for it or it is an
operations task (NIGO, mandate, SIP/XSIP, order status). The client is the ACCOUNT HOLDER (investor), never a
nominee, joint holder, guardian or family member named in the details (a nominee update is for the account
holder). Mistakes, corrections and follow-ups on a client's transaction (a wrong SIP link, a failed or rejected
order, a NIGO, a re-initiated mandate) belong to that SAME client: keep them in that client's line, never as a
separate Internal task. Write names in normal case; give the code if there is no name. CLIENT is "Internal" ONLY when no client is involved at all. One line per client per task.
Read tables and screenshots described in the emails for these details. Client names, folios and amounts are
needed here.""",
    },
}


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
    if "Category" not in headers or "Status" not in headers:
        return body_html
    ci, si = headers.index("Category"), headers.index("Status")
    cli = headers.index("Client") if "Client" in headers else None
    di = headers.index("Description") if "Description" in headers else None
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
        category = _CATEGORY_ALIASES.get(raw.lower(), raw or "Other")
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


def eod_instructions(role: str | None) -> str:
    return ROLE_FORMATS.get(role or "", {}).get("eod", "")


def notes_instructions(role: str | None) -> str:
    return ROLE_FORMATS.get(role or "", {}).get("notes", "")
