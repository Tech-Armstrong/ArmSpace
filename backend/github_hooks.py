"""Add the ArmSpace push webhook to every team repo on GitHub, so commits reach the Workbench within seconds.

GitHub user accounts have no account-wide webhook: each repo needs its own. Without one, a repo's commits still
arrive, but only through the live server's 30-minute check (github_sync.import_missed) or Sync GitHub.

Needs, in backend/.env or the environment (never printed):
    GITHUB_TOKEN            a token that may manage the repos' webhooks: a classic token with the
                            "admin:repo_hook" scope, or a fine-grained one with "Webhooks: Read and write"
    GITHUB_WEBHOOK_SECRET   the same secret as the live server's App Setting (GitHub signs each push with it)
    PUBLIC_URL              optional: the site (default https://armspace.armstrong-cap.com)

    python backend/github_hooks.py            # shows what it would do, changes nothing
    python backend/github_hooks.py --apply    # adds the webhook where it's missing

Repos that already have the webhook are left alone. Repos the token can't manage are listed and skipped.
"""
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent / ".env")

import github_repos  # noqa: E402 - after the settings are loaded

API = "https://api.github.com"


def _call(method: str, path: str, body: dict | None = None):
    token = os.getenv("GITHUB_TOKEN", "").strip()
    req = urllib.request.Request(API + path, method=method, data=json.dumps(body).encode() if body else None, headers={
        "Accept": "application/vnd.github+json", "User-Agent": "armspace-workbench",
        "X-GitHub-Api-Version": "2022-11-28", "Authorization": f"Bearer {token}",
        **({"Content-Type": "application/json"} if body else {})})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read().decode("utf-8") or "null")


def hook_url() -> str:
    return (os.getenv("PUBLIC_URL", "").rstrip("/") or "https://armspace.armstrong-cap.com") + "/api/github/webhook"


def main() -> None:
    apply = "--apply" in sys.argv
    if not os.getenv("GITHUB_TOKEN", "").strip():
        sys.exit("Set GITHUB_TOKEN first (a token that may manage webhooks), e.g. in backend/.env.")
    secret = os.getenv("GITHUB_WEBHOOK_SECRET", "").strip()
    if not secret:
        sys.exit("Set GITHUB_WEBHOOK_SECRET first: the same secret as the live server's App Setting.")
    url = hook_url()
    repos = github_repos.repos(force=True)
    if repos is None:
        sys.exit("Couldn't read the repos from GitHub.")
    print(f"Webhook: {url} (push events, JSON){'' if apply else '  [dry run: add --apply to make the changes]'}\n")
    counts = {"added": 0, "would add": 0, "already set": 0, "skipped": 0}
    for r in sorted(repos, key=lambda r: r["full_name"].lower()):
        name = r["full_name"]
        try:
            hooks = _call("GET", f"/repos/{name}/hooks") or []
        except urllib.error.HTTPError as e:
            why = "the token can't manage this repo's webhooks" if e.code in (403, 404) else f"GitHub said {e.code}"
            print(f"  skipped      {name}: {why}")
            counts["skipped"] += 1
            continue
        if any((h.get("config") or {}).get("url", "").rstrip("/") == url for h in hooks):
            print(f"  already set  {name}")
            counts["already set"] += 1
            continue
        if not apply:
            print(f"  would add    {name}")
            counts["would add"] += 1
            continue
        try:
            _call("POST", f"/repos/{name}/hooks", {"name": "web", "active": True, "events": ["push"],
                                                   "config": {"url": url, "content_type": "json",
                                                              "secret": secret, "insecure_ssl": "0"}})
            print(f"  added        {name}")
            counts["added"] += 1
        except urllib.error.HTTPError as e:
            print(f"  skipped      {name}: GitHub said {e.code} when adding it")
            counts["skipped"] += 1
    print("\n" + ", ".join(f"{v} {k}" for k, v in counts.items() if v))


if __name__ == "__main__":
    main()
