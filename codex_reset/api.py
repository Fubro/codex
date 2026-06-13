import json
import logging
import time
import uuid
from typing import Any
from urllib.parse import unquote, urlparse

from curl_cffi import requests as cf_requests
from websocket import WebSocketTimeoutException, create_connection
from flask import current_app, has_app_context

from codex_reset.app_logging import log_event
from codex_reset.config import BACKEND_API, PROXIES


LOGGER = logging.getLogger(__name__)
API_USER_AGENT = "Codex Desktop"


def build_headers(token: str, account_id: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {token}",
        "ChatGPT-Account-Id": account_id,
        "User-Agent": API_USER_AGENT,
        "OAI-Language": "zh-CN",
        "originator": "Codex Desktop",
        "Content-Type": "application/json",
    }


def api_logger() -> logging.Logger:
    if has_app_context():
        return current_app.logger
    return LOGGER


def summarize_payload(kwargs: dict[str, Any]) -> dict[str, Any]:
    summary: dict[str, Any] = {}
    if "params" in kwargs:
        summary["params"] = kwargs["params"]
    if "json" in kwargs:
        body = kwargs["json"]
        if isinstance(body, dict):
            summary["json_keys"] = sorted(body.keys())
            if "emails" in body and isinstance(body["emails"], list):
                summary["emails_count"] = len(body["emails"])
            if "referral_key" in body:
                summary["referral_key"] = body["referral_key"]
        else:
            summary["json_type"] = type(body).__name__
    return summary


def websocket_url(path: str) -> str:
    base = BACKEND_API.replace("https://", "wss://", 1).replace("http://", "ws://", 1)
    return f"{base.rstrip('/')}/{path.lstrip('/')}"


def websocket_proxy_options() -> dict[str, Any]:
    proxy = PROXIES.get("https") or PROXIES.get("http") or ""
    parsed = urlparse(proxy)
    if not parsed.hostname or not parsed.port:
        return {}
    proxy_type = parsed.scheme if parsed.scheme in {"socks4", "socks4a", "socks5", "socks5h"} else "http"
    options: dict[str, Any] = {
        "http_proxy_host": parsed.hostname,
        "http_proxy_port": parsed.port,
        "proxy_type": proxy_type,
    }
    if parsed.username or parsed.password:
        options["http_proxy_auth"] = (unquote(parsed.username or ""), unquote(parsed.password or ""))
    return options


CODEX_WS_USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"


def build_ws_headers(token: str, account_id: str) -> dict[str, str]:
    session_id = str(uuid.uuid4()) if "Mac OS" in CODEX_WS_USER_AGENT else ""
    return {
        "Authorization": f"Bearer {token}",
        "OpenAI-Beta": "responses_websockets=2026-02-06",
        "User-Agent": CODEX_WS_USER_AGENT,
        "x-codex-beta-features": "",
        "x-codex-turn-state": "",
        "x-codex-turn-metadata": "",
        "x-client-request-id": "",
        "x-responsesapi-include-timing-metrics": "",
        "Version": "",
        "Originator": "codex-cli",
        "ChatGPT-Account-ID": account_id,
        "session_id": session_id,
    }


def build_codex_ws_request(text: str = "ping") -> dict[str, Any]:
    return {
        "type": "response.create",
        "model": "gpt-5.5",
        "stream": True,
        "instructions": "Reply with exactly pong.",
        "input": [
            {
                "type": "message",
                "role": "user",
                "content": [
                    {
                        "type": "input_text",
                        "text": text,
                    }
                ],
            }
        ],
    }


def format_ws_error(message: dict[str, Any]) -> str:
    error = message.get("error")
    if isinstance(error, dict):
        parts = [str(error[key]).strip() for key in ("message", "code", "type") if error.get(key)]
        if parts:
            return " | ".join(parts)
    if isinstance(error, str) and error:
        return error
    if message.get("message"):
        return str(message["message"])
    return json.dumps(message, ensure_ascii=False)


