import json
import logging
import os
import re
import time
import uuid
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

from flask import Flask, g, request


SENSITIVE_KEYS = {
    "authorization",
    "cookie",
    "set_cookie",
    "password",
    "code",
    "cdk_code",
    "secret",
    "client_secret",
    "token",
    "accesstoken",
    "access_token",
    "id_token",
    "refresh_token",
    "verifier",
}


def is_sensitive_key(key: str) -> bool:
    normalized = key.lower().replace("-", "_")
    return (
        normalized in SENSITIVE_KEYS
        or normalized.endswith("_token")
        or normalized.endswith("_secret")
        or normalized.endswith("_verifier")
        or normalized.endswith("email")
    )


def sanitize(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: "[REDACTED]" if is_sensitive_key(str(key)) else sanitize(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [sanitize(item) for item in value]
    if isinstance(value, tuple):
        return [sanitize(item) for item in value]
    return value


class JsonLogFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        event = getattr(record, "event", None)
        if event:
            payload["event"] = event
        details = getattr(record, "details", None)
        if details is not None:
            payload["details"] = sanitize(details)
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False, default=str)


def log_event(logger: logging.Logger, event: str, details: dict[str, Any] | None = None, level: int = logging.INFO) -> None:
    logger.log(level, event, extra={"event": event, "details": sanitize(details or {})})


def redact_path(path: str) -> str:
    path = re.sub(r"/CDK-[^/?#]+", "/[REDACTED]", path)
    path = re.sub(r"/((?:access|id|refresh)[_-]?token)/[^/?#]+", r"/\1/[REDACTED]", path, flags=re.IGNORECASE)
    return path


def request_details(include_json: bool = False) -> dict[str, Any]:
    details: dict[str, Any] = {
        "request_id": getattr(g, "request_id", ""),
        "method": request.method,
        "path": redact_path(request.path),
        "endpoint": request.endpoint,
        "remote_addr": request.headers.get("X-Forwarded-For", request.remote_addr),
        "user_agent": request.headers.get("User-Agent", ""),
        "content_length": request.content_length,
        "args": request.args.to_dict(flat=False),
    }
    if include_json and request.is_json:
        details["json"] = request.get_json(silent=True)
    return sanitize(details)


def configure_logging(app: Flask) -> None:
    level_name = os.environ.get("LOG_LEVEL", "INFO").upper()
    level = getattr(logging, level_name, logging.INFO)
    app.logger.setLevel(level)

    for handler in list(app.logger.handlers):
        if getattr(handler, "_codex_reset_handler", False):
            app.logger.removeHandler(handler)
            handler.close()

    log_file = os.environ.get("LOG_FILE", "logs/codex-reset.log")
    log_path = Path(log_file)
    log_path.parent.mkdir(parents=True, exist_ok=True)

    handler = RotatingFileHandler(log_path, maxBytes=5 * 1024 * 1024, backupCount=5, encoding="utf-8")
    handler.setLevel(level)
    handler.setFormatter(JsonLogFormatter())
    handler._codex_reset_handler = True
    app.logger.addHandler(handler)

    @app.before_request
    def _log_request_started():
        g.request_started_at = time.perf_counter()
        g.request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex
        log_event(app.logger, "request_started", request_details(include_json=True))

    @app.after_request
    def _log_request_completed(response):
        started_at = getattr(g, "request_started_at", None)
        duration_ms = None
        if started_at is not None:
            duration_ms = round((time.perf_counter() - started_at) * 1000, 2)
        details = request_details()
        details.update({
            "status_code": response.status_code,
            "duration_ms": duration_ms,
            "response_content_length": response.content_length,
        })
        log_event(app.logger, "request_completed", details)
        return response

    @app.teardown_request
    def _log_request_exception(error):
        if error is None:
            return
        details = request_details()
        details.update({"error_type": type(error).__name__, "error": str(error)})
        log_event(app.logger, "request_exception", details, logging.ERROR)
