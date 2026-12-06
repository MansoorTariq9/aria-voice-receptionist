import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.core.config import settings

DB_PATH: Path = settings.db_path
DATABASE_URL: str = settings.database_url

DEFAULT_SLOTS = [
    "09:00", "09:30", "10:00", "10:30", "11:00", "11:30",
    "13:00", "13:30", "14:00", "14:30", "15:00", "15:30", "16:00", "16:30",
]

_SPOKEN_DIGITS = {
    "zero": "0", "oh": "0", "one": "1", "two": "2", "three": "3", "four": "4",
    "five": "5", "six": "6", "seven": "7", "eight": "8", "nine": "9",
}
_EMAIL_RE = re.compile(r"^[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}$")


def _use_postgres() -> bool:
    return bool(DATABASE_URL)


def get_db_mode() -> str:
    return "neon_postgres" if _use_postgres() else "sqlite_local"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def normalize_email(raw: str) -> str:
    """Normalize spoken-transcript email strings like 'mansoor tariq nine at gmail dot com'."""
    s = raw.strip().lower()
    s = re.sub(r"\s+at\s+", "@", s)
    s = re.sub(r"\s+dot\s+", ".", s)
    for word, digit in _SPOKEN_DIGITS.items():
        s = re.sub(rf"\b{word}\b", digit, s)
    s = re.sub(r"\s+", "", s)
    return s


def is_valid_email(email: str) -> bool:
    return bool(_EMAIL_RE.match(email))


def _sql(query: str) -> str:
    """Translate SQLite '?' placeholders to Postgres '%s' when using Neon."""
    return query.replace("?", "%s") if _use_postgres() else query


@contextmanager
def get_conn():
    if _use_postgres():
        import psycopg
        from psycopg.rows import dict_row

        conn = psycopg.connect(DATABASE_URL, row_factory=dict_row)
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
    else:
        conn = sqlite3.connect(DB_PATH)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()


def init_db() -> None:
    """Initialize callers, meetings, and call_logs tables in Neon Postgres or SQLite."""
    if _use_postgres():
        with get_conn() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    CREATE TABLE IF NOT EXISTS callers (
                        id SERIAL PRIMARY KEY,
                        email TEXT UNIQUE NOT NULL,
                        name TEXT NOT NULL,
                        company TEXT DEFAULT '',
                        notes TEXT DEFAULT '',
                        updated_at TEXT NOT NULL
                    );
                    """
                )
                cur.execute(
                    """
                    CREATE TABLE IF NOT EXISTS meetings (
                        id SERIAL PRIMARY KEY,
                        caller_email TEXT NOT NULL,
                        caller_name TEXT NOT NULL,
                        title TEXT NOT NULL,
                        date TEXT NOT NULL,
                        time_slot TEXT NOT NULL,
                        status TEXT NOT NULL DEFAULT 'confirmed',
                        notes TEXT DEFAULT '',
                        google_event_id TEXT DEFAULT '',
                        meet_link TEXT DEFAULT '',
                        created_at TEXT NOT NULL
                    );
                    """
                )
                cur.execute(
                    """
                    CREATE TABLE IF NOT EXISTS call_logs (
                        id SERIAL PRIMARY KEY,
                        business_name TEXT NOT NULL,
                        caller_name TEXT DEFAULT '',
                        caller_email TEXT DEFAULT '',
                        intent TEXT DEFAULT '',
                        sentiment TEXT DEFAULT 'neutral',
                        lead_score INTEGER DEFAULT 0,
                        outcome TEXT DEFAULT '',
                        summary TEXT DEFAULT '',
                        next_action TEXT DEFAULT '',
                        created_at TEXT NOT NULL
                    );
                    """
                )
    else:
        with get_conn() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS callers (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    email TEXT UNIQUE NOT NULL,
                    name TEXT NOT NULL,
                    company TEXT DEFAULT '',
                    notes TEXT DEFAULT '',
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS meetings (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    caller_email TEXT NOT NULL,
                    caller_name TEXT NOT NULL,
                    title TEXT NOT NULL,
                    date TEXT NOT NULL,
                    time_slot TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'confirmed',
                    notes TEXT DEFAULT '',
                    google_event_id TEXT DEFAULT '',
                    meet_link TEXT DEFAULT '',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS call_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    business_name TEXT NOT NULL,
                    caller_name TEXT DEFAULT '',
                    caller_email TEXT DEFAULT '',
                    intent TEXT DEFAULT '',
                    sentiment TEXT DEFAULT 'neutral',
                    lead_score INTEGER DEFAULT 0,
                    outcome TEXT DEFAULT '',
                    summary TEXT DEFAULT '',
                    next_action TEXT DEFAULT '',
                    created_at TEXT NOT NULL
                );
                """
            )


