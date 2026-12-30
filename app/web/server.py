"""Web interface of the tutor: a local server + a page in the browser.

Run from the project root:   python -m app.web.server     (or: python -m app.launcher)
Open:                        http://localhost:8000

The browser records the microphone and detects the end of a phrase (hands-free).
The server does everything else with the existing code: Whisper, the local LLM,
memory, ratings and Piper. Everything stays on this computer.
"""
import asyncio
import base64
import json
import os
import queue
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import numpy as np
from fastapi import FastAPI, HTTPException, Request, WebSocket
from fastapi.responses import FileResponse

from app.config import (
    CORRECTION_INTROS,
    DB_PATH,
    DEFAULT_EXPLAIN_LANGUAGE,
    DEFAULT_LANGUAGE,
    DEFAULT_LEVEL,
    EXIT_COMMANDS,
    HOST,
    LANGUAGES,
    LEVELS,
    LLM_THINK,
    STT_KEEP_MISTAKES,
    MODEL,
    NUM_CTX,
    PIPER_VOICES,
    PORT,
    PROJECT_ROOT,
    SILENCE_SECONDS,
    SPEAK_CORRECTION,
    SPEAK_EXPLANATION,
    SPEAK_REPLIES,
    TEMPERATURE,
    VOICE_SPEED,
    VOICE_SPEEDS,
    WHISPER_MODEL,
    LANGUAGE_CODES,
)
from app.core.commands import is_exit_phrase
from app.core.evaluator import BACKFILL_LIMIT, Evaluator, wait_for_ratings
from app.core.memory import format_history, lesson_memory, summarize_pending
from app.core.progress import build_report, progress_data
from app import app_settings, updater
from app.core import vocabulary
from app.core.session import TutorSession
from app.llm.base import BaseLLM, LLMError
from app.llm.ollama_client import OllamaLLM
from app.speech.base import STTError
from app.speech.faster_whisper_stt import FasterWhisperSTT
from app.speech.streaming import SentenceSplitter, plan_sentence, split_by_language
from app.prompts import keep_mistakes_prompts
from app.storage.db import Database
from app.web.tts_wav import PiperWav

STATIC = Path(__file__).parent / "static"

# SQLite connections belong to one thread, and the lesson is strictly sequential
# (listen -> think -> speak), so all lesson work runs in ONE worker thread.
executor = ThreadPoolExecutor(max_workers=1)
stt = FasterWhisperSTT(
    WHISPER_MODEL, LANGUAGE_CODES, keep_mistakes_prompts() if STT_KEEP_MISTAKES else None
)
_state = {"active": False, "stt_ready": False, "stt_error": "", "warming": False, "lesson": None}


def make_llm() -> BaseLLM:
    """The chat model. TUTOR_FAKE_LLM=1 gives a canned tutor, for trying the page without Ollama."""
    if os.environ.get("TUTOR_FAKE_LLM"):
        from app.llm.fake import FakeTutorLLM

        return FakeTutorLLM()
    return OllamaLLM(MODEL, TEMPERATURE, NUM_CTX, think=LLM_THINK)


def warm_up_model() -> None:
    """Load the language model into memory (no answer is generated). Ollama keeps it
    loaded for an hour, so the first reply of a lesson does not wait for the disk."""
    if os.environ.get("TUTOR_FAKE_LLM"):
        import time

        time.sleep(float(os.environ.get("TUTOR_FAKE_WARMUP", "0")))   # to see the loading screen
        return
    _state["warming"] = True
    try:
        import ollama

        ollama.generate(model=MODEL, prompt="", keep_alive="1h")
    except Exception:
        pass   # the lesson shows a clear error later if Ollama is not there
    finally:
        _state["warming"] = False


def _speed(value) -> float:
    """One of VOICE_SPEEDS (0.5 ... 2); anything else becomes the nearest of them."""
    try:
        value = float(value)
    except (TypeError, ValueError):
        return 1.0
    return min(VOICE_SPEEDS, key=lambda s: abs(s - value))


