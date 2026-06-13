import re
import time
from collections import defaultdict, deque
from typing import Callable

from flask import Flask, jsonify, request

from codex_reset.app_logging import log_event


CDK_RE = re.compile(r"^CDK-[A-Z0-9_-]{8,80}$")
EMAIL_RE = re.compile(r"^[^@\s]{1,120}@[^@\s]{1,120}\.[^@\s]{2,40}$")
JOB_ID_RE = re.compile(r"^[a-f0-9]{32}$")


class RateLimiter:
    def __init__(self):
        self.buckets: dict[str, deque[float]] = defaultdict(deque)

    def allow(self, key: str, limit: int, window_seconds: int) -> bool:
        now = time.monotonic()
        bucket = self.buckets[key]
        while bucket and now - bucket[0] > window_seconds:
            bucket.popleft()
        if len(bucket) >= limit:
            return False
        bucket.append(now)
        return True


def get_client_ip() -> str:
    forwarded = request.headers.get("X-Forwarded-For", "")
    if forwarded:
        return forwarded.split(",", 1)[0].strip()
    return request.remote_addr or "unknown"


def require_json_payload() -> dict:
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ValueError("请求 JSON 格式错误")
    return data


def normalize_cdk(value: str) -> str:
    cdk = str(value or "").strip().upper()
    if not CDK_RE.match(cdk):
        raise ValueError("CDK 格式错误")
    return cdk


def normalize_email(value: str) -> str:
    email = str(value or "").strip().lower()
    if not EMAIL_RE.match(email):
        raise ValueError("邮箱格式错误")
    return email


def normalize_job_id(value: str) -> str:
    job_id = str(value or "").strip().lower()
    if not JOB_ID_RE.match(job_id):
        raise ValueError("任务 ID 格式错误")
    return job_id


def configure_security(app: Flask) -> RateLimiter:
    app.config.setdefault("MAX_CONTENT_LENGTH", 256 * 1024)
    limiter = RateLimiter()

    @app.after_request
    def _security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'",
        )
        return response

    @app.errorhandler(404)
    def _not_found(error):
        return jsonify({"error": "not found"}), 404

    @app.errorhandler(413)
    def _payload_too_large(error):
        return jsonify({"error": "请求体过大"}), 413

    @app.errorhandler(Exception)
    def _unhandled_error(error):
        if getattr(error, "code", None):
            return error
        log_event(app.logger, "unhandled_exception", {
            "error_type": type(error).__name__,
            "error": str(error),
        })
        return jsonify({"error": "服务器内部错误"}), 500

    return limiter


def require_rate_limit(limiter: RateLimiter, bucket: str, limit: int, window_seconds: int) -> tuple[bool, tuple | None]:
    key = f"{bucket}:{get_client_ip()}"
    if limiter.allow(key, limit, window_seconds):
        return True, None
    return False, (jsonify({"error": "请求过于频繁，请稍后再试"}), 429)
