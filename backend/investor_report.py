"""Back-office reports -> Client Tracker AUM and SIP.

An RM uploads one of the back office's Excel reports; the kind is read from the file:
- Investor Report (AUM): title rows, "Report taken on: DD-MM-YYYY", then one table:
  Investor Name | Mobile | Email | AUM. Each investor's AUM replaces the client's `aum`.
- SIP Investor Report (SIP): title rows, "Report Date: DD-MM-YYYY", then one block per investor:
  a row Investor Name | Pan | Mobile | Email, a header Scheme Name | Folio Number | SIP Amount, one row per SIP,
  then a blank row. The investor's SIP amounts added up (their total SIP) replace the client's `sip`.
  The PAN is read past and never stored.

Two steps, both from POST /api/tracker/investor-report:
- preview (apply=false): what would change, nothing is saved;
- apply (apply=true): the same plan, saved into the tracker document in one go (with the usual `rev` check).

Matching, per investor:
1. the client's name (case, spacing and a leading Mr. / Mrs. / Ms. ignored), when exactly one tracker client has it;
2. otherwise the mobile number (last 10 digits), when exactly one tracker client has it and that client's own name
   isn't in the report too (families often share a number, so a name match always wins).
A tracker client two investors point at is left alone and listed as unclear.

What changes for a matched client: the figure, `<field>AsOf` (the report's date) and `<field>Source` on its details,
and the mobile / email on its client list entry when those are empty. A prospect who now has a figure becomes an
existing client. Investors not in the tracker are added as clients only when the RM ticks that (add_new). Tracker
clients missing from the report keep their figure, unless the RM ticks zero_missing (e.g. their SIPs have stopped).
"""
import io
import json
import re
import uuid
from datetime import date, datetime, timezone

import db
import tracker

MAX_BYTES = 5 * 1024 * 1024
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
NAME_HEADS = {"investor name", "investor", "client name", "client", "name"}
DATE = re.compile(r"report\s+(?:taken\s+on|date)\W*(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})", re.I)
# "Mr. X" always; "Mr X" too, but not "Ms" / "Dr" without a dot (could be initials)
TITLE = re.compile(r"^(?:(?:mr|mrs|ms|miss|dr|shri|smt)\.|(?:mr|mrs|miss|shri|smt)\s)\s*", re.I)

KINDS = {
    "aum": {"field": "aum", "label": "AUM", "source": "Investor report", "key": "aumReport"},
    "sip": {"field": "sip", "label": "SIP", "source": "SIP investor report", "key": "sipReport"},
}


class BadReport(ValueError):
    pass


def _clean_name(s) -> str:
    return TITLE.sub("", re.sub(r"\s+", " ", str(s or "")).strip()).strip()


def _norm(s) -> str:
    return _clean_name(s).lower()


def _head(s) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip().lower()


def _mobile(s) -> str:
    d = re.sub(r"\D", "", str(s or ""))
    return d[-10:] if len(d) >= 10 else ""


def _slug(name: str) -> str:
    """Same as the page's ADVfmt.slug: the id of a client's details row."""
    return re.sub(r"[^A-Za-z0-9_.~:@+-]", "_", str(name).strip())[:120]


def _amount(v):
    if v is None or str(v).strip() == "":
        return None
    if isinstance(v, (int, float)):
        return max(0, round(v))
    s = re.sub(r"(?i)rs\.?|inr|[₹,\s]", "", str(v))
    try:
        return max(0, round(float(s)))
    except ValueError:
        return None


def _text(v) -> str:
    return "" if v is None else re.sub(r"\s+", " ", str(v)).strip()


def _col(heads, *words):
    return next((i for i, c in enumerate(heads) if any(w in c for w in words)), None)


