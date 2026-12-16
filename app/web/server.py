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
    WHISPER_MODEL,
    LANGUAGE_CODES,
)
from app.core.commands import is_exit_phrase
from app.core.evaluator import BACKFILL_LIMIT, Evaluator, wait_for_ratings
from app.core.memory import format_history, prepare_memory
from app.core.progress import build_report, progress_data
from app.core.session import TutorSession
from app.llm.base import BaseLLM, LLMError
from app.llm.ollama_client import OllamaLLM
from app.speech.base import STTError
from app.speech.faster_whisper_stt import FasterWhisperSTT
from app.speech.streaming import SentenceSplitter
from app.storage.db import Database
from app.web.tts_wav import PiperWav

STATIC = Path(__file__).parent / "static"

# SQLite connections belong to one thread, and the lesson is strictly sequential
# (listen -> think -> speak), so all lesson work runs in ONE worker thread.
executor = ThreadPoolExecutor(max_workers=1)
stt = FasterWhisperSTT(WHISPER_MODEL, LANGUAGE_CODES)
_state = {"active": False, "stt_ready": False, "stt_error": ""}


def make_llm() -> BaseLLM:
    """The chat model. TUTOR_FAKE_LLM=1 gives a canned tutor, for trying the page without Ollama."""
    if os.environ.get("TUTOR_FAKE_LLM"):
        from app.llm.fake import FakeTutorLLM

        return FakeTutorLLM()
    return OllamaLLM(MODEL, TEMPERATURE, NUM_CTX)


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
        }
        self.turn = 0
        self.cancelled_turn = -1
        self._last_part: str | None = None

    # ---- output to the browser ----------------------------------------------------

    def emit(self, event: dict) -> None:
        if not self.closed:
            self.loop.call_soon_threadsafe(self.out.put_nowait, event)

    def _say(self, text: str, language: str) -> None:
        self.tts_q.put(("say", self.turn, text, language))

    def _plan_speech(self, pairs: list[tuple[str, str]]) -> None:
        """Same rules as speak_stream(): which sentence is spoken in which language."""
        intro = CORRECTION_INTROS.get(self.explain)
        for part, sentence in pairs:
            if not self.settings["speak"]:
                break
            if part == "explanation":
                if self.settings["speak_explanation"]:
                    self._say(sentence, self.explain)
            elif part == "correction":
                if self.settings["speak_correction"]:
                    if self._last_part != "correction" and intro:
                        self._say(intro, self.explain)
                    self._say(sentence, self.language)
            else:
                self._say(sentence, self.language)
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
            _kind, turn, text, language = item
            if turn <= self.cancelled_turn or self.closed:
                continue   # the student interrupted this reply
            audio = None
            if self.tts is not None:
                try:
                    wav = self.tts.synth_wav(text, language)
                    if wav:
                        audio = base64.b64encode(wav).decode("ascii")
                except Exception:
                    audio = None   # the browser falls back to its own voice
            if turn <= self.cancelled_turn:
                continue
            self.emit(
                {
                    "type": "speech",
                    "turn": turn,
                    "text": text,
                    "lang": LANGUAGES.get(language, {}).get("bcp47", "en-US"),
                    "audio": audio,
                }
            )

    # ---- commands from the browser -------------------------------------------------

    def apply_settings(self, data: dict) -> None:
        for key in self.settings:
            if key in data:
                self.settings[key] = bool(data[key])

    def interrupt(self) -> None:
        """Stop the current reply: no more text, no more voice for this turn."""
        self.cancelled_turn = self.turn

    def start(self, language: str, level: str, explain: str) -> None:
        self.language = language if language in LANGUAGES else DEFAULT_LANGUAGE
        self.level = level if level in LEVELS else DEFAULT_LEVEL
        self.explain = explain if explain in LANGUAGES else DEFAULT_EXPLAIN_LANGUAGE

        status = lambda text: self.emit({"type": "status", "text": text})
        status("Загружаю память и модели…")
        self.db = Database(DB_PATH)
        llm = make_llm()
        memory = prepare_memory(self.db, llm, self.language, on_progress=status)
        self.evaluator = Evaluator(llm, DB_PATH)
        self.session = TutorSession(
            llm, self.db, self.language, self.level, self.explain, memory, evaluator=self.evaluator
        )
        self.evaluator.backfill(self.db, self.language, BACKFILL_LIMIT)

        status("Загружаю голоса…")
        self.tts = PiperWav(PIPER_VOICES)
        self.tts.warm_up([self.language, self.explain])
        self.tts_thread = threading.Thread(target=self._tts_loop, daemon=True)
        self.tts_thread.start()

        self.emit({"type": "ready", "session_id": self.session.session_id})
        self.run_turn(None)

    def handle_audio(self, raw: bytes) -> None:
        if self.session is None:
            return
        audio = np.frombuffer(raw, dtype=np.float32)
        try:
            text = stt.transcribe(audio, self.language)
        except STTError as e:
            self.emit({"type": "error", "message": str(e)})
            self.emit({"type": "turn_end", "reply": ""})
            return
        if not text:
            self.emit({"type": "turn_end", "reply": "", "silent": True})   # noise: keep listening
            return
        self.emit({"type": "heard", "text": text})
        if is_exit_phrase(text):
            self.emit({"type": "bye"})
            return
        self.run_turn(text)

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

    def run_turn(self, text: str | None) -> None:
        """One exchange. text=None means the tutor speaks first."""
        self.turn += 1
        turn = self.turn
        self._last_part = None
        self.emit({"type": "turn_start", "turn": turn})
        reply = ""
        interrupted = False
        gen = self.session.start() if text is None else self.session.reply(text)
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
        if self.evaluator is not None:
            wait_for_ratings(self.evaluator, say=lambda *_: None)
        if self.db is not None:
            self.db.close()


