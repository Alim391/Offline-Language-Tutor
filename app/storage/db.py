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

    def close(self) -> None:
        self.conn.close()