"""NOVA device registry and mTLS certificate lifecycle."""

from __future__ import annotations

import hashlib
import os
import re
import secrets
import shutil
import sqlite3
import subprocess
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
DB_PATH = DATA_DIR / "nova_devices.db"
MTLS_DIR = ROOT / "caddy" / "mtls"
CA_CERT = MTLS_DIR / "nova_device_ca.crt"
CA_KEY = MTLS_DIR / "private" / "nova_device_ca.key"
ALLOWED_DIR = MTLS_DIR / "allowed"
ISSUED_DIR = MTLS_DIR / "issued"
ALLOWED_BUNDLE = ROOT / "caddy" / "mtls" / "allowed_clients.pem"
CADDYFILE = ROOT / "caddy" / "Caddyfile"
CADDY_BIN = ROOT / "bin" / "caddy"
DUCKDNS_TOKEN = ROOT / ".secrets" / "duckdns_token"

PLATFORMS = {
    "windows": "Windows",
    "android": "Android",
    "ios_ipados": "iPhone / iPad",
    "macos": "macOS",
    "other": "기타",
}

SEED_DEVICES = {}


def _connect() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _ensure_dirs() -> None:
    for path in (ALLOWED_DIR, ISSUED_DIR, MTLS_DIR / "private"):
        path.mkdir(parents=True, exist_ok=True)
        try:
            path.chmod(0o700)
        except OSError:
            pass


