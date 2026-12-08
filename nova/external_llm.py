"""Optional external LLM providers for NOVA.

Free-oriented integrations:
- Gemini API: Google AI Studio API key + Gemini 3.8 Flash free tier.
- Codex CLI: ChatGPT-plan authentication, without an OpenAI API key.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from .api_key_config import read_gemini_api_key
from .llm_provider_config import (
    GEMINI_MODEL_SPECS,
    gemini_model_options,
    get_llm_config,
)

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CODEX_TIMEOUT = 180
DEFAULT_GEMINI_MODEL = "gemini-3.8-flash"


def _build_prompt(messages: list[dict]) -> tuple[str, list[dict]]:
    system_parts: list[str] = []
    history: list[dict] = []

    for item in messages:
        role = item.get("role")
        content = str(item.get("content", "")).strip()
        if not content:
            continue
        if role == "system":
            system_parts.append(content)
        elif role in {"user", "assistant"}:
            history.append({"role": role, "content": content})

    system = "\n\n".join(system_parts).strip()
    return system, history


def _gemini_contents(history: list[dict]):
    from google.genai import types

    contents = []
    for item in history:
        role = "model" if item["role"] == "assistant" else "user"
        contents.append(
            types.Content(
                role=role,
                parts=[types.Part.from_text(text=item["content"])],
            )
        )
    return contents


def gemini_available() -> bool:
    return bool(read_gemini_api_key())




def _gemini_level_for_budget(model: str, budget: int | None) -> str:
    spec = GEMINI_MODEL_SPECS.get(model) or GEMINI_MODEL_SPECS[DEFAULT_GEMINI_MODEL]
    levels = list(spec["reasoning_levels"])
    if budget is None:
        return str(spec["default_reasoning"])
    if int(budget) == -1:
        return levels[-1]

    value = max(0, int(budget))
    if value == 0:
        preferred = "minimal" if "minimal" in levels else "low"
    elif value <= 192:
        preferred = "medium" if "medium" in levels else "low"
    else:
        preferred = "high" if "high" in levels else levels[-1]

    return preferred if preferred in levels else levels[0]


def _gemini_output_limit_for_level(max_tokens: int, level: str) -> int:
    reserve = {
        "minimal": 128,
        "low": 512,
        "medium": 1024,
        "high": 4096,
    }.get(str(level).lower(), 1024)
    return max(1, int(max_tokens)) + reserve


def _thinking_level_enum(types, level: str):
    value = str(level).strip().upper()
    try:
        return types.ThinkingLevel(value)
    except ValueError as exc:
        raise ValueError(f"지원하지 않는 Gemini 추론 수준입니다: {level}") from exc


def _gemini_output_limit(max_tokens: int, thinking_budget: int | None) -> tuple[int, int]:
    requested = 0 if thinking_budget is None else int(thinking_budget)
    if requested < -1:
        requested = -1

    if requested == -1:
        limit = max(int(max_tokens), 2048)
    elif requested > 0:
        limit = max(1, int(max_tokens)) + requested
    else:
        limit = max(1, int(max_tokens))
    return requested, limit


def _gemini_response_text(response) -> str:
    text = (getattr(response, "text", None) or "").strip()
    if text:
        return text

    parts = []
    for candidate in getattr(response, "candidates", None) or []:
        content = getattr(candidate, "content", None)
        for part in getattr(content, "parts", None) or []:
            if getattr(part, "thought", False):
                continue
            value = getattr(part, "text", None)
            if value:
                parts.append(str(value))
    return "\n".join(parts).strip()


def gemini_complete(
    messages: list[dict],
    max_tokens: int = 512,
    temperature: float = 0.7,
    thinking_budget: int | None = None,
    thinking_level: str | None = None,
    model: str | None = None,
) -> str:
    api_key = read_gemini_api_key()
    if not api_key:
        raise RuntimeError("Gemini API Key가 설정되지 않았습니다.")

    try:
        from google import genai
        from google.genai import types
    except ImportError as exc:
        raise RuntimeError(
            "google-genai가 설치되지 않았습니다. requirements를 설치하십시오."
        ) from exc

    system, history = _build_prompt(messages)
    if not history:
        raise RuntimeError("Gemini 요청에 사용자 메시지가 없습니다.")

    client = genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(
            timeout=30_000,
            retry_options=types.HttpRetryOptions(
                attempts=1,
                initial_delay=1.0,
                max_delay=2.0,
                exp_base=2.0,
                jitter=0.2,
                http_status_codes=[408, 429, 500, 502, 503, 504],
            ),
        ),
    )
    settings = get_llm_config()["gemini"]
    selected_model = (
        str(model or os.getenv("NOVA_GEMINI_MODEL") or settings["model"]).strip()
    )
    if selected_model not in GEMINI_MODEL_SPECS:
        raise RuntimeError(f"지원하지 않는 Gemini 모델입니다: {selected_model}")

    if thinking_level is not None:
        selected_level = str(thinking_level).strip().lower()
        if selected_level not in GEMINI_MODEL_SPECS[selected_model]["reasoning_levels"]:
            raise RuntimeError(
                f"{selected_model}에서 지원하지 않는 추론 수준입니다: {selected_level}"
            )
        output_limit = _gemini_output_limit_for_level(max_tokens, selected_level)
        thinking_config = types.ThinkingConfig(
            thinking_level=_thinking_level_enum(types, selected_level),
            include_thoughts=False,
        )
    elif thinking_budget is not None:
        requested_thinking, output_limit = _gemini_output_limit(
            max_tokens,
            thinking_budget,
        )
        thinking_config = types.ThinkingConfig(
            thinking_budget=requested_thinking,
            include_thoughts=False,
        )
    else:
        selected_level = str(settings["reasoning"]).strip().lower()
        output_limit = _gemini_output_limit_for_level(max_tokens, selected_level)
        thinking_config = types.ThinkingConfig(
            thinking_level=_thinking_level_enum(types, selected_level),
            include_thoughts=False,
        )

    config_kwargs = {
        "temperature": temperature,
        "max_output_tokens": output_limit,
        "thinking_config": thinking_config,
    }
    if system:
        config_kwargs["system_instruction"] = system

    try:
        response = client.models.generate_content(
            model=selected_model,
            contents=_gemini_contents(history),
            config=types.GenerateContentConfig(**config_kwargs),
        )
        try:
            from .services.llm_usage import record_gemini_usage

            record_gemini_usage(
                selected_model,
                getattr(response, "usage_metadata", None),
            )
        except Exception:
            # Usage telemetry must never break a successful model response.
            pass

        text = _gemini_response_text(response)

        if not text:
            finish_reasons = [
                str(getattr(candidate, "finish_reason", "") or "")
                for candidate in response.candidates or []
            ]
            detail = ", ".join(reason for reason in finish_reasons if reason)
            if "MAX_TOKENS" in detail:
                raise RuntimeError(
                    "Gemini 출력 토큰이 thinking에 소진되었습니다. "
                    "출력 한도 또는 reasoning 설정을 조정하십시오."
                )
            raise RuntimeError("Gemini가 텍스트 응답을 반환하지 않았습니다.")
        return text
    except Exception as exc:
        raise RuntimeError(f"Gemini API 요청 실패: {exc}") from exc


def codex_binary() -> str | None:
    binary = shutil.which("codex")
    if binary:
        return binary

    fallback = Path.home() / ".npm-global" / "bin" / "codex"
    if fallback.is_file():
        return str(fallback)

    return None


def codex_logged_in() -> bool:
    binary = codex_binary()
    if not binary:
        return False
    try:
        result = subprocess.run(
            [binary, "login", "status"],
            cwd="/tmp",
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False

    status_text = f"{result.stdout}\n{result.stderr}"
    return result.returncode == 0 and "Logged in" in status_text


def codex_version() -> str | None:
    binary = codex_binary()
    if not binary:
        return None
    try:
        result = subprocess.run(
            [binary, "--version"],
            cwd="/tmp",
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None

    text = (result.stdout or result.stderr).strip()
    return text or None


def codex_available() -> bool:
    return bool(codex_binary()) and codex_logged_in()




def codex_model_options() -> list[dict]:
    cache_path = Path.home() / ".codex" / "models_cache.json"
    options: list[dict] = []
    try:
        data = json.loads(cache_path.read_text(encoding="utf-8"))
        models = data.get("models") if isinstance(data, dict) else []
    except (OSError, json.JSONDecodeError):
        models = []

    for item in models or []:
        if not isinstance(item, dict):
            continue
        slug = str(item.get("slug") or "").strip()
        if not slug or slug == "codex-auto-review":
            continue
        if item.get("visibility") not in {None, "list"}:
            continue

        levels = []
        for entry in item.get("supported_reasoning_levels") or []:
            if isinstance(entry, dict) and entry.get("effort"):
                levels.append(str(entry["effort"]))
            elif isinstance(entry, str):
                levels.append(entry)

        options.append(
            {
                "id": slug,
                "label": str(item.get("display_name") or slug),
                "description": str(item.get("description") or ""),
                "reasoning_levels": levels,
                "default_reasoning": str(
                    item.get("default_reasoning_level") or "auto"
                ),
                "reasoning_selectable": bool(levels),
            }
        )

    return options


def _codex_reasoning_for_model(
    model: str,
    requested: str | None,
) -> str | None:
    level = str(requested or "auto").strip().lower()
    if level == "auto":
        return None

    if model == "auto":
        return level

    for item in codex_model_options():
        if item["id"] != model:
            continue
        if not item["reasoning_selectable"]:
            return None
        return level if level in item["reasoning_levels"] else None

    return level


def _codex_reasoning_from_budget(model: str, budget: int | None) -> str | None:
    if budget is None:
        return None

    options = next(
        (item for item in codex_model_options() if item["id"] == model),
        None,
    )
    levels = list(options.get("reasoning_levels") or []) if options else []
    if not levels:
        if model == "auto":
            levels = ["low", "medium", "high"]
        else:
            return None

    if int(budget) == -1:
        return levels[-1]

    value = max(0, int(budget))
    preferred = "low" if value == 0 else ("medium" if value <= 128 else ("high" if value <= 384 else levels[-1]))
    if preferred in levels:
        return preferred
    if preferred == "high" and "xhigh" in levels:
        return "xhigh"
    return levels[0]


def codex_complete(
    messages: list[dict],
    timeout: int = DEFAULT_CODEX_TIMEOUT,
    model: str | None = None,
    reasoning_effort: str | None = None,
) -> str:
    binary = codex_binary()
    if not binary:
        raise RuntimeError("Codex CLI가 설치되지 않았습니다.")
    if not codex_logged_in():
        raise RuntimeError(
            "Codex CLI가 ChatGPT 계정으로 로그인되지 않았습니다."
        )

    system, history = _build_prompt(messages)
    if not history:
        raise RuntimeError("Codex 요청에 사용자 메시지가 없습니다.")

    prompt_parts = [
        "You are the response engine for NOVA, a personal assistant.",
        "Answer the user's request directly. Do not edit files, run commands, "
        "or perform external actions. Return only the answer that should be "
        "shown to the user.",
    ]
    if system:
        prompt_parts.append(system)

    for item in history:
        speaker = "User" if item["role"] == "user" else "Assistant"
        prompt_parts.append(f"{speaker}:\n{item['content']}")

    prompt = "\n\n".join(prompt_parts)

    with tempfile.NamedTemporaryFile(
        mode="w",
        suffix=".txt",
        prefix="nova-codex-",
        delete=False,
        encoding="utf-8",
    ) as output_file:
        output_path = Path(output_file.name)

    settings = get_llm_config()["codex"]
    selected_model = str(model or settings["model"] or "auto").strip()
    selected_reasoning = _codex_reasoning_for_model(
        selected_model,
        reasoning_effort if reasoning_effort is not None else settings["reasoning"],
    )

    command = [
        binary,
        "--ask-for-approval",
        "never",
    ]
    if selected_model and selected_model != "auto":
        command.extend(["--model", selected_model])
    if selected_reasoning:
        command.extend(
            ["--config", f'model_reasoning_effort="{selected_reasoning}"']
        )
    command.extend([
        "exec",
        "--skip-git-repo-check",
        "--sandbox",
        "read-only",
        "--ephemeral",
        "--output-last-message",
        str(output_path),
        "-",
    ])

    try:
        result = subprocess.run(
            command,
            input=prompt,
            cwd="/tmp",
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )

        if output_path.is_file():
            answer = output_path.read_text(encoding="utf-8").strip()
            if answer:
                return answer

        if result.returncode != 0:
            detail = (result.stderr or result.stdout).strip()
            raise RuntimeError(
                f"Codex CLI 요청 실패: {detail[-1200:]}"
            )

        answer = result.stdout.strip()
        if answer:
            return answer

        raise RuntimeError("Codex CLI가 빈 응답을 반환했습니다.")
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("Codex CLI 요청 시간이 초과되었습니다.") from exc
    finally:
        try:
            output_path.unlink()
        except FileNotFoundError:
            pass


def provider_status() -> dict:
    codex_installed = bool(codex_binary())
    codex_authenticated = codex_logged_in() if codex_installed else False
    config = get_llm_config()
    gemini_settings = config["gemini"]
    codex_settings = config["codex"]
    gemini_model = (
        os.getenv("NOVA_GEMINI_MODEL") or gemini_settings["model"]
    )

    return {
        "gemini": {
            "configured": gemini_available(),
            "model": gemini_model,
            "reasoning": gemini_settings["reasoning"],
            "model_options": gemini_model_options(),
            "free_tier": True,
        },
        "codex": {
            "installed": codex_installed,
            "authenticated": codex_authenticated,
            "version": codex_version() if codex_installed else None,
            "login_method": "ChatGPT" if codex_authenticated else None,
            "model": codex_settings["model"],
            "reasoning": codex_settings["reasoning"],
            "model_options": codex_model_options() if codex_installed else [],
            "free_chatgpt_plan": True,
        },
    }
