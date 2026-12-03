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
                      "body": final_body(args.get("body_html", "")), "is_html": True},
    }]


def final_body(body_html: str) -> str:
    """The body exactly as it will be sent. A Back Office task table gets its Summary line recounted from the rows."""
    from role_formats import fix_back_office_summary

    return fix_back_office_summary(body_html)


def send(user_id: str, subject: str, body_html: str, extra_cc: list[str] | None = None) -> dict:
    from composio.core.models._files import FileUploadable

    from composio_setup import client

    r = recipients(user_id, extra_cc)
    args = {"user_id": "me", "recipient_email": r["to"][0], "extra_recipients": r["to"][1:], "cc": r["cc"],
            "subject": subject, "body": final_body(body_html), "is_html": True}
    c = client()
    files = list_attachments(user_id)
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
    if data.get("successful") is False or data.get("error"):
        return {"sent": False, "error": str(data.get("error") or "Gmail did not accept the email.")}
    clear_attachments(user_id)  # sent: the next EOD starts without attachments
    return {"sent": True, "to": r["to"], "cc": r["cc"], "attachments": [a["name"] for a in files]}


def eod_tools(user_id: str) -> list:
    @tool(TOOL_NAME)
    def send_eod_report(subject: str, body_html: str, extra_cc: list[str] | None = None) -> dict:
        """Send the user's EOD report by email. ALWAYS use this for EOD reports, never GMAIL_SEND_EMAIL.

        The app adds the recipients itself (the reporting manager and the fixed EOD list in To, the fixed Cc list in Cc), so never
        ask the user who it goes to. The user sees the email and approves it, declines it, or adds points first.
        Files the user attaches in that review are added to the email automatically: never ask for attachments,
        and don't name attachment files in the body.

        Args:
            subject: e.g. "EOD Report – 24 Nov 2026".
            body_html: The full report in simple HTML (<p>, <strong>, <br>), in the EOD shape from your instructions.
            extra_cc: Only if the user explicitly asks to copy someone else in; otherwise leave empty.
        """
        try:
            return send(user_id, subject, body_html, extra_cc)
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

    return [send_eod_report, save_my_name]
