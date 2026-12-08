#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
umask 077

NAME="${1:-}"
LABEL="${2:-NOVA Device}"

if [[ -z "$NAME" ]]; then
  echo "Usage: $0 <client-base-name> [display-label]" >&2
  echo "Example: $0 ipad_app 'NOVA iPad App'" >&2
  exit 2
fi

CLIENT_DIR="caddy/mtls/clients"
KEY="$CLIENT_DIR/$NAME.key"
CERT="$CLIENT_DIR/$NAME.crt"
OUT="$CLIENT_DIR/$NAME.p12"

if [[ ! -f "$KEY" || ! -f "$CERT" ]]; then
  echo "Client key/certificate not found for: $NAME" >&2
  exit 1
fi

printf "\n[%s] PKCS#12 password: " "$LABEL"
openssl pkcs12 -export \
  -out "$OUT" \
  -inkey "$KEY" \
  -in "$CERT" \
  -certfile caddy/mtls/nova_device_ca.crt \
  -name "$LABEL"

echo
echo "Created: $OUT"
ls -lh "$OUT"
