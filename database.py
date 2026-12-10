"""SQLite persistence layer for LiveTranscribe subtitles.

Each transcribed segment is stored as a row with its raw text, the
semantically highlighted HTML, and a creation timestamp. Rows can be queried
incrementally (for the live UI polling) and deleted individually.
"""

from __future__ import annotations

import os
import sqlite3
from typing import Optional

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "transcriptions.db")


def get_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")  # better concurrency for reader/writer
    return conn


def init_db() -> None:
    """Create the subtitles table if it does not already exist."""
    conn = get_connection()
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS subtitles (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                raw_text TEXT NOT NULL,
                highlighted_html TEXT NOT NULL,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_subtitles_created_at "
            "ON subtitles(created_at DESC)"
        )
        conn.commit()
    finally:
        conn.close()


def add_subtitle(raw_text: str, highlighted_html: str) -> int:
    """Insert a subtitle row and return its new id."""
    conn = get_connection()
    try:
        cur = conn.execute(
            "INSERT INTO subtitles (raw_text, highlighted_html) VALUES (?, ?)",
            (raw_text, highlighted_html),
        )
        conn.commit()
        return int(cur.lastrowid)
    finally:
        conn.close()


def get_subtitles(since_id: int = 0, limit: int = 100) -> list[dict]:
    """Return subtitles with id > since_id, newest first, capped at `limit`."""
    conn = get_connection()
    try:
        rows = conn.execute(
            """
            SELECT id, raw_text, highlighted_html, created_at
            FROM subtitles
            WHERE id > ?
            ORDER BY id DESC
            LIMIT ?
            """,
            (since_id, limit),
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()


def get_subtitle(subtitle_id: int) -> Optional[dict]:
    """Return a single subtitle by id, or None if it does not exist."""
    conn = get_connection()
    try:
        row = conn.execute(
            """
            SELECT id, raw_text, highlighted_html, created_at
            FROM subtitles
            WHERE id = ?
            """,
            (subtitle_id,),
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def delete_subtitle(subtitle_id: int) -> bool:
    """Delete a single subtitle by id. Returns True if a row was removed."""
    conn = get_connection()
    try:
        cur = conn.execute(
            "DELETE FROM subtitles WHERE id = ?", (subtitle_id,)
        )
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def clear_subtitles() -> int:
    """Delete all subtitles. Returns the number of rows removed."""
    conn = get_connection()
    try:
        cur = conn.execute("DELETE FROM subtitles")
        conn.commit()
        return cur.rowcount
    finally:
        conn.close()
