import json
import random
import sqlite3
import threading
import time
import uuid
from typing import Callable, Optional

from flask import Flask

from codex_reset.api import send_ws_ping
from codex_reset.config import SELF_USE_MODE
from codex_reset.database import get_app_settings, get_db
from codex_reset.inviters import (
    list_available_inviters,
    refresh_inviter_eligibility_with_credentials,
    send_invite_with_credentials,
    send_invites_with_credentials,
)
from codex_reset.utils import utc_now


RESET_QUEUE_MAX_PENDING_SETTING = "reset_queue_max_pending"
DEFAULT_RESET_QUEUE_MAX_PENDING = 5


class ResetQueueFull(ValueError):
    pass


JobHandler = Callable[[Flask, int], dict]
InviteHandler = Callable[[Flask, int, str], dict]
ChooseInviter = Callable[[Flask], Optional[sqlite3.Row]]

TERMINAL_STATUSES = {"success", "failed"}


def serialize_result(result: dict | None) -> str | None:
    if result is None:
        return None
    return json.dumps(result, ensure_ascii=False, separators=(",", ":"))


def row_to_job(row: sqlite3.Row | None) -> dict | None:
    if row is None:
        return None
    job = dict(row)
    result_json = job.pop("result_json", None)
    job["result"] = json.loads(result_json) if result_json else None
    return job


def get_reset_queue_max_pending(app: Flask) -> int:
    value = get_app_settings(app, (RESET_QUEUE_MAX_PENDING_SETTING,)).get(RESET_QUEUE_MAX_PENDING_SETTING, "")
    try:
        return max(1, min(100, int(value)))
    except (TypeError, ValueError):
        return DEFAULT_RESET_QUEUE_MAX_PENDING


def count_pending_reset_jobs(app: Flask) -> int:
    conn = get_db(app)
    count = conn.execute(
        "SELECT COUNT(*) FROM reset_jobs WHERE status IN ('queued', 'running')"
    ).fetchone()[0]
    conn.close()
    return count


def enqueue_reset_job(
    app: Flask,
    cdk_code: str,
    invitee_email: str,
    invite_access_token: str = "",
    invite_account_id: str = "",
    invite_sender_email: str = "",
) -> dict:
    max_pending = get_reset_queue_max_pending(app)
    if count_pending_reset_jobs(app) >= max_pending:
        raise ResetQueueFull(f"重置队列已满，请稍后再试（当前上限 {max_pending}）")

    conn = get_db(app)
    c = conn.cursor()
    if not SELF_USE_MODE:
        c.execute("SELECT * FROM cdk_cards WHERE code = ?", (cdk_code,))
        cdk = c.fetchone()
        if not cdk:
            conn.close()
            raise ValueError("兑换码不存在")
        if cdk["status"] == "exhausted" or cdk["used_count"] >= cdk["max_uses"]:
            conn.close()
            raise ValueError("兑换码次数已用完")

    now = utc_now()
    job_id = uuid.uuid4().hex
    c.execute(
        """
        INSERT INTO reset_jobs (
            id, cdk_code, invitee_email, invite_access_token, invite_account_id, invite_sender_email,
            status, created_at, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, 'queued', ?, ?)
        """,
        (
            job_id,
            cdk_code,
            invitee_email,
            invite_access_token or None,
            invite_account_id or None,
            invite_sender_email or None,
            now,
            now,
        ),
    )
    conn.commit()
    c.execute("SELECT * FROM reset_jobs WHERE id = ?", (job_id,))
    job = row_to_job(c.fetchone())
    conn.close()
    return job


def get_reset_job(app: Flask, job_id: str) -> dict | None:
    conn = get_db(app)
    c = conn.cursor()
    c.execute("SELECT * FROM reset_jobs WHERE id = ?", (job_id,))
    job = row_to_job(c.fetchone())
    conn.close()
    return job


def claim_next_reset_job(app: Flask) -> dict | None:
    conn = get_db(app)
    c = conn.cursor()
    try:
        c.execute("BEGIN IMMEDIATE")
        c.execute(
            """
            SELECT * FROM reset_jobs
            WHERE status = 'queued'
            ORDER BY created_at ASC
            LIMIT 1
            """
        )
        row = c.fetchone()
        if not row:
            conn.commit()
            return None
        now = utc_now()
        c.execute(
            """
            UPDATE reset_jobs
            SET status = 'running', attempts = attempts + 1, started_at = ?, updated_at = ?
            WHERE id = ? AND status = 'queued'
            """,
            (now, now, row["id"]),
        )
        conn.commit()
        return get_reset_job(app, row["id"])
    finally:
        conn.close()