# ---------- reading the file ----------
def parse(content: bytes) -> dict:
    """{kind: 'aum'|'sip', date: 'YYYY-MM-DD'|None, rows: [{name, mobile, email, value, count}], skipped: [...]}"""
    from openpyxl import load_workbook

    try:
        wb = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except Exception as e:  # noqa: BLE001  (zip / xml errors: not an .xlsx)
        raise BadReport("That isn't an Excel (.xlsx) file.") from e
    try:
        for ws in wb.worksheets:
            rows = list(ws.iter_rows(max_row=20000, values_only=True))
            for h, row in enumerate(rows[:30]):
                heads = [_head(c) for c in row]
                name = next((i for i, c in enumerate(heads) if c in NAME_HEADS), None)
                if name is None:
                    continue
                found = _date(rows[:h])
                aum = next((i for i, c in enumerate(heads) if c == "aum" or "aum" in c.split()), None)
                if aum is not None:
                    return _read_table(rows, h, name, aum, _col(heads, "mobile", "phone"), _col(heads, "email", "e-mail"),
                                       found)
                nxt = [_head(c) for c in rows[h + 2]] if h + 2 < len(rows) else []
                if "scheme name" in nxt and _col(nxt, "sip amount", "amount") is not None:
                    return _read_sip(rows, h, name, _col(heads, "mobile", "phone"), _col(heads, "email", "e-mail"),
                                     _col(nxt, "sip amount", "amount"), found)
        raise BadReport("This doesn't look like the Investor Report (an 'Investor Name' and an 'AUM' column) or the SIP "
                        "Investor Report (each investor followed by 'Scheme Name … SIP Amount').")
    finally:
        wb.close()


def _date(rows):
    for row in rows:
        for c in row:
            m = c and DATE.search(str(c))
            if m:
                try:
                    return date(int(m.group(3)), int(m.group(2)), int(m.group(1))).isoformat()
                except ValueError:
                    pass
    return None


def _pick(row, i):
    return row[i] if i is not None and i < len(row) else None


def _read_table(rows, h, name, aum, mobile, email, found) -> dict:
    out, skipped = [], []
    for row in rows[h + 1:]:
        n = _clean_name(_pick(row, name))
        if not n or n.lower() in ("total", "grand total"):
            continue
        a = _amount(_pick(row, aum))
        if a is None:
            skipped.append({"name": n, "reason": "no AUM figure"})
            continue
        out.append({"name": n, "mobile": _mobile(_pick(row, mobile)), "email": _text(_pick(row, email)).lower(),
                    "value": a, "count": 1})
    if not out:
        raise BadReport("The report has no investors with an AUM figure.")
    return {"kind": "aum", "date": found, "rows": out, "skipped": skipped}


def _read_sip(rows, h, name, mobile, email, amount, found) -> dict:
    """Investor row, 'Scheme Name' header, scheme rows, blank row; repeated."""
    investors, skipped = [], []
    cur, in_schemes = None, False
    for row in rows[h + 1:]:
        if all(c is None or str(c).strip() == "" for c in row):
            cur, in_schemes = None, False
            continue
        first = _head(_pick(row, 0))
        if first == "scheme name":
            in_schemes = True
            continue
        if first in ("total", "grand total", "sip total"):
            continue
        if cur is None or not in_schemes:
            n = _clean_name(_pick(row, name))
            if not n:
                continue
            cur = {"name": n, "mobile": _mobile(_pick(row, mobile)), "email": _text(_pick(row, email)).lower(),
                   "value": 0, "count": 0}
            investors.append(cur)
            in_schemes = False
            continue
        a = _amount(_pick(row, amount))
        if a is None:
            skipped.append({"name": cur["name"], "reason": f"a SIP without an amount ({_text(_pick(row, 0))[:60]})"})
            continue
        cur["value"] += a
        cur["count"] += 1
    # the same investor split over two blocks: add them up
    merged = {}
    for r in investors:
        k = (_norm(r["name"]), r["mobile"])
        if k in merged:
            merged[k]["value"] += r["value"]
            merged[k]["count"] += r["count"]
        else:
            merged[k] = r
    out = [r for r in merged.values() if r["count"]]
    skipped += [{"name": r["name"], "reason": "no SIPs listed"} for r in merged.values() if not r["count"]]
    if not out:
        raise BadReport("The SIP report has no investors with SIP amounts.")
    return {"kind": "sip", "date": found, "rows": out, "skipped": skipped}


