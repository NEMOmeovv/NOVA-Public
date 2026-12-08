"""NOVA 웹 채팅의 비즈니스 로직.

Controller는 HTTP 입출력만 담당하고,
도구 선택/예약 해석/메모리/LLM 처리는 이 Service에서 수행합니다.
"""

from dataclasses import dataclass

from ..agent import decide_tool, should_consider_tool
from ..command_registry import parse_slash_command
from ..llm import chat
from .conversation_context import (
    context_query,
    fast_contextual_reply,
    is_contextual_followup,
)
from ..memory_store import (
    retrieve_context,
    should_compact,
    stage_turn,
)
from ..reasoning_config import REASONING_PROFILES, reasoning_profile
from ..scheduler import handle_schedule_chat
from ..skills.router import execute_agent_tool
from .agent_trace import trace_event
from .automation_service import handle_automation_chat
from .pc_power_service import handle_pc_power_chat
from .plain_chat_service import process_plain_chat
from .shared_slash_command_service import execute_shared_slash_command
from .lucid_conversation_archive import (
    recent_session_context,
    search_conversation_logs,
)


@dataclass
class ChatServiceError(Exception):
    status_code: int
    detail: str


def _reasoning_profile(mode: str | None) -> tuple[str, dict]:
    try:
        return reasoning_profile(mode)
    except ValueError as exc:
        raise ChatServiceError(400, "invalid reasoning mode") from exc


def _parse_skill_command(text: str) -> tuple[bool, str]:
    raw = str(text or "").strip()
    if raw == "/skill":
        return True, ""
    if raw.lower().startswith("/skill "):
        return True, raw[7:].strip()
    return False, raw


def _messages_with_latest_user(messages: list[dict], content: str) -> list[dict]:
    copied = [dict(item) for item in messages]
    for index in range(len(copied) - 1, -1, -1):
        if copied[index].get("role") == "user":
            copied[index]["content"] = content
            break
    return copied


def _compact_skill_context(data: dict | None) -> dict:
    if not isinstance(data, dict):
        return {}

    keep = (
        "error", "message", "ok", "reachable", "status",
        "vault_path", "scope", "region", "station", "data_time",
    )
    result = {}
    for key in keep:
        value = data.get(key)
        if value in (None, "", [], {}):
            continue
        if isinstance(value, (str, int, float, bool)):
            result[key] = value
    return result


