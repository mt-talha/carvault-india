"""PostgreSQL session persistence for multi-turn car search conversations and shortlist."""

from __future__ import annotations

import json
import threading
import uuid
from datetime import datetime, timezone
from typing import Any

from backend.db import DbConnection

SESSION_SCHEMA = """
CREATE TABLE IF NOT EXISTS chat_sessions (
    session_id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    filters_json TEXT NOT NULL DEFAULT '{}',
    last_shown_refs_json TEXT NOT NULL DEFAULT '[]',
    shortlist_refs_json TEXT NOT NULL DEFAULT '[]'
);

CREATE TABLE IF NOT EXISTS chat_messages (
    id BIGSERIAL PRIMARY KEY,
    session_id TEXT NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    meta_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_chat_messages_sess ON chat_messages (session_id, id);

CREATE TABLE IF NOT EXISTS chat_history (
    id BIGSERIAL PRIMARY KEY,
    session_id TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    turn_id TEXT NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    candidates_json TEXT NOT NULL DEFAULT '[]',
    total_matches INTEGER,
    ambiguity_json TEXT NOT NULL DEFAULT '[]',
    questions_json TEXT NOT NULL DEFAULT '[]',
    suggestions_json TEXT NOT NULL DEFAULT '[]',
    filters_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_chat_history_sess ON chat_history (session_id, id);
CREATE INDEX IF NOT EXISTS idx_chat_history_created ON chat_history (created_at DESC);
"""


_INIT_LOCK = threading.Lock()
_INITIALIZED_SCHEMAS: set[tuple[str, str]] = set()


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def ensure_session_tables(conn: DbConnection) -> None:
    try:
        row = conn.execute("SELECT current_database(), current_schema()").fetchone()
        key = (str(row[0]), str(row[1])) if row else ("default", "public")
    except Exception:
        key = ("default", "public")
    with _INIT_LOCK:
        if key in _INITIALIZED_SCHEMAS:
            return
        conn.executescript(SESSION_SCHEMA)
        conn.commit()
        _INITIALIZED_SCHEMAS.add(key)


def get_or_create_session(conn: DbConnection, session_id: str | None = None) -> dict[str, Any]:
    ensure_session_tables(conn)
    sid = session_id or str(uuid.uuid4())
    row = conn.execute(
        "SELECT session_id, filters_json, last_shown_refs_json, shortlist_refs_json FROM chat_sessions WHERE session_id = ?",
        (sid,),
    ).fetchone()
    if row is None:
        now = _now_iso()
        conn.execute(
            "INSERT INTO chat_sessions (session_id, created_at, updated_at) VALUES (?, ?, ?)",
            (sid, now, now),
        )
        conn.commit()
        return {
            "session_id": sid,
            "filters": {},
            "last_shown_refs": [],
            "shortlist_refs": [],
        }
    return {
        "session_id": row["session_id"],
        "filters": json.loads(row["filters_json"] or "{}"),
        "last_shown_refs": json.loads(row["last_shown_refs_json"] or "[]"),
        "shortlist_refs": json.loads(row["shortlist_refs_json"] or "[]"),
    }


def save_session_state(
    conn: DbConnection,
    session_id: str,
    filters: dict[str, Any],
    last_shown_refs: list[str] | None = None,
    shortlist_refs: list[str] | None = None,
) -> None:
    ensure_session_tables(conn)
    now = _now_iso()
    filters_json = json.dumps(filters, ensure_ascii=False)
    shown_json = json.dumps(last_shown_refs, ensure_ascii=False) if last_shown_refs is not None else None
    shortlist_json = json.dumps(shortlist_refs, ensure_ascii=False) if shortlist_refs is not None else None
    conn.execute(
        """
        INSERT INTO chat_sessions (
            session_id, created_at, updated_at, filters_json, last_shown_refs_json, shortlist_refs_json
        ) VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT (session_id) DO UPDATE SET
            updated_at = excluded.updated_at,
            filters_json = excluded.filters_json,
            last_shown_refs_json = COALESCE(?, chat_sessions.last_shown_refs_json),
            shortlist_refs_json = COALESCE(?, chat_sessions.shortlist_refs_json)
        """,
        (
            session_id,
            now,
            now,
            filters_json,
            shown_json or "[]",
            shortlist_json or "[]",
            shown_json,
            shortlist_json,
        ),
    )
    conn.commit()


