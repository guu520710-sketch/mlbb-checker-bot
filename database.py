import os
import sqlite3
from typing import Dict, List, Tuple

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "bot_data.db")


def _connect() -> sqlite3.Connection:
    return sqlite3.connect(DB_PATH, timeout=10)


def init_db() -> None:
    with _connect() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                username TEXT,
                full_name TEXT,
                status TEXT NOT NULL DEFAULT 'none',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        conn.commit()


def upsert_user(user_id: int, username: str = "", full_name: str = "") -> None:
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO users (user_id, username, full_name, status)
            VALUES (?, ?, ?, 'none')
            ON CONFLICT(user_id) DO UPDATE SET
                username = excluded.username,
                full_name = excluded.full_name
            """,
            (user_id, username or "", full_name or ""),
        )
        conn.commit()


def get_user_status(user_id: int) -> str:
    with _connect() as conn:
        cur = conn.execute(
            "SELECT status FROM users WHERE user_id = ?", (user_id,)
        )
        row = cur.fetchone()
        return row[0] if row else "none"


def set_user_status(
    user_id: int, status: str, username: str = "", full_name: str = ""
) -> None:
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO users (user_id, username, full_name, status)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                status = excluded.status
            """,
            (user_id, username or "", full_name or "", status),
        )
        conn.commit()


def get_all_user_ids() -> List[int]:
    with _connect() as conn:
        cur = conn.execute("SELECT user_id FROM users")
        return [row[0] for row in cur.fetchall()]


def get_users_by_status(status: str) -> List[Tuple[int, str, str]]:
    with _connect() as conn:
        cur = conn.execute(
            "SELECT user_id, username, full_name FROM users WHERE status = ?",
            (status,),
        )
        return cur.fetchall()


def get_stats() -> Dict[str, int]:
    with _connect() as conn:
        total = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        approved = conn.execute(
            "SELECT COUNT(*) FROM users WHERE status = 'approved'"
        ).fetchone()[0]
        pending = conn.execute(
            "SELECT COUNT(*) FROM users WHERE status = 'pending'"
        ).fetchone()[0]
        rejected = conn.execute(
            "SELECT COUNT(*) FROM users WHERE status = 'rejected'"
        ).fetchone()[0]
    return {
        "total": total,
        "approved": approved,
        "pending": pending,
        "rejected": rejected,
    }
