"""Test Granola's MCP server (GRANOLA_MCP_URL in backend/.env, e.g. https://mcp.granola.ai/mcp).

The MCP server uses OAuth (your Granola login), not the API key. Run once:

    python backend/test_granola/test_granola_mcp.py login        # sign in to Granola (link + code, or a browser tab)

then:

    python backend/test_granola/test_granola_mcp.py tools        # every tool the server offers, with its inputs
    python backend/test_granola/test_granola_mcp.py account      # which Granola account/workspace you're signed in as
    python backend/test_granola/test_granola_mcp.py meetings     # your meetings from the last 7 days (with IDs)
    python backend/test_granola/test_granola_mcp.py meetings --days 30 --query "SIF factsheet"
    python backend/test_granola/test_granola_mcp.py transcript <meeting_id>   # full raw transcript, saved to output/
    python backend/test_granola/test_granola_mcp.py call <tool_name> '{"arg": "value"}'   # any tool, raw result
    python backend/test_granola/test_granola_mcp.py logout       # forget the saved sign-in

Sign-in data (OAuth client + tokens) and transcripts are saved in backend/test_granola/output/ (git-ignored).
No extra packages: plain HTTP (requests) for both OAuth and MCP (JSON-RPC over "streamable HTTP").
"""
import argparse
import base64
import hashlib
import http.server
import json
import os
import secrets
import sys
import threading
import time
import urllib.parse
import webbrowser
from pathlib import Path

import requests
from dotenv import load_dotenv

HERE = Path(__file__).resolve().parent
load_dotenv(HERE.parent / ".env")  # backend/.env

MCP_URL = (os.getenv("GRANOLA_MCP_URL") or "https://mcp.granola.ai/mcp").strip().rstrip("/")
OUT = HERE / "output"
CLIENT_FILE = OUT / ".granola_mcp_client.json"
TOKEN_FILE = OUT / ".granola_mcp_token.json"
REDIRECT_PORT = 8765
REDIRECT_URI = f"http://127.0.0.1:{REDIRECT_PORT}/callback"
DEVICE_GRANT = "urn:ietf:params:oauth:grant-type:device_code"
PROTOCOL = "2025-06-18"