def voice_available(language: str) -> bool:
    path = PIPER_VOICES.get(language)
    return path is not None and (PROJECT_ROOT / path).exists()


class Lesson:
    """State of one open browser page. Methods run in the worker thread
    (except interrupt() and apply_settings(), which only set flags)."""

    def __init__(self, loop: asyncio.AbstractEventLoop, out: asyncio.Queue) -> None:
        self.loop = loop
        self.out = out
        self.closed = False
        self.session: TutorSession | None = None
        self.db: Database | None = None
        self.evaluator: Evaluator | None = None
        self.tts: PiperWav | None = None
        self.tts_q: queue.Queue = queue.Queue()
        self.tts_thread: threading.Thread | None = None
        self.language = DEFAULT_LANGUAGE
        self.level = DEFAULT_LEVEL
        self.explain = DEFAULT_EXPLAIN_LANGUAGE
        self.settings = {
            "speak": SPEAK_REPLIES,
            "speak_correction": SPEAK_CORRECTION,
            "speak_explanation": SPEAK_EXPLANATION,
            "speed": VOICE_SPEED,
        }
        self.turn = 0
        self.cancelled_turn = -1
        self._question = False
        self._command = False
        self._last_part: str | None = None

    # ---- output to the browser ----------------------------------------------------

    def emit(self, event: dict) -> None:
        if not self.closed:
            self.loop.call_soon_threadsafe(self.out.put_nowait, event)

    def _plan_speech(self, pairs: list[tuple[str, str]]) -> None:
        """Same rules as the console (plan_sentence): which piece is said in which voice."""
        if not self.settings["speak"]:
            return
        intro = CORRECTION_INTROS.get(self.explain)
        for part, sentence in pairs:
            if self._command:   # "added to your dictionary": the explanation voice, the word in its own
                self.tts_q.put(("say", self.turn, split_by_language(sentence, self.language, self.explain)))
                continue
            if self._question and part in ("correction", "explanation"):
                continue   # a question is never corrected, even if the model tried
            for utterance in plan_sentence(
                part, sentence, self._last_part, self.language, self.explain,
                self.settings["speak_correction"], self.settings["speak_explanation"], intro,
            ):
                self.tts_q.put(("say", self.turn, utterance))
            self._last_part = part

    def _tts_loop(self) -> None:
        """Synthesizes sentences in order; events queued behind them stay in order too."""
        while True:
            item = self.tts_q.get()
            if item is None:
                return
            if item[0] == "event":
                self.emit(item[1])
                continue
            _kind, turn, pieces = item
            if turn <= self.cancelled_turn or self.closed:
                continue   # the student interrupted this reply
            audio = None
            if self.tts is not None:
                self.tts.speed = self.settings["speed"]   # a new speed applies from the next phrase
                try:
                    if len(pieces) == 1:
                        wav = self.tts.synth_wav(*pieces[0])
                    else:
                        wav = self.tts.synth_mixed_wav(pieces)
                    if wav:
                        audio = base64.b64encode(wav).decode("ascii")
                except Exception:
                    audio = None   # the browser falls back to its own voice
            if turn <= self.cancelled_turn:
                continue
            text = " ".join(t for t, _l in pieces)
            main = max(pieces, key=lambda p: len(p[0]))[1]
            self.emit(
                {
                    "type": "speech",
                    "turn": turn,
                    "text": text,
                    "lang": LANGUAGES.get(main, {}).get("bcp47", "en-US"),
                    "audio": audio,
                }
            )

    # ---- commands from the browser -------------------------------------------------

    def apply_settings(self, data: dict) -> None:
        for key in self.settings:
            if key not in data:
                continue
            if key == "speed":
                self.settings["speed"] = _speed(data["speed"])
            else:
                self.settings[key] = bool(data[key])

    def interrupt(self) -> None:
        """Stop the current reply: no more text, no more voice for this turn."""
        self.cancelled_turn = self.turn

    def _progress(self, stage: str, percent: int, text: str) -> None:
        self.emit({"type": "progress", "stage": stage, "percent": percent, "text": text})

    def start(self, language: str, level: str, explain: str) -> None:
        self.language = language if language in LANGUAGES else DEFAULT_LANGUAGE
        self.level = level if level in LEVELS else DEFAULT_LEVEL
        self.explain = explain if explain in LANGUAGES else DEFAULT_EXPLAIN_LANGUAGE

        self._progress("data", 5, "Открываю ваши уроки и словарь")
        self.db = Database(DB_PATH)
        llm = make_llm()

        self._progress("model", 12, "Загружаю языковую модель в память")
        warm_up_model()   # the longest step the first time: the model is read from disk

        self._progress("speech", 60, "Готовлю распознавание речи")
        self._progress("voices", 66, "Готовлю голоса")
        self.tts = PiperWav(PIPER_VOICES)
        self.tts.warm_up([self.language, self.explain])
        self.tts_thread = threading.Thread(target=self._tts_loop, daemon=True)
        self.tts_thread.start()

        self._progress("memory", 78, "Вспоминаю прошлые уроки и слова для повторения")
        memory = lesson_memory(self.db, self.language)
        self.evaluator = Evaluator(llm, DB_PATH)
        self.session = TutorSession(
            llm, self.db, self.language, self.level, self.explain, memory, evaluator=self.evaluator
        )
        self.evaluator.backfill(self.db, self.language, BACKFILL_LIMIT)
        # Notes about earlier lessons are written in the background, between replies,
        # instead of making the student wait for them before the lesson starts.
        language_, explain_ = self.language, self.explain
        self.evaluator.submit_task(lambda db: summarize_pending(db, llm, language_))
        # words that are still without a translation get one, in the explanation language
        self.evaluator.submit_task(lambda db: vocabulary.translate_missing(db, llm, language_, explain_))

        self._progress("greeting", 88, "Репетитор готовит приветствие")
        self.emit({"type": "ready", "session_id": self.session.session_id,
                   "context": self.session.context_usage()})
        self.run_turn(None)

    def handle_audio(self, raw: bytes) -> None:
        if self.session is None:
            return
        audio = np.frombuffer(raw, dtype=np.float32)
        try:
            text = stt.transcribe(audio, self.language, self.explain)
        except STTError as e:
            self.emit({"type": "error", "message": str(e)})
            self.emit({"type": "turn_end", "reply": ""})
            return
        if not text:
            # noise -> keep listening quietly; a word that could not be made out -> say so
            self.emit({"type": "turn_end", "reply": "", "silent": True, "unclear": stt.last_unclear})
            return
        self.emit({"type": "heard", "text": text})
        if is_exit_phrase(text):
            self.emit({"type": "bye"})
            return
        self.run_turn(text, stt.last_language)

    def handle_text(self, text: str) -> None:
        if self.session is None:
            return
        text = text.strip()
        if text in EXIT_COMMANDS:
            self.emit({"type": "bye"})
        elif text == "/history":
            self.emit({"type": "info", "text": format_history(self.db)})
            self.emit({"type": "turn_end", "reply": ""})
        elif text == "/progress":
            self.emit({"type": "info", "text": build_report(self.db, self.language, self.level)})
            self.emit({"type": "turn_end", "reply": ""})
        elif text:
            self.run_turn(text)
        else:
            self.emit({"type": "turn_end", "reply": ""})

    def fresh(self) -> None:
        if self.session is None:
            return
        self.session.fresh_start()
        self.emit({"type": "fresh", "context": self.session.context_usage()})

    def forget(self, message_id: int) -> None:
        if self.session is None:
            return
        if self.session.forget_message(message_id):
            self.emit({"type": "forgotten", "id": message_id, "context": self.session.context_usage()})

    def run_turn(self, text: str | None, spoken_code: str | None = None) -> None:
        """One exchange. text=None means the tutor speaks first."""
        self.turn += 1
        turn = self.turn
        self._last_part = None
        self._command = text is not None and self.session.is_command(text)
        self._question = text is not None and not self._command and self.session.is_question(text, spoken_code)
        self.emit({"type": "turn_start", "turn": turn, "question": self._question, "command": self._command})
        reply = ""
        interrupted = False
        gen = self.session.start() if text is None else self.session.reply(text, spoken_code)
        splitter = SentenceSplitter()
        try:
            try:
                for chunk in gen:
                    if self.closed or self.cancelled_turn >= turn:
                        interrupted = True
                        break
                    self.emit({"type": "chunk", "turn": turn, "text": chunk})
                    self._plan_speech(splitter.feed(chunk))
                else:
                    self._plan_speech(splitter.flush())
                    reply = self.session.last_reply
                    c = self.session.last_correction
                    if c is not None:
                        self.emit({"type": "correction", "turn": turn,
                                   "corrected": c.corrected, "explanation": c.explanation})
                    self.emit({"type": "saved", "turn": turn, **self.session.last_ids,
                               "context": self.session.context_usage()})
                    words = self.session.last_words
                    if words["added"] or words["reviewed"]:
                        self.emit({"type": "words", "turn": turn, **words})
            finally:
                gen.close()   # an unfinished reply is dropped from the history
        except LLMError as e:
            self.emit({"type": "error", "message": str(e)})
        # goes through the voice queue, so the browser gets it after the last sentence
        self.tts_q.put(("event", {"type": "turn_end", "turn": turn, "reply": reply,
                                  "interrupted": interrupted}))

    def close(self) -> None:
        self.closed = True
        self.tts_q.put(None)
        if self.db is not None:
            try:
                app_settings.run_cleanup(self.db)
            except Exception:
                pass
        if self.evaluator is not None:
            wait_for_ratings(self.evaluator, say=lambda *_: None)
        if self.db is not None:
            self.db.close()


