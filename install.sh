#!/usr/bin/env bash
# Vytvori lokalni venv a nainstaluje yt-dlp. Nepotrebuje sudo.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"

if [ ! -d .venv ]; then
  echo "==> vytvarim .venv"
  python3 -m venv .venv
fi

echo "==> instaluji zavislosti"
./.venv/bin/pip install --quiet --upgrade pip
./.venv/bin/pip install --quiet --upgrade -r requirements.txt

if ! command -v ffmpeg >/dev/null 2>&1; then
  echo "!! ffmpeg nenalezen (potreba jen pro --whisper): sudo apt install ffmpeg"
fi

echo "==> hotovo: $(./.venv/bin/yt-dlp --version)"
echo "    zkus:  ./ytt --list 'https://www.youtube.com/watch?v=...'"
