"""Web interface of the tutor: a local server + a page in the browser.

Run from the project root:   python -m app.web.server
Open:                        http://localhost:8000

The browser records the microphone and detects the end of a phrase (hands-free).
The server does everything else with the existing code: Whisper, the local LLM,
memory, ratings and Piper. Everything stays on this computer.
"""
import asyncio
import base64
import json
import queue
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from pathlib import Path

import numpy as np
from fastapi import FastAPI, WebSocket
from fastapi.responses import FileResponse

from app.config import (
    CORRECTION_INTROS,
    DB_PATH,
    DEFAULT_EXPLAIN_LANGUAGE,
    DEFAULT_LANGUAGE,
    DEFAULT_LEVEL,
    EXIT_COMMANDS,
    LANGUAGE_CODES,
    MODEL,
    NUM_CTX,
    PIPER_VOICES,
    SILENCE_SECONDS,
    SPEAK_CORRECTION,
    SPEAK_EXPLANATION,
    SPEAK_REPLIES,
    TEMPERATURE,
    VOICE_EXIT_PHRASES,
    WHISPER_MODEL,
)
from app.core.evaluator import BACKFILL_LIMIT, Evaluator, wait_for_ratings
from app.core.memory import format_history, prepare_memory
from app.core.progress import build_report
from app.core.session import TutorSession
from app.llm.base import LLMError
from app.llm.ollama_client import OllamaLLM
from app.speech.base import STTError
from app.speech.faster_whisper_stt import FasterWhisperSTT
from app.speech.streaming import SentenceSplitter
from app.storage.db import Database
from app.web.tts_wav import PiperWav

STATIC = Path(__file__).parent / "static"
LEVELS = ["A1", "A2", "B1", "B2", "C1", "C2"]

# SQLite connections belong to one thread, and the lesson is strictly sequential
# (listen -> think -> speak), so all lesson work runs in ONE worker thread.
executor = ThreadPoolExecutor(max_workers=1)
stt = FasterWhisperSTT(WHISPER_MODEL, LANGUAGE_CODES)
_active = False   # one lesson at a time: one model, one microphone, one database


def normalize(text: str) -> str:
    return re.sub(r"[^\w\s]", "", text.lower()).strip()