def complete_job(app: Flask, job_id: str, status: str, result: dict | None = None, error: str | None = None) -> dict:
    now = utc_now()
    conn = get_db(app)
    c = conn.cursor()
    c.execute(
        """
        UPDATE reset_jobs
        SET status = ?, result_json = ?, error = ?,
            invite_access_token = NULL, invite_account_id = NULL, invite_sender_email = NULL,
            finished_at = ?, updated_at = ?
        WHERE id = ?
        """,
        (status, serialize_result(result), error, now, now, job_id),
    )
    conn.commit()
    c.execute("SELECT * FROM reset_jobs WHERE id = ?", (job_id,))
    job = row_to_job(c.fetchone())
    conn.close()
    return job


def fail_job(app: Flask, job_id: str, error: str) -> dict:
    return complete_job(app, job_id, "failed", error=error)


def cdk_available(app: Flask, cdk_code: str) -> tuple[bool, str | None]:
    conn = get_db(app)
    c = conn.cursor()
    c.execute("SELECT * FROM cdk_cards WHERE code = ?", (cdk_code,))
    cdk = c.fetchone()
    conn.close()
    if not cdk:
        return False, "兑换码不存在"
    if cdk["status"] == "exhausted" or cdk["used_count"] >= cdk["max_uses"]:
        return False, "兑换码次数已用完"
    return True, None


def consume_cdk_after_invite(app: Flask, cdk_code: str, inviter_id: int | None, invitee_email: str) -> dict:
    now = utc_now()
    conn = get_db(app)
    c = conn.cursor()
    try:
        c.execute("BEGIN IMMEDIATE")
        c.execute(
            """
            UPDATE cdk_cards
            SET used_count = used_count + 1
            WHERE code = ? AND status != 'exhausted' AND used_count < max_uses
            """,
            (cdk_code,),
        )
        if c.rowcount != 1:
            conn.rollback()
            raise ValueError("兑换码次数已用完")

        c.execute(
            """
            UPDATE cdk_cards SET status = 'exhausted'
            WHERE code = ? AND used_count >= max_uses
            """,
            (cdk_code,),
        )
        c.execute(
            """
            INSERT INTO reset_logs (cdk_code, inviter_id, invitee_email, status, created_at)
            VALUES (?, ?, ?, 'success', ?)
            """,
            (cdk_code, inviter_id, invitee_email, now),
        )
        c.execute("SELECT * FROM cdk_cards WHERE code = ?", (cdk_code,))
        updated_cdk = c.fetchone()
        conn.commit()
        return {
            "success": True,
            "message": "重置成功",
            "cdk": {
                "code": cdk_code,
                "used_count": updated_cdk["used_count"],
                "remaining_uses": updated_cdk["max_uses"] - updated_cdk["used_count"],
            },
        }
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def record_failed_reset(app: Flask, cdk_code: str, inviter_id: int | None, invitee_email: str, error: str) -> None:
    conn = get_db(app)
    c = conn.cursor()
    c.execute(
        """
        INSERT INTO reset_logs (cdk_code, inviter_id, invitee_email, status, error, created_at)
        VALUES (?, ?, ?, 'failed', ?, ?)
        """,
        (cdk_code, inviter_id, invitee_email, error, utc_now()),
    )
    conn.commit()
    conn.close()


def mark_invitee_used(app: Flask, inviter_id: int, sender_email: str = "", status: str = "used") -> None:
    conn = get_db(app)
    c = conn.cursor()
    now = utc_now()
    c.execute(
        """
        UPDATE inviter_tokens
        SET enabled = 0,
            remaining_invites = 0,
            last_status = ?,
            inviter_email = CASE WHEN ? != '' THEN ? ELSE inviter_email END,
            updated_at = ?
        WHERE id = ?
        """,
        (status, sender_email, sender_email, now, inviter_id),
    )
    conn.commit()
    conn.close()


def reset_queue_dev_mode_enabled(app: Flask) -> bool:
    return bool(app.config.get("RESET_QUEUE_DEV_MODE")) or bool(app.debug)


def mark_invitees_used(app: Flask, invitees: list[sqlite3.Row], sender_email: str = "", status: str = "used") -> None:
    for invitee in invitees:
        mark_invitee_used(app, invitee["id"], sender_email, status)