# ---------- what it would change ----------
def plan(data: dict, report: dict) -> dict:
    """What the report would change in this tracker document (nothing is changed here)."""
    k = KINDS[report["kind"]]
    field = k["field"]
    roster = [c for c in data.get("clients") or [] if c.get("client")]
    details = {}
    for d in data.get("details") or []:
        details[d.get("client")] = d  # the page uses the last row per client too
    value = lambda client: _amount((details.get(client) or {}).get(field)) or 0  # noqa: E731
    by_name, by_mobile = {}, {}
    for c in roster:
        by_name.setdefault(_norm(c["client"]), []).append(c)
        if _mobile(c.get("mobile")):
            by_mobile.setdefault(_mobile(c.get("mobile")), []).append(c)
    rows = report["rows"]
    report_names = {_norm(r["name"]) for r in rows}
    phones = {}
    for r in rows:
        if r["mobile"]:
            phones[r["mobile"]] = phones.get(r["mobile"], 0) + 1

    hits, new, unclear = [], [], []
    for r in rows:
        named = by_name.get(_norm(r["name"]), [])
        if len(named) == 1:
            hits.append((r, named[0]["client"], "name"))
            continue
        if len(named) > 1:
            unclear.append({"name": r["name"], "reason": "more than one client in your tracker has this name"})
            continue
        phone = by_mobile.get(r["mobile"], []) if r["mobile"] else []
        if len(phone) == 1 and phones.get(r["mobile"]) == 1 and _norm(phone[0]["client"]) not in report_names:
            hits.append((r, phone[0]["client"], "mobile"))
        elif phone:
            unclear.append({"name": r["name"], "reason": "the mobile number is shared, so it's unclear which client this is"})
        else:
            new.append(r)

    counts = {}
    for _, client, _ in hits:
        counts[client] = counts.get(client, 0) + 1
    updated, unchanged, converted = [], [], []
    for r, client, how in hits:
        if counts[client] > 1:
            unclear.append({"name": r["name"], "reason": f"{client} appears more than once in the report"})
            continue
        old = value(client)
        item = {"client": client, "report_name": r["name"], "matched_by": how, "old": old, "new": r["value"],
                "count": r["count"], "mobile": r["mobile"], "email": r["email"]}
        (updated if old != r["value"] else unchanged).append(item)
        if (details.get(client) or {}).get("category") == "prospect" and r["value"] > 0:
            converted.append(client)

    matched = {i["client"] for i in updated + unchanged}
    missing = [c["client"] for c in roster
               if c["client"] not in matched and (details.get(c["client"]) or {}).get("category") != "prospect"]
    with_value = sorted(({"client": c, "value": value(c)} for c in missing if value(c) > 0), key=lambda x: -x["value"])
    before = sum(value(c["client"]) for c in roster)
    last = (data.get(k["key"]) or {}).get("date")
    return {
        "kind": report["kind"],
        "label": k["label"],
        "report_date": report["date"],
        "investors": len(rows),
        "updated": sorted(updated, key=lambda i: -abs(i["new"] - i["old"])),
        "unchanged": len(unchanged),
        "new": [{"name": r["name"], "mobile": r["mobile"], "email": r["email"], "value": r["value"]} for r in new],
        "converted": converted,
        "missing": sorted(missing),
        "missing_with_value": with_value,
        "unclear": unclear,
        "skipped": report["skipped"],
        "total_before": before,
        "total_after": before + sum(i["new"] - i["old"] for i in updated),
        "total_new": sum(r["value"] for r in new),
        "total_missing": sum(x["value"] for x in with_value),
        "last_report_date": last,
        "older_than_last": bool(report["date"] and last and report["date"] < last),
        "match_rate": round(len(hits) / len(rows), 3) if rows else 0,
        "_hits": updated + unchanged,
    }


