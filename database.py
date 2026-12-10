"""SQLite persistence layer for LiveTranscribe.

Subtitles are only written here when a transcription session is stopped.
While a session is active, subtitles live in memory (see app.py).
"""

from __future__ import annotations

import os
import sqlite3
from typing import Optional

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "transcriptions.db")


def get_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db() -> None:
    conn = get_connection()
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS sessions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                started_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                ended_at DATETIME
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS subtitles (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id INTEGER NOT NULL,
                raw_text TEXT NOT NULL,
                highlighted_html TEXT NOT NULL,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (session_id) REFERENCES sessions(id)
            )
            """
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_sessions_started_at "
            "ON sessions(started_at DESC)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_subtitles_session_created "
            "ON subtitles(session_id, created_at ASC)"
        )
        conn.commit()
    finally:
        conn.close()


def create_session() -> int:
    conn = get_connection()
    try:
        cur = conn.execute("INSERT INTO sessions DEFAULT VALUES")
        conn.commit()
        return int(cur.lastrowid)
    finally:
        conn.close()


def end_session(session_id: int) -> bool:
    conn = get_connection()
    try:
        cur = conn.execute(
            "UPDATE sessions SET ended_at = CURRENT_TIMESTAMP "
            "WHERE id = ? AND ended_at IS NULL",
            (session_id,),
        )
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def save_subtitles(session_id: int, subtitles: list[dict]) -> int:
    """Persist an in-memory session's subtitles to the database."""
    if not subtitles:
        return 0
    conn = get_connection()
    try:
        conn.executemany(
            """
            INSERT INTO subtitles (session_id, raw_text, highlighted_html)
            VALUES (?, ?, ?)
            """,
            [(session_id, s["raw_text"], s["highlighted_html"]) for s in subtitles],
        )
        conn.commit()
        return conn.total_changes
    finally:
        conn.close()


def get_sessions(limit: int = 50) -> list[dict]:
    """Return completed sessions, newest first, with subtitle counts."""
    conn = get_connection()
    try:
        rows = conn.execute(
            """
            SELECT s.id, s.started_at, s.ended_at,
                   (SELECT COUNT(*) FROM subtitles WHERE subtitles.session_id = s.id)
                       AS subtitle_count
            FROM sessions s
            WHERE s.ended_at IS NOT NULL
            ORDER BY s.started_at DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()


def get_session_subtitles(session_id: int) -> list[dict]:
    """Return all subtitles for a completed session, oldest first."""
    conn = get_connection()
    try:
        rows = conn.execute(
            """
            SELECT id, raw_text, highlighted_html, created_at
            FROM subtitles
            WHERE session_id = ?
            ORDER BY created_at ASC
            """,
            (session_id,),
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()