def get_eligibility_error(result: dict, allow_ineligible: bool = False) -> str | None:
    if result.get("error"):
        return str(result["error"])
    status = result.get("status")
    if status != "ok":
        return f"邀请资格不可用: {status or 'unknown'}"

    data = result.get("data")
    if isinstance(data, dict) and data.get("should_show") is False:
        if allow_ineligible:
            return None
        reason = data.get("ineligible_reason") or data.get("ineligible_reason_code") or "should_show=false"
        return f"邀请资格不可用: {reason}"

    remaining = result.get("remaining_invites")
    if remaining is not None:
        try:
            if int(remaining) <= 0:
                return "邀请次数不足"
        except (TypeError, ValueError):
            return "邀请次数返回值异常"
    return None


def invite_error_failed_emails(result: dict) -> list[str]:
    data = result.get("data")
    if not isinstance(data, dict):
        return []
    detail = data.get("detail")
    candidates = []
    if isinstance(detail, dict):
        candidates = detail.get("failed_emails") or []
    if not candidates:
        candidates = data.get("failed_emails") or []
    return [str(email).strip().lower() for email in candidates if str(email).strip()]


def invite_error_message(result: dict) -> str:
    data = result.get("data")
    if not isinstance(data, dict):
        return ""
    detail = data.get("detail")
    if isinstance(detail, dict):
        return str(detail.get("message") or "")
    return str(detail or data.get("message") or "")


def is_already_referred_error(result: dict, email: str) -> bool:
    message = invite_error_message(result).lower()
    failed_emails = invite_error_failed_emails(result)
    return "already has a referral" in message and email.strip().lower() in failed_emails


def format_invite_error(result: dict) -> str:
    if result.get("error"):
        return str(result["error"])
    parts = []
    if result.get("status"):
        parts.append(str(result["status"]))
    if result.get("status_code") is not None:
        parts.append(f"status_code={result['status_code']}")
    if result.get("data") is not None:
        parts.append(json.dumps(result["data"], ensure_ascii=False, separators=(",", ":")))
    return " | ".join(parts) if parts else "邀请发送失败"


def invite_response_has_confirmation(data: object) -> bool:
    if not isinstance(data, dict):
        return False
    if data.get("referral_id") or data.get("invite_url"):
        return True

    invites = data.get("invites")
    if not isinstance(invites, list):
        return False

    for item in invites:
        if isinstance(item, dict) and (item.get("referral_id") or item.get("invite_url")):
            return True
    return False


def verify_invite_confirmed(result: dict) -> str | None:
    if invite_response_has_confirmation(result.get("data")):
        return None
    return "未确认邀请成功: 响应缺少 referral_id 或 invite_url"