def check_availability(date: str) -> Dict[str, Any]:
    """Return available and booked 30-min time slots for a given YYYY-MM-DD date."""
    with get_conn() as conn:
        rows = conn.execute(
            _sql("SELECT time_slot FROM meetings WHERE date = ? AND status = 'confirmed'"),
            (date,),
        ).fetchall()
    booked = {r["time_slot"] for r in rows}
    available = [s for s in DEFAULT_SLOTS if s not in booked]
    return {"date": date, "available_slots": available, "booked_slots": sorted(booked)}


def get_meeting(meeting_id: int) -> Optional[Dict[str, Any]]:
    with get_conn() as conn:
        row = conn.execute(_sql("SELECT * FROM meetings WHERE id = ?"), (meeting_id,)).fetchone()
    return dict(row) if row else None


def book_meeting(
    caller_email: str,
    caller_name: str,
    date: str,
    time_slot: str,
    title: str = "Discovery Call",
    notes: str = "",
    google_event_id: str = "",
    meet_link: str = "",
) -> Dict[str, Any]:
    """Book a meeting if the slot is available and upsert caller memory."""
    clean_email = normalize_email(caller_email)
    if not is_valid_email(clean_email):
        return {
            "ok": False,
            "error": f"Invalid email address '{caller_email}'. Ask the caller to spell out a valid email.",
        }
    if time_slot not in DEFAULT_SLOTS:
        return {
            "ok": False,
            "error": f"Invalid time_slot '{time_slot}'. Choose from 30-min slots: {', '.join(DEFAULT_SLOTS)}",
        }

    now = _utc_now()
    with get_conn() as conn:
        existing = conn.execute(
            _sql("SELECT id FROM meetings WHERE date = ? AND time_slot = ? AND status = 'confirmed'"),
            (date, time_slot),
        ).fetchone()
        if existing:
            return {"ok": False, "error": f"Slot {date} at {time_slot} is already booked."}

        conn.execute(
            _sql(
                """
                INSERT INTO callers (email, name, company, notes, updated_at)
                VALUES (?, ?, '', ?, ?)
                ON CONFLICT(email) DO UPDATE SET
                    name = excluded.name,
                    updated_at = excluded.updated_at
                """
            ),
            (clean_email, caller_name, notes, now),
        )

        if _use_postgres():
            row = conn.execute(
                """
                INSERT INTO meetings (caller_email, caller_name, title, date, time_slot, status, notes, google_event_id, meet_link, created_at)
                VALUES (%s, %s, %s, %s, %s, 'confirmed', %s, %s, %s, %s)
                RETURNING id
                """,
                (clean_email, caller_name, title, date, time_slot, notes, google_event_id, meet_link, now),
            ).fetchone()
            meeting_id = row["id"]
        else:
            cur = conn.execute(
                """
                INSERT INTO meetings (caller_email, caller_name, title, date, time_slot, status, notes, google_event_id, meet_link, created_at)
                VALUES (?, ?, ?, ?, ?, 'confirmed', ?, ?, ?, ?)
                """,
                (clean_email, caller_name, title, date, time_slot, notes, google_event_id, meet_link, now),
            )
            meeting_id = cur.lastrowid

    return {
        "ok": True,
        "meeting": {
            "id": meeting_id,
            "caller_email": clean_email,
            "caller_name": caller_name,
            "title": title,
            "date": date,
            "time_slot": time_slot,
            "status": "confirmed",
            "google_event_id": google_event_id,
            "meet_link": meet_link,
        },
    }


def reschedule_meeting(meeting_id: int, new_date: str, new_time_slot: str) -> Dict[str, Any]:
    """Reschedule an existing confirmed meeting to a new date and 30-min slot."""
    if new_time_slot not in DEFAULT_SLOTS:
        return {
            "ok": False,
            "error": f"Invalid time_slot '{new_time_slot}'. Choose from 30-min slots: {', '.join(DEFAULT_SLOTS)}",
        }

    with get_conn() as conn:
        current = conn.execute(
            _sql("SELECT * FROM meetings WHERE id = ? AND status = 'confirmed'"),
            (meeting_id,),
        ).fetchone()
        if not current:
            return {"ok": False, "error": f"No confirmed meeting found with id {meeting_id}."}

        conflict = conn.execute(
            _sql("SELECT id FROM meetings WHERE date = ? AND time_slot = ? AND status = 'confirmed' AND id != ?"),
            (new_date, new_time_slot, meeting_id),
        ).fetchone()
        if conflict:
            return {"ok": False, "error": f"Slot {new_date} at {new_time_slot} is already booked."}

        conn.execute(
            _sql("UPDATE meetings SET date = ?, time_slot = ? WHERE id = ?"),
            (new_date, new_time_slot, meeting_id),
        )
        updated = conn.execute(_sql("SELECT * FROM meetings WHERE id = ?"), (meeting_id,)).fetchone()

    return {"ok": True, "meeting": dict(updated)}


