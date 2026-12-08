#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV_DIR="$ROOT_DIR/.venv"

echo "[NOVA] Raspberry Pi / Linux install"
echo "[1/4] Installing system packages..."
sudo apt update
sudo apt install -y python3 python3-venv python3-pip git curl

echo "[2/4] Creating Python virtual environment..."
python3 -m venv "$VENV_DIR"

echo "[3/4] Installing NOVA dependencies..."
"$VENV_DIR/bin/python" -m pip install --upgrade pip
"$VENV_DIR/bin/pip" install -r "$ROOT_DIR/requirements.txt"

echo "[4/4] Checking NOVA import..."
cd "$ROOT_DIR"
"$VENV_DIR/bin/python" -c "import nova.main; print('NOVA import OK')"

echo
echo "[NOVA] Installation complete."
echo "Run: ./start.sh"