def append_message(
    conn: DbConnection,
    session_id: str,
    role: str,
    content: str,
    meta: dict[str, Any] | None = None,
) -> None:
    ensure_session_tables(conn)
    conn.execute(
        "INSERT INTO chat_messages (session_id, role, content, meta_json, created_at) VALUES (?, ?, ?, ?, ?)",
        (session_id, role, content, json.dumps(meta or {}, ensure_ascii=False), _now_iso()),
    )
    conn.commit()


def get_messages(conn: DbConnection, session_id: str, limit: int = 16) -> list[dict[str, Any]]:
    ensure_session_tables(conn)
    rows = conn.execute(
        "SELECT role, content, meta_json, created_at FROM chat_messages WHERE session_id = ? ORDER BY id DESC LIMIT ?",
        (session_id, limit),
    ).fetchall()
    return [
        {
            "role": r["role"],
            "content": r["content"],
            "meta": json.loads(r["meta_json"] or "{}"),
            "created_at": r["created_at"],
        }
        for r in reversed(rows)
    ]


def derive_history_title(conn: DbConnection, session_id: str, fallback_text: str) -> str:
    ensure_session_tables(conn)
    row = conn.execute(
        "SELECT title FROM chat_history WHERE session_id = ? AND title != '' ORDER BY id ASC LIMIT 1",
        (session_id,),
    ).fetchone()
    if row and row["title"]:
        return row["title"]
    clean = " ".join(fallback_text.strip().split())
    return (clean[:64] + "…") if len(clean) > 64 else (clean or "New Search")