def cancel_meeting(meeting_id: int) -> Dict[str, Any]:
    """Cancel a confirmed meeting by ID and return its record (including google_event_id)."""
    with get_conn() as conn:
        row = conn.execute(
            _sql("SELECT * FROM meetings WHERE id = ? AND status = 'confirmed'"),
            (meeting_id,),
        ).fetchone()
        if not row:
            return {"ok": False, "error": f"No confirmed meeting found with id {meeting_id}."}
        conn.execute(_sql("UPDATE meetings SET status = 'cancelled' WHERE id = ?"), (meeting_id,))
    return {"ok": True, "cancelled_id": meeting_id, "meeting": dict(row)}


def lookup_caller(identifier: str) -> Dict[str, Any]:
    """Look up a returning caller by email or name, including their confirmed & past meetings."""
    raw = identifier.strip()
    norm_email = normalize_email(raw)
    q_raw = f"%{raw.lower()}%"
    q_email = f"%{norm_email}%"

    with get_conn() as conn:
        caller = conn.execute(
            _sql(
                "SELECT * FROM callers WHERE lower(email) LIKE ? OR lower(email) LIKE ? OR lower(name) LIKE ? LIMIT 1"
            ),
            (q_email, q_raw, q_raw),
        ).fetchone()
        if not caller:
            return {"found": False, "caller": None, "meetings": [], "confirmed_meetings": []}

        meetings = conn.execute(
            _sql("SELECT * FROM meetings WHERE lower(caller_email) = ? ORDER BY date ASC, time_slot ASC"),
            (caller["email"].lower(),),
        ).fetchall()

    all_meetings = [dict(m) for m in meetings]
    confirmed = [m for m in all_meetings if m.get("status") == "confirmed"]
    return {
        "found": True,
        "caller": dict(caller),
        "meetings": all_meetings,
        "confirmed_meetings": confirmed,
    }


def save_caller_note(
    caller_email: str,
    caller_name: str,
    company: str = "",
    note: str = "",
) -> Dict[str, Any]:
    """Save or update persistent memory/notes for a caller."""
    clean_email = normalize_email(caller_email)
    now = _utc_now()
    with get_conn() as conn:
        conn.execute(
            _sql(
                """
                INSERT INTO callers (email, name, company, notes, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(email) DO UPDATE SET
                    name = COALESCE(NULLIF(excluded.name, ''), callers.name),
                    company = COALESCE(NULLIF(excluded.company, ''), callers.company),
                    notes = CASE
                        WHEN callers.notes = '' THEN excluded.notes
                        WHEN excluded.notes = '' THEN callers.notes
                        ELSE callers.notes || ' | ' || excluded.notes
                    END,
                    updated_at = excluded.updated_at
                """
            ),
            (clean_email, caller_name, company, note, now),
        )
    return {"ok": True, "caller_email": clean_email}


def save_call_log(summary: Dict[str, Any]) -> None:
    """Persist structured post-call CRM summary to call_logs."""
    now = _utc_now()
    with get_conn() as conn:
        conn.execute(
            _sql(
                """
                INSERT INTO call_logs
                (business_name, caller_name, caller_email, intent, sentiment, lead_score, outcome, summary, next_action, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """
            ),
            (
                summary.get("business_name", ""),
                str(summary.get("caller_name") or ""),
                str(summary.get("caller_email") or ""),
                str(summary.get("intent") or ""),
                str(summary.get("sentiment") or "neutral"),
                int(summary.get("lead_score") or 0),
                str(summary.get("outcome") or ""),
                str(summary.get("summary") or ""),
                str(summary.get("next_action") or ""),
                now,
            ),
        )


def list_meetings() -> List[Dict[str, Any]]:
    """List all meetings ordered by date and time."""
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM meetings ORDER BY date ASC, time_slot ASC").fetchall()
    return [dict(r) for r in rows]


def list_call_logs(limit: int = 20) -> List[Dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            _sql("SELECT * FROM call_logs ORDER BY id DESC LIMIT ?"), (limit,)
        ).fetchall()
    return [dict(r) for r in rows]
