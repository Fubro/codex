import sqlite3
from pathlib import Path

from flask import Flask


def init_db(db_path: str) -> None:
    """Initialize SQLite schema."""
    db_parent = Path(db_path).expanduser().resolve().parent
    db_parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    c = conn.cursor()

    c.execute("""
    CREATE TABLE IF NOT EXISTS inviter_tokens (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        access_token TEXT NOT NULL,
        account_id TEXT NOT NULL,
        email TEXT,
        inviter_email TEXT,
        enabled INTEGER DEFAULT 1,
        remaining_invites INTEGER,
        last_status TEXT,
        last_checked_at TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """)

    c.execute("PRAGMA table_info(inviter_tokens)")
    inviter_columns = {row[1] for row in c.fetchall()}
    if "inviter_email" not in inviter_columns:
        c.execute("ALTER TABLE inviter_tokens ADD COLUMN inviter_email TEXT")

    c.execute("""
    CREATE TABLE IF NOT EXISTS cdk_cards (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        code TEXT NOT NULL UNIQUE,
        name TEXT NOT NULL DEFAULT '',
        cdk_type TEXT NOT NULL DEFAULT '1次',
        max_uses INTEGER NOT NULL,
        used_count INTEGER DEFAULT 0,
        status TEXT NOT NULL,
        created_at TEXT NOT NULL,
        expires_at TEXT
    )
    """)

    c.execute("PRAGMA table_info(cdk_cards)")
    cdk_columns = {row[1] for row in c.fetchall()}
    if "name" not in cdk_columns:
        c.execute("ALTER TABLE cdk_cards ADD COLUMN name TEXT NOT NULL DEFAULT ''")
    if "cdk_type" not in cdk_columns:
        c.execute("ALTER TABLE cdk_cards ADD COLUMN cdk_type TEXT NOT NULL DEFAULT '1次'")
        c.execute(
            """
            UPDATE cdk_cards
            SET cdk_type = CASE max_uses
                WHEN 1 THEN '1次'
                WHEN 2 THEN '2次'
                WHEN 3 THEN '3次'
                ELSE CAST(max_uses AS TEXT) || '次'
            END
            WHERE cdk_type IS NULL OR cdk_type = '' OR cdk_type = '1次'
            """
        )

    c.execute("""
    CREATE TABLE IF NOT EXISTS reset_logs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        cdk_code TEXT NOT NULL,
        inviter_id INTEGER,
        invitee_email TEXT,
        status TEXT NOT NULL,
        error TEXT,
        created_at TEXT NOT NULL,
        FOREIGN KEY (cdk_code) REFERENCES cdk_cards(code),
        FOREIGN KEY (inviter_id) REFERENCES inviter_tokens(id)
    )
    """)

    c.execute("""
    CREATE TABLE IF NOT EXISTS app_settings (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """)

    c.execute("""
    CREATE TABLE IF NOT EXISTS reset_jobs (
        id TEXT PRIMARY KEY,
        cdk_code TEXT NOT NULL,
        invitee_email TEXT NOT NULL,
        invite_access_token TEXT,
        invite_account_id TEXT,
        invite_sender_email TEXT,
        status TEXT NOT NULL,
        error TEXT,
        result_json TEXT,
        attempts INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        started_at TEXT,
        finished_at TEXT
    )
    """)

    c.execute("PRAGMA table_info(reset_jobs)")
    reset_job_columns = {row[1] for row in c.fetchall()}
    if "invite_access_token" not in reset_job_columns:
        c.execute("ALTER TABLE reset_jobs ADD COLUMN invite_access_token TEXT")
    if "invite_account_id" not in reset_job_columns:
        c.execute("ALTER TABLE reset_jobs ADD COLUMN invite_account_id TEXT")
    if "invite_sender_email" not in reset_job_columns:
        c.execute("ALTER TABLE reset_jobs ADD COLUMN invite_sender_email TEXT")

    c.execute("""
    CREATE INDEX IF NOT EXISTS idx_reset_jobs_status_created ON reset_jobs(status, created_at)
    """)

    c.execute("""
    CREATE INDEX IF NOT EXISTS idx_cdk_code ON reset_logs(cdk_code)
    """)

    c.execute("""
    CREATE INDEX IF NOT EXISTS idx_cdk_status ON cdk_cards(status)
    """)

    conn.commit()
    conn.close()


def get_db(app: Flask) -> sqlite3.Connection:
    conn = sqlite3.connect(app.config["DB_PATH"])
    conn.row_factory = sqlite3.Row
    return conn


def get_app_settings(app: Flask, keys: tuple[str, ...]) -> dict[str, str]:
    if not keys:
        return {}
    conn = get_db(app)
    placeholders = ",".join("?" for _ in keys)
    rows = conn.execute(
        f"SELECT key, value FROM app_settings WHERE key IN ({placeholders})",
        keys,
    ).fetchall()
    conn.close()
    return {row["key"]: row["value"] for row in rows}


def set_app_settings(app: Flask, values: dict[str, str], updated_at: str) -> None:
    conn = get_db(app)
    for key, value in values.items():
        value = value.strip()
        if value:
            conn.execute(
                """
                INSERT INTO app_settings (key, value, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
                """,
                (key, value, updated_at),
            )
        else:
            conn.execute("DELETE FROM app_settings WHERE key = ?", (key,))
    conn.commit()
    conn.close()