def record_history_entry(
    conn: DbConnection,
    *,
    session_id: str,
    title: str,
    turn_id: str,
    role: str,
    content: str,
    candidates: list[dict[str, Any]] | None = None,
    total_matches: int | None = None,
    ambiguity: list[dict[str, Any]] | None = None,
    questions: list[dict[str, Any]] | None = None,
    suggestions: list[str] | None = None,
    filters: dict[str, Any] | None = None,
) -> None:
    ensure_session_tables(conn)
    conn.execute(
        """
        INSERT INTO chat_history (
            session_id, title, turn_id, role, content,
            candidates_json, total_matches, ambiguity_json,
            questions_json, suggestions_json, filters_json, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            session_id,
            title,
            turn_id,
            role,
            content,
            json.dumps(candidates or [], ensure_ascii=False),
            total_matches,
            json.dumps(ambiguity or [], ensure_ascii=False),
            json.dumps(questions or [], ensure_ascii=False),
            json.dumps(suggestions or [], ensure_ascii=False),
            json.dumps(filters or {}, ensure_ascii=False),
            _now_iso(),
        ),
    )
    conn.commit()


def list_chat_history(conn: DbConnection, limit: int = 30) -> list[dict[str, Any]]:
    ensure_session_tables(conn)
    rows = conn.execute(
        """
        WITH recent AS (
            SELECT session_id,
                   COUNT(*) AS turn_count,
                   MAX(created_at) AS updated_at,
                   MAX(id) AS max_id
            FROM chat_history
            GROUP BY session_id
            ORDER BY MAX(id) DESC
            LIMIT ?
        )
        SELECT
            r.session_id,
            COALESCE(t.title, '') AS title,
            r.turn_count,
            r.updated_at,
            last_h.content AS last_content,
            COALESCE(s.filters_json, last_h.filters_json) AS last_filters_json
        FROM recent r
        LEFT JOIN chat_sessions s ON s.session_id = r.session_id
        LEFT JOIN chat_history last_h ON last_h.id = r.max_id
        LEFT JOIN LATERAL (
            SELECT h4.title
            FROM chat_history h4
            WHERE h4.session_id = r.session_id AND h4.title != ''
            ORDER BY h4.id ASC
            LIMIT 1
        ) t ON TRUE
        ORDER BY r.max_id DESC
        """,
        (limit,),
    ).fetchall()
    return [
        {
            "session_id": r["session_id"],
            "title": r["title"] or "Car Search",
            "turn_count": r["turn_count"],
            "updated_at": r["updated_at"],
            "preview": " ".join((r["last_content"] or "").split())[:90],
            "filters": json.loads(r["last_filters_json"] or "{}"),
        }
        for r in rows
    ]


def get_chat_history_thread(conn: DbConnection, session_id: str) -> dict[str, Any] | None:
    ensure_session_tables(conn)
    rows = conn.execute(
        """
        SELECT title, turn_id, role, content, candidates_json, total_matches,
               ambiguity_json, questions_json, suggestions_json, filters_json, created_at
        FROM chat_history
        WHERE session_id = ?
        ORDER BY id ASC
        """,
        (session_id,),
    ).fetchall()
    if not rows:
        return None
    turns: list[dict[str, Any]] = []
    latest_filters: dict[str, Any] = {}
    for r in rows:
        latest_filters = json.loads(r["filters_json"] or "{}")
        turn: dict[str, Any] = {
            "id": r["turn_id"],
            "role": r["role"],
            "content": r["content"],
        }
        if latest_filters:
            turn["filters"] = latest_filters
        cands = json.loads(r["candidates_json"] or "[]")
        if cands:
            turn["candidates"] = cands
        if r["total_matches"] is not None:
            turn["totalMatches"] = r["total_matches"]
        amb = json.loads(r["ambiguity_json"] or "[]")
        if amb:
            turn["ambiguity"] = amb
        qs = json.loads(r["questions_json"] or "[]")
        if qs:
            turn["questions"] = qs
        sugs = json.loads(r["suggestions_json"] or "[]")
        if sugs:
            turn["suggestions"] = sugs
        turns.append(turn)
    sess_row = conn.execute(
        "SELECT filters_json FROM chat_sessions WHERE session_id = ?",
        (session_id,),
    ).fetchone()
    if sess_row and sess_row["filters_json"]:
        latest_filters = json.loads(sess_row["filters_json"] or "{}")
    return {
        "session_id": session_id,
        "title": rows[0]["title"] or "Car Search",
        "filters": latest_filters,
        "turns": turns,
    }


def delete_chat_history(conn: DbConnection, session_id: str) -> bool:
    ensure_session_tables(conn)
    c1 = conn.execute("DELETE FROM chat_history WHERE session_id = ?", (session_id,)).rowcount
    c2 = conn.execute("DELETE FROM chat_messages WHERE session_id = ?", (session_id,)).rowcount
    c3 = conn.execute("DELETE FROM chat_sessions WHERE session_id = ?", (session_id,)).rowcount
    conn.commit()
    return (c1 + c2 + c3) > 0


def _dedupe_refs(refs: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for raw in refs:
        clean = str(raw).strip()
        if clean and ":" in clean and clean not in seen:
            seen.add(clean)
            out.append(clean)
    return out[:40]


def get_shortlist(conn: DbConnection, session_id: str) -> list[str]:
    sess = get_or_create_session(conn, session_id)
    return _dedupe_refs(sess.get("shortlist_refs") or [])


def save_shortlist(conn: DbConnection, session_id: str, refs: list[str]) -> list[str]:
    sess = get_or_create_session(conn, session_id)
    cleaned = _dedupe_refs(refs)
    conn.execute(
        "UPDATE chat_sessions SET updated_at = ?, shortlist_refs_json = ? WHERE session_id = ?",
        (_now_iso(), json.dumps(cleaned, ensure_ascii=False), sess["session_id"]),
    )
    conn.commit()
    return cleaned


def toggle_shortlist(conn: DbConnection, session_id: str, ref: str) -> dict[str, Any]:
    clean = str(ref).strip()
    current = get_shortlist(conn, session_id)
    if clean in current:
        updated = [r for r in current if r != clean]
        saved = False
    else:
        updated = _dedupe_refs([clean, *current])
        saved = True
    save_shortlist(conn, session_id, updated)
    return {"shortlist_refs": updated, "saved": saved}
