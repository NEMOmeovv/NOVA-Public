#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PYTHON="$ROOT_DIR/.venv/bin/python"
TOKEN_FILE="$ROOT_DIR/.secrets/discord_bot_token"
OWNER_FILE="$ROOT_DIR/.secrets/discord_owner_id"

if [ ! -x "$PYTHON" ]; then
  echo "[NOVA Discord] .venv not found."
  exit 1
fi

if [ ! -s "$TOKEN_FILE" ] || [ ! -s "$OWNER_FILE" ]; then
  echo "[NOVA Discord] Discord secrets are not configured."
  exit 0
fi

cd "$ROOT_DIR"
exec "$PYTHON" -m nova.discord_bot
