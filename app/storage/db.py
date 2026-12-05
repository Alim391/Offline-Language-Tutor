import sqlite3
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    language TEXT NOT NULL,
    level TEXT NOT NULL,
    explain_language TEXT NOT NULL,
    started_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER NOT NULL REFERENCES sessions(id),
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS mistakes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER NOT NULL REFERENCES sessions(id),
    original TEXT NOT NULL,
    corrected TEXT NOT NULL,
    explanation TEXT,
    created_at TEXT NOT NULL
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Database:
    def __init__(self, path: str) -> None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(path)
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.executescript(SCHEMA)
        self._migrate()

    def _migrate(self) -> None:
        """Add columns that older databases do not have yet (existing data is kept)."""
        columns = {row[1] for row in self.conn.execute("PRAGMA table_info(sessions)")}
        if "summary" not in columns:
            with self.conn:
                self.conn.execute("ALTER TABLE sessions ADD COLUMN summary TEXT")

    def create_session(self, language: str, level: str, explain_language: str) -> int:
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO sessions (language, level, explain_language, started_at) "
                "VALUES (?, ?, ?, ?)",
                (language, level, explain_language, _now()),
            )
        return cur.lastrowid

    def add_message(self, session_id: int, role: str, content: str) -> None:
        with self.conn:
            self.conn.execute(
                "INSERT INTO messages (session_id, role, content, created_at) "
                "VALUES (?, ?, ?, ?)",
                (session_id, role, content, _now()),
            )

    def add_mistake(
        self, session_id: int, original: str, corrected: str, explanation: str | None = None
    ) -> None:
        with self.conn:
            self.conn.execute(
                "INSERT INTO mistakes (session_id, original, corrected, explanation, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (session_id, original, corrected, explanation, _now()),
            )

    # ---- memory: reading the past -------------------------------------------------

    def pending_summaries(self, language: str) -> list[tuple[int, str, int]]:
        """Sessions in this language that have no summary yet: (id, level, message count), newest first."""
        return self.conn.execute(
            "SELECT s.id, s.level, COUNT(m.id) FROM sessions s "
            "LEFT JOIN messages m ON m.session_id = s.id "
            "WHERE s.language = ? AND s.summary IS NULL "
            "GROUP BY s.id ORDER BY s.id DESC",
            (language,),
        ).fetchall()

    def get_transcript(self, session_id: int) -> list[tuple[str, str]]:
        """All messages of one session as (role, content), oldest first."""
        return self.conn.execute(
            "SELECT role, content FROM messages WHERE session_id = ? ORDER BY id",
            (session_id,),
        ).fetchall()

    def set_summary(self, session_id: int, summary: str) -> None:
        """Store the summary. An empty string means "nothing worth summarizing"."""
        with self.conn:
            self.conn.execute(
                "UPDATE sessions SET summary = ? WHERE id = ?", (summary, session_id)
            )

    def recent_summaries(self, language: str, limit: int) -> list[tuple[int, str, str, str]]:
        """Newest summaries: (session id, started_at, level, summary), oldest of them first."""
        rows = self.conn.execute(
            "SELECT id, started_at, level, summary FROM sessions "
            "WHERE language = ? AND summary IS NOT NULL AND summary <> '' "
            "ORDER BY id DESC LIMIT ?",
            (language, limit),
        ).fetchall()
        return rows[::-1]

    def recent_mistakes(self, language: str, limit: int) -> list[tuple[str, str]]:
        """Newest mistakes in this language: (what the student wrote, corrected form)."""
        return self.conn.execute(
            "SELECT m.original, m.corrected FROM mistakes m "
            "JOIN sessions s ON s.id = m.session_id "
            "WHERE s.language = ? ORDER BY m.id DESC LIMIT ?",
            (language, limit),
        ).fetchall()

    def last_messages(self, language: str, limit: int) -> list[tuple[str, str]]:
        """The end of the newest lesson in this language that has a student message."""
        row = self.conn.execute(
            "SELECT s.id FROM sessions s WHERE s.language = ? AND EXISTS "
            "(SELECT 1 FROM messages m WHERE m.session_id = s.id AND m.role = 'user') "
            "ORDER BY s.id DESC LIMIT 1",
            (language,),
        ).fetchone()
        if row is None:
            return []
        rows = self.conn.execute(
            "SELECT role, content FROM messages WHERE session_id = ? "
            "ORDER BY id DESC LIMIT ?",
            (row[0], limit),
        ).fetchall()
        return rows[::-1]

    def list_sessions(self, limit: int) -> list[tuple[int, str, str, str, int, str | None]]:
        """Newest sessions: (id, started_at, language, level, message count, summary)."""
        return self.conn.execute(
            "SELECT s.id, s.started_at, s.language, s.level, COUNT(m.id), s.summary "
            "FROM sessions s LEFT JOIN messages m ON m.session_id = s.id "
            "GROUP BY s.id ORDER BY s.id DESC LIMIT ?",
            (limit,),
        ).fetchall()

    def close(self) -> None:
        self.conn.close()