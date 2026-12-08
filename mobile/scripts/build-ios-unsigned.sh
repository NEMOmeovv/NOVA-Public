#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
REPO_ROOT="$(cd "$ROOT/.." && pwd)"
cd "$ROOT"

if ! command -v xcodebuild >/dev/null 2>&1; then
  echo "xcodebuild not found. macOS + Xcode is required." >&2
  exit 1
fi

if [[ ! -d node_modules ]]; then
  echo "node_modules not found. Run npm ci first." >&2
  exit 1
fi

node scripts/sync-version.mjs
node scripts/configure.mjs
npx cap sync ios

IDENTITY_TARGET="ios/App/App/ios_client.p12"
PASSPHRASE_TARGET="ios/App/App/ios_client.passphrase"

if [[ -f "secure/ios_client_apple.p12" && -f "secure/ios_client.passphrase" ]]; then
  cp "secure/ios_client_apple.p12" "$IDENTITY_TARGET"
  cp "secure/ios_client.passphrase" "$PASSPHRASE_TARGET"
  echo "Using local NOVA iOS mTLS identity."
elif [[ "${NOVA_IOS_ALLOW_PLACEHOLDER_IDENTITY:-0}" == "1" ]]; then
  : > "$IDENTITY_TARGET"
  printf '%s\n' 'NOVA_LOCAL_P12_PASSPHRASE_PLACEHOLDER' > "$PASSPHRASE_TARGET"
  echo "Using placeholder iOS identity for unsigned compile verification."
else
  echo "Missing secure/ios_client_apple.p12 or secure/ios_client.passphrase." >&2
  echo "For CI compile verification only, set NOVA_IOS_ALLOW_PLACEHOLDER_IDENTITY=1." >&2
  exit 1
fi

VERSION="$(python3 - <<'PY'
import json
from pathlib import Path
data=json.loads(Path("../release/manifest.json").read_text(encoding="utf-8"))
print(data["version"])
PY
)"

BUILD="$(python3 - <<'PY'
import json
from pathlib import Path
data=json.loads(Path("../release/manifest.json").read_text(encoding="utf-8"))
print(data["builds"]["ios-ipados"]["build"])
PY
)"

rm -rf build/ios build/package
mkdir -p build/ios build/package/Payload dist

xcodebuild \
  -project ios/App/App.xcodeproj \
  -scheme App \
  -configuration Release \
  -sdk iphoneos \
  -destination 'generic/platform=iOS' \
  -derivedDataPath build/ios \
  CODE_SIGNING_ALLOWED=NO \
  CODE_SIGNING_REQUIRED=NO \
  DEVELOPMENT_TEAM="" \
  build

APP_PATH="build/ios/Build/Products/Release-iphoneos/App.app"
if [[ ! -d "$APP_PATH" ]]; then
  echo "Built App.app not found: $APP_PATH" >&2
  exit 1
fi

cp -R "$APP_PATH" build/package/Payload/NOVA.app
OUTPUT="dist/NOVA-${VERSION}-ios-ipados-build${BUILD}-unsigned.ipa"
(
  cd build/package
  zip -qry "../../$OUTPUT" Payload
)

python3 - <<PY
import hashlib, json
from pathlib import Path
out = Path("$OUTPUT")
meta = {
    "product": "NOVA",
    "version": "$VERSION",
    "platform": "ios-ipados",
    "build": int("$BUILD"),
    "signed": False,
    "mtls_identity": "local" if Path("secure/ios_client_apple.p12").is_file() else "placeholder",
    "filename": out.name,
    "size": out.stat().st_size,
    "sha256": hashlib.sha256(out.read_bytes()).hexdigest(),
}
Path("dist/ios-build-info.json").write_text(
    json.dumps(meta, indent=2) + "\n",
    encoding="utf-8",
)
print(json.dumps(meta, indent=2))
PY