def init_device_registry() -> None:
    _ensure_dirs()
    with _connect() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS devices (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                platform TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'active',
                cert_file TEXT NOT NULL,
                fingerprint TEXT NOT NULL,
                created_at TEXT NOT NULL,
                revoked_at TEXT,
                last_seen_at TEXT,
                app_version_name TEXT,
                app_version_code INTEGER
            )
            """
        )

        columns = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(devices)").fetchall()
        }
        if "last_seen_at" not in columns:
            conn.execute("ALTER TABLE devices ADD COLUMN last_seen_at TEXT")
        if "app_version_name" not in columns:
            conn.execute("ALTER TABLE devices ADD COLUMN app_version_name TEXT")
        if "app_version_code" not in columns:
            conn.execute("ALTER TABLE devices ADD COLUMN app_version_code INTEGER")
        conn.commit()

        for name, (platform, source_name) in SEED_DEVICES.items():
            source = MTLS_DIR / "clients" / source_name
            if not source.is_file():
                continue

            row = conn.execute(
                "SELECT id, status, cert_file FROM devices WHERE name = ?",
                (name,),
            ).fetchone()

            if row is None:
                device_id = uuid.uuid4().hex
                destination = ALLOWED_DIR / f"{device_id}.crt"
                shutil.copy2(source, destination)
                fingerprint = _fingerprint(destination)
                conn.execute(
                    """
                    INSERT INTO devices
                    (id, name, platform, status, cert_file, fingerprint, created_at)
                    VALUES (?, ?, ?, 'active', ?, ?, ?)
                    """,
                    (
                        device_id,
                        name,
                        platform,
                        destination.name,
                        fingerprint,
                        _utc_now(),
                    ),
                )
            elif row["status"] == "active":
                destination = ALLOWED_DIR / row["cert_file"]
                if not destination.is_file():
                    shutil.copy2(source, destination)
        conn.commit()

    _rebuild_allowed_bundle()


def _rebuild_allowed_bundle() -> None:
    """Rebuild the exact client-certificate allowlist used by Caddy."""
    with _connect() as conn:
        rows = conn.execute(
            "SELECT cert_file FROM devices WHERE status = 'active' ORDER BY name"
        ).fetchall()

    bundle = bytearray()
    for row in rows:
        cert = ALLOWED_DIR / row["cert_file"]
        if cert.is_file():
            bundle.extend(cert.read_bytes())
            if not bundle.endswith(b"\n"):
                bundle.extend(b"\n")

    temp = ALLOWED_BUNDLE.with_suffix(".tmp")
    temp.write_bytes(bytes(bundle))
    temp.chmod(0o600)
    temp.replace(ALLOWED_BUNDLE)


def _fingerprint(cert_path: Path) -> str:
    der = subprocess.run(
        ["openssl", "x509", "-in", str(cert_path), "-outform", "DER"],
        capture_output=True,
        check=True,
    ).stdout
    return hashlib.sha256(der).hexdigest().upper()


def _certificate_expiry(cert_path: Path) -> str | None:
    if not cert_path.is_file():
        return None

    result = subprocess.run(
        ["openssl", "x509", "-in", str(cert_path), "-noout", "-enddate"],
        capture_output=True,
        text=True,
        timeout=5,
        check=False,
    )
    if result.returncode != 0:
        return None

    line = result.stdout.strip()
    if not line.startswith("notAfter="):
        return None

    value = line.split("=", 1)[1].strip()
    try:
        parsed = datetime.strptime(
            value,
            "%b %d %H:%M:%S %Y %Z",
        ).replace(tzinfo=timezone.utc)
    except ValueError:
        return None
    return parsed.replace(microsecond=0).isoformat()


def _reload_caddy() -> None:
    env = os.environ.copy()
    if DUCKDNS_TOKEN.is_file():
        env["DUCKDNS_API_TOKEN"] = DUCKDNS_TOKEN.read_text(
            encoding="utf-8"
        ).strip()

    result = subprocess.run(
        [
            str(CADDY_BIN),
            "reload",
            "--config",
            str(CADDYFILE),
            "--adapter",
            "caddyfile",
            "--force",
        ],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        raise RuntimeError(f"Caddy reload 실패: {detail[-1000:]}")


def _safe_common_name(device_id: str) -> str:
    return f"NOVA-{device_id[:12]}"


def _make_p12(
    device_id: str,
    name: str,
    platform: str,
) -> tuple[str, str, Path]:
    if not CA_CERT.is_file() or not CA_KEY.is_file():
        raise RuntimeError("NOVA Device CA가 준비되지 않았습니다.")

    extension = ".pfx" if platform == "windows" else ".p12"
    filename = f"NOVA-{device_id[:12]}{extension}"
    password = secrets.token_urlsafe(16)
    issued_path = ISSUED_DIR / f"{device_id}{extension}"

    with tempfile.TemporaryDirectory(prefix="nova-device-") as tmp:
        tmp_path = Path(tmp)
        key = tmp_path / "client.key"
        csr = tmp_path / "client.csr"
        cert = tmp_path / "client.crt"
        ext = tmp_path / "client.ext"
        serial = tmp_path / "ca.serial"

        ext.write_text(
            "basicConstraints=critical,CA:FALSE\n"
            "keyUsage=critical,digitalSignature\n"
            "extendedKeyUsage=clientAuth\n",
            encoding="utf-8",
        )

        subprocess.run(
            [
                "openssl",
                "req",
                "-new",
                "-newkey",
                "rsa:2048",
                "-nodes",
                "-keyout",
                str(key),
                "-out",
                str(csr),
                "-subj",
                f"/CN={_safe_common_name(device_id)}",
            ],
            capture_output=True,
            check=True,
        )

        subprocess.run(
            [
                "openssl",
                "x509",
                "-req",
                "-sha256",
                "-days",
                "825",
                "-in",
                str(csr),
                "-CA",
                str(CA_CERT),
                "-CAkey",
                str(CA_KEY),
                "-CAserial",
                str(serial),
                "-CAcreateserial",
                "-out",
                str(cert),
                "-extfile",
                str(ext),
            ],
            capture_output=True,
            check=True,
        )

        completed = subprocess.run(
            [
                "openssl",
                "pkcs12",
                "-export",
                "-out",
                str(issued_path),
                "-inkey",
                str(key),
                "-in",
                str(cert),
                "-certfile",
                str(CA_CERT),
                "-passout",
                "stdin",
                "-name",
                f"NOVA {name}",
            ],
            input=password.encode("utf-8"),
            capture_output=True,
            check=True,
        )
        _ = completed

        cert_destination = ALLOWED_DIR / f"{device_id}.crt"
        shutil.copy2(cert, cert_destination)
        cert_destination.chmod(0o600)
        issued_path.chmod(0o600)

    return filename, password, issued_path


def list_devices() -> list[dict]:
    init_device_registry()
    with _connect() as conn:
        rows = conn.execute(
            """
            SELECT id, name, platform, status, cert_file, fingerprint,
                   created_at, revoked_at, last_seen_at,
                   app_version_name, app_version_code
            FROM devices
            ORDER BY created_at ASC
            """
        ).fetchall()

    devices: list[dict] = []
    for row in rows:
        cert_path = ALLOWED_DIR / row["cert_file"]
        devices.append(
            {
                "id": row["id"],
                "name": row["name"],
                "platform": PLATFORMS.get(row["platform"], row["platform"]),
                "platform_id": row["platform"],
                "status": row["status"],
                "fingerprint": row["fingerprint"],
                "created_at": row["created_at"],
                "revoked_at": row["revoked_at"],
                "expires_at": _certificate_expiry(cert_path),
                "last_seen_at": row["last_seen_at"],
                "app_version_name": row["app_version_name"],
                "app_version_code": row["app_version_code"],
            }
        )
    return devices


def record_app_heartbeat(
    platform: str,
    version_name: str | None,
    version_code: int | None,
) -> dict:
    init_device_registry()

    platform = (platform or "").strip().lower()
    if platform == "ios":
        platform = "ios_ipados"
    if platform not in {"android", "ios_ipados"}:
        raise ValueError("지원하지 않는 앱 플랫폼입니다.")

    clean_version_name = (version_name or "").strip()[:40] or None
    clean_version_code = version_code
    if clean_version_code is not None:
        clean_version_code = int(clean_version_code)
        if clean_version_code < 0 or clean_version_code > 2_147_483_647:
            raise ValueError("잘못된 앱 versionCode입니다.")

    with _connect() as conn:
        row = conn.execute(
            """
            SELECT id
            FROM devices
            WHERE status = 'active'
              AND platform = ?
              AND name LIKE '%NOVA App%'
            ORDER BY created_at DESC
            LIMIT 1
            """,
            (platform,),
        ).fetchone()

        if row is None:
            return {"ok": True, "matched": False}

        conn.execute(
            """
            UPDATE devices
            SET last_seen_at = ?,
                app_version_name = ?,
                app_version_code = ?
            WHERE id = ?
            """,
            (
                _utc_now(),
                clean_version_name,
                clean_version_code,
                row["id"],
            ),
        )
        conn.commit()

    return {"ok": True, "matched": True, "device_id": row["id"]}


def register_device(name: str, platform: str) -> dict:
    init_device_registry()

    name = name.strip()
    platform = platform.strip().lower()
    if not name or len(name) > 80:
        raise ValueError("기기 이름은 1~80자로 입력하십시오.")
    if platform not in PLATFORMS:
        raise ValueError("지원하지 않는 기기 종류입니다.")

    device_id = uuid.uuid4().hex
    filename, password, issued_path = _make_p12(device_id, name, platform)
    cert_path = ALLOWED_DIR / f"{device_id}.crt"

    try:
        fingerprint = _fingerprint(cert_path)
        with _connect() as conn:
            conn.execute(
                """
                INSERT INTO devices
                (id, name, platform, status, cert_file, fingerprint, created_at)
                VALUES (?, ?, ?, 'active', ?, ?, ?)
                """,
                (
                    device_id,
                    name,
                    platform,
                    cert_path.name,
                    fingerprint,
                    _utc_now(),
                ),
            )
            conn.commit()
        _rebuild_allowed_bundle()

        try:
            _reload_caddy()
        except Exception:
            with _connect() as conn:
                conn.execute("DELETE FROM devices WHERE id = ?", (device_id,))
                conn.commit()
            cert_path.unlink(missing_ok=True)
            _rebuild_allowed_bundle()
            issued_path.unlink(missing_ok=True)
            raise

        return {
            "id": device_id,
            "name": name,
            "platform": PLATFORMS[platform],
            "filename": filename,
            "download_url": f"/api/devices/{device_id}/download",
            "password": password,
        }
    except Exception:
        cert_path.unlink(missing_ok=True)
        issued_path.unlink(missing_ok=True)
        raise


def revoke_device(device_id: str) -> dict:
    init_device_registry()
    with _connect() as conn:
        row = conn.execute(
            "SELECT * FROM devices WHERE id = ?",
            (device_id,),
        ).fetchone()
        if row is None:
            raise ValueError("등록된 기기를 찾을 수 없습니다.")
        if row["status"] == "revoked":
            return {"ok": True, "status": "revoked"}

        conn.execute(
            """
            UPDATE devices
            SET status = 'revoked', revoked_at = ?
            WHERE id = ?
            """,
            (_utc_now(), device_id),
        )
        conn.commit()

    (ALLOWED_DIR / row["cert_file"]).unlink(missing_ok=True)
    _rebuild_allowed_bundle()
    for candidate in ISSUED_DIR.glob(f"{device_id}.*"):
        candidate.unlink(missing_ok=True)

    try:
        _reload_caddy()
    except Exception:
        # Keep the database state explicit; Caddy will be retried on the
        # next registry change/reload.
        raise

    return {"ok": True, "status": "revoked"}


def delete_download(device_id: str) -> None:
    for candidate in ISSUED_DIR.glob(f"{device_id}.*"):
        candidate.unlink(missing_ok=True)


def get_download(device_id: str) -> tuple[Path, str]:
    init_device_registry()
    with _connect() as conn:
        row = conn.execute(
            "SELECT * FROM devices WHERE id = ?",
            (device_id,),
        ).fetchone()

    if row is None:
        raise ValueError("등록된 기기를 찾을 수 없습니다.")
    if row["status"] != "active":
        raise ValueError("비활성화된 기기의 인증서는 다운로드할 수 없습니다.")

    matches = list(ISSUED_DIR.glob(f"{device_id}.*"))
    if not matches:
        raise ValueError("다운로드 가능한 인증서가 없습니다. 재발급이 필요합니다.")

    return matches[0], row["name"]


def reissue_device(device_id: str) -> dict:
    init_device_registry()
    with _connect() as conn:
        row = conn.execute(
            "SELECT * FROM devices WHERE id = ?",
            (device_id,),
        ).fetchone()
    if row is None:
        raise ValueError("등록된 기기를 찾을 수 없습니다.")

    filename, password, issued_path = _make_p12(
        device_id,
        row["name"],
        row["platform"],
    )
    cert_path = ALLOWED_DIR / f"{device_id}.crt"
    fingerprint = _fingerprint(cert_path)

    with _connect() as conn:
        conn.execute(
            """
            UPDATE devices
            SET status = 'active', cert_file = ?, fingerprint = ?,
                created_at = ?, revoked_at = NULL,
                last_seen_at = NULL,
                app_version_name = NULL,
                app_version_code = NULL
            WHERE id = ?
            """,
            (cert_path.name, fingerprint, _utc_now(), device_id),
        )
        conn.commit()

    _rebuild_allowed_bundle()
    try:
        _reload_caddy()
    except Exception:
        raise

    return {
        "id": device_id,
        "name": row["name"],
        "platform": PLATFORMS.get(row["platform"], row["platform"]),
        "filename": filename,
        "download_url": f"/api/devices/{device_id}/download",
        "password": password,
    }
