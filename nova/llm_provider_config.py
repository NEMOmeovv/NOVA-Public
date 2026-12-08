"""Persistent selection for NOVA's LLM provider, model, and reasoning."""
from __future__ import annotations

import json
import re
from copy import deepcopy
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "data" / "llm_provider.json"

ALLOWED_PROVIDERS = {"local", "gemini", "codex"}

GEMINI_MODEL_SPECS = {
    "gemini-3.8-flash": {
        "label": "Gemini 3.8 Flash",
        "reasoning_levels": ["low", "medium", "high"],
        "default_reasoning": "medium",
    },
    "gemini-3.6-flash": {
        "label": "Gemini 3.6 Flash",
        "reasoning_levels": ["minimal", "low", "medium", "high"],
        "default_reasoning": "medium",
    },
    "gemini-3.5-flash-lite": {
        "label": "Gemini 3.5 Flash-Lite",
        "reasoning_levels": ["minimal", "low", "medium", "high"],
        "default_reasoning": "minimal",
    },
    "gemini-3.1-flash-lite": {
        "label": "Gemini 3.1 Flash-Lite",
        "reasoning_levels": ["minimal", "low", "medium", "high"],
        "default_reasoning": "minimal",
    },
    "gemini-3.1-pro-preview": {
        "label": "Gemini 3.1 Pro Preview",
        "reasoning_levels": ["low", "medium", "high"],
        "default_reasoning": "high",
    },
}

CODEX_REASONING_LEVELS = {"auto", "low", "medium", "high", "xhigh", "max", "ultra"}
_MODEL_ID_RE = re.compile(r"^[A-Za-z0-9._:-]{1,120}$")

DEFAULT_CONFIG = {
    "provider": "local",
    "gemini": {
        "model": "gemini-3.8-flash",
        "reasoning": "medium",
    },
    "codex": {
        "model": "auto",
        "reasoning": "auto",
    },
}


def _read_config() -> dict:
    data = {}
    try:
        raw = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            data = raw
    except (FileNotFoundError, OSError, json.JSONDecodeError):
        pass

    result = deepcopy(DEFAULT_CONFIG)

    provider = str(data.get("provider", "")).strip().lower()
    if provider in ALLOWED_PROVIDERS:
        result["provider"] = provider

    for name in ("gemini", "codex"):
        source = data.get(name)
        if isinstance(source, dict):
            result[name].update(
                {
                    key: str(value).strip()
                    for key, value in source.items()
                    if key in {"model", "reasoning"} and value is not None
                }
            )

    # Backward-compatible flat keys, if an older development build wrote them.
    if data.get("gemini_model"):
        result["gemini"]["model"] = str(data["gemini_model"]).strip()
    if data.get("gemini_reasoning"):
        result["gemini"]["reasoning"] = str(data["gemini_reasoning"]).strip()
    if data.get("codex_model"):
        result["codex"]["model"] = str(data["codex_model"]).strip()
    if data.get("codex_reasoning"):
        result["codex"]["reasoning"] = str(data["codex_reasoning"]).strip()

    model = result["gemini"]["model"]
    if model not in GEMINI_MODEL_SPECS:
        result["gemini"] = deepcopy(DEFAULT_CONFIG["gemini"])
    else:
        levels = GEMINI_MODEL_SPECS[model]["reasoning_levels"]
        if result["gemini"]["reasoning"] not in levels:
            result["gemini"]["reasoning"] = GEMINI_MODEL_SPECS[model][
                "default_reasoning"
            ]

    codex_model = result["codex"]["model"]
    if codex_model != "auto" and not _MODEL_ID_RE.fullmatch(codex_model):
        result["codex"]["model"] = "auto"
    if result["codex"]["reasoning"] not in CODEX_REASONING_LEVELS:
        result["codex"]["reasoning"] = "auto"

    return result


def _write_config(data: dict) -> None:
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    temp = CONFIG_PATH.with_suffix(".tmp")
    temp.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temp.replace(CONFIG_PATH)


def get_provider() -> str:
    return _read_config()["provider"]


def get_llm_config() -> dict:
    return _read_config()


def set_provider(provider: str) -> str:
    return update_llm_config(provider=provider)["provider"]


def update_llm_config(
    *,
    provider: str | None = None,
    gemini_model: str | None = None,
    gemini_reasoning: str | None = None,
    codex_model: str | None = None,
    codex_reasoning: str | None = None,
) -> dict:
    data = _read_config()

    if provider is not None:
        value = str(provider).strip().lower()
        if value not in ALLOWED_PROVIDERS:
            raise ValueError("지원하지 않는 LLM Provider입니다.")
        data["provider"] = value

    if gemini_model is not None:
        model = str(gemini_model).strip()
        if model not in GEMINI_MODEL_SPECS:
            raise ValueError("지원하지 않는 Gemini 모델입니다.")
        data["gemini"]["model"] = model
        supported = GEMINI_MODEL_SPECS[model]["reasoning_levels"]
        if data["gemini"]["reasoning"] not in supported:
            data["gemini"]["reasoning"] = GEMINI_MODEL_SPECS[model][
                "default_reasoning"
            ]

    if gemini_reasoning is not None:
        level = str(gemini_reasoning).strip().lower()
        model = data["gemini"]["model"]
        if level not in GEMINI_MODEL_SPECS[model]["reasoning_levels"]:
            raise ValueError(
                f"{model}에서 지원하지 않는 Gemini 추론 수준입니다."
            )
        data["gemini"]["reasoning"] = level

    if codex_model is not None:
        model = str(codex_model).strip()
        if model != "auto" and not _MODEL_ID_RE.fullmatch(model):
            raise ValueError("올바르지 않은 Codex 모델 ID입니다.")
        data["codex"]["model"] = model

    if codex_reasoning is not None:
        level = str(codex_reasoning).strip().lower()
        if level not in CODEX_REASONING_LEVELS:
            raise ValueError("지원하지 않는 Codex 추론 수준입니다.")
        data["codex"]["reasoning"] = level

    _write_config(data)
    return data


def gemini_model_options() -> list[dict]:
    return [
        {
            "id": model_id,
            "label": spec["label"],
            "reasoning_levels": list(spec["reasoning_levels"]),
            "default_reasoning": spec["default_reasoning"],
        }
        for model_id, spec in GEMINI_MODEL_SPECS.items()
    ]