def _save(path: Path, data: dict) -> None:
    OUT.mkdir(exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def _load(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


# ---------- OAuth discovery, client registration, sign-in ----------
def auth_server() -> dict:
    """The authorization server's endpoints, found from the MCP server itself."""
    base = f"{urllib.parse.urlsplit(MCP_URL).scheme}://{urllib.parse.urlsplit(MCP_URL).netloc}"
    pr = requests.get(f"{base}/.well-known/oauth-protected-resource", timeout=30).json()
    issuer = pr["authorization_servers"][0].rstrip("/")
    return requests.get(f"{issuer}/.well-known/oauth-authorization-server", timeout=30).json()


def client(meta: dict) -> dict:
    """A registered OAuth client (dynamic registration, done once and saved)."""
    saved = _load(CLIENT_FILE)
    if saved and saved.get("issuer") == meta["issuer"]:
        return saved
    r = requests.post(meta["registration_endpoint"], json={
        "client_name": "EOD - Granola MCP test",
        "redirect_uris": [REDIRECT_URI],
        "grant_types": ["authorization_code", "refresh_token", DEVICE_GRANT],
        "response_types": ["code"],
        "token_endpoint_auth_method": "none",
        "scope": "openid email profile offline_access",
    }, timeout=30)
    if not r.ok:
        sys.exit(f"Couldn't register with Granola's sign-in server: {r.status_code} {r.text[:300]}")
    data = {**r.json(), "issuer": meta["issuer"]}
    _save(CLIENT_FILE, data)
    return data


def _store_token(tok: dict) -> dict:
    tok["expires_at"] = time.time() + int(tok.get("expires_in") or 3600) - 60
    _save(TOKEN_FILE, tok)
    return tok


def device_login(meta: dict, cl: dict) -> dict | None:
    """Device sign-in: show a link + code, wait while the user approves in a browser. None if not allowed."""
    r = requests.post(meta["device_authorization_endpoint"],
                      data={"client_id": cl["client_id"], "scope": "openid email profile offline_access"}, timeout=30)
    if not r.ok:
        print(f"(Device sign-in not available for this client: {r.status_code} {r.text[:150]}; using the browser.)")
        return None
    d = r.json()
    link = d.get("verification_uri_complete") or d["verification_uri"]
    print("\nSign in to Granola:")
    print(f"  1. Open: {link}")
    if not d.get("verification_uri_complete"):
        print(f"  2. Enter the code: {d['user_code']}")
    else:
        print(f"  (code: {d['user_code']})")
    try:
        webbrowser.open(link)
    except Exception:
        pass
    print("\nWaiting for you to approve (Ctrl+C to cancel)...")
    interval, deadline = int(d.get("interval") or 5), time.time() + int(d.get("expires_in") or 600)
    while time.time() < deadline:
        time.sleep(interval)
        t = requests.post(meta["token_endpoint"], data={
            "grant_type": DEVICE_GRANT, "device_code": d["device_code"], "client_id": cl["client_id"]}, timeout=30)
        if t.ok:
            return _store_token(t.json())
        err = (t.json() if t.headers.get("content-type", "").startswith("application/json") else {}).get("error")
        if err == "authorization_pending":
            continue
        if err == "slow_down":
            interval += 5
            continue
        sys.exit(f"Sign-in failed: {t.status_code} {t.text[:300]}")
    sys.exit("The sign-in code expired. Run login again.")


def browser_login(meta: dict, cl: dict) -> dict:
    """Authorization code + PKCE: opens the browser, catches the redirect on 127.0.0.1."""
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    state = secrets.token_urlsafe(16)
    url = meta["authorization_endpoint"] + "?" + urllib.parse.urlencode({
        "response_type": "code", "client_id": cl["client_id"], "redirect_uri": REDIRECT_URI,
        "scope": "openid email profile offline_access", "state": state,
        "code_challenge": challenge, "code_challenge_method": "S256", "resource": MCP_URL})
    got: dict = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.path).query))
            got.update(q)
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            msg = "Signed in. You can close this tab." if q.get("code") else f"Sign-in failed: {q.get('error', '?')}"
            self.wfile.write(f"<p style='font:16px sans-serif'>{msg}</p>".encode())

    server = http.server.HTTPServer(("127.0.0.1", REDIRECT_PORT), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print(f"\nOpening the Granola sign-in page. If it doesn't open, visit:\n  {url}\n")
    webbrowser.open(url)
    deadline = time.time() + 600
    while not got and time.time() < deadline:
        time.sleep(0.5)
    server.shutdown()
    if got.get("state") != state or not got.get("code"):
        sys.exit(f"Sign-in didn't complete: {got.get('error_description') or got.get('error') or 'timed out'}")
    t = requests.post(meta["token_endpoint"], data={
        "grant_type": "authorization_code", "code": got["code"], "redirect_uri": REDIRECT_URI,
        "client_id": cl["client_id"], "code_verifier": verifier, "resource": MCP_URL}, timeout=30)
    if not t.ok:
        sys.exit(f"Couldn't get a token: {t.status_code} {t.text[:300]}")
    return _store_token(t.json())


def login() -> dict:
    meta = auth_server()
    cl = client(meta)
    return device_login(meta, cl) or browser_login(meta, cl)


def access_token() -> str:
    tok = _load(TOKEN_FILE)
    if not tok:
        sys.exit("Not signed in yet. Run:  python backend/test_granola/test_granola_mcp.py login")
    if time.time() < tok.get("expires_at", 0):
        return tok["access_token"]
    if tok.get("refresh_token"):  # expired: refresh quietly
        meta, cl = auth_server(), _load(CLIENT_FILE) or {}
        r = requests.post(meta["token_endpoint"], data={
            "grant_type": "refresh_token", "refresh_token": tok["refresh_token"], "client_id": cl.get("client_id")},
            timeout=30)
        if r.ok:
            new = r.json()
            new.setdefault("refresh_token", tok["refresh_token"])
            return _store_token(new)["access_token"]
    sys.exit("Your Granola sign-in expired. Run login again.")


# ---------- MCP over streamable HTTP (JSON-RPC) ----------
class MCP:
    def __init__(self, token: str):
        self.headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json",
                        "Accept": "application/json, text/event-stream"}
        self.session_id = None
        self.next_id = 0

    def _post(self, payload: dict) -> dict | None:
        headers = dict(self.headers)
        if self.session_id:
            headers["Mcp-Session-Id"] = self.session_id
            headers["MCP-Protocol-Version"] = PROTOCOL
        r = requests.post(MCP_URL, headers=headers, data=json.dumps(payload), timeout=180)
        if r.status_code == 401:
            sys.exit("Granola says the sign-in isn't valid (401). Run login again.")
        if not r.ok and r.status_code != 202:
            sys.exit(f"MCP error {r.status_code}: {r.text[:400]}")
        self.session_id = r.headers.get("Mcp-Session-Id", self.session_id)
        if "id" not in payload:  # a notification: no answer
            return None
        if r.headers.get("content-type", "").startswith("text/event-stream"):
            for line in r.text.splitlines():  # SSE: the answer is a "data:" line with our id
                if line.startswith("data:"):
                    msg = json.loads(line[5:].strip())
                    if msg.get("id") == payload["id"]:
                        return msg
            sys.exit("MCP server sent no answer.")
        return r.json()

    def request(self, method: str, params: dict | None = None) -> dict:
        self.next_id += 1
        msg = self._post({"jsonrpc": "2.0", "id": self.next_id, "method": method, "params": params or {}})
        if msg.get("error"):
            raise RuntimeError(f"{msg['error'].get('code')}: {msg['error'].get('message')}")
        return msg.get("result") or {}

    def start(self) -> dict:
        info = self.request("initialize", {"protocolVersion": PROTOCOL, "capabilities": {},
                                           "clientInfo": {"name": "eod-granola-test", "version": "1.0"}})
        self._post({"jsonrpc": "2.0", "method": "notifications/initialized"})
        return info

    def tools(self) -> list[dict]:
        out, cursor = [], None
        while True:
            res = self.request("tools/list", {"cursor": cursor} if cursor else {})
            out += res.get("tools") or []
            cursor = res.get("nextCursor")
            if not cursor:
                return out

    def call(self, name: str, args: dict) -> dict:
        return self.request("tools/call", {"name": name, "arguments": args})


