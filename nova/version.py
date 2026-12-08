"""NOVA product/build version metadata."""

from __future__ import annotations

import json
import platform
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST_PATH = ROOT / "release" / "manifest.json"


@lru_cache(maxsize=1)
def release_manifest() -> dict:
    try:
        data = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def product_version() -> str:
    return str(release_manifest().get("version") or "0.0.0-dev")


def release_channel() -> str:
    return str(release_manifest().get("channel") or "dev")


def current_platform_target() -> str:
    system = platform.system().lower()
    machine = platform.machine().lower()

    if system == "linux":
        if machine in {"aarch64", "arm64"}:
            return "linux-arm64"
        if machine in {"x86_64", "amd64"}:
            return "linux-x64"
    if system == "windows":
        return "windows-x64"
    if system == "darwin":
        return "macos-universal"
    return f"{system}-{machine}"


def build_info() -> dict:
    manifest = release_manifest()
    target = current_platform_target()
    builds = manifest.get("builds") or {}
    platform_build = builds.get(target) or {}

    return {
        "product": manifest.get("product", "NOVA"),
        "version": product_version(),
        "channel": release_channel(),
        "core_api": manifest.get("core_api", 1),
        "platform": target,
        "build": platform_build.get("build", 0),
        "status": platform_build.get("status", "unknown"),
    }