def process_chat(
    messages: list[dict],
    session_id: str | None = None,
    reasoning_mode: str | None = None,
    request_id: str | None = None,
) -> tuple[dict, bool]:
    """채팅 한 턴을 처리하고 (응답, 메모리 압축 필요 여부)를 반환합니다."""
    mode, reasoning = _reasoning_profile(reasoning_mode)

    if not messages:
        raise ChatServiceError(400, "messages required")

    if any(item.get("role") not in {"user", "assistant"} for item in messages):
        raise ChatServiceError(400, "invalid role")

    user_messages = [
        str(item.get("content", "")).strip()
        for item in messages
        if item.get("role") == "user"
        and str(item.get("content", "")).strip()
    ]

    if not user_messages:
        raise ChatServiceError(400, "user message required")

    latest_user = user_messages[-1][:12000]
    parsed_command = parse_slash_command(latest_user)

    if parsed_command is None:
        # Max mode is agent-first even without /skill. Retrieval only narrows
        # which Skill manuals are shown; the reasoning model still decides
        # command vs question, Skill composition, ordering and scheduling.
        if mode == "max":
            from .skill_planner import retrieve_skill_candidates

            retrieval = retrieve_skill_candidates(messages)
            candidates = list(retrieval.get("candidates") or [])
            trace_event(
                "agent.retrieval",
                request_id,
                mode=mode,
                actionable=bool(candidates),
                candidates=candidates,
            )
            if candidates:
                try:
                    automation_result = handle_automation_chat(
                        messages,
                        force_semantic=True,
                        force_full_catalog=False,
                        reasoning_budget_tokens=reasoning["budget"],
                        max_tokens=max(900, reasoning["router_tokens"]),
                        timeout_seconds=reasoning["timeout_seconds"],
                        request_id=request_id,
                    )
                except ValueError as exc:
                    raise ChatServiceError(400, str(exc)) from exc
                except RuntimeError as exc:
                    raise ChatServiceError(503, str(exc)) from exc

                if automation_result is not None:
                    trace_event(
                        "agent.route",
                        request_id,
                        decision="execute",
                        skill=str(automation_result.get("skill") or ""),
                    )
                    reply = str(automation_result.get("reply") or "")
                    stage_turn(latest_user, reply)
                    return (
                        {
                            "reply": reply,
                            "skill": automation_result.get("skill"),
                            "skill_data": automation_result.get("data") or {},
                            "memories_used": 0,
                            "reasoning_mode": "max",
                            "agent_mode": True,
                        },
                        should_compact(),
                    )

                trace_event(
                    "agent.route",
                    request_id,
                    decision="no_tool",
                    candidates=candidates,
                )

        try:
            return process_plain_chat(
                messages,
                latest_user=latest_user,
                session_id=session_id,
                mode=mode,
                reasoning=reasoning,
                request_id=request_id,
            )
        except RuntimeError as exc:
            raise ChatServiceError(503, str(exc)) from exc

    command_path, command_argument = parsed_command

    if command_path == "/nova":
        if not command_argument:
            reply = "주인님, /nova 뒤에 질문이나 명령을 입력해 주세요."
            stage_turn(latest_user, reply)
            return ({"reply": reply, "memories_used": 0}, should_compact())
        plain_messages = _messages_with_latest_user(messages, command_argument)
        try:
            return process_plain_chat(
                plain_messages,
                latest_user=command_argument,
                session_id=session_id,
                mode=mode,
                reasoning=reasoning,
                request_id=request_id,
            )
        except RuntimeError as exc:
            raise ChatServiceError(503, str(exc)) from exc

    if command_path != "/skill":
        try:
            result = execute_shared_slash_command(
                command_path,
                command_argument,
                request_id=request_id,
            )
        except ValueError as exc:
            raise ChatServiceError(400, str(exc)) from exc
        except RuntimeError as exc:
            raise ChatServiceError(503, str(exc)) from exc
        reply = str(result.get("reply") or "")
        stage_turn(latest_user, reply)
        return (
            {
                "reply": reply,
                "skill": result.get("skill"),
                "skill_data": result.get("data") or {},
                "memories_used": 0,
                "command": command_path,
            },
            should_compact(),
        )

    skill_text = command_argument
    if not skill_text:
        reply = "주인님, /skill 뒤에 실행할 내용을 입력해 주세요."
        stage_turn(latest_user, reply)
        return (
            {
                "reply": reply,
                "memories_used": 0,
                "reasoning_mode": "max",
                "skill_mode": True,
            },
            should_compact(),
        )

    messages = _messages_with_latest_user(messages, skill_text)
    latest_user = skill_text
    mode, reasoning = _reasoning_profile("max")
    trace_event(
        "agent.commentary",
        request_id,
        text="사용자가 /skill로 실행 요청을 보냈습니다. 요청 의미와 사용 가능한 Skill을 확인합니다.",
    )

    # Explicit /skill always belongs to the Max semantic Agent.
    # It sees the full Skill Catalog and decides intent/Skill composition itself.
    # No lexical/keyword retrieval is allowed on this path.
    trace_event(
        "agent.catalog",
        request_id,
        mode="max",
        scope="full",
    )
    semantic_agent_authoritative = True

    # Lower reasoning modes keep the legacy deterministic cancellation path.
    # Max mode must not execute from keywords before semantic interpretation.
    if mode != "max":
        cancel_result = handle_pc_power_chat(messages, cancel_only=True)
        if cancel_result is not None:
            reply = cancel_result["reply"]
            stage_turn(latest_user, reply)
            return (
                {
                    "reply": reply,
                    "skill": cancel_result["skill"],
                    "skill_data": cancel_result["data"],
                    "memories_used": 0,
                },
                should_compact(),
            )

    # Compound/time-based control requests are interpreted semantically with
    # maximum local reasoning before any single-action keyword router can
    # swallow part of the request.
    try:
        automation_result = handle_automation_chat(
            messages,
            force_semantic=(mode == "max"),
            force_full_catalog=True,
            reasoning_budget_tokens=reasoning["budget"],
            max_tokens=max(900, reasoning["router_tokens"]),
            timeout_seconds=reasoning["timeout_seconds"],
            request_id=request_id,
        )
    except ValueError as exc:
        raise ChatServiceError(400, str(exc)) from exc
    except RuntimeError as exc:
        raise ChatServiceError(503, str(exc)) from exc

    if automation_result is not None:
        trace_event(
            "agent.route",
            request_id,
            decision="execute",
            skill=str(automation_result.get("skill") or ""),
        )
        reply = automation_result["reply"]
        stage_turn(latest_user, reply)
        return (
            {
                "reply": reply,
                "skill": automation_result["skill"],
                "skill_data": automation_result["data"],
                "memories_used": 0,
                "reasoning_mode": "max",
                "skill_mode": True,
            },
            should_compact(),
        )

    if semantic_agent_authoritative:
        trace_event(
            "agent.route",
            request_id,
            decision="no_tool",
            catalog_scope="full",
        )

    # Lower modes keep the native Windows timer fast path. In max mode,
    # a semantic no_tool decision must not be reversed by this keyword parser.
    if mode != "max":
        power_result = handle_pc_power_chat(messages)
        if power_result is not None:
            reply = power_result["reply"]
            stage_turn(latest_user, reply)
            return (
                {
                    "reply": reply,
                    "skill": power_result["skill"],
                    "skill_data": power_result["data"],
                    "memories_used": 0,
                },
                should_compact(),
            )

    # Generic reminder scheduling remains as a compatibility path only when the
    # max Agent did not have any relevant Skill manuals to consider.
    schedule_result = None
    if not semantic_agent_authoritative:
        try:
            schedule_result = handle_schedule_chat(latest_user)
        except ValueError as exc:
            raise ChatServiceError(400, str(exc)) from exc

    if schedule_result is not None:
        reply = schedule_result["reply"]
        stage_turn(latest_user, reply)
        return (
            {
                "reply": reply,
                "skill": "scheduler",
                "skill_data": schedule_result["data"],
                "memories_used": 0,
                "reasoning_mode": "max",
                "skill_mode": True,
            },
            should_compact(),
        )

    trace_event(
        "agent.route",
        request_id,
        decision="no_tool",
        catalog_scope="full",
    )
    reply = "주인님, 이 요청에 실행할 수 있는 Skill을 찾지 못했습니다."
    stage_turn(latest_user, reply)
    return (
        {
            "reply": reply,
            "memories_used": 0,
            "reasoning_mode": "max",
            "skill_mode": True,
        },
        should_compact(),
    )

    fast_reply = fast_contextual_reply(messages)
    if fast_reply is not None:
        stage_turn(latest_user, fast_reply)
        return (
            {
                "reply": fast_reply,
                "memories_used": 0,
                "context_fast_path": True,
            },
            should_compact(),
        )

    contextual_followup = is_contextual_followup(messages)
    memory_query = context_query(messages) or latest_user
    memories = []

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
                    retrieve_context(
                        memory_query,
                        limit=remaining,
                    )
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

    skill_result = None
    tool_call = None

    # If the max Agent saw relevant Skill manuals and decided no_tool, that
    # semantic decision is authoritative. Legacy direct/regex tool routing may
    # only fill gaps where the retrieval index found no relevant Skill at all.
    if not semantic_agent_authoritative and should_consider_tool(messages):
        try:
            tool_call = decide_tool(
                messages,
                reasoning_budget_tokens=reasoning["budget"],
                max_tokens=reasoning["router_tokens"],
                timeout_seconds=reasoning["timeout_seconds"],
            )
        except RuntimeError as exc:
            raise ChatServiceError(503, str(exc)) from exc

    if tool_call is not None:
        try:
            tool_args = dict(tool_call["args"])
            if tool_call["name"] in {"news_brief", "web_research", "news_read"}:
                tool_args["_reasoning_budget"] = reasoning["budget"]
            skill_result = execute_agent_tool(
                tool_call["name"],
                tool_args,
            )
            tool_call["args"] = tool_args
        except ValueError:
            skill_result = None
        except Exception as exc:
            raise ChatServiceError(
                502,
                f"skill failed: {exc}",
            ) from exc

    if skill_result is not None:
        reply = skill_result["reply"]
    else:
        try:
            reply = chat(
                messages,
                memories=memories,
                reasoning_budget_tokens=reasoning["budget"],
                max_tokens=reasoning["answer_tokens"],
                timeout_seconds=reasoning["timeout_seconds"],
            )
        except RuntimeError as exc:
            raise ChatServiceError(503, str(exc)) from exc

    stage_turn(latest_user, reply)

    response = {
        "reply": reply,
        "memories_used": len(memories),
        "reasoning_mode": mode,
    }
    if skill_result is not None:
        response["skill"] = skill_result["skill"]
        response["skill_data"] = skill_result["data"]
        response["skill_context"] = _compact_skill_context(skill_result.get("data"))
        if tool_call is not None:
            response["skill_args"] = tool_call.get("args", {})

    return response, should_compact()
