"""ArmSpace <- Claude Code: uploads your Claude Code work so ArmSpace can write it into your EOD.

Runs on YOUR computer (the one you use Claude Code on), not on the server. Standard library only, Python 3.8+.
ArmSpace shows the exact command to run under "Claude Code" in the EOD rail (Tech & Automation role):

    python armspace_claude_sync.py connect --server https://armspace.example.com --token acc_...

`connect` does three things:
1. Saves the server address and your personal upload key to ~/.armspace/credentials.json (readable only by you).
   This is NOT Claude's own ~/.claude/.credentials.json, which this script never reads or changes.
2. Adds a hook to ~/.claude/settings.json so Claude Code runs `sync` when a session ends, and at most every
   2 minutes while you work (a copy of settings.json is saved next to it first).
3. Uploads today's and yesterday's sessions.

What is uploaded, per session: your prompts, Claude's text replies, and one line per action ("Edit backend/eod.py",
"Bash: Run the tests"), with the project folder name, git branch and times. NOT uploaded: tool output, file
contents, Claude's thinking, subagent transcripts. Anything that looks like a secret (API keys, tokens, passwords,
private keys, credentials in URLs) is replaced with [removed] before anything leaves your computer.

Other commands:
    python armspace_claude_sync.py sync [--days N]     upload now (default: today and yesterday)
    python armspace_claude_sync.py status
    python armspace_claude_sync.py disconnect          remove the hook and key (and revoke the key on the server)
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import socket
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

VERSION = 6  # 2: also sends the project list (Workbench) and updates itself; 3: project descriptions; 4: IGNORED_PROJECTS;
#             5: each project's GitHub repo (owner/name, from .git/config), to match GitHub pushes to it;
#             6: syncs every 2 minutes while you work (was 10), so Refresh in ArmSpace shows new work sooner
HOME = Path.home()
APP_DIR = HOME / ".armspace"
CRED_FILE = APP_DIR / "credentials.json"
STATE_FILE = APP_DIR / "claude-sync-state.json"
LOG_FILE = APP_DIR / "claude-sync.log"
INSTALLED_SCRIPT = APP_DIR / "armspace_claude_sync.py"
CLAUDE_DIR = Path(os.environ.get("CLAUDE_CONFIG_DIR") or HOME / ".claude")
SETTINGS_FILE = CLAUDE_DIR / "settings.json"
HOOK_MARK = "armspace_claude_sync"  # how we recognise our own hook entries in settings.json

HOOK_THROTTLE = 2 * 60  # a Stop hook (after each Claude reply) syncs at most this often; SessionEnd always syncs
MAX_TEXT = 2000  # characters kept per prompt or reply
MAX_EVENTS = 400  # per session per upload (the newest are kept)
BATCH = 20  # sessions per request
# Project folders that are never uploaded (sessions or project list) nor kept by the server: as if they didn't exist.
# Matched like the Workbench matches projects (letters and digits only, case ignored), on the project's name or on the
# end of its ~/.claude/projects folder name (e.g. "d--Projects-kenzol-demo").
IGNORED_PROJECTS = ("kenzoldemo", "wordtowork")


def is_ignored(*names) -> bool:
    """True if any of these project names / folder names is one of IGNORED_PROJECTS."""
    for n in names:
        k = re.sub(r"[\W_]+", "", str(n or "").lower())
        if k and any(k == i or k.endswith(i) for i in IGNORED_PROJECTS):
            return True
    return False

# ---------- secrets ----------
_SECRETS = [
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(-----END [A-Z ]*PRIVATE KEY-----|$)"), "[private key removed]"),
    (re.compile(r"\b(sk|rk|pk)-[A-Za-z0-9_\-]{20,}"), "[secret removed]"),  # OpenAI, Anthropic, Stripe...
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}|\bgithub_pat_[A-Za-z0-9_]{20,}"), "[secret removed]"),
    (re.compile(r"\b(AKIA|ASIA)[0-9A-Z]{16}\b"), "[secret removed]"),  # AWS
    (re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"), "[secret removed]"),  # Slack
    (re.compile(r"\bAIza[0-9A-Za-z_\-]{30,}"), "[secret removed]"),  # Google
    (re.compile(r"\bya29\.[0-9A-Za-z_\-]{20,}"), "[secret removed]"),  # Google OAuth
    (re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"), "[secret removed]"),  # JWT
    (re.compile(r"\bacc_[A-Za-z0-9_\-]{20,}"), "[secret removed]"),  # ArmSpace upload keys
    (re.compile(r"(?i)\b(bearer|token|basic)\s+[A-Za-z0-9._\-~+/]{20,}=*"), r"\1 [removed]"),
    (re.compile(r"(?i)\b([a-z][a-z0-9+.\-]*://[^\s:/@]+:)[^\s@/]+@"), r"\1[removed]@"),  # user:password@host
    (re.compile(r"(?i)\b([A-Za-z0-9_.\-]*(?:api[_\-]?key|secret|token|passw(?:or)?d|pwd|private[_\-]?key|"
                r"access[_\-]?key|client[_\-]?secret|credentials?)[A-Za-z0-9_.\-]*\"?)(\s*[:=]\s*[\"']?)"
                r"([^\s\"',;}{]{6,})"), r"\1\2[removed]"),
]


def redact(text: str) -> str:
    for pattern, repl in _SECRETS:
        text = pattern.sub(repl, text)
    return text


# ---------- reading Claude Code's session files ----------
_DROP_BLOCKS = re.compile(
    r"<(system-reminder|ide_opened_file|ide_selection|local-command-stdout|local-command-stderr|"
    r"command-message|command-args)>[\s\S]*?</\1>", re.I)
_TAGS = re.compile(r"</?[a-z][a-z0-9_\-]*(\s[^<>]*)?>", re.I)


def _when(ts):
    try:
        return datetime.fromisoformat(str(ts).replace("Z", "+00:00")).astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None


def _clip(text: str) -> str:
    text = re.sub(r"\n\s*\n\s*\n+", "\n\n", text).strip()
    return text if len(text) <= MAX_TEXT else text[:MAX_TEXT] + " [...]"


def _prompt_text(raw: str) -> str:
    cmd = re.search(r"<command-name>\s*([^<]+?)\s*</command-name>", raw)
    raw = re.sub(r"<command-name>[\s\S]*?</command-name>", "", raw)
    text = _TAGS.sub("", _DROP_BLOCKS.sub("", raw)).strip()
    if raw.lstrip().startswith("Caveat:"):  # Claude Code's own note about local commands
        return ""
    if cmd:
        text = f"Ran {cmd.group(1)}" + (f": {text}" if text else "")
    return text


def _short_path(path: str, cwd: str) -> str:
    p = str(path or "")
    if cwd and p.lower().startswith(cwd.lower()):
        p = p[len(cwd):].lstrip("\\/")
    return p.replace("\\", "/")


def _tool_line(name: str, inp: dict, cwd: str) -> str:
    """One line for an action, or '' for read-only lookups (they say little about the work done)."""
    if not isinstance(inp, dict):
        inp = {}
    if name in ("Edit", "MultiEdit", "Write", "NotebookEdit"):
        return f"{name} {_short_path(inp.get('file_path') or inp.get('notebook_path'), cwd)}"
    if name in ("Bash", "PowerShell"):
        return f"{name}: {inp.get('description') or str(inp.get('command') or '')[:200]}"
    if name in ("WebSearch",):
        return f"Web search: {inp.get('query', '')}"
    if name in ("WebFetch",):
        return f"Read web page: {inp.get('url', '')}"
    if name in ("Agent", "Task"):
        return f"Subagent: {inp.get('description', '')}"
    if name in ("Read", "Glob", "Grep", "LS", "TodoWrite", "ToolSearch", "AskUserQuestion", "ExitPlanMode",
                "EnterPlanMode", "BashOutput", "Monitor", "ScheduleWakeup"):
        return ""
    if name.startswith("mcp__"):
        return f"Tool: {name[5:].replace('__', ' / ')}"
    return f"Tool: {name}"


def parse_session(path: Path, since: datetime) -> dict | None:
    """The session's events since `since` (UTC), or None if it has none."""
    title = branch = cwd = start_cwd = None
    events = []
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            try:
                r = json.loads(line)
            except ValueError:
                continue
            kind = r.get("type")
            if kind == "ai-title":
                title = r.get("aiTitle") or title
                continue
            if kind == "summary" and not title:
                title = r.get("summary")
                continue
            if kind not in ("user", "assistant") or r.get("isSidechain") or r.get("isMeta"):
                continue
            when = _when(r.get("timestamp"))
            if not when or when < since:
                continue
            cwd = r.get("cwd") or cwd
            start_cwd = start_cwd or cwd
            branch = r.get("gitBranch") or branch
            ts = when.strftime("%Y-%m-%dT%H:%M:%SZ")
            content = (r.get("message") or {}).get("content")
            blocks = [{"type": "text", "text": content}] if isinstance(content, str) else content or []
            for b in blocks:
                if not isinstance(b, dict):
                    continue
                if kind == "user":
                    if b.get("type") == "text" and r.get("toolUseResult") is None:
                        text = _prompt_text(b.get("text") or "")
                        if text:
                            events.append({"t": ts, "k": "user", "x": _clip(redact(text))})
                elif b.get("type") == "text" and (b.get("text") or "").strip():
                    events.append({"t": ts, "k": "assistant", "x": _clip(redact(b["text"]))})
                elif b.get("type") == "tool_use":
                    line_ = _tool_line(str(b.get("name") or ""), b.get("input"), cwd or "")
                    if line_ and not (events and events[-1]["k"] == "tool" and events[-1]["x"] == line_):
                        events.append({"t": ts, "k": "tool", "x": _clip(redact(line_))})
    if not any(e["k"] == "user" for e in events):
        return None
    return {
        "session_id": path.stem,
        "project": Path(start_cwd).name if start_cwd else path.parent.name,
        "branch": branch,
        "title": redact(title)[:500] if title else None,
        "events": events[-MAX_EVENTS:],
    }


