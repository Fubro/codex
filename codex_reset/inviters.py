import json
import sqlite3
from typing import Optional

from flask import Flask

from codex_reset.api import cg
from codex_reset.config import REFERRAL_KEY
from codex_reset.database import get_db
from codex_reset.utils import clean_json, parse_json_or_text, utc_now


def parse_token_file(content: str, filename: str = "") -> dict:
    """Parse inviter token JSON."""
    data = json.loads(clean_json(content))

    token = data.get("access_token") or data.get("accessToken")
    if not token:
        raise ValueError("Missing access_token or accessToken")

    account_id = data.get("account_id")
    if not account_id and "account" in data:
        account_id = data["account"].get("account_id") or data["account"].get("id")
    if not account_id and "user" in data:
        account_id = data["user"].get("account_id") or data["user"].get("id")
    if not account_id:
        raise ValueError("Missing account_id")

    email = data.get("email", "")
    inviter_email = data.get("inviter_email") or data.get("inviterEmail") or ""
    if not inviter_email and isinstance(data.get("inviter"), dict):
        inviter_email = data["inviter"].get("email", "")

    return {
        "access_token": token,
        "account_id": account_id,
        "email": email,
        "inviter_email": inviter_email,
    }


def choose_inviter(app: Flask) -> Optional[sqlite3.Row]:
    """Choose an available inviter with remaining quota."""
    conn = get_db(app)
    c = conn.cursor()
    c.execute("""
        SELECT * FROM inviter_tokens
        WHERE enabled = 1
        AND (remaining_invites IS NULL OR remaining_invites > 0)
        AND (last_status IS NULL OR last_status = 'ok')
        ORDER BY RANDOM()
        LIMIT 1
    """)
    row = c.fetchone()
    conn.close()
    return row


def list_available_inviters(app: Flask) -> list[sqlite3.Row]:
    """List all inviter rows that are currently usable as invite targets."""
    conn = get_db(app)
    c = conn.cursor()
    c.execute("""
        SELECT * FROM inviter_tokens
        WHERE enabled = 1
        AND (remaining_invites IS NULL OR remaining_invites > 0)
        AND (last_status IS NULL OR last_status = 'ok')
        AND TRIM(COALESCE(email, '')) != ''
        ORDER BY id ASC
    """)
    rows = c.fetchall()
    conn.close()
    return rows


def refresh_inviter_eligibility_with_credentials(token: str, account_id: str) -> dict:
    """Call eligibility API with explicit credentials."""
    try:
        r = cg(
            "GET",
            "/referrals/invite/eligibility",
            token,
            account_id,
            params={"referral_key": REFERRAL_KEY},
        )
        data = parse_json_or_text(r)
        status = "ok" if r.status_code == 200 else f"error_{r.status_code}"
        remaining = data.get("remaining_referrals") if r.status_code == 200 and isinstance(data, dict) else None
        return {"status": status, "status_code": r.status_code, "data": data, "remaining_invites": remaining}
    except Exception as e:
        return {"error": str(e)}


def refresh_inviter_eligibility(app: Flask, inviter_id: int) -> dict:
    """Call eligibility API and update inviter state."""
    conn = get_db(app)
    c = conn.cursor()
    c.execute("SELECT * FROM inviter_tokens WHERE id = ?", (inviter_id,))
    row = c.fetchone()
    if not row:
        conn.close()
        return {"error": "inviter not found"}

    try:
        result = refresh_inviter_eligibility_with_credentials(row["access_token"], row["account_id"])
        now = utc_now()
        c.execute("""
            UPDATE inviter_tokens
            SET remaining_invites = ?, last_status = ?, last_checked_at = ?, updated_at = ?
            WHERE id = ?
        """, (result.get("remaining_invites"), result.get("status"), now, now, inviter_id))
        conn.commit()
        conn.close()
        return result
    except Exception as e:
        now = utc_now()
        c.execute(
            "UPDATE inviter_tokens SET last_status = ?, updated_at = ? WHERE id = ?",
            (f"exception: {e}", now, inviter_id),
        )
        conn.commit()
        conn.close()
        return {"error": str(e)}


def send_invites_with_credentials(token: str, account_id: str, emails: list[str]) -> dict:
    """Send invite via /wham/referrals/invite with explicit credentials."""
    try:
        r = cg(
            "POST",
            "/wham/referrals/invite",
            token,
            account_id,
            json={"referral_key": REFERRAL_KEY, "emails": emails},
        )
        data = parse_json_or_text(r)
        status = "ok" if r.status_code == 200 else f"error_{r.status_code}"
        return {"status": status, "status_code": r.status_code, "data": data}
    except Exception as e:
        return {"error": str(e)}


def send_invite_with_credentials(token: str, account_id: str, email: str) -> dict:
    return send_invites_with_credentials(token, account_id, [email])


def send_invite(app: Flask, inviter_id: int, email: str) -> dict:
    """Send invite via /wham/referrals/invite."""
    conn = get_db(app)
    c = conn.cursor()
    c.execute("SELECT * FROM inviter_tokens WHERE id = ?", (inviter_id,))
    row = c.fetchone()
    if not row:
        conn.close()
        return {"error": "inviter not found"}

    try:
        result = send_invite_with_credentials(row["access_token"], row["account_id"], email)
        status = result.get("status")
        now = utc_now()
        if status == "ok":
            c.execute(
                """
                UPDATE inviter_tokens
                SET last_status = ?,
                    remaining_invites = CASE
                        WHEN remaining_invites IS NULL THEN NULL
                        WHEN remaining_invites > 0 THEN remaining_invites - 1
                        ELSE 0
                    END,
                    updated_at = ?
                WHERE id = ?
                """,
                (status, now, inviter_id),
            )
        else:
            c.execute(
                "UPDATE inviter_tokens SET last_status = ?, updated_at = ? WHERE id = ?",
                (status, now, inviter_id),
            )
        conn.commit()
        conn.close()
        return result
    except Exception as e:
        now = utc_now()
        c.execute(
            "UPDATE inviter_tokens SET last_status = ?, updated_at = ? WHERE id = ?",
            (f"exception: {e}", now, inviter_id),
        )
        conn.commit()
        conn.close()
        return {"error": str(e)}
