"""The team's GitHub repos: the Workbench lists its projects from these (not from people's local folders).

Settings (backend/.env):
    GITHUB_OWNER   the GitHub account or organisation whose repos are the projects (default Tech-Armstrong;
                   several, comma-separated)
    GITHUB_TOKEN   optional: a token that can read private repos too (without it, public repos only)
Repos the owner only collaborates on (another person's repo they were added to) count as the team's too.

The list is fetched at most every 10 minutes. If GitHub can't be reached, the last list is used; if there never
was one, `repos()` returns None and the Workbench falls back to the projects people worked on in Claude Code.

    python backend/github_repos.py        (what the Workbench would list)
"""
import json
import os
import threading
import time
import urllib.error
import urllib.request

API = "https://api.github.com"
REFRESH = 10 * 60  # seconds between fetches
RETRY = 60  # after a failure, wait this long before asking GitHub again
PAGES = 5  # 100 repos per page

_lock = threading.Lock()
_cache: dict = {"at": 0.0, "failed_at": 0.0, "repos": None}


def owners() -> list[str]:
    raw = os.getenv("GITHUB_OWNER") or "Tech-Armstrong"
    return [o.strip() for o in raw.split(",") if o.strip()]


def _get(path: str) -> tuple[list | dict, dict]:
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "armspace-workbench",
               "X-GitHub-Api-Version": "2022-11-28"}
    if token := os.getenv("GITHUB_TOKEN", "").strip():
        headers["Authorization"] = f"Bearer {token}"
    with urllib.request.urlopen(urllib.request.Request(API + path, headers=headers), timeout=15) as r:
        return json.loads(r.read().decode("utf-8")), dict(r.headers)


def _pages(path: str) -> list[dict]:
    out = []
    sep = "&" if "?" in path else "?"
    for page in range(1, PAGES + 1):
        data, _ = _get(f"{path}{sep}per_page=100&page={page}")
        if not isinstance(data, list):
            break
        out += data
        if len(data) < 100:
            break
    return out


def _fetch() -> list[dict]:
    """Every repo of the owners, newest push first: [{full_name, name, description, url, private, created_at,
    pushed_at}]. Archived repos are left out."""
    found: dict[str, dict] = {}
    wanted = {o.lower() for o in owners()}
    for owner in owners():
        try:
            rows = _pages(f"/orgs/{owner}/repos?type=all")
        except urllib.error.HTTPError as e:
            if e.code != 404:
                raise
            rows = _pages(f"/users/{owner}/repos?type=all")  # a personal account: its own repos and ones it's a member of
        for r in rows:
            found[r["full_name"].lower()] = r
    if os.getenv("GITHUB_TOKEN", "").strip():  # private repos too: the owner's, its organisations' and shared ones
        try:
            me = (_get("/user")[0] or {}).get("login", "").lower()
            for r in _pages("/user/repos?affiliation=owner,collaborator,organization_member"):
                # the owner's own token: everything it can see; someone else's: only the owners' repos
                if me in wanted or r["owner"]["login"].lower() in wanted:
                    found[r["full_name"].lower()] = r
        except urllib.error.HTTPError:
            pass
    out = [{"full_name": r["full_name"], "name": r["name"], "description": r.get("description") or "",
            "url": r.get("html_url"), "private": bool(r.get("private")),
            "created_at": r.get("created_at"), "pushed_at": r.get("pushed_at")}
           for r in found.values() if not r.get("archived")]
    return sorted(out, key=lambda r: r["pushed_at"] or "", reverse=True)


def repos(force: bool = False) -> list[dict] | None:
    """The owners' repos (cached), or None if GitHub has never answered."""
    now = time.time()
    with _lock:
        fresh = _cache["repos"] is not None and now - _cache["at"] < REFRESH
        waiting = now - _cache["failed_at"] < RETRY
        if (fresh or waiting) and not force:
            return _cache["repos"]
    try:
        got = _fetch()
    except Exception:  # noqa: BLE001 - GitHub down or rate-limited: keep the last list
        with _lock:
            _cache["failed_at"] = now
            return _cache["repos"]
    with _lock:
        _cache.update(at=now, failed_at=0.0, repos=got)
    return got


if __name__ == "__main__":
    for r in repos(force=True) or []:
        print(f'{r["full_name"]:50} {"private" if r["private"] else "public ":7} pushed {(r["pushed_at"] or "")[:10]}')
