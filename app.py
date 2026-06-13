"""
Codex Reset Credit - CDK System (Browser-based)

Architecture:
- Backend: CDK validation, proxy API calls, no user data storage
- Frontend: localStorage for CDK + tokens, all user data stays in browser
- Admin: Upload inviter tokens, generate CDKs

Features:
- CDK activation (1x/2x/3x uses)
- Token management in browser
- Real-time status query (5h/weekly limits)
- One-click reset
"""

import os
import re
import secrets
import sqlite3
import uuid
from datetime import datetime
from pathlib import Path
from typing import Optional

from urllib.parse import urlparse

from flask import Flask, Response, abort, jsonify, render_template, request, session

from codex_reset.api import build_headers, cg, send_ws_ping
from codex_reset.app_logging import configure_logging, log_event
from codex_reset.cdk import build_cdk_csv, cdk_type_from_uses, default_cdk_name, generate_cdk
from codex_reset.config import (
    ADMIN_PASSWORD,
    ADMIN_USERNAME,
    BACKEND_API,
    DEFAULT_PROXY,
    PROXIES,
    REFERRAL_KEY,
    SELF_USE_MODE,
    resolve_proxy_url,
)
from codex_reset.database import get_app_settings, get_db, init_db, set_app_settings
from codex_reset.inviters import (
    choose_inviter,
    parse_token_file,
    refresh_inviter_eligibility,
    send_invite,
)
from codex_reset.oauth import (
    OAUTH_CALLBACK_PATH_SETTING,
    OAUTH_CLIENT_ID,
    OAUTH_REDIRECT_KEY,
    OAUTH_REDIRECT_URI_SETTING,
    OAUTH_SETTING_KEYS,
    OAUTH_STATE_KEY,
    OAUTH_VERIFIER_KEY,
    build_codex_oauth_url,
    exchange_codex_code_for_tokens,
    generate_local_oauth_redirect_uri,
    generate_oauth_state,
    generate_pkce_codes,
    normalize_callback_path,
    oauth_callback_path,
    oauth_redirect_uri,
    oauth_success_html,
    parse_authorization_input,
)
from codex_reset.reset_queue import (
    RESET_QUEUE_MAX_PENDING_SETTING,
    ResetQueueFull,
    enqueue_reset_job,
    get_reset_job,
    get_reset_queue_max_pending,
    start_reset_queue_worker,
)
from codex_reset.security import (
    configure_security,
    normalize_cdk,
    normalize_email,
    normalize_job_id,
    require_json_payload,
    require_rate_limit,
)
from codex_reset.utils import clean_json, json_text, parse_json_or_text, utc_now