def text_of(result: dict) -> str:
    """Tool results come as content parts: join the text ones (pretty-print JSON when it is JSON)."""
    parts = []
    for c in result.get("content") or []:
        if c.get("type") == "text":
            t = c.get("text") or ""
            try:
                t = json.dumps(json.loads(t), indent=2, ensure_ascii=False)
            except ValueError:
                pass
            parts.append(t)
        else:
            parts.append(f"[{c.get('type')} content]")
    if result.get("structuredContent") and not parts:
        parts.append(json.dumps(result["structuredContent"], indent=2, ensure_ascii=False))
    return "\n".join(parts)


def connect() -> MCP:
    m = MCP(access_token())
    info = m.start()
    server = info.get("serverInfo") or {}
    print(f"Connected to {server.get('name', 'Granola MCP')} {server.get('version', '')}".strip())
    return m


# ---------- commands ----------
def cmd_tools(_a) -> None:
    tools = connect().tools()
    print(f"\n{len(tools)} tools:\n")
    for t in tools:
        props = (t.get("inputSchema") or {}).get("properties") or {}
        req = set((t.get("inputSchema") or {}).get("required") or [])
        args = ", ".join(f"{k}{'*' if k in req else ''}" for k in props)
        print(f"- {t['name']}({args})")
        print(f"    {(t.get('description') or '').strip().splitlines()[0][:150] if t.get('description') else ''}")
    print("\n* = required")


