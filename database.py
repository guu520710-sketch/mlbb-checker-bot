import os
import sqlite3
import time
from typing import Any, Dict, List, Optional, Tuple

POSTGRES_URL = (
    os.getenv("DATABASE_URL")
    or os.getenv("POSTGRES_URL")
    or os.getenv("POSTGRES_PRISMA_URL")
    or ""
).strip()

USE_POSTGRES = bool(POSTGRES_URL)

# Vercel တွင် /tmp ကိုသုံးပြီး PythonAnywhere တွင် Project Folder ထဲ၌ မပျက်ဘဲသိမ်းမည်
if os.getenv("VERCEL"):
    SQLITE_PATH = "/tmp/bot_data.db"
else:
    SQLITE_PATH = os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "bot_data.db"
    )

if USE_POSTGRES:
    import psycopg2
    from psycopg2.extras import RealDictCursor

_DB_INITIALIZED = False


def _connect():
    if USE_POSTGRES:
        return psycopg2.connect(POSTGRES_URL, connect_timeout=10)
    conn = sqlite3.connect(SQLITE_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def _fmt_query(query: str) -> str:
    return query.replace("?", "%s") if USE_POSTGRES else query


def _run(query: str, params: Tuple = (), fetch: Optional[str] = None) -> Any:
    conn = _connect()
    try:
        if USE_POSTGRES:
            cur = conn.cursor(cursor_factory=RealDictCursor)
        else:
            cur = conn.cursor()

        cur.execute(_fmt_query(query), params)

        if fetch == "one":
            row = cur.fetchone()
            result = dict(row) if row else None
        elif fetch == "all":
            rows = cur.fetchall()
            result = [dict(r) for r in rows]
        else:
            result = None

        conn.commit()
        cur.close()
        return result
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    global _DB_INITIALIZED
    if _DB_INITIALIZED:
        return

    _run(
        """
        CREATE TABLE IF NOT EXISTS users (
            user_id BIGINT PRIMARY KEY,
            username TEXT,
            full_name TEXT,
            status TEXT NOT NULL DEFAULT 'none',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """
    )

    _run(
        """
        CREATE TABLE IF NOT EXISTS scheduled_messages (
            slot TEXT PRIMARY KEY,
            enabled INTEGER NOT NULL DEFAULT 0,
            send_time TEXT NOT NULL DEFAULT '',
            text_body TEXT,
            entities_json TEXT,
            from_chat_id BIGINT,
            reply_message_id BIGINT,
            last_sent_date TEXT NOT NULL DEFAULT ''
        )
        """
    )

    _run(
        """
        CREATE TABLE IF NOT EXISTS bot_settings (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL DEFAULT ''
        )
        """
    )

    _run(
        """
        CREATE TABLE IF NOT EXISTS user_locks (
            user_id BIGINT PRIMARY KEY,
            busy_until DOUBLE PRECISION NOT NULL DEFAULT 0
        )
        """
    )

    _DB_INITIALIZED = True


def get_db_mode() -> str:
    if USE_POSTGRES:
        return "PostgreSQL (Neon)"
    if os.getenv("VERCEL"):
        return "SQLite (/tmp - Temporary)"
    return "SQLite (bot_data.db - Persistent)"


# ==========================================
# USER FUNCTIONS
# ==========================================
def upsert_user(user_id: int, username: str = "", full_name: str = "") -> None:
    init_db()
    _run(
        """
        INSERT INTO users (user_id, username, full_name, status)
        VALUES (?, ?, ?, 'none')
        ON CONFLICT(user_id) DO UPDATE SET
            username = excluded.username,
            full_name = excluded.full_name
        """,
        (user_id, username or "", full_name or ""),
    )


def get_user_status(user_id: int) -> str:
    init_db()
    row = _run("SELECT status FROM users WHERE user_id = ?", (user_id,), fetch="one")
    return row["status"] if row else "none"


def set_user_status(
    user_id: int, status: str, username: str = "", full_name: str = ""
) -> None:
    init_db()
    _run(
        """
        INSERT INTO users (user_id, username, full_name, status)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(user_id) DO UPDATE SET
            status = excluded.status
        """,
        (user_id, username or "", full_name or "", status),
    )


def get_all_user_ids() -> List[int]:
    init_db()
    rows = _run("SELECT user_id FROM users", fetch="all")
    return [int(r["user_id"]) for r in rows]


def get_users_by_status(status: str) -> List[Tuple[int, str, str]]:
    init_db()
    rows = _run(
        "SELECT user_id, username, full_name FROM users WHERE status = ?",
        (status,),
        fetch="all",
    )
    return [(int(r["user_id"]), r["username"] or "", r["full_name"] or "") for r in rows]


def get_stats() -> Dict[str, int]:
    init_db()
    total = _run("SELECT COUNT(*) AS cnt FROM users", fetch="one")["cnt"]
    approved = _run(
        "SELECT COUNT(*) AS cnt FROM users WHERE status = 'approved'", fetch="one"
    )["cnt"]
    pending = _run(
        "SELECT COUNT(*) AS cnt FROM users WHERE status = 'pending'", fetch="one"
    )["cnt"]
    rejected = _run(
        "SELECT COUNT(*) AS cnt FROM users WHERE status = 'rejected'", fetch="one"
    )["cnt"]
    return {
        "total": int(total),
        "approved": int(approved),
        "pending": int(pending),
        "rejected": int(rejected),
    }


# ==========================================
# SETTINGS & MAINTENANCE MODE
# ==========================================
def get_setting(key: str, default: str = "") -> str:
    init_db()
    row = _run("SELECT value FROM bot_settings WHERE key = ?", (key,), fetch="one")
    return row["value"] if row else default


def set_setting(key: str, value: str) -> None:
    init_db()
    _run(
        """
        INSERT INTO bot_settings (key, value)
        VALUES (?, ?)
        ON CONFLICT(key) DO UPDATE SET value = excluded.value
        """,
        (key, value),
    )


def is_maintenance_on() -> bool:
    return get_setting("maintenance_mode", "off") == "on"


def set_maintenance(enabled: bool, reason: str = "") -> None:
    set_setting("maintenance_mode", "on" if enabled else "off")
    if enabled:
        set_setting("maintenance_reason", reason.strip())
    else:
        set_setting("maintenance_reason", "")


def get_maintenance_reason() -> str:
    return get_setting("maintenance_reason", "")


# ==========================================
# PENDING QUEUE LOCK (PER USER)
# ==========================================
def try_acquire_user_lock(user_id: int, ttl_seconds: int = 25) -> bool:
    """User တစ်ယောက်အတွက် ရှေ့က ID စစ်ဆေးမှု မပြီးသေးရင် False ပြန်ပေးသည်"""
    init_db()
    now = time.time()
    row = _run(
        "SELECT busy_until FROM user_locks WHERE user_id = ?",
        (user_id,),
        fetch="one",
    )
    if row and float(row["busy_until"]) > now:
        return False

    _run(
        """
        INSERT INTO user_locks (user_id, busy_until)
        VALUES (?, ?)
        ON CONFLICT(user_id) DO UPDATE SET busy_until = excluded.busy_until
        """,
        (user_id, now + ttl_seconds),
    )
    return True


def release_user_lock(user_id: int) -> None:
    init_db()
    _run(
        """
        INSERT INTO user_locks (user_id, busy_until)
        VALUES (?, 0)
        ON CONFLICT(user_id) DO UPDATE SET busy_until = 0
        """,
        (user_id,),
    )


# ==========================================
# SCHEDULED MESSAGES (/mnmsg & /gnmsg)
# ==========================================
def save_schedule(
    slot: str,
    send_time: str,
    text_body: Optional[str] = None,
    entities_json: Optional[str] = None,
    from_chat_id: Optional[int] = None,
    reply_message_id: Optional[int] = None,
) -> None:
    init_db()
    _run(
        """
        INSERT INTO scheduled_messages (
            slot, enabled, send_time, text_body, entities_json,
            from_chat_id, reply_message_id, last_sent_date
        )
        VALUES (?, 1, ?, ?, ?, ?, ?, '')
        ON CONFLICT(slot) DO UPDATE SET
            enabled = 1,
            send_time = excluded.send_time,
            text_body = excluded.text_body,
            entities_json = excluded.entities_json,
            from_chat_id = excluded.from_chat_id,
            reply_message_id = excluded.reply_message_id,
            last_sent_date = ''
        """,
        (slot, send_time, text_body, entities_json, from_chat_id, reply_message_id),
    )


def disable_schedule(slot: str) -> None:
    init_db()
    _run(
        """
        INSERT INTO scheduled_messages (slot, enabled, send_time, last_sent_date)
        VALUES (?, 0, '', '')
        ON CONFLICT(slot) DO UPDATE SET enabled = 0
        """,
        (slot,),
    )


def get_schedule(slot: str) -> Optional[Dict[str, Any]]:
    init_db()
    return _run(
        "SELECT * FROM scheduled_messages WHERE slot = ?", (slot,), fetch="one"
    )


def get_enabled_schedules() -> List[Dict[str, Any]]:
    init_db()
    return _run(
        "SELECT * FROM scheduled_messages WHERE enabled = 1", fetch="all"
    )


def mark_schedule_sent(slot: str, today_str: str) -> None:
    init_db()
    _run(
        "UPDATE scheduled_messages SET last_sent_date = ? WHERE slot = ?",
        (today_str, slot),
    )