EMAIL_IN_TEXT_RE = re.compile(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", re.IGNORECASE)
PUBLIC_RETRY_ERROR = "请重试或联系客服"
DEFAULT_CDK_PURCHASE_URL = ""
CDK_PURCHASE_URL_SETTING = "cdk_purchase_url"


def public_error_message(error: str | None) -> str | None:
    if not error:
        return error
    if EMAIL_IN_TEXT_RE.search(str(error)):
        return PUBLIC_RETRY_ERROR
    return error


def create_app(db_path: Optional[str] = None) -> Flask:
    app = Flask(__name__)
    app.json.ensure_ascii = False
    app.config["JSON_AS_ASCII"] = False
    app.secret_key = os.environ.get("SECRET_KEY", secrets.token_hex(32))
    configure_logging(app)
    limiter = configure_security(app)
    app.config["RESET_QUEUE_POLL_SECONDS"] = float(os.environ.get("RESET_QUEUE_POLL_SECONDS", "1"))
    app.config["RESET_QUEUE_DEV_MODE"] = os.environ.get("RESET_QUEUE_DEV_MODE", "0").strip().lower() in {"1", "true", "yes", "on"}

    if db_path is None:
        db_path = os.environ.get("DB_PATH", str(Path(__file__).parent / "data" / "cdk_system.db"))

    app.config["DB_PATH"] = db_path
    init_db(db_path)
    if os.environ.get("RESET_QUEUE_AUTOSTART", "1") != "0":
        app.reset_queue_worker = start_reset_queue_worker(
            app,
            lambda flask_app: choose_inviter(flask_app),
            lambda flask_app, inviter_id: refresh_inviter_eligibility(flask_app, inviter_id),
            lambda flask_app, inviter_id, email: send_invite(flask_app, inviter_id, email),
        )

    def oauth_settings() -> dict[str, str]:
        return get_app_settings(app, OAUTH_SETTING_KEYS)

    def cdk_purchase_url() -> str:
        configured = get_app_settings(app, (CDK_PURCHASE_URL_SETTING,)).get(CDK_PURCHASE_URL_SETTING, "").strip()
        if not configured:
            return DEFAULT_CDK_PURCHASE_URL
        parsed = urlparse(configured)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            return DEFAULT_CDK_PURCHASE_URL
        return configured

    # User Routes
    @app.route("/")
    def index():
        return render_template("index.html", cdk_purchase_url=cdk_purchase_url(), self_use_mode=SELF_USE_MODE)

    @app.route("/api/config")
    def api_config():
        return jsonify({"self_use_mode": SELF_USE_MODE})

    @app.route("/api/cdk/validate", methods=["POST"])
    def api_cdk_validate():
        """Validate CDK and return remaining uses."""
        if SELF_USE_MODE:
            return jsonify({
                "valid": True,
                "code": "SELF_USE",
                "max_uses": 999999,
                "used_count": 0,
                "remaining_uses": 999999,
                "self_use_mode": True,
            })
        try:
            data = require_json_payload()
            cdk_code = normalize_cdk(data.get("code", ""))
        except ValueError as e:
            return jsonify({"error": str(e)}), 400

        conn = get_db(app)
        c = conn.cursor()
        c.execute("SELECT * FROM cdk_cards WHERE code = ?", (cdk_code,))
        cdk = c.fetchone()
        conn.close()

        if not cdk:
            return jsonify({"error": "兑换码不存在"}), 404

        if cdk["status"] == "exhausted":
            return jsonify({"error": "兑换码已用完"}), 400

        remaining = cdk["max_uses"] - cdk["used_count"]
        if remaining <= 0:
            return jsonify({"error": "兑换码次数已用完"}), 400

        return jsonify({
            "valid": True,
            "code": cdk_code,
            "max_uses": cdk["max_uses"],
            "used_count": cdk["used_count"],
            "remaining_uses": remaining
        })

    @app.route("/api/cdk/<string:code>/history", methods=["GET"])
    def api_cdk_history():
        cdk_code = normalize_cdk(code) if False else code.strip().upper()
        conn = get_db(app)
        c = conn.cursor()
        c.execute("SELECT max_uses, used_count, status FROM cdk_cards WHERE code = ?", (cdk_code,))
        cdk = c.fetchone()
        if not cdk:
            conn.close()
            return jsonify({"error": "兑换码不存在"}), 404
        c.execute(
            """
            SELECT id, invitee_email, status, error, created_at
            FROM reset_logs
            WHERE cdk_code = ?
            ORDER BY id DESC
            LIMIT 50
            """,
            (cdk_code,),
        )
        logs = [dict(r) for r in c.fetchall()]
        conn.close()
        return jsonify({
            "code": cdk_code,
            "max_uses": cdk["max_uses"],
            "used_count": cdk["used_count"],
            "remaining_uses": max(0, cdk["max_uses"] - cdk["used_count"]),
            "status": cdk["status"],
            "logs": logs,
        })

    @app.route("/api/token/query", methods=["POST"])
    def api_token_query():
        """Query token status (credits + usage)."""
        try:
            data = require_json_payload()
        except ValueError as e:
            return jsonify({"error": str(e)}), 400
        token = data.get("token", "").strip()
        account_id = data.get("account_id", "").strip()

        if not token or not account_id:
            return jsonify({"error": "token 和 account_id 不能为空"}), 400

        try:
            r_eligibility = cg(
                "GET",
                "/referrals/invite/eligibility",
                token,
                account_id,
                params={"referral_key": REFERRAL_KEY},
            )
            if r_eligibility.status_code == 401:
                return jsonify({"error": "Token 已过期"}), 401
            eligibility_data = parse_json_or_text(r_eligibility) if r_eligibility.status_code == 200 else {}

            # Query credits
            r_credits = cg("GET", "/wham/rate-limit-reset-credits", token, account_id)
            credits_data = parse_json_or_text(r_credits) if r_credits.status_code == 200 else {}

            # Query usage
            r_usage = cg("GET", "/wham/usage", token, account_id)
            usage_data = parse_json_or_text(r_usage) if r_usage.status_code == 200 else {}

            usage_reset_credits = {}
            if isinstance(usage_data, dict):
                raw_usage_reset_credits = usage_data.get("rate_limit_reset_credits") or {}
                if isinstance(raw_usage_reset_credits, dict):
                    usage_reset_credits = raw_usage_reset_credits

            usage_available_count = usage_reset_credits.get("available_count")
            if usage_available_count is not None:
                if isinstance(credits_data, dict):
                    credits_data = {**credits_data, "available_count": usage_available_count}
                else:
                    credits_data = {"available_count": usage_available_count}

            return jsonify({
                "success": True,
                "eligibility": eligibility_data,
                "credits": credits_data,
                "usage": usage_data
            })
        except Exception as e:
            return jsonify({"error": str(e)}), 500

    @app.route("/api/token/consume_credit", methods=["POST"])
    def api_token_consume_credit():
        """Consume one rate-limit-reset credit on the user's own token."""
        allowed, response = require_rate_limit(limiter, "consume_credit", 20, 60)
        if not allowed:
            return response
        try:
            data = require_json_payload()
        except ValueError as e:
            return jsonify({"error": str(e)}), 400
        token = (data.get("token") or "").strip()
        account_id = (data.get("account_id") or "").strip()
        credit_id = (data.get("credit_id") or "").strip()
        if not token or not account_id:
            return jsonify({"error": "token 和 account_id 不能为空"}), 400

        try:
            if not credit_id:
                r_list = cg("GET", "/wham/rate-limit-reset-credits", token, account_id)
                if r_list.status_code == 401:
                    return jsonify({"error": "Token 已过期"}), 401
                if r_list.status_code >= 400:
                    return jsonify({"error": f"查询额度失败 ({r_list.status_code})"}), r_list.status_code
                payload = parse_json_or_text(r_list) or {}
                credits = payload.get("credits") if isinstance(payload, dict) else None
                if isinstance(credits, list) and credits:
                    first = credits[0] or {}
                    credit_id = first.get("id") or first.get("credit_id") or ""
                if not credit_id:
                    return jsonify({"error": "无可用重置额度"}), 400

            redeem_id = str(uuid.uuid4())
            r = cg(
                "POST",
                "/wham/rate-limit-reset-credits/consume",
                token,
                account_id,
                json={"credit_id": credit_id, "redeem_request_id": redeem_id},
            )
            if r.status_code == 401:
                return jsonify({"error": "Token 已过期"}), 401
            if r.status_code >= 400:
                return jsonify({"error": f"使用失败 ({r.status_code})"}), r.status_code
            return jsonify({
                "success": True,
                "result": parse_json_or_text(r),
                "redeem_request_id": redeem_id,
                "credit_id": credit_id,
            })
        except Exception as e:
            return jsonify({"error": f"使用失败: {e}"}), 502

    @app.route("/api/oauth/codex/start", methods=["GET"])
    def api_oauth_codex_start():
        """Start Codex OAuth login with PKCE."""
        verifier, challenge = generate_pkce_codes()
        state = generate_oauth_state()
        redirect_uri = generate_local_oauth_redirect_uri()

        session[OAUTH_STATE_KEY] = state
        session[OAUTH_VERIFIER_KEY] = verifier
        session[OAUTH_REDIRECT_KEY] = redirect_uri
        log_event(app.logger, "oauth_login_started", {
            "client_id": OAUTH_CLIENT_ID,
            "redirect_uri": redirect_uri,
        })

        return jsonify({
            "auth_url": build_codex_oauth_url(state, challenge, redirect_uri),
            "state": state,
            "redirect_uri": redirect_uri,
            "popup": True,
            "manual": True,
            "instructions": "登录完成后会跳到 localhost 回调地址。把浏览器地址栏里的完整回调地址粘贴回来即可。",
        })

    @app.route("/api/oauth/codex/complete", methods=["POST"])
    def api_oauth_codex_complete():
        try:
            data = require_json_payload()
        except ValueError as e:
            return jsonify({"error": str(e)}), 400

        parsed = parse_authorization_input(str(data.get("callback_input", "")))
        code = (parsed.get("code") or "").strip()
        state = (parsed.get("state") or "").strip()
        expected_state = session.get(OAUTH_STATE_KEY)
        verifier = session.get(OAUTH_VERIFIER_KEY)
        redirect_uri = session.get(OAUTH_REDIRECT_KEY)

        if not code:
            return jsonify({"error": "缺少授权码，请粘贴完整回调地址或 code"}), 400
        if state and expected_state and state != expected_state:
            return jsonify({"error": "state mismatch"}), 400
        if not expected_state:
            return jsonify({"error": "登录会话已过期，请重新点击 OAuth 登录"}), 400
        if not verifier or not redirect_uri:
            return jsonify({"error": "缺少 pkce verifier 或 redirect_uri，请重新点击 OAuth 登录"}), 400

        try:
            token = exchange_codex_code_for_tokens(code, verifier, redirect_uri)
        except Exception as e:
            log_event(app.logger, "oauth_callback_failed", {
                "reason": "token_exchange_failed",
                "error": str(e),
            })
            return jsonify({"error": str(e)}), 502

        session.pop(OAUTH_STATE_KEY, None)
        session.pop(OAUTH_VERIFIER_KEY, None)
        session.pop(OAUTH_REDIRECT_KEY, None)
        log_event(app.logger, "oauth_callback_succeeded", {
            "account_id": token.get("account_id", ""),
            "email": token.get("email", ""),
        })
        return jsonify({"success": True, "token": token})

    @app.route("/oauth/callback", methods=["GET"])
    def oauth_callback():
        """Handle Codex OAuth callback and return browser-local token data."""
        oauth_error = request.args.get("error", "")
        if oauth_error:
            log_event(app.logger, "oauth_callback_failed", {
                "reason": "provider_error",
                "error": oauth_error,
            })
            return jsonify({
                "error": oauth_error,
                "error_description": request.args.get("error_description", ""),
            }), 400

        code = request.args.get("code", "")
        state = request.args.get("state", "")
        expected_state = session.get(OAUTH_STATE_KEY)
        verifier = session.get(OAUTH_VERIFIER_KEY)
        redirect_uri = session.get(OAUTH_REDIRECT_KEY) or oauth_redirect_uri(request.url_root, oauth_settings())

        if not code:
            log_event(app.logger, "oauth_callback_failed", {"reason": "missing_code"})
            return jsonify({"error": "missing code"}), 400
        if not expected_state or state != expected_state:
            log_event(app.logger, "oauth_callback_failed", {"reason": "state_mismatch"})
            return jsonify({"error": "state mismatch"}), 400
        if not verifier:
            log_event(app.logger, "oauth_callback_failed", {"reason": "missing_pkce_verifier"})
            return jsonify({"error": "missing pkce verifier"}), 400

        try:
            token = exchange_codex_code_for_tokens(code, verifier, redirect_uri)
        except Exception as e:
            log_event(app.logger, "oauth_callback_failed", {
                "reason": "token_exchange_failed",
                "error": str(e),
            })
            return jsonify({"error": str(e)}), 502

        session.pop(OAUTH_STATE_KEY, None)
        session.pop(OAUTH_VERIFIER_KEY, None)
        session.pop(OAUTH_REDIRECT_KEY, None)

        log_event(app.logger, "oauth_callback_succeeded", {
            "account_id": token.get("account_id", ""),
            "email": token.get("email", ""),
        })

        if request.args.get("format") == "json":
            return jsonify({"success": True, "token": token})
        return Response(oauth_success_html(token), mimetype="text/html")

    configured_oauth_callback_path = oauth_callback_path(oauth_settings())
    if configured_oauth_callback_path != "/oauth/callback":
        app.add_url_rule(
            configured_oauth_callback_path,
            "oauth_callback_configured",
            oauth_callback,
            methods=["GET"],
        )

    @app.route("/api/reset/execute", methods=["POST"])
    def api_reset_execute():
        """Queue reset work so concurrent users cannot race CDK consumption."""
        allowed, response = require_rate_limit(limiter, "reset", 20, 60)
        if not allowed:
            return response
        invite_account_id = ""
        invitee_email = ""
        try:
            data = require_json_payload()
            cdk_code = "SELF_USE" if SELF_USE_MODE else normalize_cdk(data.get("cdk_code", ""))
            invite_access_token = (data.get("token") or data.get("access_token") or "").strip()
            invite_account_id = (data.get("account_id") or "").strip()
            invite_sender_email = (data.get("inviter_email") or "").strip()
            if invite_sender_email:
                invite_sender_email = normalize_email(invite_sender_email)

            if invite_access_token or invite_account_id:
                if not invite_access_token or not invite_account_id:
                    raise ValueError("token 和 account_id 不能为空")
                job = enqueue_reset_job(app, cdk_code, "", invite_access_token, invite_account_id, invite_sender_email)
            else:
                invitee_email = normalize_email(data.get("invitee_email", ""))
                job = enqueue_reset_job(app, cdk_code, invitee_email)
        except ResetQueueFull as e:
            return jsonify({"error": str(e)}), 429
        except ValueError as e:
            return jsonify({"error": str(e)}), 400

        log_event(app.logger, "reset_queued", {
            "job_id": job["id"],
            "cdk_code": cdk_code,
            "account_id": invite_account_id,
            "invitee_email": invitee_email,
        })
        return jsonify({
            "queued": True,
            "job_id": job["id"],
            "status": job["status"],
        }), 202

    @app.route("/api/reset/jobs/<string:job_id>", methods=["GET"])
    def api_reset_job(job_id: str):
        try:
            normalized_job_id = normalize_job_id(job_id)
        except ValueError as e:
            return jsonify({"error": str(e)}), 400
        job = get_reset_job(app, normalized_job_id)
        if not job:
            return jsonify({"error": "任务不存在"}), 404
        payload = {
            "job_id": job["id"],
            "status": job["status"],
            "error": public_error_message(job["error"]),
            "result": job["result"],
            "created_at": job["created_at"],
            "updated_at": job["updated_at"],
            "started_at": job["started_at"],
            "finished_at": job["finished_at"],
        }
        if job["status"] == "success" and job["result"]:
            payload.update(job["result"])
        return jsonify(payload)

    # Admin Routes
    @app.route("/admin")
    def admin_index():
        if not session.get("admin_logged_in"):
            return render_template("admin_login.html")
        return render_template("admin.html")

    @app.route("/admin/login", methods=["POST"])
    def admin_login():
        data = request.get_json()
        username = data.get("username", "")
        password = data.get("password", "")
        if username == ADMIN_USERNAME and password == ADMIN_PASSWORD:
            session["admin_logged_in"] = True
            log_event(app.logger, "admin_login_succeeded", {"username": username})
            return jsonify({"success": True})
        log_event(app.logger, "admin_login_failed", {"username": username})
        return jsonify({"error": "用户名或密码错误"}), 401

    @app.route("/admin/logout", methods=["POST"])
    def admin_logout():
        session.pop("admin_logged_in", None)
        log_event(app.logger, "admin_logout")
        return jsonify({"success": True})

    @app.route("/admin/api/oauth_config", methods=["GET"])
    def admin_oauth_config():
        if not session.get("admin_logged_in"):
            return jsonify({"error": "未登录"}), 401

        settings = oauth_settings()
        return jsonify({
            "redirect_uri": settings.get(OAUTH_REDIRECT_URI_SETTING, ""),
            "callback_path": settings.get(OAUTH_CALLBACK_PATH_SETTING, ""),
            "effective_redirect_uri": oauth_redirect_uri(request.url_root, settings),
            "effective_callback_path": oauth_callback_path(settings),
        })

    @app.route("/admin/api/oauth_config", methods=["POST"])
    def admin_oauth_config_update():
        if not session.get("admin_logged_in"):
            return jsonify({"error": "未登录"}), 401

        data = request.get_json() or {}
        redirect_uri = str(data.get("redirect_uri", "")).strip()
        callback_path = normalize_callback_path(str(data.get("callback_path", "")))

        if redirect_uri:
            parsed = urlparse(redirect_uri)
            if parsed.scheme not in {"http", "https"} or not parsed.netloc:
                return jsonify({"error": "redirect_uri 必须是 http(s) 绝对地址"}), 400
        if callback_path:
            parsed_path = urlparse(callback_path)
            if parsed_path.scheme or parsed_path.netloc or parsed_path.query or parsed_path.fragment:
                return jsonify({"error": "callback_path 只能是路径"}), 400

        set_app_settings(app, {
            OAUTH_REDIRECT_URI_SETTING: redirect_uri,
            OAUTH_CALLBACK_PATH_SETTING: callback_path,
        }, utc_now())

        settings = oauth_settings()
        log_event(app.logger, "oauth_config_updated", {
            "redirect_uri": settings.get(OAUTH_REDIRECT_URI_SETTING, ""),
            "callback_path": settings.get(OAUTH_CALLBACK_PATH_SETTING, ""),
        })
        return jsonify({
            "success": True,
            "redirect_uri": settings.get(OAUTH_REDIRECT_URI_SETTING, ""),
            "callback_path": settings.get(OAUTH_CALLBACK_PATH_SETTING, ""),
            "effective_redirect_uri": oauth_redirect_uri(request.url_root, settings),
            "effective_callback_path": oauth_callback_path(settings),
        })

    @app.route("/admin/api/stats", methods=["GET"])
    def admin_stats():
        if not session.get("admin_logged_in"):
            return jsonify({"error": "未登录"}), 401

        conn = get_db(app)
        c = conn.cursor()

        c.execute("SELECT COUNT(*) as count FROM inviter_tokens WHERE enabled = 1")
        inviter_count = c.fetchone()["count"]

        c.execute("SELECT COUNT(*) as count FROM cdk_cards WHERE status = 'active'")
        active_cdk_count = c.fetchone()["count"]

        c.execute("SELECT COUNT(*) as count FROM reset_logs WHERE status = 'success'")
        success_resets = c.fetchone()["count"]

        conn.close()

        return jsonify({
            "self_use_mode": SELF_USE_MODE,
            "inviter_count": inviter_count,
            "active_cdk_count": active_cdk_count,
            "success_resets": success_resets
        })

    @app.route("/admin/api/reset_queue_config", methods=["GET", "POST"])
    def admin_reset_queue_config():
        if not session.get("admin_logged_in"):
            return jsonify({"error": "未登录"}), 401

        if request.method == "GET":
            return jsonify({"max_pending": get_reset_queue_max_pending(app)})

        try:
            data = require_json_payload()
            max_pending = int(data.get("max_pending", 5))
        except (TypeError, ValueError):
            return jsonify({"error": "max_pending 必须是数字"}), 400
        if max_pending < 1 or max_pending > 100:
            return jsonify({"error": "max_pending 必须在 1-100 之间"}), 400

        set_app_settings(app, {RESET_QUEUE_MAX_PENDING_SETTING: str(max_pending)}, utc_now())
        log_event(app.logger, "reset_queue_config_updated", {"max_pending": max_pending})
        return jsonify({"success": True, "max_pending": max_pending})

    @app.route("/admin/api/cdk_purchase_config", methods=["GET", "POST"])
    def admin_cdk_purchase_config():
        if not session.get("admin_logged_in"):
            return jsonify({"error": "未登录"}), 401

        configured = get_app_settings(app, (CDK_PURCHASE_URL_SETTING,)).get(CDK_PURCHASE_URL_SETTING, "")
        if request.method == "GET":
            return jsonify({
                "cdk_purchase_url": cdk_purchase_url(),
                "configured_cdk_purchase_url": configured,
            })

        try:
            data = require_json_payload()
        except ValueError as e:
            return jsonify({"error": str(e)}), 400

        purchase_url = str(data.get("cdk_purchase_url", "")).strip()
        if purchase_url:
            parsed = urlparse(purchase_url)
            if parsed.scheme not in {"http", "https"} or not parsed.netloc:
                return jsonify({"error": "cdk_purchase_url 必须是 http(s) 绝对地址"}), 400

        set_app_settings(app, {CDK_PURCHASE_URL_SETTING: purchase_url}, utc_now())
        log_event(app.logger, "cdk_purchase_config_updated", {"cdk_purchase_url": cdk_purchase_url()})
        return jsonify({
            "success": True,
            "cdk_purchase_url": cdk_purchase_url(),
            "configured_cdk_purchase_url": purchase_url,
        })

    @app.route("/admin/api/upload_inviters", methods=["POST"])
    def admin_upload_inviters():
        if not session.get("admin_logged_in"):
            return jsonify({"error": "未登录"}), 401

        files = request.files.getlist("files")
        results = []

        for f in files:
            try:
                content = f.read().decode("utf-8")
                parsed = parse_token_file(content, f.filename)

                conn = get_db(app)
                c = conn.cursor()
                now = utc_now()
                c.execute("""
                    INSERT INTO inviter_tokens
                    (access_token, account_id, email, inviter_email, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                """, (
                    parsed["access_token"],
                    parsed["account_id"],
                    parsed["email"],
                    parsed.get("inviter_email", ""),
                    now,
                    now,
                ))
                conn.commit()
                inviter_id = c.lastrowid
                conn.close()

                results.append({"success": True, "filename": f.filename, "id": inviter_id})
            except Exception as e:
                results.append({"success": False, "filename": f.filename, "error": str(e)})

        log_event(app.logger, "inviter_tokens_uploaded", {
            "file_count": len(files),
            "success_count": sum(1 for result in results if result["success"]),
            "failure_count": sum(1 for result in results if not result["success"]),
        })
        return jsonify(results)

    @app.route("/admin/api/generate_cdk", methods=["POST"])
    def admin_generate_cdk():
        if not session.get("admin_logged_in"):
            return jsonify({"error": "未登录"}), 401

        data = request.get_json() or {}

        try:
            max_uses = int(data.get("max_uses", 1))
            count = int(data.get("count", 1))
        except (TypeError, ValueError):
            return jsonify({"error": "max_uses 和 count 必须是数字"}), 400

        name = str(data.get("name", "")).strip() or default_cdk_name(max_uses)
        cdk_type = cdk_type_from_uses(max_uses)

        if max_uses not in [1, 2, 3]:
            return jsonify({"error": "max_uses 必须是 1、2 或 3"}), 400

        if count < 1 or count > 100:
            return jsonify({"error": "count 必须在 1-100 之间"}), 400

        conn = get_db(app)
        c = conn.cursor()
        now = utc_now()
        generated = []

        for _ in range(count):
            code = generate_cdk()
            c.execute(
                """
                INSERT INTO cdk_cards (code, name, cdk_type, max_uses, status, created_at)
                VALUES (?, ?, ?, ?, 'active', ?)
                """,
                (code, name, cdk_type, max_uses, now),
            )
            generated.append({"name": name, "cdk_type": cdk_type, "code": code})

        conn.commit()
        conn.close()
        log_event(app.logger, "cdk_batch_generated", {
            "name": name,
            "cdk_type": cdk_type,
            "max_uses": max_uses,
            "count": count,
        })

        filename = f"cdk-export-{datetime.now().strftime('%Y%m%d%H%M%S')}.csv"
        return Response(
            build_cdk_csv(generated),
            mimetype="text/csv",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    def _paginate():
        try:
            page = max(1, int(request.args.get("page", 1)))
        except (TypeError, ValueError):
            page = 1
        try:
            page_size = int(request.args.get("page_size", 20))
        except (TypeError, ValueError):
            page_size = 20
        page_size = max(1, min(100, page_size))
        return page, page_size, (page - 1) * page_size

    def _paged_response(items, total, page, page_size):
        return jsonify({
            "items": items,
            "total": total,
            "page": page,
            "page_size": page_size,
        })

    @app.route("/admin/api/cdk_list", methods=["GET"])
    def admin_cdk_list():
        if not session.get("admin_logged_in"):
            return jsonify({"error": "未登录"}), 401

        page, page_size, offset = _paginate()
        q = (request.args.get("q") or "").strip()
        status_filter = (request.args.get("status") or "").strip()

        where = []
        params = []
        if q:
            where.append("(code LIKE ? OR name LIKE ?)")
            like = f"%{q}%"
            params.extend([like, like])
        if status_filter in ("active", "exhausted"):
            where.append("status = ?")
            params.append(status_filter)
        where_sql = (" WHERE " + " AND ".join(where)) if where else ""

        conn = get_db(app)
        c = conn.cursor()
        total = c.execute(
            f"SELECT COUNT(*) FROM cdk_cards{where_sql}", params
        ).fetchone()[0]
        c.execute(
            f"""
            SELECT code, name, cdk_type, max_uses, used_count, status, created_at
            FROM cdk_cards{where_sql}
            ORDER BY id DESC
            LIMIT ? OFFSET ?
            """,
            (*params, page_size, offset),
        )
        rows = [dict(row) for row in c.fetchall()]
        conn.close()
        return _paged_response(rows, total, page, page_size)

    @app.route("/admin/api/cdk/<string:code>", methods=["DELETE"])
    def admin_cdk_delete(code: str):
        if not session.get("admin_logged_in"):
            return jsonify({"error": "未登录"}), 401
        conn = get_db(app)
        c = conn.cursor()
        c.execute("DELETE FROM cdk_cards WHERE code = ?", (code,))
        deleted = c.rowcount
        conn.commit()
        conn.close()
        if not deleted:
            return jsonify({"error": "cdk 不存在"}), 404
        return jsonify({"success": True})

    @app.route("/admin/api/reset_logs", methods=["GET"])
    def admin_reset_logs():
        if not session.get("admin_logged_in"):
            return jsonify({"error": "未登录"}), 401

        page, page_size, offset = _paginate()
        cdk_code = (request.args.get("cdk_code") or "").strip()
        invitee_email = (request.args.get("invitee_email") or "").strip()
        inviter_email = (request.args.get("inviter_email") or "").strip()
        status_filter = (request.args.get("status") or "").strip()

        where = []
        params = []
        if cdk_code:
            where.append("reset_logs.cdk_code = ?")
            params.append(cdk_code)
        if invitee_email:
            where.append("reset_logs.invitee_email LIKE ?")
            params.append(f"%{invitee_email}%")
        if inviter_email:
            where.append("inviter_tokens.email LIKE ?")
            params.append(f"%{inviter_email}%")
        if status_filter in ("success", "failed"):
            where.append("reset_logs.status = ?")
            params.append(status_filter)
        where_sql = (" WHERE " + " AND ".join(where)) if where else ""
        join_sql = " LEFT JOIN inviter_tokens ON inviter_tokens.id = reset_logs.inviter_id"

        conn = get_db(app)
        c = conn.cursor()
        total = c.execute(
            f"SELECT COUNT(*) FROM reset_logs{join_sql}{where_sql}", params
        ).fetchone()[0]
        c.execute(
            f"""
            SELECT reset_logs.id, reset_logs.cdk_code, reset_logs.invitee_email,
                   inviter_tokens.email AS inviter_email,
                   reset_logs.status, reset_logs.error, reset_logs.created_at
            FROM reset_logs{join_sql}{where_sql}
            ORDER BY reset_logs.id DESC
            LIMIT ? OFFSET ?
            """,
            (*params, page_size, offset),
        )
        rows = [dict(row) for row in c.fetchall()]
        conn.close()
        return _paged_response(rows, total, page, page_size)

    @app.route("/admin/api/inviter_list", methods=["GET"])
    def admin_inviter_list():
        if not session.get("admin_logged_in"):
            return jsonify({"error": "未登录"}), 401

        page, page_size, offset = _paginate()
        email = (request.args.get("email") or request.args.get("q") or "").strip()
        inviter_email = (request.args.get("inviter_email") or "").strip()

        where = []
        params = []
        if email:
            where.append("email LIKE ?")
            params.append(f"%{email}%")
        if inviter_email:
            where.append("inviter_email LIKE ?")
            params.append(f"%{inviter_email}%")
        where_sql = (" WHERE " + " AND ".join(where)) if where else ""

        conn = get_db(app)
        c = conn.cursor()
        total = c.execute(f"SELECT COUNT(*) FROM inviter_tokens{where_sql}", params).fetchone()[0]
        c.execute(
            f"""
            SELECT id, email, inviter_email, account_id, enabled, remaining_invites, last_status, last_checked_at, created_at
            FROM inviter_tokens{where_sql}
            ORDER BY id DESC
            LIMIT ? OFFSET ?
            """,
            (*params, page_size, offset),
        )
        rows = [dict(row) for row in c.fetchall()]
        conn.close()
        return _paged_response(rows, total, page, page_size)

    @app.route("/admin/api/inviter/<int:inviter_id>/send_invite", methods=["POST"])
    def admin_inviter_send_invite(inviter_id: int):
        if not session.get("admin_logged_in"):
            return jsonify({"error": "未登录"}), 401

        try:
            data = require_json_payload()
            invitee_email = normalize_email(data.get("invitee_email", ""))
        except ValueError as e:
            return jsonify({"error": str(e)}), 400

        result = send_invite(app, inviter_id, invitee_email)
        if result.get("error"):
            status_code = 404 if result["error"] == "inviter not found" else 502
            return jsonify({"success": False, "invitee_email": invitee_email, "result": result, "error": result["error"]}), status_code
        if result.get("status") != "ok":
            return jsonify({"success": False, "invitee_email": invitee_email, "result": result, "error": "邀请发送失败"}), 502

        log_event(app.logger, "manual_invite_sent", {
            "inviter_id": inviter_id,
            "invitee_email": invitee_email,
            "status_code": result.get("status_code"),
        })
        return jsonify({"success": True, "invitee_email": invitee_email, "result": result})

    @app.route("/admin/api/inviter/<int:inviter_id>/refresh", methods=["POST"])
    def admin_inviter_refresh(inviter_id: int):
        if not session.get("admin_logged_in"):
            return jsonify({"error": "未登录"}), 401

        result = refresh_inviter_eligibility(app, inviter_id)
        if result.get("error"):
            status_code = 404 if result["error"] == "inviter not found" else 502
            return jsonify({"success": False, "result": result, "error": result["error"]}), status_code

        log_event(app.logger, "inviter_refreshed", {
            "inviter_id": inviter_id,
            "status": result.get("status"),
            "remaining_invites": result.get("remaining_invites"),
        })
        return jsonify({"success": True, "result": result})

    @app.route("/admin/api/inviter/<int:inviter_id>/ws_ping", methods=["POST"])
    def admin_inviter_ws_ping(inviter_id: int):
        if not session.get("admin_logged_in"):
            return jsonify({"error": "未登录"}), 401

        conn = get_db(app)
        c = conn.cursor()
        c.execute("SELECT access_token, account_id FROM inviter_tokens WHERE id = ?", (inviter_id,))
        row = c.fetchone()
        if not row:
            conn.close()
            return jsonify({"error": "账号不存在"}), 404

        try:
            result = send_ws_ping(row["access_token"], row["account_id"])
        except Exception as e:
            now = utc_now()
            c.execute(
                "UPDATE inviter_tokens SET last_status = ?, updated_at = ? WHERE id = ?",
                (f"ws_ping_failed: {e}", now, inviter_id),
            )
            conn.commit()
            conn.close()
            return jsonify({"success": False, "error": str(e)}), 502

        now = utc_now()
        c.execute(
            "UPDATE inviter_tokens SET last_status = ?, updated_at = ? WHERE id = ?",
            ("ws_ping_ok", now, inviter_id),
        )
        conn.commit()
        conn.close()
        log_event(app.logger, "inviter_ws_ping_sent", {"inviter_id": inviter_id})
        return jsonify({"success": True, "result": result})

    @app.route("/admin/api/inviter/<int:inviter_id>/toggle", methods=["POST"])
    def admin_inviter_toggle(inviter_id: int):
        if not session.get("admin_logged_in"):
            return jsonify({"error": "未登录"}), 401

        conn = get_db(app)
        c = conn.cursor()

        # Get current status
        c.execute("SELECT enabled FROM inviter_tokens WHERE id = ?", (inviter_id,))
        row = c.fetchone()
        if not row:
            conn.close()
            return jsonify({"error": "账号不存在"}), 404

        new_status = 0 if row["enabled"] == 1 else 1
        now = utc_now()
        c.execute("""
            UPDATE inviter_tokens SET enabled = ?, updated_at = ? WHERE id = ?
        """, (new_status, now, inviter_id))
        conn.commit()
        conn.close()
        log_event(app.logger, "inviter_toggled", {
            "inviter_id": inviter_id,
            "enabled": new_status,
        })

        return jsonify({"success": True, "enabled": new_status})

    @app.route("/admin/api/inviter/<int:inviter_id>/delete", methods=["DELETE"])
    def admin_inviter_delete(inviter_id: int):
        if not session.get("admin_logged_in"):
            return jsonify({"error": "未登录"}), 401

        conn = get_db(app)
        c = conn.cursor()
        c.execute("DELETE FROM inviter_tokens WHERE id = ?", (inviter_id,))
        conn.commit()
        conn.close()
        log_event(app.logger, "inviter_deleted", {"inviter_id": inviter_id})

        return jsonify({"success": True})

    @app.route("/admin/api/inviter/delete_all", methods=["DELETE"])
    def admin_inviter_delete_all():
        if not session.get("admin_logged_in"):
            return jsonify({"error": "未登录"}), 401

        conn = get_db(app)
        c = conn.cursor()
        c.execute("SELECT COUNT(*) FROM inviter_tokens")
        n = c.fetchone()[0]
        c.execute("DELETE FROM inviter_tokens")
        conn.commit()
        conn.close()
        log_event(app.logger, "inviter_delete_all", {"deleted": n})
        return jsonify({"success": True, "deleted": n})

    @app.route("/admin/api/inviter/cleanup_used", methods=["POST"])
    def admin_inviter_cleanup_used():
        if not session.get("admin_logged_in"):
            return jsonify({"error": "未登录"}), 401

        conn = get_db(app)
        c = conn.cursor()
        c.execute(
            "SELECT COUNT(*) FROM inviter_tokens "
            "WHERE remaining_invites IS NOT NULL AND remaining_invites <= 0"
        )
        n = c.fetchone()[0]
        c.execute(
            "DELETE FROM inviter_tokens "
            "WHERE remaining_invites IS NOT NULL AND remaining_invites <= 0"
        )
        conn.commit()
        conn.close()
        log_event(app.logger, "inviter_cleanup_used", {"deleted": n})
        return jsonify({"success": True, "deleted": n})

    @app.route("/<path:callback_path>", methods=["GET"])
    def configured_oauth_callback(callback_path: str):
        if normalize_callback_path(callback_path) == oauth_callback_path(oauth_settings()):
            return oauth_callback()
        abort(404)

    return app


if __name__ == "__main__":
    app = create_app()
    print(f"Proxy: {DEFAULT_PROXY}")
    print(f"DB: {app.config['DB_PATH']}")
    print(f"Admin Username: {ADMIN_USERNAME}")
    print(f"Admin Password: {ADMIN_PASSWORD}")
    app.run(host="127.0.0.1", port=5300, debug=True)
