import base64
import hashlib
import json
import os
import random
import secrets
import threading
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse

from curl_cffi import requests as cf_requests

from codex_reset.config import PROXIES
from codex_reset.utils import json_text, utc_now


OAUTH_AUTH_URL = "https://auth.openai.com/oauth/authorize"
OAUTH_TOKEN_URL = "https://auth.openai.com/oauth/token"
OAUTH_CLIENT_ID = "app_EMoamEEZ73f0CkXaXp7hrann"
CODEX_BROWSER_REDIRECT_URI = "http://localhost:1455/auth/callback"
CODEX_CALLBACK_HOST = os.environ.get("CODEX_OAUTH_CALLBACK_HOST", "127.0.0.1")
CODEX_CALLBACK_PORT = 1455
CODEX_CALLBACK_PATH = "/auth/callback"
OAUTH_SCOPES = ("openid", "email", "profile", "offline_access")
OAUTH_STATE_KEY = "codex_oauth_state"
OAUTH_VERIFIER_KEY = "codex_oauth_verifier"
OAUTH_REDIRECT_KEY = "codex_oauth_redirect_uri"
OAUTH_REDIRECT_URI_SETTING = "oauth_redirect_uri"
OAUTH_CALLBACK_PATH_SETTING = "oauth_callback_path"
OAUTH_SETTING_KEYS = (OAUTH_REDIRECT_URI_SETTING, OAUTH_CALLBACK_PATH_SETTING)
LOCAL_OAUTH_HOSTS = {"localhost", "127.0.0.1"}
LOCAL_OAUTH_PORT_MIN = 20000
LOCAL_OAUTH_PORT_MAX = 60000


def normalize_callback_path(path: str) -> str:
    path = path.strip().rstrip("/")
    if not path:
        return ""
    return path if path.startswith("/") else f"/{path}"


def oauth_callback_path(settings: dict[str, str] | None = None) -> str:
    settings = settings or {}
    configured_uri = settings.get(OAUTH_REDIRECT_URI_SETTING, "").strip()
    if configured_uri:
        path = normalize_callback_path(urlparse(configured_uri).path)
        return path or "/oauth/callback"

    configured_path = normalize_callback_path(settings.get(OAUTH_CALLBACK_PATH_SETTING, ""))
    if configured_path:
        return configured_path

    configured_uri = os.environ.get("OAUTH_REDIRECT_URI", "").strip()
    if configured_uri:
        path = normalize_callback_path(urlparse(configured_uri).path)
        return path or "/oauth/callback"

    configured_path = normalize_callback_path(os.environ.get("OAUTH_CALLBACK_PATH", ""))
    if configured_path:
        return configured_path

    return "/oauth/callback"


def oauth_redirect_uri(url_root: str, settings: dict[str, str] | None = None) -> str:
    settings = settings or {}
    configured = settings.get(OAUTH_REDIRECT_URI_SETTING, "").strip()
    if configured:
        return configured

    configured = os.environ.get("OAUTH_REDIRECT_URI", "").strip()
    if configured:
        return configured
    return f"{url_root.rstrip('/')}{oauth_callback_path(settings)}"


def is_local_oauth_redirect_uri(redirect_uri: str) -> bool:
    hostname = (urlparse(redirect_uri).hostname or "").strip().lower()
    return hostname in LOCAL_OAUTH_HOSTS


def base64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def generate_pkce_codes() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(32)
    challenge = base64url(hashlib.sha256(verifier.encode("ascii")).digest())
    return verifier, challenge


def generate_oauth_state() -> str:
    return secrets.token_urlsafe(24)


def generate_local_oauth_redirect_uri() -> str:
    port = random.randint(LOCAL_OAUTH_PORT_MIN, LOCAL_OAUTH_PORT_MAX)
    return f"http://localhost:{port}{CODEX_CALLBACK_PATH}"


def parse_authorization_input(value: str) -> dict[str, str]:
    value = value.strip()
    if not value:
        return {}

    try:
        parsed_url = urlparse(value)
        if parsed_url.scheme and parsed_url.netloc:
            params = parse_qs(parsed_url.query)
            return {
                "code": params.get("code", [""])[0],
                "state": params.get("state", [""])[0],
            }
    except Exception:
        pass

    if "#" in value:
        code, state = value.split("#", 1)
        return {"code": code.strip(), "state": state.strip()}

    if "code=" in value:
        params = parse_qs(value)
        return {
            "code": params.get("code", [""])[0],
            "state": params.get("state", [""])[0],
        }

    return {"code": value}


