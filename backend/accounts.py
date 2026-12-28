"""Move one ArmSpace account's data into another, then delete the old account.

For one person's data in two accounts, e.g. a techops+name profile on the shared team login (see auth.py,
TECH_SHARED_LOGINS) and their own address (TECH_TEAM_EMAILS):
techops+aishwaryasingh@armstrong-cap.com -> aishwarya.conveyingconcepts@gmail.com.

Moved: chats and notes, EODs (daily and monthly summaries), memories, leave days, Client Tracker data, meeting
notes, the Daily Work Report workbook, Claude Code (upload keys, so the uploader on their computer keeps working with
no reconnect, plus its sessions and projects) and their Workbench lists. Where both accounts have the same thing (an
EOD for the same date, a workbook, ...) the newer one is kept; the
assistant's memories of both are put together.
Not moved: the old account's sign-ins (its devices are signed out) and its Composio connections (they are for the old
mailbox; they are removed).

    python backend/accounts.py move <old email> <new email>            (dry run: says what it would do)
    python backend/accounts.py move <old email> <new email> --apply
    add --create to make the new account when it has never signed in (it takes the old one's name and role)
"""
import json
import sys

from sqlalchemy import and_, delete, select, update

import db

# table -> the columns that, with user_id, identify a row (None: a row of its own, no clash possible);
# children before parents is not needed: rows are moved, not deleted
MOVE = {
    "conversations": None,
    "notes": None,
    "claude_tokens": None,
    "claude_sessions": ["session_id"],
    "claude_projects": ["key"],
    "daily_summaries": ["summary_date"],
    "monthly_summaries": ["month"],
    "memories": [],
    "leave_days": ["leave_date"],
    "tracker_data": [],
    "tracker_events": None,
    "meeting_metadata": ["source_meeting_id"],
    "work_reports": [],
    "crew_profiles": [],
    "leave_requests": None,
}
NEWER = ("updated_at", "processed_at", "uploaded_at", "last_at", "created_at")  # which of two clashing rows is newer


def _when(row):
    for col in NEWER:
        if col in row._mapping and row._mapping[col] is not None:
            return row._mapping[col]
    return None


def _merge_workbench_lists(c, src: str, dst: str, report: list, apply: bool) -> None:
    w = db.workbench_projects
    for r in c.execute(select(w.c.key, w.c.agenda, w.c.deliverables)).all():
        values = {}
        for field in ("agenda", "deliverables"):
            try:
                data = json.loads(getattr(r, field) or "{}")
            except ValueError:
                continue
            if not isinstance(data, dict):
                continue
            changed = False
            for item in data.get("_shared") or []:  # the team's shared deliverables: who it's for, who ticked it
                for k in ("owner", "done_by"):
                    if isinstance(item, dict) and item.get(k) == src:
                        item[k], changed = dst, True
            if src in data:
                data[dst] = (data.get(dst) or []) + (data.pop(src) or [])
                changed = True
            if changed:
                values[field] = json.dumps(data, ensure_ascii=False)
        if values:
            if apply:
                c.execute(update(w).where(w.c.key == r.key).values(**values))
            report.append(f"workbench_projects: {r.key}: lists moved")


