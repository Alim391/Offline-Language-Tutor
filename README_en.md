# Offline Language Tutor

A speaking partner for practicing a foreign language that runs entirely on my own computer. It uses a local LLM through Ollama, Whisper for speech recognition and Piper for the voice, so after the models are downloaded it works without internet and nothing leaves the machine.

I made it because I wanted to practice speaking every day without paying for a service and without sending my voice anywhere.

## What it does

- Holds a simple conversation in the language you are learning (English, Spanish or Russian), at the CEFR level you pick (A1 to C2)
- When you make a real grammar or spelling mistake, it starts the reply with a correction and a short explanation in the language you choose, then continues the conversation
- Remembers past lessons. At startup it summarizes previous sessions with the local model and adds the notes, recent mistakes and the end of the last lesson to the prompt, so it can pick up where you stopped
- Quietly rates every answer on the CEFR scale in the background and shows progress over time (average level of the first answers vs the latest ones, and how the share of answers with mistakes changed). You can also just ask "what's my level?" in the chat
- Saves everything to a local SQLite database

## Three ways to run it

- `chat.py`: text chat in the terminal, replies are spoken out loud
- `voice.py`: voice mode in the terminal. By default it is hands-free: you talk, it stops recording after a pause and answers. Say "stop" (or "exit", "стоп", "пока") to quit, Ctrl+C to pause and type instead
- `app/web/server.py`: a web page on localhost. The browser records the microphone, the server does the rest with the same code

## Stack

Python, Ollama (qwen2.5), faster-whisper, Piper TTS (macOS `say` as a fallback), sounddevice, FastAPI with WebSocket for the web version, SQLite, pytest.

## Setup

1. Install [Ollama](https://ollama.com) and pull the model (this step needs internet):

   ```
   ollama pull qwen2.5:14b
   ```

   On a weaker machine `qwen2.5:7b` also works, just change `MODEL` in `app/config.py`.

2. Install the Python packages:

   ```
   python -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   pip install faster-whisper sounddevice fastapi uvicorn
   ```

3. Download Piper voices into `models/piper/`. The file names the app expects are in `PIPER_VOICES` in `app/config.py`:

   ```
   models/piper/en_US-lessac-medium.onnx
   models/piper/es_ES-davefx-medium.onnx
   models/piper/ru_RU-irina-medium.onnx
   ```

   Each `.onnx` needs its `.onnx.json` next to it. If a voice is missing, the app falls back to macOS `say`.

The Whisper model (`small` by default) is downloaded automatically on the first run of the voice mode.

## Running

```
python chat.py              # text
python voice.py             # voice
python -m app.web.server    # web, then open http://localhost:8000
```

The app asks for the language you are learning, your level and the language for explanations.

In the terminal versions:

- `/progress` shows the level estimate and the last lessons
- `/history` shows past lessons
- `/exit` quits

## Settings

Everything is in `app/config.py`: the model and temperature, default language and level, the Whisper model size, `AUTO_LISTEN` (hands-free or push-to-talk), the pause length that ends a phrase, which TTS engine to use and whether to read corrections and explanations aloud.

## Project structure

```
app/
  core/      lesson logic, memory between sessions, background rating, progress
  llm/       Ollama client
  speech/    recording, Whisper, Piper and macOS say, sentence-by-sentence speaking
  storage/   SQLite
  web/       FastAPI server and the page
  prompts.py system prompt and examples for the model
chat.py      text mode
voice.py     voice mode
tests/
```

## Tests

```
pytest
```

## Notes

- Tested on macOS. The `say` fallback only works on a Mac, on other systems you need the Piper voices.
- The web version runs one lesson at a time and listens only on 127.0.0.1.
- With a 7B model corrections are sometimes wrong or missing. The 14B model is noticeably better but slower.