# ---- HTTP -----------------------------------------------------------------------------


def _cleanup_at_start() -> None:
    db = Database(DB_PATH)
    try:
        app_settings.run_cleanup(db)
    except Exception:
        pass
    finally:
        db.close()


def _active_session_id() -> int | None:
    lesson = _state.get("lesson")
    return lesson.session.session_id if lesson is not None and lesson.session is not None else None


def _load_stt() -> None:
    try:
        stt.load()
        _state["stt_ready"] = True
    except STTError as e:
        _state["stt_error"] = str(e)
        print(e)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    loop = asyncio.get_running_loop()
    print(f"Loading the speech model '{WHISPER_MODEL}'...")
    loop.run_in_executor(executor, _load_stt)   # the page opens meanwhile
    loop.run_in_executor(executor, _cleanup_at_start)
    # Start loading the model right away, while the student is still choosing a language.
    threading.Thread(target=warm_up_model, daemon=True).start()
    threading.Thread(target=_auto_update_check, daemon=True).start()
    watcher = None
    if getattr(_app.state, "stop_when_closed", False):
        watcher = asyncio.create_task(stop_when_closed(_app.state.server))
    yield
    if watcher is not None:
        watcher.cancel()


app = FastAPI(lifespan=lifespan)


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-store"})


@app.get("/i18n/{code}.json")
async def interface_texts(code: str) -> FileResponse:
    """Texts of the interface in one language (app/web/static/i18n/<code>.json)."""
    path = STATIC / "i18n" / f"{code}.json"
    if not code.isalpha() or len(code) > 3 or not path.exists():
        raise HTTPException(404, "No such language")
    return FileResponse(path, media_type="application/json")