def move_account(src: str, dst: str, apply: bool = False, create: bool = False) -> tuple[list[str], list[str]]:
    """Returns (what was done or would be done, Composio connection ids of the old account)."""
    src, dst = src.strip().lower(), dst.strip().lower()
    if src == dst:
        raise ValueError("The two accounts are the same.")
    report: list[str] = []
    eng = db.engine()
    with (eng.begin() if apply else eng.connect()) as c:
        users = db.users
        old = c.execute(select(users).where(users.c.id == src)).first()
        new = c.execute(select(users).where(users.c.id == dst)).first()
        if old is None:
            raise ValueError(f"No account {src}.")
        if new is None and not create:
            raise ValueError(f"No account {dst}: sign in with it once first, or add --create.")
        if new is None:
            report.append(f"users: {dst} created")
            if apply:
                db.ensure_user(c, dst)
            new_fields = {}
        else:
            new_fields = dict(new._mapping)

        for name, key in MOVE.items():
            t = db.metadata.tables[name]
            rows = c.execute(select(t).where(t.c.user_id == src)).all()
            moved = kept_new = replaced = 0
            for r in rows:
                if name == "memories":  # what the assistant learned in both accounts: keep both (new one first)
                    mine = c.execute(select(t).where(t.c.user_id == dst)).first()
                    if mine is not None:
                        merged = mine.content.rstrip() + "\n\n" + r.content.strip() + "\n"
                        moved += 1
                        if apply:
                            c.execute(update(t).where(t.c.user_id == dst).values(content=merged, updated_at=db.utcnow()))
                            c.execute(delete(t).where(t.c.user_id == src))
                        continue
                clash = None
                if key is not None:
                    cond = [t.c.user_id == dst] + [t.c[k] == r._mapping[k] for k in key]
                    clash = c.execute(select(t).where(and_(*cond))).first()
                if clash is not None:
                    a, b = _when(r), _when(clash)
                    if b is not None and (a is None or b >= a):
                        kept_new += 1  # the new account's one is newer: the old one goes
                        if apply:
                            c.execute(delete(t).where(and_(t.c.user_id == src, *[t.c[k] == r._mapping[k] for k in key])))
                        continue
                    replaced += 1
                    if apply:
                        c.execute(delete(t).where(and_(t.c.user_id == dst, *[t.c[k] == r._mapping[k] for k in key])))
                moved += 1
                if apply:
                    where = [t.c.user_id == src] + ([t.c[k] == r._mapping[k] for k in key] if key else
                                                    [t.c[pk.name] == r._mapping[pk.name] for pk in t.primary_key.columns])
                    c.execute(update(t).where(and_(*where)).values(user_id=dst))
            if rows:
                extra = (f", {kept_new} kept from the new account (newer)" if kept_new else "") + \
                        (f", {replaced} replaced the new account's older ones" if replaced else "")
                report.append(f"{name}: {moved} moved{extra}")

        _merge_workbench_lists(c, src, dst, report, apply)

        values = {}
        for col in ("display_name", "role"):  # reporting manager: the new account's own answer stands
            if new_fields.get(col) is None and old._mapping[col] is not None:
                values[col] = old._mapping[col]
        if values:
            report.append(f"users: {', '.join(values)} copied to {dst}")
            if apply:
                c.execute(update(users).where(users.c.id == dst).values(**values))

        accounts = [r.account_id for r in c.execute(select(db.connected_accounts).where(
            db.connected_accounts.c.user_id == src)).all()]
        signed_in = c.execute(select(db.devices.c.token_hash).where(db.devices.c.user_id == src)).all()
        report.append(f"{len(signed_in)} sign-ins of {src} ended, {len(accounts)} Composio connections removed, "
                      f"account {src} deleted")
        if apply:
            c.execute(delete(db.devices).where(db.devices.c.user_id == src))
            c.execute(delete(db.connected_accounts).where(db.connected_accounts.c.user_id == src))
            c.execute(delete(users).where(users.c.id == src))
    return report, accounts


def main() -> None:
    from dotenv import load_dotenv

    load_dotenv()
    args = sys.argv[1:]
    apply, create = "--apply" in args, "--create" in args
    args = [a for a in args if a not in ("--apply", "--create")]
    if len(args) != 3 or args[0] != "move":
        sys.exit(__doc__)
    try:
        report, accounts = move_account(args[1], args[2], apply, create)
    except ValueError as e:
        sys.exit(str(e))
    print(("Done:" if apply else "Dry run (add --apply to do it):"))
    for line in report:
        print("  " + line)
    if apply:
        import composio_setup as cs

        for a in accounts:
            try:
                cs.delete_account(a)
            except Exception as e:  # noqa: BLE001 - the rows are gone either way
                print(f"  (couldn't remove Composio connection {a}: {e})")


if __name__ == "__main__":
    main()