_OAUTH_LOCK = threading.Lock()
_OAUTH_CALLBACK_SERVER: ThreadingHTTPServer | None = None
_OAUTH_FLOWS: dict[str, dict[str, str]] = {}


def register_codex_oauth_flow(state: str, verifier: str, opener_origin: str) -> None:
    with _OAUTH_LOCK:
        _OAUTH_FLOWS[state] = {
            "verifier": verifier,
            "opener_origin": opener_origin,
        }


def ensure_codex_oauth_callback_server() -> None:
    global _OAUTH_CALLBACK_SERVER
    with _OAUTH_LOCK:
        if _OAUTH_CALLBACK_SERVER is not None:
            return
        try:
            server = ThreadingHTTPServer((CODEX_CALLBACK_HOST, CODEX_CALLBACK_PORT), CodexOAuthCallbackHandler)
        except OSError as e:
            raise RuntimeError(f"Codex OAuth callback server unavailable on port {CODEX_CALLBACK_PORT}: {e}") from e
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        _OAUTH_CALLBACK_SERVER = server


class CodexOAuthCallbackHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        return

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path != CODEX_CALLBACK_PATH:
            self.send_html(404, oauth_popup_error_html("Callback route not found."))
            return

        params = parse_qs(parsed.query)
        state = params.get("state", [""])[0]
        code = params.get("code", [""])[0]
        if not state or not code:
            self.send_html(400, oauth_popup_error_html("Missing authorization state or code."))
            return

        with _OAUTH_LOCK:
            flow = _OAUTH_FLOWS.pop(state, None)
        if not flow:
            self.send_html(400, oauth_popup_error_html("State mismatch or expired login."))
            return

        try:
            token = exchange_codex_code_for_tokens(code, flow["verifier"], CODEX_BROWSER_REDIRECT_URI)
        except Exception as e:
            self.send_html(502, oauth_popup_error_html("Token exchange failed.", str(e), flow["opener_origin"], state))
            return

        self.send_html(200, oauth_popup_success_html(token, state, flow["opener_origin"]))

    def send_html(self, status: int, body: str) -> None:
        data = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def build_codex_oauth_url(state: str, challenge: str, redirect_uri: str) -> str:
    params = {
        "client_id": OAUTH_CLIENT_ID,
        "response_type": "code",
        "redirect_uri": redirect_uri,
        "scope": " ".join(OAUTH_SCOPES),
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "prompt": "login",
        "id_token_add_organizations": "true",
        "codex_cli_simplified_flow": "true",
    }
    return f"{OAUTH_AUTH_URL}?{urlencode(params)}"


def parse_jwt_payload(token: str) -> dict[str, Any]:
    parts = token.split(".")
    if len(parts) < 2:
        return {}
    payload = parts[1]
    payload += "=" * (-len(payload) % 4)
    try:
        return json.loads(base64.urlsafe_b64decode(payload.encode("ascii")).decode("utf-8"))
    except Exception:
        return {}


def extract_account_id(claims: dict[str, Any]) -> str:
    for key in ("account_id", "chatgpt_account_id", "https://api.openai.com/account_id"):
        value = claims.get(key)
        if isinstance(value, str) and value:
            return value

    auth = claims.get("https://api.openai.com/auth") or claims.get("auth")
    if isinstance(auth, dict):
        for key in ("account_id", "chatgpt_account_id", "user_id"):
            value = auth.get(key)
            if isinstance(value, str) and value:
                return value
        account = first_account_id(auth.get("accounts"))
        if account:
            return account

    account = first_account_id(claims.get("accounts"))
    if account:
        return account

    sub = claims.get("sub")
    return sub if isinstance(sub, str) else ""


def first_account_id(accounts: Any) -> str:
    if not isinstance(accounts, list):
        return ""
    for account in accounts:
        if not isinstance(account, dict):
            continue
        for key in ("account_id", "id"):
            value = account.get(key)
            if isinstance(value, str) and value:
                return value
    return ""


