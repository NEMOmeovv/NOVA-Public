#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

LLAMA="${NOVA_LLM_SERVER_BINARY:-}"
if [[ -z "$LLAMA" ]]; then
  LLAMA="$(python3 - <<'PY'
from nova.instance_config import llm_server_binary
print(llm_server_binary())
PY
)"
fi
if [[ -z "$LLAMA" ]]; then
  LLAMA="$(command -v llama-server || true)"
fi
if [[ -z "$LLAMA" || ! -x "$LLAMA" ]]; then
  echo "llama-server executable not configured." >&2
  exit 1
fi

HOST="${NOVA_LLM_HOST:-127.0.0.1}"
PORT="${NOVA_LLM_PORT:-8080}"
MODEL="${NOVA_LLM_HF_MODEL:-unsloth/gemma-4-E2B-it-GGUF:UD-Q4_K_XL}"

exec "$LLAMA" \
  -hf "$MODEL" \
  --host "$HOST" \
  --port "$PORT" \
  --jinja -rea auto --reasoning-budget 128 \
  -t 4 -tb 4 -c 16384 -n 512 \
  --temp 1.0 --top-p 0.95 --top-k 64
