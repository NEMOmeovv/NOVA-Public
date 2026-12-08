"""Normal NOVA conversation path with no Skill routing."""
from __future__ import annotations

import time

from ..llm import chat
from ..memory_store import retrieve_context, should_compact, stage_turn
from .conversation_context import (
    context_query,
    fast_contextual_reply,
    is_contextual_followup,
)
from .agent_trace import trace_event
from .lucid_conversation_archive import (
    recent_session_context,
    search_conversation_logs,
)


def process_plain_chat(
    messages: list[dict],
    *,
    latest_user: str,
    session_id: str | None,
    mode: str,
    reasoning: dict,
    request_id: str | None = None,
) -> tuple[dict, bool]:
    started = time.monotonic()
    trace_event(
        "chat.commentary",
        request_id,
        text="사용자 요청을 일반 대화로 처리합니다.",
        mode=mode,
    )
    fast_reply = fast_contextual_reply(messages)
    if fast_reply is not None:
        trace_event(
            "chat.fast_reply",
            request_id,
            text="이전 대화 맥락만으로 바로 답할 수 있어 빠른 응답 경로를 사용합니다.",
            duration_ms=int((time.monotonic() - started) * 1000),
        )
        stage_turn(latest_user, fast_reply)
        return (
            {
                "reply": fast_reply,
                "memories_used": 0,
                "context_fast_path": True,
                "reasoning_mode": mode,
            },
            should_compact(),
        )

    contextual_followup = is_contextual_followup(messages)
    memory_query = context_query(messages) or latest_user
    memories = []
    trace_event(
        "chat.context_start",
        request_id,
        text=(
            "직전 대화와 이어지는 요청으로 보고 현재 대화 맥락을 우선 확인합니다."
            if contextual_followup
            else "요청과 관련된 대화 맥락과 기억이 필요한지 확인합니다."
        ),
        contextual_followup=contextual_followup,
    )

    if session_id and len(messages) <= 1:
        try:
            session_tail = recent_session_context(session_id)
            if session_tail:
                memories.append(session_tail)
        except Exception:
            pass

    if not contextual_followup:
        try:
            remaining = max(0, min(3, 5 - len(memories)))
            if remaining:
                memories.extend(
                    retrieve_context(memory_query, limit=remaining)
                )
        except Exception:
            pass

        try:
            remaining = max(0, 5 - len(memories))
            if remaining:
                memories.extend(
                    search_conversation_logs(
                        memory_query,
                        limit=min(2, remaining),
                        exclude_session_id=session_id,
                    )
                )
        except Exception:
            pass

    trace_event(
        "chat.context_ready",
        request_id,
        text=(
            f"관련 맥락 {len(memories)}건을 반영합니다."
            if memories
            else "추가 기억 없이 현재 대화만으로 답변합니다."
        ),
        memory_count=len(memories),
    )
    trace_event(
        "chat.generate_start",
        request_id,
        text="요청의 핵심을 정리하고 최종 답변을 생성합니다.",
        mode=mode,
        reasoning=(
            "unrestricted"
            if int(reasoning.get("budget", 0)) < 0
            else str(int(reasoning.get("budget", 0)))
        ),
    )
    reply = chat(
        messages,
        memories=memories,
        reasoning_budget_tokens=reasoning["budget"],
        max_tokens=reasoning["answer_tokens"],
        timeout_seconds=reasoning["timeout_seconds"],
    )
    trace_event(
        "chat.finish",
        request_id,
        text="답변 생성을 완료했습니다.",
        duration_ms=int((time.monotonic() - started) * 1000),
        memory_count=len(memories),
    )

    stage_turn(latest_user, reply)
    return (
        {
            "reply": reply,
            "memories_used": len(memories),
            "reasoning_mode": mode,
        },
        should_compact(),
    )
