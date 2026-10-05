# case_db.py

import json
import sqlite3
from pathlib import Path
from typing import Optional


BASE_DIR = Path(__file__).resolve().parent
DB_DIR = BASE_DIR / "db"
DB_FILE = DB_DIR / "case_cache.db"


def get_connection():
    """取得 SQLite connection，若 db 資料夾不存在則自動建立。"""
    DB_DIR.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(
        DB_FILE,
        timeout=30,
    )

    conn.row_factory = sqlite3.Row

    return conn


def init_db():
    """初始化案件快取資料庫。"""

    with get_connection() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS closed_cases (
                case_no TEXT PRIMARY KEY,
                query_code TEXT NOT NULL,
                status TEXT NOT NULL,
                organ TEXT,
                officer TEXT,
                contact TEXT,
                attachments TEXT,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
            """
        )

        conn.commit()


def get_closed_case(case_no: str) -> Optional[dict]:
    """取得本地已結案案件。"""

    case_no = str(case_no).strip()

    if not case_no:
        return None

    with get_connection() as conn:
        row = conn.execute(
            """
            SELECT
                case_no,
                query_code,
                status,
                organ,
                officer,
                contact,
                attachments,
                created_at,
                updated_at
            FROM closed_cases
            WHERE case_no = ?
            """,
            (case_no,),
        ).fetchone()

    if not row:
        return None

    data = dict(row)

    try:
        data["attachments"] = json.loads(
            data.get("attachments") or "[]"
        )
    except json.JSONDecodeError:
        data["attachments"] = []

    return data


def save_closed_case(
    *,
    case_no: str,
    query_code: str,
    status: str,
    organ: str,
    officer: str,
    contact: str,
    attachments: list,
):
    """儲存已結案案件。"""

    case_no = str(case_no).strip()

    if not case_no:
        return

    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO closed_cases (
                case_no,
                query_code,
                status,
                organ,
                officer,
                contact,
                attachments,
                created_at,
                updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)

            ON CONFLICT(case_no)
            DO UPDATE SET
                query_code = excluded.query_code,
                status = excluded.status,
                organ = excluded.organ,
                officer = excluded.officer,
                contact = excluded.contact,
                attachments = excluded.attachments,
                updated_at = CURRENT_TIMESTAMP
            """,
            (
                case_no,
                str(query_code or ""),
                str(status or ""),
                str(organ or ""),
                str(officer or ""),
                str(contact or ""),
                json.dumps(
                    attachments,
                    ensure_ascii=False,
                ),
            ),
        )

        conn.commit()


def is_closed_case(case_no: str) -> bool:
    """判斷案件是否已存在於本地已結案資料庫。"""

    case_no = str(case_no).strip()

    if not case_no:
        return False

    with get_connection() as conn:
        row = conn.execute(
            """
            SELECT 1
            FROM closed_cases
            WHERE case_no = ?
            LIMIT 1
            """,
            (case_no,),
        ).fetchone()

    return row is not None