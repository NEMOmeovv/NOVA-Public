from __future__ import annotations

import hashlib
import hmac
import json
import os
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Header, HTTPException, Request
from fastapi.responses import FileResponse

from .dependencies import require_user

router = APIRouter(prefix="/api/app-builds", tags=["app-builds"])

ROOT = Path(__file__).resolve().parents[2]
BUILD_DIR = ROOT / "data" / "app_builds"
MANIFEST_FILE = BUILD_DIR / "manifest.json"
DEPLOY_TOKEN_FILE = ROOT / ".secrets" / "mobile_deploy_token"

ANDROID_FILE = BUILD_DIR / "NOVA-Android.apk"
IOS_FILE = BUILD_DIR / "NOVA-iPad.ipa"

MAX_BUILD_BYTES = 100 * 1024 * 1024


def _load_manifest() -> dict:
    try:
        data = json.loads(MANIFEST_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return {}


def _save_manifest(data: dict) -> None:
    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    tmp = MANIFEST_FILE.with_suffix(".json.tmp")
    tmp.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    os.replace(tmp, MANIFEST_FILE)


def _platform_file(platform: str) -> tuple[Path, str]:
    if platform == "android":
        return ANDROID_FILE, "application/vnd.android.package-archive"
    if platform == "ios":
        return IOS_FILE, "application/octet-stream"
    raise HTTPException(status_code=404, detail="지원하지 않는 플랫폼입니다.")


def _build_info(path: Path, platform: str) -> dict:
    exists = path.is_file()
    stat = path.stat() if exists else None
    meta = _load_manifest().get(platform, {})
    if not isinstance(meta, dict):
        meta = {}

    return {
        "platform": platform,
        "ready": exists,
        "filename": path.name,
        "size": stat.st_size if stat else None,
        "updated_at": stat.st_mtime if stat else None,
        "version_name": meta.get("version_name"),
        "version_code": meta.get("version_code"),
        "sha256": meta.get("sha256"),
        "published_at": meta.get("published_at"),
        "download_url": f"/api/app-builds/{platform}/download" if exists else None,
    }


def _require_deploy(authorization: str | None) -> None:
    try:
        token = DEPLOY_TOKEN_FILE.read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise HTTPException(status_code=503, detail="deploy token unavailable") from exc

    if not token or not authorization:
        raise HTTPException(status_code=403, detail="forbidden")

    if not hmac.compare_digest(authorization, "Bearer " + token):
        raise HTTPException(status_code=403, detail="forbidden")


@router.get("")
def app_build_status(request: Request):
    require_user(request)
    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    return {
        "android": _build_info(ANDROID_FILE, "android"),
        "ios": _build_info(IOS_FILE, "ios"),
    }


@router.put("/deploy/{platform}")
async def deploy_app_build(
    platform: str,
    request: Request,
    authorization: str | None = Header(default=None),
    x_nova_version_name: str | None = Header(default=None),
    x_nova_version_code: str | None = Header(default=None),
    x_nova_sha256: str | None = Header(default=None),
):
    _require_deploy(authorization)
    path, _media_type = _platform_file(platform)

    body = await request.body()
    if not body or len(body) > MAX_BUILD_BYTES:
        raise HTTPException(status_code=413, detail="invalid build size")

    actual_sha256 = hashlib.sha256(body).hexdigest()
    expected_sha256 = (x_nova_sha256 or "").strip().lower()
    if expected_sha256 and not hmac.compare_digest(actual_sha256, expected_sha256):
        raise HTTPException(status_code=400, detail="sha256 mismatch")

    version_name = (x_nova_version_name or "").strip() or None
    version_code: int | None = None
    if x_nova_version_code:
        try:
            version_code = int(x_nova_version_code)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="invalid version code") from exc

    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(body)
    tmp.chmod(0o600)
    os.replace(tmp, path)

    manifest = _load_manifest()
    manifest[platform] = {
        "version_name": version_name,
        "version_code": version_code,
        "sha256": actual_sha256,
        "size": len(body),
        "published_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
    }
    _save_manifest(manifest)

    return {"ok": True, **_build_info(path, platform)}


@router.get("/{platform}/download")
def download_app_build(platform: str, request: Request):
    require_user(request)
    path, media_type = _platform_file(platform)

    if not path.is_file():
        raise HTTPException(status_code=404, detail="아직 빌드 파일이 준비되지 않았습니다.")

    return FileResponse(
        path=path,
        filename=path.name,
        media_type=media_type,
        headers={
            "Cache-Control": "private, no-store, no-cache, must-revalidate",
            "Pragma": "no-cache",
        },
    )