# ---- HTTP -----------------------------------------------------------------------------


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
    yield


app = FastAPI(lifespan=lifespan)


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-store"})


@app.get("/api/config")
async def get_config() -> dict:
    return {
        "languages": [
            {
                "name": name,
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
        "model": MODEL,
    }


def _ollama_status() -> dict:
    if os.environ.get("TUTOR_FAKE_LLM"):
        return {"running": True, "model_installed": True}
    host = os.environ.get("OLLAMA_HOST", "127.0.0.1:11434")
    if not host.startswith("http"):
        host = "http://" + host
    try:
        response = httpx.get(host.rstrip("/") + "/api/tags", timeout=1.5)
        names = [m.get("name", "") for m in response.json().get("models", [])]
    except Exception:
        return {"running": False, "model_installed": False}
    wanted = MODEL if ":" in MODEL else MODEL + ":latest"
    return {"running": True, "model_installed": wanted in names}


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
        transcript = db.get_transcript(session_id)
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
        "messages": [{"role": role, "content": content} for role, content in transcript],
    }


@app.post("/api/shutdown")
async def shutdown(request: Request) -> dict:
    """The 'Выключить' button: stop the local server (the page then shows it is off)."""
    server = getattr(request.app.state, "server", None)
    if server is not None:
        server.should_exit = True
    else:
        asyncio.get_running_loop().call_later(0.5, os._exit, 0)
    return {"ok": True}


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
        await loop.run_in_executor(executor, lesson.close)


def create_server(host: str = HOST, port: int = PORT):
    import uvicorn

    server = uvicorn.Server(
        uvicorn.Config(app, host=host, port=port, log_level="warning", timeout_graceful_shutdown=3)
    )
    app.state.server = server
    return server


def main() -> None:
    # 127.0.0.1: only this computer. Browsers allow the microphone on localhost without HTTPS.
    print(f"Open http://localhost:{PORT} in your browser.")
    create_server().run()


if __name__ == "__main__":
    main()
