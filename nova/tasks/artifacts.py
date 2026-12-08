"""Artifact persistence for durable tasks."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from . import store

ROOT = Path(__file__).resolve().parents[2]
TASK_DATA_ROOT = ROOT / "data" / "tasks"


def _safe_name(value: str, fallback: str = "artifact") -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", str(value or "")).strip("-._")
    return cleaned[:96] or fallback


def task_directory(task_id: str) -> Path:
    path = TASK_DATA_ROOT / task_id
    path.mkdir(parents=True, exist_ok=True)
    return path


def save_text_artifact(
    task_id: str,
    *,
    title: str,
    text: str,
    step_id: str | None = None,
    artifact_type: str = "text",
    suffix: str = ".txt",
    summary: str | None = None,
) -> dict:
    artifacts_dir = task_directory(task_id) / "artifacts"
    artifacts_dir.mkdir(parents=True, exist_ok=True)

    raw = str(text)
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    file_name = f"{_safe_name(title)}-{digest[:10]}{suffix}"
    path = artifacts_dir / file_name
    path.write_text(raw, encoding="utf-8")

    return store.create_artifact_record(
        task_id,
        artifact_type=artifact_type,
        title=title,
        path=str(path.relative_to(ROOT)),
        step_id=step_id,
        mime_type="text/plain; charset=utf-8",
        size_bytes=path.stat().st_size,
        sha256=digest,
        summary=summary or raw[:1000],
    )


def save_json_artifact(
    task_id: str,
    *,
    title: str,
    data,
    step_id: str | None = None,
    artifact_type: str = "json",
    summary: str | None = None,
) -> dict:
    raw = json.dumps(data, ensure_ascii=False, indent=2, default=str)
    artifact = save_text_artifact(
        task_id,
        title=title,
        text=raw,
        step_id=step_id,
        artifact_type=artifact_type,
        suffix=".json",
        summary=summary or raw[:1000],
    )
    return artifact


def read_artifact_text(artifact: dict, max_chars: int = 6000) -> str:
    raw_path = str(artifact.get("path") or "")
    path = (ROOT / raw_path).resolve()
    if ROOT not in path.parents:
        raise ValueError("artifact path escaped repository root")
    if not path.is_file():
        raise FileNotFoundError(raw_path)
    return path.read_text(encoding="utf-8", errors="replace")[:max_chars]