def process_next_reset_job(
    app: Flask,
    choose_inviter: ChooseInviter,
    refresh_inviter_eligibility: JobHandler,
    send_invite: InviteHandler,
) -> dict | None:
    job = claim_next_reset_job(app)
    if not job:
        return None

    cdk_code = job["cdk_code"]
    invitee_email = job["invitee_email"]
    available, error = cdk_available(app, cdk_code)
    if not available:
        return fail_job(app, job["id"], error or "兑换码不可用")

    invite_access_token = job.get("invite_access_token") or ""
    invite_account_id = job.get("invite_account_id") or ""
    invite_sender_email = job.get("invite_sender_email") or ""
    dev_mode = reset_queue_dev_mode_enabled(app)
    batch_invitees: list[sqlite3.Row] = []
    batch_invitee_emails: list[str] = []
    if invite_access_token and invite_account_id:
        if dev_mode:
            batch_invitees = list_available_inviters(app)
            if not batch_invitees:
                record_failed_reset(app, cdk_code, None, "", "无可用被邀请账号")
                return fail_job(app, job["id"], "无可用被邀请账号")
            batch_invitee_emails = [str(invitee["email"]).strip().lower() for invitee in batch_invitees if str(invitee["email"]).strip()]
            if not batch_invitee_emails:
                record_failed_reset(app, cdk_code, None, "", "被邀请账号缺少邮箱")
                return fail_job(app, job["id"], "被邀请账号缺少邮箱")
            inviter_id = None
            invitee_email = ",".join(batch_invitee_emails)
        else:
            invitee = choose_inviter(app)
            if not invitee:
                record_failed_reset(app, cdk_code, None, "", "无可用被邀请账号")
                return fail_job(app, job["id"], "无可用被邀请账号")
            inviter_id = invitee["id"]
            invitee_email = invitee["email"] or ""
            if not invitee_email:
                record_failed_reset(app, cdk_code, inviter_id, "", "被邀请账号缺少邮箱")
                return fail_job(app, job["id"], "被邀请账号缺少邮箱")
            batch_invitees = [invitee]
            batch_invitee_emails = [invitee_email]
        eligibility = refresh_inviter_eligibility_with_credentials(invite_access_token, invite_account_id)
    else:
        inviter = choose_inviter(app)
        if not inviter:
            record_failed_reset(app, cdk_code, None, invitee_email, "无可用被邀请账号")
            return fail_job(app, job["id"], "无可用被邀请账号")
        inviter_id = inviter["id"]
        eligibility = refresh_inviter_eligibility(app, inviter_id)

    eligibility_error = get_eligibility_error(
        eligibility,
        allow_ineligible=bool(invite_access_token and invite_account_id),
    )
    if eligibility_error:
        record_failed_reset(app, cdk_code, inviter_id, invitee_email, eligibility_error)
        return fail_job(app, job["id"], eligibility_error)

    if invite_access_token and invite_account_id:
        if dev_mode:
            invite_result = send_invites_with_credentials(invite_access_token, invite_account_id, batch_invitee_emails)
        else:
            invite_result = send_invite_with_credentials(invite_access_token, invite_account_id, invitee_email)
    else:
        invite_result = send_invite(app, inviter_id, invitee_email)
    if invite_result.get("status") != "ok":
        error = format_invite_error(invite_result)
        if invite_access_token and invite_account_id:
            already_referred = [
                invitee for invitee in batch_invitees if is_already_referred_error(invite_result, invitee["email"] or "")
            ]
            if already_referred:
                mark_invitees_used(app, already_referred, invite_sender_email, "already_referred")
        record_failed_reset(app, cdk_code, inviter_id, invitee_email, error)
        return fail_job(app, job["id"], error)

    verification_error = verify_invite_confirmed(invite_result)
    if verification_error:
        record_failed_reset(app, cdk_code, inviter_id, invitee_email, verification_error)
        return fail_job(app, job["id"], verification_error)

    if invite_access_token and invite_account_id:
        mark_invitees_used(app, batch_invitees, invite_sender_email)
        for invitee in batch_invitees:
            time.sleep(random.uniform(1, 3))
            try:
                send_ws_ping(invitee["access_token"], invitee["account_id"])
            except Exception as e:
                error = f"ws_ping_failed: {e}"
                record_failed_reset(app, cdk_code, inviter_id, invitee_email, error)
                return fail_job(app, job["id"], error)

    try:
        result = consume_cdk_after_invite(app, cdk_code, inviter_id, invitee_email)
    except Exception as e:
        record_failed_reset(app, cdk_code, inviter_id, invitee_email, str(e))
        return fail_job(app, job["id"], str(e))
    return complete_job(app, job["id"], "success", result=result)


class ResetQueueWorker:
    def __init__(
        self,
        app: Flask,
        choose_inviter: ChooseInviter,
        refresh_inviter_eligibility: JobHandler,
        send_invite: InviteHandler,
        poll_seconds: float = 1.0,
    ):
        self.app = app
        self.choose_inviter = choose_inviter
        self.refresh_inviter_eligibility = refresh_inviter_eligibility
        self.send_invite = send_invite
        self.poll_seconds = poll_seconds
        self.stop_event = threading.Event()
        self.thread = threading.Thread(target=self.run, name="reset-queue-worker", daemon=True)

    def start(self) -> None:
        self.thread.start()

    def stop(self) -> None:
        self.stop_event.set()
        self.thread.join(timeout=2)

    def run(self) -> None:
        with self.app.app_context():
            while not self.stop_event.is_set():
                try:
                    processed = process_next_reset_job(
                        self.app,
                        self.choose_inviter,
                        self.refresh_inviter_eligibility,
                        self.send_invite,
                    )
                except Exception:
                    self.app.logger.exception("reset_queue_worker_error")
                    processed = None
                if not processed:
                    time.sleep(self.poll_seconds)


def start_reset_queue_worker(
    app: Flask,
    choose_inviter: ChooseInviter,
    refresh_inviter_eligibility: JobHandler,
    send_invite: InviteHandler,
) -> ResetQueueWorker:
    poll_seconds = float(app.config.get("RESET_QUEUE_POLL_SECONDS", 1.0))
    worker = ResetQueueWorker(app, choose_inviter, refresh_inviter_eligibility, send_invite, poll_seconds)
    worker.start()
    return worker
