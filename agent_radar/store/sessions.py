"""Session persistence: chat turns stored in SQLite (server-authoritative).

No foreign keys declared (the legacy schema pattern is plain tables);
delete_session performs the cascade explicitly: messages first, then
the session row."""

import time
import uuid

from agent_radar.store.db import sqlite3


def create_session(conn: sqlite3.Connection) -> str:
    """Create an empty session; returns its id (uuid4 hex)."""
    sid = uuid.uuid4().hex
    ts = time.strftime("%Y-%m-%dT%H:%M:%S")
    conn.execute(
        "INSERT INTO sessions (id, title, created_at, updated_at) "
        "VALUES (?, '', ?, ?)", (sid, ts, ts))
    conn.commit()
    return sid


def list_sessions(conn: sqlite3.Connection, limit: int = 50) -> list[dict]:
    """Sessions newest-first (id/title/updated_at).

    Untitled rows are filtered: a first-turn disconnect leaves an empty
    session row behind (round 25 cleanup) — they would show as ghost
    entries with nothing to open."""
    rows = conn.execute(
        "SELECT id, title, updated_at FROM sessions "
        "WHERE title != '' "
        "ORDER BY updated_at DESC, id LIMIT ?", (limit,)).fetchall()
    return [{"id": r["id"], "title": r["title"],
             "updated_at": r["updated_at"]} for r in rows]


def get_session(conn: sqlite3.Connection, sid: str) -> dict | None:
    row = conn.execute(
        "SELECT id, title, created_at, updated_at FROM sessions "
        "WHERE id = ?", (sid,)).fetchone()
    return dict(row) if row else None


def load_messages(conn: sqlite3.Connection,
                  sid: str) -> list[dict]:
    """Full history in chronological order ({role, content} pairs)."""
    rows = conn.execute(
        "SELECT role, content FROM session_messages "
        "WHERE session_id = ? ORDER BY id", (sid,)).fetchall()
    return [{"role": r["role"], "content": r["content"]} for r in rows]


def append_pair(conn: sqlite3.Connection, sid: str,
                user: str, assistant: str) -> None:
    """Append a user/assistant turn; first user message becomes the title."""
    ts = time.strftime("%Y-%m-%dT%H:%M:%S")
    conn.execute(
        "INSERT INTO session_messages (session_id, role, content, ts) "
        "VALUES (?, 'user', ?, ?)", (sid, user, ts))
    conn.execute(
        "INSERT INTO session_messages (session_id, role, content, ts) "
        "VALUES (?, 'assistant', ?, ?)", (sid, assistant, ts))
    # Title materializes on the first turn (40-char snippet of user msg).
    conn.execute(
        "UPDATE sessions SET title = CASE WHEN title = '' THEN ? ELSE title END, "
        "updated_at = ? WHERE id = ?", (user[:40], ts, sid))
    conn.commit()


def delete_session(conn: sqlite3.Connection, sid: str) -> None:
    """Delete a session and its messages (explicit cascade)."""
    conn.execute("DELETE FROM session_messages WHERE session_id = ?", (sid,))
    conn.execute("DELETE FROM sessions WHERE id = ?", (sid,))
    conn.commit()
