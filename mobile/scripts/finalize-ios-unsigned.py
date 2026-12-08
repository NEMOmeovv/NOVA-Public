from __future__ import annotations

import argparse
import hashlib
import json
import zipfile
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Inject NOVA iOS mTLS identity without changing IPA ZIP structure."
    )
    parser.add_argument("unsigned_ipa")
    parser.add_argument("--repo-root", required=True)
    args = parser.parse_args()

    repo_root = Path(args.repo_root).resolve()
    mobile_root = repo_root / "mobile"
    src = Path(args.unsigned_ipa).resolve()
    mtls = mobile_root / "secure" / "ios_client_apple.p12"
    passphrase = mobile_root / "secure" / "ios_client.passphrase"
    manifest_path = repo_root / "release" / "manifest.json"

    if not src.is_file():
        raise SystemExit(f"Unsigned IPA not found: {src}")
    if not mtls.is_file():
        raise SystemExit(f"iOS mTLS identity not found: {mtls}")
    if not passphrase.is_file():
        raise SystemExit(f"iOS mTLS passphrase not found: {passphrase}")
    if not manifest_path.is_file():
        raise SystemExit(f"Release manifest not found: {manifest_path}")

    secret = passphrase.read_text(encoding="utf-8").strip()
    if not secret:
        raise SystemExit("iOS mTLS passphrase is empty.")

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    version = str(manifest["version"])
    build = int(manifest["builds"]["ios-ipados"]["build"])

    dist = mobile_root / "dist"
    dist.mkdir(parents=True, exist_ok=True)
    out = dist / f"NOVA-{version}-ios-ipados-build{build}-unsigned-with-mtls.ipa"
    tmp = out.with_suffix(".ipa.tmp")

    replacements = {
        "Payload/NOVA.app/ios_client.p12": mtls.read_bytes(),
        "Payload/NOVA.app/ios_client.passphrase": passphrase.read_bytes(),
    }
    replaced: set[str] = set()

    with zipfile.ZipFile(src, "r") as zin, zipfile.ZipFile(tmp, "w") as zout:
        for info in zin.infolist():
            data = zin.read(info.filename)
            if info.filename in replacements:
                data = replacements[info.filename]
                replaced.add(info.filename)
            zout.writestr(info, data)

    missing = set(replacements) - replaced
    if missing:
        tmp.unlink(missing_ok=True)
        raise SystemExit(
            "Source IPA is missing required placeholders: " + ", ".join(sorted(missing))
        )

    tmp.replace(out)

    with zipfile.ZipFile(out, "r") as archive:
        names = archive.namelist()
        if "Payload/" not in names:
            raise SystemExit("Final IPA is missing the Payload/ directory entry.")
        if "Payload/NOVA.app/" not in names:
            raise SystemExit("Final IPA is missing the NOVA.app directory entry.")
        if any("\\" in name for name in names):
            raise SystemExit("Final IPA contains invalid Windows-style ZIP paths.")
        if archive.read("Payload/NOVA.app/ios_client.passphrase").strip() == b"":
            raise SystemExit("Final IPA contains an empty mTLS passphrase.")
        bad_member = archive.testzip()
        if bad_member is not None:
            raise SystemExit(f"Final IPA failed ZIP validation: {bad_member}")

    digest = hashlib.sha256(out.read_bytes()).hexdigest()
    metadata = {
        "product": "NOVA",
        "version": version,
        "platform": "ios-ipados",
        "build": build,
        "signed": False,
        "mtls_identity": "local-password-protected",
        "filename": out.name,
        "size": out.stat().st_size,
        "sha256": digest,
        "payload_dir_entry": True,
        "zip_paths": "posix",
    }
    (dist / "ios-finalized-info.json").write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    print(f"mTLS injected: {out}")
    print(f"SHA-256: {digest}")
    print("Note: IPA is still unsigned; Apple code signing is required before launch.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