class Lesson:
    """State of one open browser page. Methods run in the worker thread."""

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
        self._last_part: str | None = None

    # ---- output to the browser ----------------------------------------------------

    def emit(self, event: dict) -> None:
        if not self.closed:
            self.loop.call_soon_threadsafe(self.out.put_nowait, event)

    def _say(self, text: str, language: str) -> None:
        self.tts_q.put(("say", text, language))

    def _plan_speech(self, pairs: list[tuple[str, str]]) -> None:
        """Same rules as speak_stream(): which sentence is spoken in which language."""
        intro = CORRECTION_INTROS.get(self.explain)
        for part, sentence in pairs:
            if not SPEAK_REPLIES:
                break
            if part == "explanation":
                if SPEAK_EXPLANATION:
                    self._say(sentence, self.explain)
            elif part == "correction":
                if SPEAK_CORRECTION:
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
            _kind, text, language = item
            audio = None
            if self.tts is not None and not self.closed:
                try:
                    wav = self.tts.synth_wav(text, language)
                    if wav:
                        audio = base64.b64encode(wav).decode("ascii")
                except Exception:
                    audio = None   # the browser falls back to its own voice
            self.emit(
                {"type": "speech", "text": text, "lang": LANGUAGE_CODES.get(language, "en"), "audio": audio}
            )

    # ---- commands from the browser -------------------------------------------------

    def start(self, language: str, level: str, explain: str) -> None:
        self.language = language.strip().capitalize() or DEFAULT_LANGUAGE
        self.level = level if level in LEVELS else DEFAULT_LEVEL
        self.explain = explain.strip().capitalize() or DEFAULT_EXPLAIN_LANGUAGE

        status = lambda text: self.emit({"type": "status", "text": text})
        status("Загружаю память и модели…")
        self.db = Database(DB_PATH)
        llm = OllamaLLM(MODEL, TEMPERATURE, NUM_CTX)
        memory = prepare_memory(self.db, llm, self.language, on_progress=status)
        self.evaluator = Evaluator(llm, DB_PATH)
        self.session = TutorSession(
            llm, self.db, self.language, self.level, self.explain, memory, evaluator=self.evaluator
        )
        self.evaluator.backfill(self.db, self.language, BACKFILL_LIMIT)

        if SPEAK_REPLIES:
            status("Загружаю голоса…")
            self.tts = PiperWav(PIPER_VOICES)
            self.tts.warm_up([self.language, self.explain])
        self.tts_thread = threading.Thread(target=self._tts_loop, daemon=True)
        self.tts_thread.start()

        self.emit({"type": "ready"})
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
            self.emit({"type": "turn_end", "reply": ""})   # noise: keep listening quietly
            return
        self.emit({"type": "heard", "text": text})
        if normalize(text) in VOICE_EXIT_PHRASES:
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
        self._last_part = None
        self.emit({"type": "turn_start"})
        reply = ""
        gen = self.session.start() if text is None else self.session.reply(text)
        splitter = SentenceSplitter()
        try:
            try:
                for chunk in gen:
                    if self.closed:
                        break
                    self.emit({"type": "chunk", "text": chunk})
                    self._plan_speech(splitter.feed(chunk))
                else:
                    self._plan_speech(splitter.flush())
                    reply = self.session.last_reply
            finally:
                gen.close()
        except LLMError as e:
            self.emit({"type": "error", "message": str(e)})
        # goes through the voice queue, so the browser gets it after the last sentence
        self.tts_q.put(("event", {"type": "turn_end", "reply": reply}))

    def close(self) -> None:
        self.closed = True
        self.tts_q.put(None)
        if self.evaluator is not None:
            wait_for_ratings(self.evaluator, say=lambda *_: None)
        if self.db is not None:
            self.db.close()


# ---- HTTP / WebSocket -------------------------------------------------------------


@asynccontextmanager
async def lifespan(_app: FastAPI):
    loop = asyncio.get_running_loop()
    print(f"Loading the speech model '{WHISPER_MODEL}'...")
    try:
        await loop.run_in_executor(executor, stt.load)
    except STTError as e:
        print(e)
    print("Open http://localhost:8000 in your browser.")
    yield


app = FastAPI(lifespan=lifespan)


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(STATIC / "index.html")


@app.get("/api/config")
async def get_config() -> dict:
    return {
        "languages": list(LANGUAGE_CODES),
        "levels": LEVELS,
        "language": DEFAULT_LANGUAGE,
        "level": DEFAULT_LEVEL,
        "explain_language": DEFAULT_EXPLAIN_LANGUAGE,
        "silence_seconds": SILENCE_SECONDS,
        "model": MODEL,
    }


async def _sender(ws: WebSocket, out: asyncio.Queue) -> None:
    while True:
        await ws.send_json(await out.get())


@app.websocket("/ws")
async def lesson_socket(ws: WebSocket) -> None:
    global _active
    await ws.accept()
    if _active:
        await ws.send_json({"type": "error", "message": "Урок уже открыт в другой вкладке."})
        await ws.close()
        return
    _active = True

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
            elif message.get("text") is not None:
                data = json.loads(message["text"])
                if data.get("type") == "start":
                    submit(
                        lesson.start,
                        str(data.get("language", "")),
                        str(data.get("level", "")),
                        str(data.get("explain_language", "")),
                    )
                elif data.get("type") == "text":
                    submit(lesson.handle_text, str(data.get("text", "")))
    finally:
        sender.cancel()
        lesson.closed = True
        await loop.run_in_executor(executor, lesson.close)
        _active = False


def main() -> None:
    import uvicorn

    # 127.0.0.1: only this computer. Browsers allow the microphone on localhost without HTTPS.
    uvicorn.run(app, host="127.0.0.1", port=8000, log_level="warning")


if __name__ == "__main__":
    main()