@app.get("/api/config")
async def get_config() -> dict:
    return {
        "languages": [
            {
                "name": name,
                "code": info["code"],
                "native": info["native"],
                "rtl": info["rtl"],
                "bcp47": info["bcp47"],
                "voice": voice_available(name),
            }
            for name, info in LANGUAGES.items()
        ],
        "levels": LEVELS,
        "language": DEFAULT_LANGUAGE,
        "level": DEFAULT_LEVEL,
        "explain_language": DEFAULT_EXPLAIN_LANGUAGE,
        "silence_seconds": SILENCE_SECONDS,
        "speak": SPEAK_REPLIES,
        "speak_correction": SPEAK_CORRECTION,
        "speak_explanation": SPEAK_EXPLANATION,
        "speeds": VOICE_SPEEDS,
        "speed": VOICE_SPEED,
        "model": MODEL,
    }


def _ollama_status() -> dict:
    if os.environ.get("TUTOR_FAKE_LLM"):
        return {"running": True, "model_installed": True, "model_loaded": True}
    host = os.environ.get("OLLAMA_HOST", "127.0.0.1:11434")
    if not host.startswith("http"):
        host = "http://" + host
    try:
        response = httpx.get(host.rstrip("/") + "/api/tags", timeout=1.5)
        names = [m.get("name", "") for m in response.json().get("models", [])]
    except Exception:
        return {"running": False, "model_installed": False, "model_loaded": False}
    wanted = MODEL if ":" in MODEL else MODEL + ":latest"
    try:
        loaded_names = [m.get("name", "") for m in httpx.get(host.rstrip("/") + "/api/ps", timeout=1.5)
                        .json().get("models", [])]
    except Exception:
        loaded_names = []
    return {"running": True, "model_installed": wanted in names, "model_loaded": wanted in loaded_names}