def preview(user_id: str, content: bytes) -> dict:
    p = plan(tracker.get(user_id)["data"], parse(content))
    p.pop("_hits")
    return p


def apply(user_id: str, content: bytes, filename: str, add_new: bool, zero_missing: bool = False) -> dict:
    report = parse(content)
    k = KINDS[report["kind"]]
    field = k["field"]
    for _ in range(3):  # the page may save in between: re-plan on the newer document
        doc = tracker.get(user_id)
        data, rev = doc["data"], doc["rev"]
        p = plan(data, report)
        now = datetime.now(timezone.utc)
        stamp, today = now.strftime("%Y-%m-%dT%H:%M:%S.") + f"{now.microsecond // 1000:03d}Z", now.date()
        as_of = report["date"] or today.isoformat()
        figure = {field + "AsOf": as_of, field + "Source": k["source"], "savedAt": stamp}
        hits = {i["client"]: i["new"] for i in p["_hits"]}
        if zero_missing:
            hits.update({x["client"]: 0 for x in p["missing_with_value"]})
        info = {i["client"]: i for i in p["_hits"]}

        seen = set()
        for d in data.setdefault("details", []):
            client = d.get("client")
            if client not in hits:
                continue
            seen.add(client)
            d.update(figure, **{field: hits[client]})
            if d.get("category") == "prospect" and hits[client] > 0:
                d.update(category="existing", convertedAt=today.isoformat())
                d.setdefault("onboarded", f"{MONTHS[today.month - 1]} {today.year}")
        for client, v in hits.items():
            if client not in seen:
                data["details"].append({"id": _slug(client), "client": client, field: v, **figure})
        for c in data.setdefault("clients", []):
            i = info.get(c.get("client"))
            if i:
                if not _mobile(c.get("mobile")) and i["mobile"]:
                    c["mobile"] = i["mobile"]
                if not c.get("email") and i["email"]:
                    c["email"] = i["email"]

        added = 0
        if add_new:
            for r in p["new"]:
                data["clients"].append({"id": uuid.uuid4().hex[:16], "client": r["name"], "mobile": r["mobile"],
                                        "email": r["email"], "source": k["source"], "createdAt": stamp})
                data["details"].append({"id": _slug(r["name"]), "client": r["name"], field: r["value"], **figure})
                added += 1
        zeroed = len(p["missing_with_value"]) if zero_missing else 0

        data[k["key"]] = {"date": as_of, "file": str(filename or "")[:200], "appliedAt": stamp,
                          "updated": len(p["updated"]), "unchanged": p["unchanged"], "added": added, "zeroed": zeroed}
        try:
            saved = tracker.put(user_id, data, rev)
        except tracker.Conflict:
            continue
        return {"rev": saved["rev"], "kind": report["kind"], "label": k["label"], "report_date": as_of,
                "updated": len(p["updated"]), "unchanged": p["unchanged"], "added": added, "zeroed": zeroed,
                "converted": len(p["converted"]),
                "total_after": p["total_after"] + (p["total_new"] if add_new else 0)
                - (p["total_missing"] if zero_missing else 0)}
    raise tracker.Conflict(tracker.get(user_id))


def main() -> None:
    """python backend/investor_report.py <user email> <report.xlsx>   (preview only, changes nothing)"""
    import sys
    from pathlib import Path

    if len(sys.argv) != 3:
        sys.exit(main.__doc__)
    db.engine()
    p = preview(sys.argv[1].strip().lower(), Path(sys.argv[2]).read_bytes())
    p["updated"] = p["updated"][:10]
    print(json.dumps(p, indent=1, ensure_ascii=False, default=str))


if __name__ == "__main__":
    main()
