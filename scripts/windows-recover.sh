#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

HOST="${NOVA_WINDOWS_HOST:-$(python3 -c 'from nova.instance_config import windows_host; print(windows_host())')}"
USER="${NOVA_WINDOWS_USER:-$(python3 -c 'from nova.instance_config import windows_user; print(windows_user())')}"
KEY="${NOVA_WINDOWS_RECOVERY_KEY:-${HOME}/.ssh/nova_windows_recovery_ed25519}"

if [[ -z "$HOST" || -z "$USER" ]]; then
  echo "Windows recovery host/user is not configured." >&2
  exit 1
fi

exec ssh -i "$KEY" \
  -o BatchMode=yes \
  -o ConnectTimeout=5 \
  -o ServerAliveInterval=3 \
  -o ServerAliveCountMax=2 \
  -o StrictHostKeyChecking=accept-new \
  "$USER@$HOST" \
  'schtasks.exe /Run /TN "NOVA Emergency Recovery"'