def _find_tool(m: MCP, *words: str) -> str:
    """Granola names tools like get_meeting_transcript / list_meetings; find one by words, whatever the prefix."""
    names = [t["name"] for t in m.tools()]
    for n in names:
        if all(w in n.lower() for w in words):
            return n
    sys.exit(f"No tool matching {words}. Available: {', '.join(names)}")


def cmd_call(a) -> None:
    try:
        args = json.loads(a.args or "{}")
    except ValueError as e:
        sys.exit(f"Arguments must be JSON, e.g. '{{\"time_range\": \"last_30_days\"}}' ({e})")
    m = connect()
    res = m.call(a.tool, args)
    print(("TOOL ERROR:\n" if res.get("isError") else "") + text_of(res))


def cmd_account(_a) -> None:
    m = connect()
    print(text_of(m.call(_find_tool(m, "account"), {})))


def cmd_meetings(a) -> None:
    """Meetings from the last N days (search_meetings; list_meetings is deprecated on Granola's side)."""
    from datetime import date, timedelta

    m = connect()
    args = {"from_date": (date.today() - timedelta(days=a.days)).isoformat(), "limit": a.limit}
    if a.query:
        args["query"] = a.query
    res = m.call("search_meetings", args)
    print(("TOOL ERROR:\n" if res.get("isError") else "") + text_of(res))


def cmd_transcript(a) -> None:
    m = connect()
    tool = _find_tool(m, "transcript")
    if "search" in tool:  # prefer get_meeting_transcript over search_transcripts
        tool = next((t["name"] for t in m.tools() if "get" in t["name"].lower() and "transcript" in t["name"].lower()),
                    tool)
    res = m.call(tool, {"meeting_id": a.meeting_id})
    text = text_of(res)
    if res.get("isError"):
        sys.exit("TOOL ERROR:\n" + text)
    OUT.mkdir(exist_ok=True)
    path = OUT / f"mcp_{a.meeting_id}.txt"
    path.write_text(text, encoding="utf-8")
    print(text)
    print(f"\nSaved: {path}")
    print("If the transcript looks cut off, it may be paged: run `tools` to see the offset/max_chars inputs and use "
          "`call` with the next offset.")


def cmd_login(_a) -> None:
    tok = login()
    print(f"\nSigned in. Token saved to {TOKEN_FILE} (expires in {int(tok.get('expires_in') or 0) // 60} min, "
          f"refreshed automatically{'' if tok.get('refresh_token') else ' – no refresh token, log in again later'}).")
    print("Next: python backend/test_granola/test_granola_mcp.py tools")


def cmd_logout(_a) -> None:
    for f in (TOKEN_FILE, CLIENT_FILE):
        f.unlink(missing_ok=True)
    print("Signed out (saved token and client removed).")


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description="Test Granola's MCP server (sign in with your Granola account).")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("login", help="sign in to Granola (once)")
    sub.add_parser("logout", help="forget the saved sign-in")
    sub.add_parser("tools", help="list the tools the MCP server offers")
    sub.add_parser("account", help="which Granola account and workspace you're signed in as")
    pm = sub.add_parser("meetings", help="find your meetings (last 7 days by default)")
    pm.add_argument("--days", type=int, default=7, help="how many days back (default 7)")
    pm.add_argument("--limit", type=int, default=20, help="max meetings (default 20)")
    pm.add_argument("--query", default=None, help="optional words, e.g. --query \"SIF factsheet\"")
    pt = sub.add_parser("transcript", help="full raw transcript of a meeting")
    pt.add_argument("meeting_id")
    pc = sub.add_parser("call", help="call any tool with JSON arguments")
    pc.add_argument("tool")
    pc.add_argument("args", nargs="?", default="{}")
    a = p.parse_args()
    commands = {"login": cmd_login, "logout": cmd_logout, "tools": cmd_tools, "account": cmd_account,
                "meetings": cmd_meetings, "transcript": cmd_transcript, "call": cmd_call}
    try:
        commands[a.cmd](a)
    except RuntimeError as e:
        sys.exit(f"MCP error: {e}")
    except requests.RequestException as e:
        sys.exit(f"Couldn't reach Granola: {e}")


if __name__ == "__main__":
    main()
