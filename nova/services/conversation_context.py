"""Lightweight conversational context resolution for NOVA.

This module deliberately avoids an extra LLM call. It detects short Korean
follow-ups, keeps recent tool state usable, and creates a compact context hint
for the main chat model only when needed.
"""

from __future__ import annotations

import re

_REFERENCE_RE = re.compile(
    r"(그거|그게|그건|그걸|그걸로|그거랑|그거지|그거잖|그렇지|그럼|그러면|"
    r"그래서|그러니까|아까|방금|저거|저게|저건|이거|이게|이건|그것|그게)"
)

_SHORT_FOLLOWUPS = {
    "응", "어", "ㅇㅇ", "네", "그래", "맞아", "맞지", "맞네",
    "그렇지", "그거지", "그게 그거지", "그게 그거잖아",
    "그래서?", "그럼?", "그러면?", "그건?", "그거?", "왜?",
}

_RETRY_RE = re.compile(
    r"(다시|재시도|한번 더|한 번 더|또 해|다시 해|다시봐|다시 봐|"
    r"다시 확인|재확인|한번만 더|한 번만 더)"
)


def _content(item: dict | None) -> str:
    return str((item or {}).get("content", "")).strip()


def _previous_turns(messages: list[dict]) -> tuple[dict | None, dict | None]:
    """Return (previous user, previous assistant) before the latest user turn."""
    if not messages:
        return None, None

    prev_user = None
    prev_assistant = None
    for item in reversed(messages[:-1]):
        role = item.get("role")
        if role == "assistant" and prev_assistant is None:
            prev_assistant = item
        elif role == "user" and prev_user is None:
            prev_user = item
        if prev_user is not None and prev_assistant is not None:
            break
    return prev_user, prev_assistant


def is_contextual_followup(messages: list[dict]) -> bool:
    if len(messages) < 2:
        return False

    latest = _content(messages[-1])
    if not latest or len(latest) > 90:
        return False

    compact = re.sub(r"\s+", " ", latest).strip()
    if compact in _SHORT_FOLLOWUPS:
        return True
    if _REFERENCE_RE.search(compact):
        return True

    # Very short requests often omit the subject because it was just discussed.
    if len(compact) <= 24 and re.search(
        r"(해줘|해봐|보여줘|알려줘|확인해|봐줘|어때|맞아|맞지|왜|어떻게|뭐야)$",
        compact,
    ):
        return True
    return False


def previous_tool_retry(messages: list[dict]) -> dict | None:
    """Reuse the most recent nearby tool call for explicit retry requests."""
    if len(messages) < 2:
        return None

    latest = _content(messages[-1])
    if not latest or len(latest) > 60 or not _RETRY_RE.search(latest):
        return None

    # A short acknowledgement may sit between the tool result and "다시 해봐".
    for item in reversed(messages[-7:-1]):
        if item.get("role") != "assistant":
            continue
        skill = str(item.get("skill") or "").strip()
        tool_args = item.get("tool_args")
        if skill and isinstance(tool_args, dict):
            return {"name": skill, "args": dict(tool_args)}

    return None


