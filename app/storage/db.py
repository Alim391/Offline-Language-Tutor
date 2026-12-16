import sqlite3
from datetime import datetime, timedelta, timezone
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

CREATE TABLE IF NOT EXISTS words (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    language TEXT NOT NULL,
    word TEXT NOT NULL,
    translation TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT '',
    example TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL,
    successes INTEGER NOT NULL DEFAULT 0,
    seen INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    last_seen_at TEXT,
    due_at TEXT NOT NULL,
    UNIQUE (language, word)
);

CREATE TABLE IF NOT EXISTS answer_ratings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    message_id INTEGER NOT NULL UNIQUE,     -- no foreign key: the rating outlives the text
    session_id INTEGER NOT NULL REFERENCES sessions(id),
    level TEXT,
    level_num INTEGER,
    had_mistake INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Database:
    def __init__(self, path: str) -> None:
        self.path = path
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        # several threads (lesson, ratings, the web page) open their own connections
        self.conn = sqlite3.connect(path, timeout=15)
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.executescript(SCHEMA)
        self._migrate()

    def _migrate(self) -> None:
        """Add columns that older databases do not have yet (existing data is kept)."""
        columns = {row[1] for row in self.conn.execute("PRAGMA table_info(sessions)")}
        if "summary" not in columns:
            with self.conn:
                self.conn.execute("ALTER TABLE sessions ADD COLUMN summary TEXT")
        # Older databases tied each rating to its message, so deleting a message would
        # have been refused (or lost progress). The table is rebuilt without that link.
        links = [row[2] for row in self.conn.execute("PRAGMA foreign_key_list(answer_ratings)")]
        if "messages" in links:
            self.conn.execute("PRAGMA foreign_keys = OFF")
            with self.conn:
                self.conn.executescript(
                    "ALTER TABLE answer_ratings RENAME TO answer_ratings_old;"
                    "CREATE TABLE answer_ratings ("
                    " id INTEGER PRIMARY KEY AUTOINCREMENT, message_id INTEGER NOT NULL UNIQUE,"
                    " session_id INTEGER NOT NULL REFERENCES sessions(id), level TEXT, level_num INTEGER,"
                    " had_mistake INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL);"
                    "INSERT INTO answer_ratings SELECT id, message_id, session_id, level, level_num,"
                    " had_mistake, created_at FROM answer_ratings_old;"
                    "DROP TABLE answer_ratings_old;"
                )
            self.conn.execute("PRAGMA foreign_keys = ON")
        # A deleted message must not be rated again: remember which ones were removed.
        self.conn.execute(
            "CREATE TABLE IF NOT EXISTS deleted_messages (message_id INTEGER PRIMARY KEY)"
        )

    def create_session(self, language: str, level: str, explain_language: str) -> int:
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO sessions (language, level, explain_language, started_at) "
                "VALUES (?, ?, ?, ?)",
                (language, level, explain_language, _now()),
            )
        return cur.lastrowid

    def add_message(self, session_id: int, role: str, content: str) -> int:
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO messages (session_id, role, content, created_at) "
                "VALUES (?, ?, ?, ?)",
                (session_id, role, content, _now()),
            )
        return cur.lastrowid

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

    def get_transcript_with_ids(self, session_id: int) -> list[tuple[int, str, str]]:
        return self.conn.execute(
            "SELECT id, role, content FROM messages WHERE session_id = ? ORDER BY id", (session_id,)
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

    def get_session(self, session_id: int) -> tuple[int, str, str, str, str, str | None] | None:
        """(id, started_at, language, level, explain_language, summary) or None."""
        return self.conn.execute(
            "SELECT id, started_at, language, level, explain_language, summary "
            "FROM sessions WHERE id = ?",
            (session_id,),
        ).fetchone()

    def list_sessions(self, limit: int) -> list[tuple[int, str, str, str, int, str | None]]:
        """Newest sessions: (id, started_at, language, level, message count, summary)."""
        return self.conn.execute(
            "SELECT s.id, s.started_at, s.language, s.level, COUNT(m.id), s.summary "
            "FROM sessions s LEFT JOIN messages m ON m.session_id = s.id "
            "GROUP BY s.id ORDER BY s.id DESC LIMIT ?",
            (limit,),
        ).fetchall()

    # ---- level ratings of the student's answers -----------------------------------

    def add_assessment(
        self,
        message_id: int,
        session_id: int,
        level: str | None,
        level_num: int | None,
        had_mistake: bool,
    ) -> None:
        """Store the rating of one answer. level None means "could not be rated"."""
        with self.conn:
            self.conn.execute(
                "INSERT OR IGNORE INTO answer_ratings "
                "(message_id, session_id, level, level_num, had_mistake, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (message_id, session_id, level, level_num, int(had_mistake), _now()),
            )

    def unrated_student_messages(
        self, language: str, limit: int
    ) -> list[tuple[int, int, str, bool, str]]:
        """Student messages without a rating, oldest first:
        (message id, session id, text, had a correction, the tutor message before it)."""
        rows = self.conn.execute(
            "SELECT m.id, m.session_id, m.content, "
            "EXISTS (SELECT 1 FROM mistakes x WHERE x.session_id = m.session_id "
            "        AND x.original = m.content), "
            "COALESCE((SELECT p.content FROM messages p WHERE p.session_id = m.session_id "
            "          AND p.id < m.id AND p.role = 'assistant' ORDER BY p.id DESC LIMIT 1), '') "
            "FROM messages m JOIN sessions s ON s.id = m.session_id "
            "WHERE s.language = ? AND m.role = 'user' "
            "AND NOT EXISTS (SELECT 1 FROM answer_ratings a WHERE a.message_id = m.id) "
            "AND NOT EXISTS (SELECT 1 FROM deleted_messages d WHERE d.message_id = m.id) "
            "ORDER BY m.id LIMIT ?",
            (language, limit),
        ).fetchall()
        return [(i, sid, text, bool(mistake), ctx) for i, sid, text, mistake, ctx in rows]

    def rated_answers(self, language: str) -> list[tuple[int, str, int, bool]]:
        """All rated answers in this language, oldest first:
        (session id, session date, level 1..6, had a correction)."""
        rows = self.conn.execute(
            "SELECT a.session_id, s.started_at, a.level_num, a.had_mistake "
            "FROM answer_ratings a JOIN sessions s ON s.id = a.session_id "
            "WHERE s.language = ? AND a.level_num IS NOT NULL ORDER BY a.id",
            (language,),
        ).fetchall()
        return [(sid, started[:10], num, bool(mistake)) for sid, started, num, mistake in rows]

    # ---- vocabulary ------------------------------------------------------------------

    def find_word(self, language: str, word: str) -> tuple | None:
        return self.conn.execute(
            "SELECT id, successes FROM words WHERE language = ? AND lower(word) = lower(?)",
            (language, word),
        ).fetchone()

    def add_word(
        self, language: str, word: str, translation: str, note: str, example: str, source: str, due_at: str
    ) -> int | None:
        """Add a word; returns its id, or None if it was already in the dictionary."""
        if self.find_word(language, word) is not None:
            return None
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO words (language, word, translation, note, example, source, created_at, due_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (language, word, translation, note, example, source, _now(), due_at),
            )
        return cur.lastrowid

    def update_word(self, word_id: int, **fields) -> None:
        allowed = {"translation", "note", "example", "successes", "seen", "last_seen_at", "due_at"}
        fields = {k: v for k, v in fields.items() if k in allowed}
        if not fields:
            return
        sets = ", ".join(f"{k} = ?" for k in fields)
        with self.conn:
            self.conn.execute(f"UPDATE words SET {sets} WHERE id = ?", (*fields.values(), word_id))

    def delete_word(self, word_id: int) -> bool:
        with self.conn:
            return self.conn.execute("DELETE FROM words WHERE id = ?", (word_id,)).rowcount > 0

    def list_words(self, language: str | None = None) -> list[dict]:
        sql = ("SELECT id, language, word, translation, note, example, source, successes, seen, "
               "created_at, last_seen_at, due_at FROM words")
        args: tuple = ()
        if language:
            sql += " WHERE language = ?"
            args = (language,)
        sql += " ORDER BY id DESC"
        cols = ["id", "language", "word", "translation", "note", "example", "source", "successes",
                "seen", "created_at", "last_seen_at", "due_at"]
        return [dict(zip(cols, row)) for row in self.conn.execute(sql, args)]

    # ---- deleting history (progress and dictionary are never touched) ---------------
    #
    # Only the texts of messages and, if asked, the notes about lessons are removed.
    # Ratings (progress), mistakes and words live in their own tables and stay.

    def _forget(self, message_ids: list[int]) -> int:
        if not message_ids:
            return 0
        with self.conn:
            self.conn.executemany(
                "INSERT OR IGNORE INTO deleted_messages (message_id) VALUES (?)",
                [(i,) for i in message_ids],
            )
            marks = ",".join("?" * len(message_ids))
            return self.conn.execute(f"DELETE FROM messages WHERE id IN ({marks})", message_ids).rowcount

    def delete_message(self, message_id: int) -> bool:
        return self._forget([message_id]) > 0

    def delete_lesson(self, session_id: int, notes: bool = False) -> int:
        """Remove the conversation of one lesson. notes=True also removes its summary,
        so the tutor no longer remembers it."""
        ids = [r[0] for r in self.conn.execute("SELECT id FROM messages WHERE session_id = ?", (session_id,))]
        count = self._forget(ids)
        if notes:
            self.set_summary(session_id, "")
        return count

    def clear_history(
        self, language: str | None = None, notes: bool = False, keep_session: int | None = None
    ) -> int:
        """Remove conversations of all lessons (of one language, or of all)."""
        sql = "SELECT id FROM sessions"
        args: tuple = ()
        if language:
            sql += " WHERE language = ?"
            args = (language,)
        count = 0
        for (sid,) in self.conn.execute(sql, args).fetchall():
            if sid != keep_session:
                count += self.delete_lesson(sid, notes)
        return count

    def cleanup_old(self, keep_lessons: int | None = None, keep_days: int | None = None,
                    keep_session: int | None = None) -> int:
        """Automatic cleanup: conversations of older lessons go, notes stay."""
        rows = self.conn.execute(
            "SELECT s.id, s.started_at FROM sessions s WHERE EXISTS "
            "(SELECT 1 FROM messages m WHERE m.session_id = s.id) ORDER BY s.id DESC"
        ).fetchall()
        old = []
        if keep_lessons is not None:
            old += [sid for sid, _ in rows[keep_lessons:]]
        if keep_days is not None:
            limit = (datetime.now(timezone.utc) - timedelta(days=keep_days)).isoformat(timespec="seconds")
            old += [sid for sid, started in rows if started < limit]
        count = 0
        for sid in set(old):
            if sid != keep_session and not self._summary_pending(sid):
                count += self.delete_lesson(sid, notes=False)
        return count

    def _summary_pending(self, session_id: int) -> bool:
        """A lesson whose note is not written yet keeps its text until the note exists."""
        row = self.conn.execute("SELECT summary FROM sessions WHERE id = ?", (session_id,)).fetchone()
        return row is not None and row[0] is None

    def close(self) -> None:
        self.conn.close()