"""Progress of the student, calculated from the rated answers (no model involved).

Every answer of the student is rated on the CEFR scale (A1=1 ... C2=6) by the
evaluator in the background. The rating of an answer is independent of the level
the student chose at the start, so the estimate can differ from it.

Progress = the average level of the newest answers compared with the average
level of the first answers, plus how the share of answers with mistakes changed.
"""
from dataclasses import dataclass

from app.storage.db import Database

LEVELS = ["A1", "A2", "B1", "B2", "C1", "C2"]
WINDOW = 10        # how many answers make the "now" and the "at the start" groups
MIN_ANSWERS = 6    # fewer rated answers than this: no estimate yet
TREND_STEP = 0.3   # smaller changes are reported as "about the same"
LESSONS_SHOWN = 5

PROGRESS_HINTS = (
    # Russian
    "уровень", "уровня", "уровне", "прогресс", "как я продвигаюсь", "как у меня дела с",
    "оцени мо", "оцените мо", "насколько хорошо я",
    # English
    "my level", "what level", "which level", "my progress", "how am i doing",
    "how well am i", "how good am i", "rate my",
    # Spanish
    "mi nivel", "qué nivel", "que nivel", "mi progreso", "cómo voy", "como voy",
    "evalúa mi", "evalua mi",
    # French
    "mon niveau", "quel niveau", "mes progrès", "mes progres",
    # Chinese
    "我的水平", "什么水平", "我的进步",
    # Hindi
    "मेरा स्तर", "मेरा लेवल", "मेरी प्रगति",
    # Arabic
    "مستواي", "مستوايا", "تقدمي",
    # Bengali
    "আমার স্তর", "আমার লেভেল", "আমার অগ্রগতি",
    # Portuguese
    "meu nível", "meu nivel", "qual nível", "meu progresso",
    # Indonesian
    "level saya", "tingkat saya", "kemajuan saya",
)


def is_progress_question(text: str) -> bool:
    lowered = text.lower()
    return any(hint in lowered for hint in PROGRESS_HINTS)


def level_label(value: float) -> str:
    return LEVELS[min(len(LEVELS), max(1, round(value))) - 1]


@dataclass(frozen=True)
class Progress:
    count: int
    window: int
    baseline: float
    current: float
    mistakes_before: float   # share of answers with a correction, first group
    mistakes_now: float      # same for the newest group
    lessons: list[tuple[str, int, float]]   # (date, answers, average level)

    @property
    def change(self) -> float:
        return self.current - self.baseline


def _mean(values) -> float:
    values = list(values)
    return sum(values) / len(values)


def compute_progress(rows: list[tuple[int, str, int, bool]]) -> Progress | None:
    """rows: (session id, date, level 1..6, had mistake), oldest first."""
    if len(rows) < MIN_ANSWERS:
        return None
    window = min(WINDOW, len(rows) // 2)
    first, last = rows[:window], rows[-window:]

    lessons: dict[int, list] = {}
    for session_id, date, level, _mistake in rows:
        lessons.setdefault(session_id, [date, []])[1].append(level)
    summary = [(date, len(levels), _mean(levels)) for date, levels in lessons.values()]

    return Progress(
        count=len(rows),
        window=window,
        baseline=_mean(r[2] for r in first),
        current=_mean(r[2] for r in last),
        mistakes_before=_mean(1.0 if r[3] else 0.0 for r in first),
        mistakes_now=_mean(1.0 if r[3] else 0.0 for r in last),
        lessons=summary[-LESSONS_SHOWN:],
    )


def _trend(change: float) -> str:
    if change >= TREND_STEP:
        return "up"
    if change <= -TREND_STEP:
        return "down"
    return "about the same"


def build_report(db: Database, language: str, chosen_level: str | None = None) -> str:
    rows = db.rated_answers(language)
    progress = compute_progress(rows)
    if progress is None:
        return (
            f"Not enough rated answers in {language} yet ({len(rows)} of {MIN_ANSWERS} needed). "
            "Answers are rated quietly in the background while you talk."
        )
    lines = [
        f"Estimated level now (average of your last {progress.window} answers): "
        f"{level_label(progress.current)} ({progress.current:.1f} of 6)",
        f"At the start (your first {progress.window} answers): "
        f"{level_label(progress.baseline)} ({progress.baseline:.1f} of 6)",
        f"Change: {progress.change:+.1f}, trend: {_trend(progress.change)}",
        f"Answers that needed a correction: {progress.mistakes_before:.0%} at the start, "
        f"{progress.mistakes_now:.0%} now",
        f"Rated answers in total: {progress.count}",
        "By lesson: "
        + "; ".join(f"{date}: {level_label(avg)} ({avg:.1f}, {n} answers)" for date, n, avg in progress.lessons),
    ]
    if chosen_level:
        lines.append(f"Level the student chose for this lesson: {chosen_level} (for reference only)")
    return "\n".join(lines)


def progress_note(
    db: Database, language: str, chosen_level: str | None, explain_language: str
) -> str:
    """Extra system message for the one reply that answers a question about progress."""
    return (
        "PROGRESS DATA (the student just asked about their level or progress; "
        "this is the only moment to talk about it):\n"
        f"{build_report(db, language, chosen_level)}\n"
        f"Answer in {explain_language}, in two or three short sentences, using only these "
        "numbers. Say that the levels are rough estimates made by a small local model, not an "
        "official test. Do not invent numbers or lessons. If there is too little data, say so "
        "and encourage the student to keep practising."
    )

def lesson_series(rows: list[tuple[int, str, int, bool]], limit: int = 20) -> list[dict]:
    """Average level and share of answers with mistakes for each lesson (for the chart)."""
    lessons: dict[int, dict] = {}
    for session_id, date, level, mistake in rows:
        item = lessons.setdefault(session_id, {"date": date, "levels": [], "mistakes": 0})
        item["levels"].append(level)
        item["mistakes"] += 1 if mistake else 0
    out = []
    for item in list(lessons.values())[-limit:]:
        n = len(item["levels"])
        avg = _mean(item["levels"])
        out.append({"date": item["date"], "answers": n, "level": round(avg, 2),
                    "label": level_label(avg), "mistakes": round(item["mistakes"] / n, 3)})
    return out


def progress_data(db: Database, language: str, mistakes_shown: int = 6) -> dict:
    """The same numbers as build_report(), as a dict for the web page."""
    rows = db.rated_answers(language)
    progress = compute_progress(rows)
    from app.core.vocabulary import counts

    data: dict = {
        "language": language,
        "series": lesson_series(rows),
        "words": counts(db, language),
        "rated": len(rows),
        "needed": MIN_ANSWERS,
        "ready": progress is not None,
        "mistakes": [
            {"original": original, "corrected": corrected}
            for original, corrected in db.recent_mistakes(language, mistakes_shown)
        ],
    }
    if progress is None:
        return data
    data.update(
        {
            "window": progress.window,
            "current": round(progress.current, 2),
            "current_label": level_label(progress.current),
            "baseline": round(progress.baseline, 2),
            "baseline_label": level_label(progress.baseline),
            "change": round(progress.change, 2),
            "trend": _trend(progress.change),
            "mistakes_before": round(progress.mistakes_before, 3),
            "mistakes_now": round(progress.mistakes_now, 3),
            "lessons": [
                {"date": date, "answers": n, "level": round(avg, 2), "label": level_label(avg)}
                for date, n, avg in progress.lessons
            ],
        }
    )
    return data
