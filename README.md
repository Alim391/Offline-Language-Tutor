# Offline Language Tutor

[![Tests](https://github.com/Alim391/Offline-Language-Tutor/actions/workflows/tests.yml/badge.svg)](https://github.com/Alim391/Offline-Language-Tutor/actions/workflows/tests.yml)

A speaking partner for practicing a foreign language that runs entirely on my own computer. It uses a local LLM through Ollama, Whisper for speech recognition and Piper for the voice, so after the models are downloaded it works without internet and nothing leaves the machine.

I made it because I wanted to practice speaking every day without paying for a service and without sending my voice anywhere.

![Demo of a lesson](docs/demo.gif)

*Demo mode with prepared replies; in a real lesson a local model answers.*

## What it does

- Holds a simple conversation in the language you are learning, at the CEFR level you pick (A1 to C2). Languages: the ten most spoken in the world: English, Mandarin Chinese, Hindi, Spanish, Arabic, French, Bengali, Portuguese, Russian and Indonesian
- When you make a real grammar or spelling mistake, it starts the reply with a correction and a short explanation in the language you choose, then continues the conversation
- Remembers past lessons. At startup it summarizes previous sessions with the local model and adds the notes, recent mistakes and the end of the last lesson to the prompt, so it can pick up where you stopped
- Quietly rates every answer on the CEFR scale in the background and shows progress over time (average level of the first answers vs the latest ones, and how the share of answers with mistakes changed). You can also just ask "what's my level?" in the chat
- Keeps a dictionary for review: words from corrections, new words the tutor introduces ("New word: ..."), and any word you select in the chat. Words that are due come back into the next conversation; using a word correctly a few times marks it as learned
- In explanations, words of the studied language are read by that language's voice, joined with the explanation voice into one even sound, so "нужно «went»" sounds right
- Shows progress as charts: average level and share of answers with mistakes per lesson, and the dictionary
- The first lesson after starting the computer shows each loading step with a percentage; the model starts loading as soon as the app opens
- Questions in your own language ("what does *home* mean?") are answered, never corrected; speech is recognised only in the two languages of the lesson
- Say or type "add this to my dictionary" ("добавь в словарь", "把这个词加到词典里"...) and the word you just asked about is saved at once
- Every dictionary word gets a translation into the explanation language, in the background
- Delete a lesson or a single message, clear the history, or let it clean itself up; progress and the dictionary are never deleted. "Start with a clean slate" and a lesson memory indicator; older parts of a long lesson are summarised instead of being dropped
- Voice speed from 0.5× to 2× (Piper changes the tempo, not the pitch)
- Interface in the same ten languages, chosen at the first start (Arabic is right to left)
- An About panel with updates from GitHub: automatic, notify only, or off. An update is downloaded first and installed by the launcher at the next start; lessons, models and settings are kept
- Saves everything to a local SQLite database

## Install in one command

macOS or Linux, in the Terminal:

```
curl -fsSL https://raw.githubusercontent.com/Alim391/Offline-Language-Tutor/main/install.sh | bash
```

Windows, in PowerShell:

```
powershell -ExecutionPolicy ByPass -c "irm https://raw.githubusercontent.com/Alim391/Offline-Language-Tutor/main/install.ps1 | iex"; if ($?) { exit }
```

The installer puts everything into `~/OfflineTutor` (`%LOCALAPPDATA%\OfflineTutor` on Windows): Python and the packages (through [uv](https://docs.astral.sh/uv/)), Ollama, a language model that fits the computer's memory (qwen2.5 14b with 16 GB or more, 7b with 12 GB, 3b with 8 GB), the Piper voices and the Whisper model. Then it adds an "Offline Tutor" shortcut (Applications and the desktop on a Mac, the desktop and the Start menu on Windows, the desktop and the app menu on Linux), opens the app and closes the terminal window (on a Mac in the Terminal app, if the window has no other tabs). If something went wrong, the window stays open so you can read the message. It needs internet and about 10 GB of space once; after that everything works offline.

Running the installer again updates the program and keeps the lessons, models and voices. `TUTOR_MODEL=qwen2.5:7b` before the command picks the model by hand.

The shortcut starts Ollama if needed, starts the local server and opens the page in the browser. The server runs in the background, with no terminal window. It stops by itself 5 minutes after the last page is closed, or at once with the "Turn off" button in the settings.

If you delete the shortcut, it does not come back by itself. To get it again, run `.venv/bin/python -m app.shortcut` in the program folder (`.venv\Scripts\python -m app.shortcut` on Windows).

## Ways to run it

- The app (`python -m app.launcher`, or the shortcut): the web page described above. Started from a terminal, it goes to the background and closes the window; `--keep-terminal` leaves the window open, `--foreground` keeps the server and its log in the terminal
- `chat.py`: text chat in the terminal, replies are spoken out loud
- `voice.py`: voice mode in the terminal. By default it is hands-free: you talk, it stops recording after a pause and answers. Say "stop" (or "стоп", "пока", "au revoir"...) to quit, Ctrl+C to pause and type instead

## Stack

Python, Ollama (qwen2.5), faster-whisper, Piper TTS (macOS `say` as a fallback), sounddevice, FastAPI with WebSocket for the web version, SQLite, pytest.

## Manual setup (for development)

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
   ```

3. Download the Piper voices and the Whisper model:

   ```
   python -m app.setup_assets --skip-llm
   ```

   The voices go to `models/piper/` (the list is `LANGUAGES` in `app/config.py`). All ten languages have a Piper voice. If a voice is missing, the terminal versions fall back to macOS `say` and the web page to the browser's own voice.

The Whisper model (`small` by default) is downloaded automatically on the first run of the voice mode.

## Running

```
python chat.py              # text
python voice.py             # voice
python -m app.launcher      # the app: starts everything and opens the page
python -m app.web.server    # only the web server, then open http://localhost:8000
```

The app asks for the language you are learning, your level and the language for explanations.

To try the page without Ollama, run `TUTOR_FAKE_LLM=1 python -m app.web.server`: a canned tutor answers instead of the model.

In the terminal versions:

- `/progress` shows the level estimate and the last lessons
- `/history` shows past lessons
- `/exit` quits

## Settings

Everything is in `app/config.py`: the languages, the model and temperature, default language and level, the Whisper model size, `AUTO_LISTEN` (hands-free or push-to-talk), the pause length that ends a phrase, which TTS engine to use and whether to read corrections and explanations aloud. The installer writes the model chosen for this computer into `settings.local.json`, which overrides `app/config.py`. In the web app the microphone mode, the pause length, the voice and the theme are changed in Settings.

## Project structure

```
app/
  core/      lesson logic, memory between sessions, background rating, progress
  llm/       Ollama client and a canned tutor for testing
  speech/    recording, Whisper, Piper and macOS say, sentence-by-sentence speaking
  storage/   SQLite
  web/       FastAPI server, the page and its texts in ten languages (static/i18n/)
  prompts.py system prompt and examples for the model
  launcher.py      what the shortcut runs (also installs a downloaded update)
  updater.py       checks for and downloads updates
  app_settings.py  settings changed from the page (cleanup, updates)
  setup_assets.py  downloads the model, voices and Whisper
assets/      app icons
install.sh   installer for macOS and Linux
install.ps1  installer for Windows
chat.py      text mode
voice.py     voice mode
tests/
```

## Releasing an update

Change the number in `VERSION`, add a section on top of `CHANGELOG.md` and push to `main`. Installed apps that check for updates will offer it.

## Tests

```
pytest
```

## Notes

- Tested on macOS. The `say` fallback only works on a Mac, on other systems you need the Piper voices.
- For languages other than English, Gemma 4 (`gemma4:12b` in `settings.local.json`) gives noticeably better replies than qwen2.5. Its silent "thinking" is turned off by the app.
- The installer is not signed. On a Mac this does not matter because the app is created on the computer itself.
- The web version runs one lesson at a time and listens only on 127.0.0.1.
- With a 7B model corrections are sometimes wrong or missing. The 14B model is noticeably better but slower.

## License

[MIT](LICENSE)
