#!/usr/bin/env bash
# Offline Tutor: installation in one command (macOS and Linux).
#
#   curl -fsSL https://raw.githubusercontent.com/Alim391/Offline-Language-Tutor/main/install.sh | bash
#
# Running it again updates the program and keeps your lessons, models and voices.
# Options (environment variables):
#   TUTOR_HOME=~/somewhere   where to install (default: ~/OfflineTutor)
#   TUTOR_MODEL=qwen2.5:7b   which model to use (default: chosen by the computer's memory)
#   TUTOR_BRANCH=main        which branch of the repository to install
#   TUTOR_KEEP_TERMINAL=1    do not close the Terminal window at the end (macOS)
#   TUTOR_SOURCE=/path       install from a local folder instead of GitHub (for testing)
set -euo pipefail

REPO="Alim391/Offline-Language-Tutor"
BRANCH="${TUTOR_BRANCH:-main}"
INSTALL_DIR="${TUTOR_HOME:-$HOME/OfflineTutor}"
PYTHON_VERSION="3.12"
OS="$(uname -s)"

bold() { printf '\n\033[1m%s\033[0m\n' "$1"; }
info() { printf '  %s\n' "$1"; }
fail() { printf '\n\033[31mОшибка: %s\033[0m\n' "$1" >&2; exit 1; }

case "$OS" in
  Darwin|Linux) ;;
  *) fail "этот установщик для macOS и Linux. Для Windows используйте install.ps1." ;;
esac
command -v curl >/dev/null || fail "нужна программа curl."
command -v tar >/dev/null || fail "нужна программа tar."

echo "Offline Tutor: установка в $INSTALL_DIR"
echo "Понадобится интернет и около 10 ГБ места. После установки интернет не нужен."

# ---- 1. uv: installs Python and the packages ---------------------------------------
bold "1/6 Менеджер пакетов uv"
export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
if command -v uv >/dev/null; then
  info "Уже установлен."
else
  curl -LsSf https://astral.sh/uv/install.sh | sh
  command -v uv >/dev/null || fail "не удалось установить uv."
fi

# ---- 2. the program itself ------------------------------------------------------------
bold "2/6 Программа"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
if [ -n "${TUTOR_SOURCE:-}" ]; then
  SRC="$TUTOR_SOURCE"   # for testing: install from a local copy of the repository
else
  curl -fsSL "https://github.com/$REPO/archive/refs/heads/$BRANCH.tar.gz" | tar -xz -C "$TMP" \
    || fail "не удалось скачать программу с GitHub."
  SRC="$(find "$TMP" -mindepth 1 -maxdepth 1 -type d | head -n 1)"
fi
mkdir -p "$INSTALL_DIR"
# Lessons (data/), models/ and settings.local.json are not in the archive, so they are kept.
cp -R "$SRC"/. "$INSTALL_DIR"/
cd "$INSTALL_DIR"
info "Готово."

# ---- 3. Python and the packages --------------------------------------------------------
bold "3/6 Python и библиотеки"
if [ ! -x .venv/bin/python ]; then
  uv venv --python "$PYTHON_VERSION" .venv
fi
uv pip install --python .venv/bin/python -r requirements.txt || fail "не удалось установить библиотеки."
if [ "$OS" = "Linux" ] && ! grep -q libportaudio <<<"$(ldconfig -p 2>/dev/null || true)"; then
  info "Для голосового режима в терминале нужна библиотека PortAudio: sudo apt install libportaudio2"
  info "(веб-версии она не нужна)"
fi

# ---- 4. Ollama: runs the language model ---------------------------------------------
bold "4/6 Ollama"
if command -v ollama >/dev/null || [ -d /Applications/Ollama.app ]; then
  info "Уже установлена."
else
  info "Устанавливаю Ollama (может попросить пароль администратора)…"
  curl -fsSL https://ollama.com/install.sh | sh || fail "не удалось установить Ollama. Скачайте её с https://ollama.com и запустите установщик снова."
fi

# ---- 5. models and voices ------------------------------------------------------------
bold "5/6 Модель, голоса и распознавание речи"
COMPLETE=1   # 0: something needs attention, so the window stays open
PYTHONUTF8=1 .venv/bin/python -m app.setup_assets ${TUTOR_MODEL:+--model "$TUTOR_MODEL"} \
  || { COMPLETE=0; info "Не всё скачалось. Запустите установщик ещё раз, уже скачанное повторно не загружается."; }

# ---- 6. the shortcut -----------------------------------------------------------------
bold "6/6 Ярлык"
mkdir -p data "$HOME/.local/bin"
cat > "$HOME/.local/bin/offline-tutor" <<EOF
#!/usr/bin/env bash
cd "$INSTALL_DIR" && exec ./.venv/bin/python -m app.launcher "\$@"
EOF
chmod +x "$HOME/.local/bin/offline-tutor"

if .venv/bin/python -m app.shortcut; then
  info "Ярлык Offline Tutor на рабочем столе и в списке программ."
else
  COMPLETE=0
  info "Ярлык создать не удалось. Приложение можно открыть командой offline-tutor."
fi

bold "Готово!"
echo "  Открыть: ярлык Offline Tutor, или команда offline-tutor в терминале."
echo "  Сейчас открою приложение в браузере…"
if [ "$OS" = "Darwin" ] && [ -d "$HOME/Applications/Offline Tutor.app" ]; then
  open "$HOME/Applications/Offline Tutor.app"
else
  nohup "$HOME/.local/bin/offline-tutor" > "$INSTALL_DIR/data/launcher.log" 2>&1 &
fi

# macOS Terminal: close this window. The app no longer needs it.
if [ "$COMPLETE" = 1 ] && [ -z "${TUTOR_KEEP_TERMINAL:-}" ]; then
  .venv/bin/python -m app.launcher --close-terminal || true
fi
