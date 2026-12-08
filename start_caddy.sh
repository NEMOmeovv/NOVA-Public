#!/usr/bin/env bash
set -euo pipefail
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TOKEN_FILE="$ROOT_DIR/.secrets/duckdns_token"

if [ ! -s "$TOKEN_FILE" ]; then
  echo "[NOVA] DuckDNS token is missing."
  exit 1
fi

export DUCKDNS_API_TOKEN
DUCKDNS_API_TOKEN="$(cat "$TOKEN_FILE")"
exec "$ROOT_DIR/bin/caddy" run --config "$ROOT_DIR/caddy/Caddyfile" --adapter caddyfile
