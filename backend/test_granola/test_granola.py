"""Test the Granola public API with the GRANOLA_API_KEY in backend/.env.

Run from the project folder (or anywhere) with the venv's Python:

    python backend/test_granola/test_granola.py check                 # is the key valid? how many notes can it see?
    python backend/test_granola/test_granola.py list                  # recent notes (newest first)
    python backend/test_granola/test_granola.py list --days 30 --limit 50
    python backend/test_granola/test_granola.py note not_XXXXXXXXXXXXXX          # one note: title, attendees, summary
    python backend/test_granola/test_granola.py transcript not_XXXXXXXXXXXXXX    # raw transcript, saved to output/
    python backend/test_granola/test_granola.py transcript latest     # raw transcript of the newest note
    python backend/test_granola/test_granola.py search "factsheet"    # find notes by keyword

API: https://docs.granola.ai (base https://public-api.granola.ai/v1, header "Authorization: Bearer grn_...").
Only notes that have a generated AI summary are visible through the API. Times are shown in India time (IST).
Transcripts are saved to backend/test_granola/output/ (git-ignored: they contain meeting content).
"""
import argparse
import json
import os
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import requests
from dotenv import load_dotenv

HERE = Path(__file__).resolve().parent
load_dotenv(HERE.parent / ".env")  # backend/.env

BASE = os.getenv("GRANOLA_API_BASE", "https://public-api.granola.ai/v1").rstrip("/")
IST = ZoneInfo("Asia/Kolkata")
OUT = HERE / "output"


class GranolaError(Exception):
    pass


def _key() -> str:
    key = (os.getenv("GRANOLA_API_KEY") or "").strip().strip("\"'")
    if not key:
        sys.exit("GRANOLA_API_KEY is missing. Add it to backend/.env as GRANOLA_API_KEY=grn_...")
    if not key.startswith("grn_"):
        print("Note: Granola keys normally start with 'grn_'. Check the value in backend/.env.", file=sys.stderr)
    return key


SESSION = requests.Session()


def call(method: str, path: str, params: dict | None = None, body: dict | None = None) -> dict:
    """One API call with retries on rate limits (429) and server errors."""
    headers = {"Authorization": f"Bearer {_key()}", "Accept": "application/json"}
    for attempt in range(5):
        r = SESSION.request(method, f"{BASE}{path}", headers=headers, params=params, json=body, timeout=60)
        if r.status_code == 429 or r.status_code >= 500:
            wait = float(r.headers.get("Retry-After") or 2 ** attempt)
            print(f"  (Granola said {r.status_code}, retrying in {wait:.0f}s)", file=sys.stderr)
            time.sleep(wait)
            continue
        if r.ok:
            return r.json()
        try:
            err = r.json()
            msg = f"{r.status_code} {err.get('code', '')}: {err.get('message', '')}"
            if err.get("details"):
                msg += f" {err['details']}"
            if err.get("requestId"):
                msg += f" (requestId {err['requestId']})"
        except ValueError:
            msg = f"{r.status_code}: {r.text[:300]}"
        hints = {
            401: "The key is missing or invalid: copy it again from Granola (Settings → API keys).",
            403: "The key works but isn't allowed this (plan, scopes, IP allowlist, or transcripts disabled by an admin).",
            404: "Not found. Only notes with a generated AI summary are visible, and IDs look like not_XXXXXXXXXXXXXX.",
            413: "Transcript too large to include inline: use the 'transcript' command (it pages).",
        }
        raise GranolaError(msg + (f"\n  Hint: {hints[r.status_code]}" if r.status_code in hints else ""))
    raise GranolaError("Still rate limited after several retries; try again in a minute.")


# ---------- helpers ----------
def when(value: str | None) -> str:
    if not value:
        return "-"
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(IST).strftime("%d %b %Y %H:%M")
    except ValueError:
        return value


def clock(value: str | None) -> str:
    if not value:
        return "--:--:--"
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(IST).strftime("%H:%M:%S")
    except ValueError:
        return value


def speaker_name(sp: dict | None) -> str:
    sp = sp or {}
    if sp.get("name"):
        return sp["name"]
    if sp.get("diarization_label"):
        return sp["diarization_label"]
    return {"me": "Me", "them": "Them"}.get(sp.get("attribution", ""), "Me" if sp.get("source") == "microphone" else "Them")


def list_notes(days: int | None = None, limit: int = 20, created_after: str | None = None) -> list[dict]:
    params = {"page_size": min(30, max(1, limit))}
    if created_after:
        params["created_after"] = created_after
    elif days:
        params["created_after"] = (date.today() - timedelta(days=days)).isoformat()
    notes: list[dict] = []
    while len(notes) < limit:
        page = call("GET", "/notes", params=params)
        notes += page.get("notes") or []
        if not page.get("hasMore") or not page.get("cursor"):
            break
        params = {**params, "cursor": page["cursor"]}
    return notes[:limit]


def get_transcript(note_id: str) -> list[dict]:
    """Every transcript item, following the cursor until the end."""
    items, params = [], {"page_size": 100}
    while True:
        page = call("GET", f"/notes/{note_id}/transcript", params=params)
        items += page.get("transcript") or []
        if not page.get("hasMore") or not page.get("cursor"):
            return items
        params = {"page_size": 100, "cursor": page["cursor"]}