@app.get("/api/status")
def get_status() -> dict:
    return {
        "model": MODEL,
        "ollama": _ollama_status(),
        "speech_recognition": {"ready": _state["stt_ready"], "error": _state["stt_error"]},
        "lesson_open": _state["active"],
    }


@app.get("/api/progress")
def get_progress(language: str = DEFAULT_LANGUAGE) -> dict:
    if language not in LANGUAGES:
        raise HTTPException(404, "Unknown language")
    db = Database(DB_PATH)
    try:
        return progress_data(db, language)
    finally:
        db.close()


@app.get("/api/lessons")
def get_lessons(limit: int = 30) -> list[dict]:
    db = Database(DB_PATH)
    try:
        rows = db.list_sessions(max(1, min(limit, 200)))
    finally:
        db.close()
    return [
        {
            "id": sid,
            "started_at": started,
            "language": language,
            "level": level,
            "messages": count,
            "summary": summary or "",
        }
        for sid, started, language, level, count, summary in rows
        if count > 0
    ]


@app.get("/api/lessons/{session_id}")
def get_lesson(session_id: int) -> dict:
    db = Database(DB_PATH)
    try:
        info = db.get_session(session_id)
        if info is None:
            raise HTTPException(404, "No such lesson")
        transcript = db.get_transcript_with_ids(session_id)
    finally:
        db.close()
    sid, started, language, level, explain, summary = info
    return {
        "id": sid,
        "started_at": started,
        "language": language,
        "level": level,
        "explain_language": explain,
        "summary": summary or "",
        "messages": [{"id": mid, "role": role, "content": content} for mid, role, content in transcript],
        "active": session_id == _active_session_id(),
    }


# ---- history: deleting conversations (never progress or the dictionary) --------------------


@app.delete("/api/lessons/{session_id}")
def delete_lesson(session_id: int, notes: bool = False) -> dict:
    if session_id == _active_session_id():
        raise HTTPException(409, "This lesson is open now")
    db = Database(DB_PATH)
    try:
        if db.get_session(session_id) is None:
            raise HTTPException(404, "No such lesson")
        count = db.delete_lesson(session_id, notes)
    finally:
        db.close()
    return {"deleted": count}