# ---------- files ----------
def _read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _write_private(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp, path)


def _log(msg: str) -> None:
    try:
        APP_DIR.mkdir(parents=True, exist_ok=True)
        old = LOG_FILE.read_text(encoding="utf-8").splitlines()[-200:] if LOG_FILE.exists() else []
        LOG_FILE.write_text("\n".join(old + [f"{datetime.now():%Y-%m-%d %H:%M:%S} {msg}"]) + "\n", encoding="utf-8")
    except OSError:
        pass


# ---------- server ----------
def _call(creds: dict, path: str, body: dict | None = None) -> dict:
    req = urllib.request.Request(
        creds["server"].rstrip("/") + path, data=json.dumps(body or {}).encode(), method="POST",
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {creds['token']}",
                 "User-Agent": f"armspace-claude-sync/{VERSION}"})
    try:
        with urllib.request.urlopen(req, timeout=30) as res:
            return json.loads(res.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        try:
            detail = json.loads(e.read().decode()).get("detail")
        except ValueError:
            detail = None
        raise RuntimeError(detail or f"The server answered {e.code}.") from None
    except urllib.error.URLError as e:
        raise RuntimeError(f"Can't reach {creds['server']}: {e.reason}") from None


_MD_NOISE = re.compile(r"!\[[^\]]*\]\([^)]*\)|<[^>]+>|\[!\[.*?\]\(.*?\)\]\(.*?\)")


def _first_paragraph(text: str) -> str:
    """The first real paragraph of a README: no headings, badges, code, tables or lists."""
    para, in_code = [], False
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            continue
        s = _MD_NOISE.sub("", s).strip()
        if not s:
            if para:
                break
            continue
        if s.startswith(("#", "|", "---", "===", ">", "-", "*", "+")) or re.match(r"^\d+\.", s):
            if para:
                break
            continue
        para.append(s)
    out = " ".join(para)
    out = re.sub(r"\[([^\]]+)\]\([^)]+\)", lambda m: m.group(1), out)  # links -> their text
    out = re.sub(r"`|\*\*|__|(?<!\w)[*_]|[*_](?!\w)", "", out)  # code and bold/italic marks, not snake_case
    return out.strip()


def project_description(cwd: str | None) -> str | None:
    """A short description of the project: README's first paragraph, else package.json / pyproject.toml."""
    if not cwd:
        return None
    root = Path(cwd)
    try:
        for name in ("README.md", "readme.md", "Readme.md", "README.MD", "README.rst", "README.txt", "README"):
            f = root / name
            if f.is_file():
                d = _first_paragraph(f.read_text(encoding="utf-8", errors="replace")[:20000])
                if len(d) >= 20:
                    return redact(d)[:600]
        f = root / "package.json"
        if f.is_file():
            d = str(json.loads(f.read_text(encoding="utf-8", errors="replace")).get("description") or "").strip()
            if d:
                return redact(d)[:600]
        f = root / "pyproject.toml"
        if f.is_file():
            m = re.search(r'^description\s*=\s*"([^"]+)"', f.read_text(encoding="utf-8", errors="replace"), re.M)
            if m:
                return redact(m.group(1))[:600]
    except (OSError, ValueError):
        pass
    return None


_GITHUB_URL = re.compile(r"github\.com[:/]+([\w.-]+)/([\w.-]+?)(?:\.git)?/?$", re.I)


def git_repo(cwd: str | None) -> str | None:
    """The project's GitHub repo as "owner/name", from the origin remote in its .git/config (read as a file: git
    itself isn't needed). None when it has no GitHub remote."""
    if not cwd:
        return None
    root = Path(cwd)
    for folder in [root, *root.parents][:4]:  # the session may have started in a subfolder of the repo
        config = folder / ".git" / "config"
        if config.is_file():
            break
    else:
        return None
    try:
        text = config.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    remotes, current = {}, None
    for line in text.splitlines():
        line = line.strip()
        m = re.match(r'\[remote\s+"([^"]+)"\]', line)
        if m:
            current = m.group(1)
        elif line.startswith("["):
            current = None
        elif current and line.lower().startswith("url"):
            remotes[current] = line.split("=", 1)[-1].strip()
    for name in ["origin", *sorted(remotes)]:
        m = _GITHUB_URL.search(remotes.get(name) or "")
        if m:
            return f"{m.group(1)}/{m.group(2)}"[:255]
    return None


def scan_projects() -> list[dict]:
    """Every project folder in ~/.claude/projects: its name, first and last activity, how many sessions.
    Only names and dates: nothing from inside the sessions."""
    out = []
    for folder in sorted((CLAUDE_DIR / "projects").glob("*")):
        files = list(folder.glob("*.jsonl")) if folder.is_dir() else []
        if not files or is_ignored(folder.name):
            continue
        first = cwd = None
        for f in files:
            f_when = f_cwd = None
            try:
                with open(f, encoding="utf-8", errors="replace") as fh:
                    for i, line in enumerate(fh):
                        if i > 300 or (f_when and f_cwd):
                            break
                        try:
                            r = json.loads(line)
                        except ValueError:
                            continue
                        if not isinstance(r, dict):
                            continue
                        f_when = f_when or _when(r.get("timestamp"))  # records are in time order
                        f_cwd = f_cwd or r.get("cwd")
            except OSError:
                continue
            if f_when and (first is None or f_when < first):
                first = f_when
            if f_cwd and (cwd is None or f_when == first):
                cwd = f_cwd
        if is_ignored(Path(cwd).name if cwd else None):
            continue
        last = max(f.stat().st_mtime for f in files)
        out.append({
            "key": folder.name[:255],
            "name": (Path(cwd).name if cwd else folder.name)[:255],
            "first_at": first.strftime("%Y-%m-%dT%H:%M:%SZ") if first else None,
            "last_at": datetime.fromtimestamp(last, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "sessions": len(files),
            "description": project_description(cwd),
            "repo": git_repo(cwd),
        })
    return out


def _self_update(creds: dict, latest) -> None:
    """The server has a newer uploader: replace the installed copy (used from the next run on)."""
    try:
        if int(latest or 0) <= VERSION:
            return
        req = urllib.request.Request(creds["server"].rstrip("/") + "/api/claude-code/uploader.py",
                                     headers={"User-Agent": f"armspace-claude-sync/{VERSION}"})
        with urllib.request.urlopen(req, timeout=30) as res:
            code = res.read()
        if b"def sync(" not in code:
            return
        tmp = INSTALLED_SCRIPT.with_suffix(".py.new")
        tmp.write_bytes(code)
        os.replace(tmp, INSTALLED_SCRIPT)
        _log(f"updated the uploader to version {latest}")
    except Exception as e:  # noqa: BLE001 - keep working with this version
        _log(f"self-update failed: {e}")


def sync(days: int = 2, quiet: bool = False) -> str:
    creds = _read_json(CRED_FILE, None)
    if not creds or not creds.get("token"):
        raise RuntimeError("Not connected. Run the connect command shown in ArmSpace first.")
    state = _read_json(STATE_FILE, {})
    sent = state.get("files", {})  # path -> mtime last uploaded
    since = datetime.now(timezone.utc) - timedelta(days=days)
    files = [p for p in (CLAUDE_DIR / "projects").glob("*/*.jsonl")
             if p.stat().st_mtime >= since.timestamp() and sent.get(str(p)) != p.stat().st_mtime
             and not is_ignored(p.parent.name)]
    sessions, mtimes = [], {}
    for p in files:
        mtimes[str(p)] = p.stat().st_mtime
        try:
            s = parse_session(p, since)
        except OSError:
            continue
        if s and not is_ignored(s.get("project")):
            sessions.append(s)
    projects = scan_projects()
    projects_changed = json.dumps(projects, sort_keys=True) != json.dumps(state.get("projects"), sort_keys=True)
    stored, latest = 0, None
    batches = [sessions[i:i + BATCH] for i in range(0, len(sessions), BATCH)] or ([[]] if projects_changed else [])
    for n, batch in enumerate(batches):
        body = {"version": VERSION, "machine": socket.gethostname(), "sessions": batch}
        if n == 0:
            body["projects"] = projects
        res = _call(creds, "/api/claude-code/upload", body)
        stored += int(res.get("stored") or 0)
        latest = res.get("latest") or latest
    keep_after = time.time() - 8 * 86400
    sent = {k: v for k, v in {**sent, **mtimes}.items() if v >= keep_after}
    _write_private(STATE_FILE, {"files": sent, "projects": projects, "last_sync": time.time()})
    if latest:
        _self_update(creds, latest)
    msg = (f"Uploaded {stored} session(s) from {len(files)} changed file(s)" if files else "No new sessions") +         (f"; {len(projects)} project(s) updated." if projects_changed else ".")
    if not quiet:
        print(msg)
    return msg


# ---------- Claude Code hook ----------
def _hook_command() -> str:
    return f'"{sys.executable}" "{INSTALLED_SCRIPT}" sync --hook'


def _strip_our_hooks(settings: dict) -> dict:
    hooks = settings.get("hooks") or {}
    for event in list(hooks):
        groups = []
        for g in hooks[event] or []:
            kept = [h for h in (g.get("hooks") or []) if HOOK_MARK not in str(h.get("command", ""))]
            if kept:
                groups.append({**g, "hooks": kept})
        if groups:
            hooks[event] = groups
        else:
            del hooks[event]
    if hooks:
        settings["hooks"] = hooks
    else:
        settings.pop("hooks", None)
    return settings


def _save_settings(settings: dict) -> None:
    CLAUDE_DIR.mkdir(parents=True, exist_ok=True)
    if SETTINGS_FILE.exists():
        shutil.copy2(SETTINGS_FILE, SETTINGS_FILE.with_name("settings.json.armspace-backup"))
    SETTINGS_FILE.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")


def install_hook() -> None:
    if SETTINGS_FILE.exists():
        settings = _read_json(SETTINGS_FILE, None)
        if not isinstance(settings, dict):
            raise RuntimeError(f"{SETTINGS_FILE} isn't valid JSON, so the hook wasn't added. Fix it and run connect again.")
    else:
        settings = {}
    settings = _strip_our_hooks(settings)
    hooks = settings.setdefault("hooks", {})
    entry = {"type": "command", "command": _hook_command(), "timeout": 60}
    for event in ("Stop", "SessionEnd"):
        hooks.setdefault(event, []).append({"hooks": [dict(entry)]})
    _save_settings(settings)


def remove_hook() -> bool:
    settings = _read_json(SETTINGS_FILE, None)
    if not isinstance(settings, dict) or HOOK_MARK not in json.dumps(settings.get("hooks") or {}):
        return False
    _save_settings(_strip_our_hooks(settings))
    return True


def run_hook() -> None:
    """Called by Claude Code. Never prints and always exits 0, so it can't disturb a session."""
    try:
        event = json.loads(sys.stdin.read() or "{}").get("hook_event_name")
    except (ValueError, OSError):
        event = None
    if event != "SessionEnd":
        last = _read_json(STATE_FILE, {}).get("last_sync") or 0
        if time.time() - last < HOOK_THROTTLE:
            return
    try:
        _log(sync(quiet=True))
    except Exception as e:  # noqa: BLE001 - a hook must never fail loudly
        _log(f"sync failed: {e}")


# ---------- commands ----------
def connect(server: str, token: str, hook: bool) -> None:
    server = server.strip().rstrip("/")
    if not re.match(r"^https?://", server):
        raise RuntimeError("--server must start with https:// (or http:// on your own network).")
    creds = {"server": server, "token": token.strip()}
    who = _call(creds, "/api/claude-code/ping", {"machine": socket.gethostname()})
    _write_private(CRED_FILE, {**creds, "user": who.get("user_id"), "connected_at": datetime.now().isoformat()})
    print(f"Connected to {server} as {who.get('user_id')}. Key saved in {CRED_FILE}")
    here = Path(__file__).resolve()
    if here != INSTALLED_SCRIPT.resolve():
        shutil.copy2(here, INSTALLED_SCRIPT)
    if hook:
        install_hook()
        print(f"Claude Code will sync after each session (hook added to {SETTINGS_FILE}).")
    sync()


def disconnect() -> None:
    creds = _read_json(CRED_FILE, None)
    if creds and creds.get("token"):
        try:
            _call(creds, "/api/claude-code/revoke")
            print("Upload key revoked on the server.")
        except RuntimeError as e:
            print(f"Couldn't revoke the key on the server ({e}). Use Disconnect in ArmSpace to revoke it.")
    if remove_hook():
        print(f"Removed the hook from {SETTINGS_FILE}.")
    for p in (CRED_FILE, STATE_FILE):
        if p.exists():
            p.unlink()
    print("Disconnected. Already uploaded sessions stay in ArmSpace.")


def status() -> None:
    creds = _read_json(CRED_FILE, None)
    if not creds:
        print("Not connected.")
        return
    last = _read_json(STATE_FILE, {}).get("last_sync")
    hooked = HOOK_MARK in json.dumps((_read_json(SETTINGS_FILE, {}) or {}).get("hooks") or {})
    print(f"Server:    {creds.get('server')}\nUser:      {creds.get('user')}")
    print(f"Last sync: {datetime.fromtimestamp(last):%d %b %Y %H:%M}" if last else "Last sync: never")
    print(f"Hook:      {'installed' if hooked else 'not installed'} ({SETTINGS_FILE})")


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # Windows consoles default to cp1252
    p = argparse.ArgumentParser(description="Upload your Claude Code work to ArmSpace for your EOD.")
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("connect", help="save the key, add the Claude Code hook, upload recent sessions")
    c.add_argument("--server", required=True)
    c.add_argument("--token", required=True)
    c.add_argument("--no-hook", action="store_true", help="don't add the hook (run `sync` yourself)")
    s = sub.add_parser("sync", help="upload recent sessions now")
    s.add_argument("--days", type=int, default=2)
    s.add_argument("--hook", action="store_true", help=argparse.SUPPRESS)
    sub.add_parser("status")
    sub.add_parser("disconnect")
    a = p.parse_args()
    try:
        if a.cmd == "connect":
            connect(a.server, a.token, not a.no_hook)
        elif a.cmd == "sync":
            run_hook() if a.hook else sync(max(1, min(a.days, 7)))
        elif a.cmd == "status":
            status()
        else:
            disconnect()
    except RuntimeError as e:
        sys.exit(f"Error: {e}")


if __name__ == "__main__":
    main()