def fast_contextual_reply(messages: list[dict]) -> str | None:
    """Handle obvious conversational acts without invoking the LLM."""
    if len(messages) < 2:
        return None

    latest = re.sub(r"\s+", " ", _content(messages[-1])).strip(" .!?？~")
    if not latest:
        return None

    # Pure acknowledgements do not need generation.
    if latest in {"응", "어", "ㅇㅇ", "오케이", "알겠어", "알았다", "그래"}:
        return "네."

    # Very short "what?" reactions normally refer to the immediately preceding answer.
    if latest in {"뭐", "뭔데", "뭐라고", "무슨 말이야", "뭔 말이야", "뭔 소리야"}:
        _, previous_assistant = _previous_turns(messages)
        previous_text = _content(previous_assistant)
        if (
            "LUCID" in previous_text
            and ("접근할 수 없습니다" in previous_text or "연결을 확인하지 못했습니다" in previous_text)
        ):
            return (
                "주인님, 방금 말은 LUCID Vault에 접근하지 못해서 "
                "연결 확인이 실패했다는 뜻입니다."
            )
        if previous_text:
            return f"주인님, 방금 말씀드린 내용은 '{previous_text[:240]}'라는 뜻입니다."

    # "왜?" after a tool result should use the actual tool error, not invent a cause.
    if latest in {"왜", "왜지", "왜 그래", "왜 그런거야", "왜 그런 거야"}:
        for item in reversed(messages[-5:-1]):
            if item.get("role") != "assistant":
                continue
            skill_context = item.get("skill_context")
            if isinstance(skill_context, dict):
                error = str(skill_context.get("error") or "").strip()
                message = str(skill_context.get("message") or "").strip()
                if error:
                    return f"주인님, 직전 실행에서 확인된 원인은 {error}입니다."
                if message and any(word in message for word in ("실패", "오류", "없", "불가")):
                    return f"주인님, 직전 실행 결과는 {message}"
            previous_text = _content(item)
            if any(word in previous_text for word in ("실패", "못했습니다", "접근할 수 없습니다", "오류")):
                return (
                    "주인님, 직전 결과에는 실패 상태만 확인됐고 구체 원인은 포함되지 않았습니다. "
                    "따라서 현재 확인된 범위 이상으로 원인을 추측하면 안 됩니다."
                )
            break

    # Explicit equivalence/recognition statements are common Korean ellipsis.
    if re.fullmatch(
        r"(?:(?:결국|그러니까)\s*)?(?:그게\s*)?그거(?:지|잖아|잖어|네|군)",
        latest,
    ) or latest in {"같은 거지", "결국 같은 거네", "그게 같은 거지"}:
        _, previous_assistant = _previous_turns(messages)
        previous_text = _content(previous_assistant)
        if (
            "LUCID" in previous_text
            and "연결" in previous_text
            and ("Vault" in previous_text or "접근" in previous_text)
        ):
            return (
                "네, 주인님. 결국 LUCID Vault에 접근하지 못해서 "
                "연결 확인도 실패한 같은 문제입니다."
            )
        return "네, 주인님. 결국 같은 맥락입니다."

    return None


def context_query(messages: list[dict]) -> str:
    """Create a better memory-retrieval query without calling an LLM."""
    if not messages:
        return ""

    latest = _content(messages[-1])
    if not is_contextual_followup(messages):
        return latest

    previous_user, previous_assistant = _previous_turns(messages)
    pieces = []
    if previous_user:
        pieces.append(_content(previous_user))
    if previous_assistant:
        # Keep only a short slice; this is for retrieval keywords, not generation.
        pieces.append(_content(previous_assistant)[:500])
    pieces.append(latest)
    return " ".join(piece for piece in pieces if piece).strip()


def build_context_hint(messages: list[dict]) -> str:
    """Build a compact hidden hint for the main response model."""
    if not is_contextual_followup(messages):
        return ""

    latest = _content(messages[-1])
    previous_user, previous_assistant = _previous_turns(messages)
    previous_user_text = _content(previous_user)
    previous_assistant_text = _content(previous_assistant)

    if not previous_assistant_text and not previous_user_text:
        return ""

    skill = str((previous_assistant or {}).get("skill") or "").strip()
    skill_line = f"직전 실행 도구: {skill}\n" if skill else ""
    skill_context = (previous_assistant or {}).get("skill_context")
    skill_context_line = (
        f"직전 도구 상태: {skill_context}\n"
        if isinstance(skill_context, dict) and skill_context
        else ""
    )

    equivalence_note = ""
    if re.search(r"그게\s*그거(?:지|잖|네)?", latest):
        equivalence_note = (
            "현재 표현은 직전 설명의 두 표현/상태가 사실상 같은 뜻이라는 "
            "확인 또는 지적으로 우선 해석하십시오. "
        )

    return (
        "\n\n[현재 발화의 대화 맥락]\n"
        "현재 사용자 발화는 독립된 새 질문보다 직전 대화에 이어지는 생략형/지시형 발화일 가능성이 높습니다.\n"
        f"직전 사용자 발화: {previous_user_text[:900] or '(없음)'}\n"
        f"직전 NOVA 응답: {previous_assistant_text[:1400] or '(없음)'}\n"
        f"{skill_line}"
        f"{skill_context_line}"
        f"현재 사용자 발화: {latest}\n"
        f"{equivalence_note}"
        "'그거/그게/그건/그럼/그래서/아까/방금'은 우선 직전 대화의 가장 자연스러운 대상을 가리킨다고 해석하십시오. "
        "맥락상 자연스러운 해석이 하나면 사용자의 말을 다시 설명해 달라고 요구하지 말고 바로 이어서 답하십시오. "
        "직전 도구 상태에 없는 구체 원인이나 사실을 새로 추측하지 마십시오. "
        "여러 해석이 실제로 충돌할 때만 짧게 확인하십시오."
    )