@app.delete("/api/messages/{message_id}")
async def delete_message(message_id: int) -> dict:
    lesson = _state.get("lesson")
    db = Database(DB_PATH)
    try:
        row = db.conn.execute("SELECT session_id FROM messages WHERE id = ?", (message_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "No such message")
        if lesson is not None and lesson.session is not None and row[0] == lesson.session.session_id:
            # the open lesson: also remove it from what the tutor sees (in the lesson thread)
            await asyncio.get_running_loop().run_in_executor(executor, lesson.forget, message_id)
            return {"ok": True}
        db.delete_message(message_id)
    finally:
        db.close()
    return {"ok": True}


@app.post("/api/history/clear")
def clear_history(payload: dict) -> dict:
    language = payload.get("language") or None
    if language is not None and language not in LANGUAGES:
        raise HTTPException(400, "Unknown language")
    db = Database(DB_PATH)
    try:
        count = db.clear_history(language, bool(payload.get("notes")), keep_session=_active_session_id())
    finally:
        db.close()
    return {"deleted": count}


@app.get("/api/app-settings")
def get_app_settings() -> dict:
    return app_settings.load()


@app.post("/api/app-settings")
def post_app_settings(payload: dict) -> dict:
    data = app_settings.save(payload)
    if "cleanup_mode" in payload or "cleanup_value" in payload:
        db = Database(DB_PATH)
        try:
            app_settings.run_cleanup(db, keep_session=_active_session_id())
        finally:
            db.close()
    return data


# ---- dictionary ------------------------------------------------------------------------

def _translate_later(language: str, target: str) -> None:
    """Fill in translations of words added by hand (in the background)."""
    db = Database(DB_PATH)
    try:
        vocabulary.translate_missing(db, make_llm(), language, target)
    except Exception:
        pass
    finally:
        db.close()


def _word_json(w: dict) -> dict:
    return {**w, "status": vocabulary.status(w["successes"])}


@app.get("/api/words")
def get_words(language: str | None = None) -> dict:
    db = Database(DB_PATH)
    try:
        words = [_word_json(w) for w in db.list_words(language)]
        stats = vocabulary.counts(db, language) if language else None
    finally:
        db.close()
    return {"words": words, "counts": stats}


@app.post("/api/words")
def post_word(payload: dict) -> dict:
    language = str(payload.get("language", ""))
    if language not in LANGUAGES:
        raise HTTPException(400, "Unknown language")
    word = str(payload.get("word", ""))
    explain = str(payload.get("explain_language") or DEFAULT_EXPLAIN_LANGUAGE)
    db = Database(DB_PATH)
    try:
        word_id = vocabulary.add_word(
            db, language, word, str(payload.get("translation", "")), "",
            str(payload.get("example", ""))[:300], "manual",
        )
        if word_id is None:
            existing = db.find_word(language, word.strip())
            return {"added": False, "id": existing[0] if existing else None}
    finally:
        db.close()
    if not payload.get("translation"):
        threading.Thread(target=_translate_later, args=(language, explain), daemon=True).start()
    return {"added": True, "id": word_id}


@app.delete("/api/words/{word_id}")
def delete_word(word_id: int) -> dict:
    db = Database(DB_PATH)
    try:
        if not db.delete_word(word_id):
            raise HTTPException(404, "No such word")
    finally:
        db.close()
    return {"ok": True}


_speaker: dict = {}


@app.post("/api/speak")
def speak(payload: dict) -> dict:
    """WAV of a word or a sentence in the voice of its language (the "Озвучить" button)."""
    language = str(payload.get("language", ""))
    text = str(payload.get("text", ""))[:300]
    if language not in LANGUAGES or not text.strip():
        raise HTTPException(400, "Nothing to say")
    tts = _speaker.setdefault("tts", PiperWav(PIPER_VOICES))
    tts.speed = _speed(payload.get("speed", 1.0))
    try:
        wav = tts.synth_wav(text, language)
    except Exception:
        wav = None
    return {
        "audio": base64.b64encode(wav).decode("ascii") if wav else None,
        "lang": LANGUAGES[language]["bcp47"],
        "text": text,
    }


# ---- about and updates -----------------------------------------------------------------------

_update = {"state": "idle", "info": None, "error": "", "staged": updater.staged_version()}


def _auto_update_check() -> None:
    """At start: check at most every 12 hours, if the student allowed it."""
    from datetime import datetime, timedelta, timezone

    settings = app_settings.load()
    if settings["updates"] == "off" or os.environ.get("TUTOR_FAKE_LLM") and not updater._source():
        return
    last = settings.get("last_update_check") or ""
    now = datetime.now(timezone.utc)
    if last and last > (now - timedelta(hours=12)).isoformat(timespec="seconds"):
        return
    try:
        info = updater.check()
    except updater.UpdateError:
        return   # offline: nothing to say
    app_settings.save({"last_update_check": now.isoformat(timespec="seconds")})
    _update["info"] = info
    if info["available"] and settings["updates"] == "auto":
        _download_update()


def _download_update() -> None:
    _update.update(state="downloading", error="")
    try:
        _update["staged"] = updater.stage()
        _update["state"] = "ready"
    except updater.UpdateError as e:
        _update.update(state="error", error=str(e))


@app.get("/api/about")
def about() -> dict:
    return {
        "version": updater.current_version(),
        "model": MODEL,
        "whisper": WHISPER_MODEL,
        "languages": [{"name": n, "voice": voice_available(n)} for n in LANGUAGES],
        "data_folder": str(PROJECT_ROOT / "data"),
        "repository": f"https://github.com/{updater.REPO}",
        "settings": app_settings.load(),
        "update": _update,
    }


@app.post("/api/update/check")
def update_check() -> dict:
    from datetime import datetime, timezone

    try:
        info = updater.check()
    except updater.UpdateError as e:
        raise HTTPException(503, str(e))
    app_settings.save({"last_update_check": datetime.now(timezone.utc).isoformat(timespec="seconds")})
    _update["info"] = info
    return info


@app.post("/api/update/download")
def update_download() -> dict:
    if _update["state"] != "downloading":
        threading.Thread(target=_download_update, daemon=True).start()
        _update["state"] = "downloading"
    return _update


@app.get("/api/update/status")
def update_status() -> dict:
    return _update


@app.post("/api/restart")
async def restart(request: Request) -> dict:
    """Restart the app (to apply an update). The page waits and reloads itself."""
    if _state["active"]:
        raise HTTPException(409, "Finish the lesson first")
    from app.launcher import restart_detached

    restart_detached()
    server = getattr(request.app.state, "server", None)
    if server is not None:
        server.should_exit = True
    else:
        asyncio.get_running_loop().call_later(0.5, os._exit, 0)
    return {"ok": True}


@app.post("/api/shutdown")
async def shutdown(request: Request) -> dict:
    """The 'Выключить' button: stop the local server (the page then shows it is off)."""
    server = getattr(request.app.state, "server", None)
    if server is not None:
        server.should_exit = True
    else:
        asyncio.get_running_loop().call_later(0.5, os._exit, 0)
    return {"ok": True}


# ---- stopping when nobody uses the app -------------------------------------------------

IDLE_SECONDS = float(os.environ.get("TUTOR_IDLE_SECONDS", "300"))
_presence = {"pages": 0, "seen": False}


@app.middleware("http")
async def _note_request(request: Request, call_next):
    _presence["seen"] = True
    return await call_next(request)


@app.websocket("/ws/presence")
async def presence_socket(ws: WebSocket) -> None:
    """Every open page keeps this connection. A connection and not a timer: browsers slow
    down or freeze the timers of hidden tabs, but keep their connections."""
    await ws.accept()
    _presence["pages"] += 1
    try:
        while (await ws.receive())["type"] != "websocket.disconnect":
            pass
    finally:
        _presence["pages"] -= 1
        _presence["seen"] = True   # the countdown starts when the page is closed


async def stop_when_closed(server, limit: float = IDLE_SECONDS) -> None:
    """Stop the server when no page has been open for `limit` seconds."""
    tick = min(5.0, limit / 4)
    idle = 0.0
    while not server.should_exit:
        await asyncio.sleep(tick)
        busy = _presence["pages"] > 0 or _state["active"] or _update["state"] == "downloading"
        # Ticks are counted, not the clock: time while the computer sleeps does not count.
        idle = 0.0 if busy or _presence["seen"] else idle + tick
        _presence["seen"] = False
        if idle >= limit:
            print("No page is open, stopping.")
            server.should_exit = True


# ---- WebSocket: the lesson ------------------------------------------------------------


async def _sender(ws: WebSocket, out: asyncio.Queue) -> None:
    while True:
        await ws.send_json(await out.get())


@app.websocket("/ws")
async def lesson_socket(ws: WebSocket) -> None:
    await ws.accept()
    if _state["active"]:
        await ws.send_json({"type": "error", "fatal": True,
                            "message": "Урок уже открыт в другой вкладке. Закройте её и обновите страницу."})
        await ws.close()
        return
    _state["active"] = True

    loop = asyncio.get_running_loop()
    out: asyncio.Queue = asyncio.Queue()
    lesson = Lesson(loop, out)
    _state["lesson"] = lesson
    sender = asyncio.create_task(_sender(ws, out))

    def submit(fn, *args) -> None:
        def done(future) -> None:
            error = future.exception()
            if error is not None:
                lesson.emit({"type": "error", "message": f"{type(error).__name__}: {error}"})
                lesson.emit({"type": "turn_end", "reply": ""})

        loop.run_in_executor(executor, fn, *args).add_done_callback(done)

    try:
        while True:
            message = await ws.receive()
            if message["type"] == "websocket.disconnect":
                break
            if message.get("bytes") is not None:
                submit(lesson.handle_audio, message["bytes"])
                continue
            if message.get("text") is None:
                continue
            data = json.loads(message["text"])
            kind = data.get("type")
            if kind == "start":
                lesson.apply_settings(data.get("settings") or {})
                submit(
                    lesson.start,
                    str(data.get("language", "")),
                    str(data.get("level", "")),
                    str(data.get("explain_language", "")),
                )
            elif kind == "text":
                submit(lesson.handle_text, str(data.get("text", "")))
            elif kind == "settings":
                lesson.apply_settings(data)
            elif kind == "interrupt":
                lesson.interrupt()
            elif kind == "fresh":
                submit(lesson.fresh)
            elif kind == "forget":
                submit(lesson.forget, int(data.get("id", 0)))
            elif kind == "end":
                lesson.interrupt()
                lesson.emit({"type": "bye"})
    finally:
        sender.cancel()
        lesson.closed = True
        lesson.interrupt()
        # A new lesson may open right away: its start() queues behind close() in the
        # single worker thread, so the two never overlap.
        _state["active"] = False
        _state["lesson"] = None
        await loop.run_in_executor(executor, lesson.close)


def create_server(host: str = HOST, port: int = PORT, stop_when_closed: bool = False):
    import uvicorn

    server = uvicorn.Server(
        uvicorn.Config(app, host=host, port=port, log_level="warning", timeout_graceful_shutdown=3)
    )
    app.state.server = server
    app.state.stop_when_closed = stop_when_closed
    return server


def main() -> None:
    # 127.0.0.1: only this computer. Browsers allow the microphone on localhost without HTTPS.
    print(f"Open http://localhost:{PORT} in your browser.")
    create_server().run()


if __name__ == "__main__":
    main()
