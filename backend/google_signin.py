"""Sign in with Google (OpenID Connect), straight with Google: proves who the person is, nothing more.

It asks only for the person's name and email address (scopes openid, email, profile), so nobody's mailbox is
read at sign-in. Reading Gmail for EODs stays a separate step, connected through Composio after sign-in.

Turned on by GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET in backend/.env (a Google Cloud "OAuth client ID" of
type Web application). Without them, sign-in falls back to Composio's Gmail sign-in, as before.
"""
from __future__ import annotations

import os
import secrets
from urllib.parse import urlencode

import requests

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
SCOPES = "openid email profile"
CALLBACK_PATH = "/api/google/callback"


class SignInError(Exception):
    """Sign-in didn't complete. `code` is the auth_error the page shows (failed, expired, unverified...)."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(detail or code)
        self.code = code


def client_id() -> str:
    return os.getenv("GOOGLE_CLIENT_ID", "").strip()


def client_secret() -> str:
    return os.getenv("GOOGLE_CLIENT_SECRET", "").strip()


def enabled() -> bool:
    return bool(client_id() and client_secret())


def new_nonce() -> str:
    return secrets.token_urlsafe(24)


def auth_url(state: str, nonce: str, redirect_uri: str, login_hint: str | None = None, scopes: str = SCOPES,
             offline: bool = False) -> str:
    """Google's sign-in page. Comes back to redirect_uri with ?code=...&state=...
    offline: also ask for a refresh token (e.g. Google Meet, read later without the person there)."""
    params = {
        "client_id": client_id(),
        "response_type": "code",
        "scope": scopes,
        "redirect_uri": redirect_uri,
        "state": state,
        "nonce": nonce,
        "prompt": "select_account",  # always show the account picker: people often have several Google accounts
    }
    if offline:  # consent every time, so Google sends a refresh token even to someone who said yes before
        params.update(access_type="offline", prompt="select_account consent", include_granted_scopes="true")
    if login_hint:
        params["login_hint"] = login_hint
    return f"{AUTH_URL}?{urlencode(params)}"


def verify_id_token(token: str) -> dict:
    """Check Google's signature, the audience and expiry. Kept apart so tests can replace it."""
    from google.auth.transport import requests as google_requests
    from google.oauth2 import id_token

    return id_token.verify_oauth2_token(token, google_requests.Request(), client_id(), clock_skew_in_seconds=10)


def finish(code: str, redirect_uri: str, nonce: str) -> str:
    """Trade the one-time code for Google's ID token and return the verified email address (lower case)."""
    return exchange(code, redirect_uri, nonce)[0]


def exchange(code: str, redirect_uri: str, nonce: str) -> tuple[str, dict]:
    """Like finish, and also Google's token answer (refresh_token, scope...): (verified email, tokens)."""
    if not code:
        raise SignInError("failed", "Google didn't send a sign-in code.")
    try:
        r = requests.post(TOKEN_URL, timeout=20, data={
            "code": code,
            "client_id": client_id(),
            "client_secret": client_secret(),
            "redirect_uri": redirect_uri,
            "grant_type": "authorization_code",
        })
    except requests.RequestException as e:
        raise SignInError("failed", f"Couldn't reach Google: {e}") from e
    if r.status_code != 200:
        raise SignInError("failed", f"Google refused the sign-in code ({r.status_code}).")
    tokens = r.json() or {}
    raw = tokens.get("id_token")
    if not raw:
        raise SignInError("failed", "Google didn't return an ID token.")
    try:
        claims = verify_id_token(raw)
    except ValueError as e:  # bad signature, wrong audience, expired
        raise SignInError("failed", f"Google's ID token didn't check out: {e}") from e
    if claims.get("nonce") != nonce:
        raise SignInError("expired", "The sign-in link doesn't match this attempt.")
    if not claims.get("email_verified"):
        raise SignInError("unverified", "That Google account's email address isn't verified.")
    return (claims.get("email") or "").strip().lower(), tokens