def send_ws_ping(token: str, account_id: str) -> dict[str, Any]:
    """Open Codex responses websocket and send one message."""
    url = websocket_url("/codex/responses")
    headers = build_ws_headers(token, account_id)
    header_lines = [f"{key}: {value}" for key, value in headers.items()]
    proxy_options = websocket_proxy_options()
    payload = build_codex_ws_request("ping")
    logger = api_logger()
    started_at = time.perf_counter()
    log_event(logger, "chatgpt_ws_ping_started", {
        "url": url,
        "account_id": account_id,
        "proxy": PROXIES.get("https"),
    })
    ws = None
    try:
        ws = create_connection(
            url,
            header=header_lines,
            origin="https://chatgpt.com",
            host="chatgpt.com",
            timeout=10,
            **proxy_options,
        )
        ws.send(json.dumps(payload))
        events = []
        output_items = []
        terminal_event = "sent"
        terminal_message: dict[str, Any] | None = None
        for _ in range(20):
            try:
                raw_message = ws.recv()
            except WebSocketTimeoutException:
                break
            if isinstance(raw_message, bytes):
                raw_message = raw_message.decode("utf-8", errors="replace")
            try:
                message = json.loads(raw_message)
            except (TypeError, ValueError):
                continue
            event_type = message.get("type")
            if event_type:
                events.append(event_type)
            if event_type == "response.output_item.done" and message.get("item") is not None:
                output_items.append(message["item"])
            if event_type in {"response.completed", "response.done", "error"}:
                terminal_event = event_type
                terminal_message = message
                break
        if terminal_event == "error":
            raise RuntimeError(f"websocket error: {format_ws_error(terminal_message or {})}")
        if terminal_event not in {"response.completed", "response.done"}:
            raise RuntimeError(f"websocket did not complete, terminal_event={terminal_event}")
        log_event(logger, "chatgpt_ws_ping_sent", {
            "account_id": account_id,
            "duration_ms": round((time.perf_counter() - started_at) * 1000, 2),
            "terminal_event": terminal_event,
        })
        return {
            "status": "ok",
            "url": url,
            "message": payload,
            "events": events,
            "output_items": output_items,
            "response": terminal_message.get("response") if terminal_message else None,
            "terminal_event": terminal_event,
            "proxy_used": proxy_options,
        }
    except Exception as e:
        log_event(logger, "chatgpt_ws_ping_failed", {
            "account_id": account_id,
            "duration_ms": round((time.perf_counter() - started_at) * 1000, 2),
            "error_type": type(e).__name__,
            "error": str(e),
        }, logging.ERROR)
        raise
    finally:
        if ws is not None:
            ws.close()


def cg(method: str, path: str, token: str, account_id: str, **kwargs: Any):
    """Call ChatGPT backend API with curl_cffi."""
    url = f"{BACKEND_API}/{path.lstrip('/')}"
    headers = build_headers(token, account_id)
    logger = api_logger()
    started_at = time.perf_counter()
    log_event(logger, "chatgpt_api_request", {
        "method": method,
        "path": path,
        "url": url,
        "account_id": account_id,
        "proxy": PROXIES.get("https"),
        **summarize_payload(kwargs),
    })
    try:
        # print("url:"+url)
        # print(PROXIES)
        # print("method:"+method)

        # print(kwargs)
        response = cf_requests.request(
            method,
            url,
            headers=headers,
            impersonate="chrome",
            proxies=PROXIES,
            timeout=30,
            **kwargs,
        )
    except Exception as e:
        log_event(logger, "chatgpt_api_exception", {
            "method": method,
            "path": path,
            "account_id": account_id,
            "duration_ms": round((time.perf_counter() - started_at) * 1000, 2),
            "error_type": type(e).__name__,
            "error": str(e),
        }, logging.ERROR)
        raise

    details: dict[str, Any] = {
        "method": method,
        "path": path,
        "account_id": account_id,
        "status_code": response.status_code,
        "duration_ms": round((time.perf_counter() - started_at) * 1000, 2),
    }
    if response.status_code >= 400:
        details["response_preview"] = response.text[:500]
    log_event(logger, "chatgpt_api_response", details)
    return response