def exchange_codex_code_for_tokens(code: str, verifier: str, redirect_uri: str) -> dict[str, str]:
    response = cf_requests.post(
        OAUTH_TOKEN_URL,
        data={
            "grant_type": "authorization_code",
            "client_id": OAUTH_CLIENT_ID,
            "code": code,
            "redirect_uri": redirect_uri,
            "code_verifier": verifier,
        },
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "application/json",
        },
        impersonate="chrome",
        proxies=PROXIES,
        timeout=30,
    )

    try:
        data = response.json()
    except Exception:
        data = {"raw": response.text[:1000]}

    if response.status_code != 200:
        raise ValueError(f"token exchange failed with status {response.status_code}: {json_text(data)}")
    if not isinstance(data, dict):
        raise ValueError("token exchange returned invalid json")

    id_token = str(data.get("id_token") or "")
    access_token = str(data.get("access_token") or "")
    id_claims = parse_jwt_payload(id_token)
    access_claims = parse_jwt_payload(access_token)
    expires_in = int(data.get("expires_in") or 0)
    expired = datetime.now(timezone.utc) + timedelta(seconds=expires_in)

    return {
        "id_token": id_token,
        "access_token": access_token,
        "refresh_token": str(data.get("refresh_token") or ""),
        "account_id": extract_account_id(access_claims) or extract_account_id(id_claims),
        "email": str(id_claims.get("email") or access_claims.get("email") or ""),
        "expired": expired.isoformat(),
        "last_refresh": utc_now(),
        "type": "codex",
    }


def token_item(token: dict[str, str]) -> dict[str, str]:
    return {
        "label": token.get("email") or "codex oauth",
        "token": token.get("access_token", ""),
        "account_id": token.get("account_id", ""),
    }


def oauth_popup_success_html(token: dict[str, str], state: str, opener_origin: str) -> str:
    message = {
        "type": "codex-oauth-success",
        "state": state,
        "token": token,
        "item": token_item(token),
    }
    message_json = json.dumps(message, ensure_ascii=False).replace("</", "<\\/")
    origin_json = json.dumps(opener_origin).replace("</", "<\\/")
    return f"""
<!doctype html>
<meta charset="utf-8">
<title>Codex OAuth</title>
<body style="font-family:system-ui;margin:40px;line-height:1.5">
  <h1>OAuth 登录成功</h1>
  <p>正在返回 codex-reset。</p>
  <script>
    const message = {message_json};
    if (window.opener) window.opener.postMessage(message, {origin_json});
    setTimeout(() => window.close(), 400);
  </script>
</body>
"""


def oauth_popup_error_html(message: str, details: str = "", opener_origin: str = "*", state: str = "") -> str:
    payload = {
        "type": "codex-oauth-error",
        "state": state,
        "error": message,
        "details": details,
    }
    payload_json = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    origin_json = json.dumps(opener_origin or "*").replace("</", "<\\/")
    return f"""
<!doctype html>
<meta charset="utf-8">
<title>Codex OAuth</title>
<body style="font-family:system-ui;margin:40px;line-height:1.5">
  <h1>OAuth 登录失败</h1>
  <p>{message}</p>
  <script>
    const message = {payload_json};
    if (window.opener) window.opener.postMessage(message, {origin_json});
  </script>
</body>
"""


def oauth_success_html(token: dict[str, str]) -> str:
    item = token_item(token)
    token_json = json.dumps(token, ensure_ascii=False).replace("</", "<\\/")
    item_json = json.dumps(item, ensure_ascii=False).replace("</", "<\\/")
    return f"""
<!doctype html>
<meta charset="utf-8">
<title>Codex OAuth</title>
<body style="font-family:system-ui;margin:40px;line-height:1.5">
  <h1>OAuth 登录成功</h1>
  <p>token 已写入本地浏览器，即将返回首页。</p>
  <script>
    const token = {token_json};
    const item = {item_json};
    localStorage.setItem('codex_oauth_last_token', JSON.stringify(token));
    const tokens = JSON.parse(localStorage.getItem('codex_tokens') || '[]');
    tokens.push(item);
    localStorage.setItem('codex_tokens', JSON.stringify(tokens));
    if (window.opener) {{
      window.opener.focus();
      setTimeout(() => window.close(), 200);
    }} else {{
      setTimeout(() => location.replace('/'), 800);
    }}
  </script>
</body>
"""