# ---------- commands ----------
def cmd_check(_args) -> None:
    print(f"Calling {BASE}/notes ...")
    page = call("GET", "/notes", params={"page_size": 1})
    notes = page.get("notes") or []
    print("Key works.")
    if notes:
        n = notes[0]
        print(f"Newest visible note: {n.get('title') or '(untitled)'} · {when(n.get('created_at'))} · {n['id']}")
        print("More notes available." if page.get("hasMore") else "That's the only visible note.")
    else:
        print("The key can't see any notes yet. Only notes with a generated AI summary show up; a 'Notes by ID' key "
              "returns nothing from list.")


def cmd_list(args) -> None:
    notes = list_notes(days=args.days, limit=args.limit)
    if not notes:
        print("No notes found for that period.")
        return
    print(f"{len(notes)} note(s), newest first:\n")
    for n in notes:
        owner = (n.get("owner") or {}).get("name") or (n.get("owner") or {}).get("email") or "-"
        print(f"  {when(n.get('created_at')):<18} {n['id']}  {n.get('title') or '(untitled)'}  · owner: {owner}")


def cmd_note(args) -> None:
    n = call("GET", f"/notes/{args.note_id}")
    print(f"Title:     {n.get('title') or '(untitled)'}")
    print(f"Created:   {when(n.get('created_at'))}")
    ev = n.get("calendar_event") or {}
    if ev:
        print(f"Meeting:   {ev.get('event_title') or '-'} · {when(ev.get('scheduled_start_time'))} – "
              f"{when(ev.get('scheduled_end_time'))}")
    attendees = ", ".join(a.get("name") or a.get("email") or "?" for a in n.get("attendees") or [])
    print(f"Attendees: {attendees or '-'}")
    if n.get("web_url"):
        print(f"Link:      {n['web_url']}")
    print("\nSummary:\n")
    print(n.get("summary_markdown") or n.get("summary_text") or "(no summary)")


def cmd_transcript(args) -> None:
    note_id = args.note_id
    if note_id == "latest":
        notes = list_notes(limit=1)
        if not notes:
            sys.exit("No visible notes to take the latest from.")
        note_id = notes[0]["id"]
    note = call("GET", f"/notes/{note_id}")
    items = get_transcript(note_id)
    if not items:
        print("This note has no transcript (or transcripts are disabled for this key).")
        return
    title = note.get("title") or "(untitled)"
    lines = [f"{title}", f"{when(note.get('created_at'))} · {note_id} · {len(items)} transcript segments", ""]
    for it in items:
        stamp = f"[{clock(it.get('start_time'))}] " if not args.no_times else ""
        lines.append(f"{stamp}{speaker_name(it.get('speaker'))}: {(it.get('text') or '').strip()}")
    text = "\n".join(lines) + "\n"

    OUT.mkdir(exist_ok=True)
    path = OUT / f"{note_id}.txt"
    path.write_text(text, encoding="utf-8")
    (OUT / f"{note_id}.json").write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
    print(text if not args.quiet else "\n".join(lines[:3]))
    print(f"Saved: {path}  (raw API items: {path.with_suffix('.json')})")


def cmd_search(args) -> None:
    res = call("POST", "/notes/search", body={"keywords": args.keywords})
    notes = res.get("notes") or res.get("results") or []
    if not notes:
        print("No matching notes." + ("" if res.get("completion_status") != "incomplete" else " (search incomplete)"))
        return
    for n in notes:
        print(f"  {when(n.get('meeting_at') or n.get('created_at')):<18} {n.get('id')}  {n.get('title') or '(untitled)'}")


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description="Test the Granola public API (key from backend/.env).")
    sub = p.add_subparsers(dest="cmd")
    sub.add_parser("check", help="check the key and show the newest visible note")
    pl = sub.add_parser("list", help="list recent notes")
    pl.add_argument("--days", type=int, default=7, help="how many days back (default 7; 0 = no limit)")
    pl.add_argument("--limit", type=int, default=20, help="max notes (default 20)")
    pn = sub.add_parser("note", help="show one note (summary, attendees)")
    pn.add_argument("note_id")
    pt = sub.add_parser("transcript", help="full raw transcript of a note ('latest' = newest note)")
    pt.add_argument("note_id")
    pt.add_argument("--no-times", action="store_true", help="leave out the [HH:MM:SS] times")
    pt.add_argument("--quiet", action="store_true", help="only save to file, don't print the transcript")
    ps = sub.add_parser("search", help="find notes by keyword")
    ps.add_argument("keywords", nargs="+", help="one or more words, e.g. search factsheet SIF")
    args = p.parse_args()
    if args.cmd == "list" and args.days == 0:
        args.days = None
    commands = {"check": cmd_check, "list": cmd_list, "note": cmd_note, "transcript": cmd_transcript,
                "search": cmd_search}
    try:
        commands.get(args.cmd or "check")(args)
    except GranolaError as e:
        sys.exit(f"Granola API error: {e}")
    except requests.RequestException as e:
        sys.exit(f"Couldn't reach Granola: {e}")


if __name__ == "__main__":
    main()
