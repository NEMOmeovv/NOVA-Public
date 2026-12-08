#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

if [[ -z "${NOVA_MOBILE_SERVER_URL:-}" ]]; then
  echo "NOVA_MOBILE_SERVER_URL is required." >&2
  exit 1
fi

node scripts/sync-version.mjs
node scripts/configure.mjs

mkdir -p secure
tmp_dir="$(mktemp -d)"
cleanup() {
  rm -rf "$tmp_dir"
  rm -f secure/android_client.p12
}
trap cleanup EXIT

openssl req -x509 -newkey rsa:2048 -nodes   -subj "/CN=NOVA Android CI Placeholder"   -keyout "$tmp_dir/client.key"   -out "$tmp_dir/client.crt"   -days 1 >/dev/null 2>&1
openssl pkcs12 -export   -inkey "$tmp_dir/client.key"   -in "$tmp_dir/client.crt"   -out secure/android_client.p12   -passout pass:

node scripts/install-device-certs.mjs android
npx cap sync android

pushd android >/dev/null
./gradlew --no-daemon assembleDebug
popd >/dev/null

mkdir -p dist
cp android/app/build/outputs/apk/debug/app-debug.apk dist/NOVA-Android-debug.apk

echo "Android CI APK: $ROOT/dist/NOVA-Android-debug.apk"
echo "NOTE: This CI artifact contains a placeholder mTLS identity and is not a deployable NOVA device build."
