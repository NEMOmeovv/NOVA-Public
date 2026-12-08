#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PYTHON="$ROOT_DIR/.venv/bin/python"

if [ ! -x "$PYTHON" ]; then
  echo "[NOVA] .venv not found. Run ./install.sh first."
  exit 1
fi

# Private Google OAuth configuration is read only on the NOVA machine.
# Never embed a Google client secret in Git, JavaScript, or the Android APK.
GOOGLE_ENV="$ROOT_DIR/.secrets/echo-google-oauth.env"
if [[ -f "$GOOGLE_ENV" ]]; then
  perms="$(stat -c '%a' "$GOOGLE_ENV")"
  if (( (8#$perms & 0077) != 0 )); then
    echo "[NOVA] Refusing world/group-accessible Google OAuth secrets file."
    exit 1
  fi
  set -a
  # Shell-style KEY=VALUE file, owned by NOVA admin and mode 600.
  source "$GOOGLE_ENV"
  set +a
fi
cd "$ROOT_DIR"
exec "$PYTHON" -m uvicorn nova.main:app --host 127.0.0.1 --port 8765
