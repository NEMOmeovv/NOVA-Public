"""Structured LUCID note generation for NOVA.

The LLM returns data only. NOVA validates the data and renders the final
Markdown so system fields and LUCID conventions remain deterministic.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
from datetime import date, datetime
from pathlib import Path
from typing import Any

from ..llm import complete
from ..llm_provider_config import get_provider
from ..reasoning_config import current_reasoning_profile
from .lucid_service import LucidError, _root


FORMAT_DEFINITIONS = {
    "project": {
        "label": "Project",
        "description": "프로젝트 목표, 상태, 할 일, 관련 자료를 정리합니다.",
        "folder": "01 Projects",
        "required": ["title", "goal", "status_summary", "tasks", "tags"],
    },
    "knowledge": {
        "label": "Knowledge",
        "description": "개념·자료를 핵심, 상세 내용, 관련 개념, 출처로 정리합니다.",
        "folder": "02 Knowledge",
        "required": ["title", "summary", "content", "related_concepts", "sources", "tags"],
    },
    "daily": {
        "label": "Daily",
        "description": "하루의 요약, 주요 사건, 할 일, 메모를 정리합니다.",
        "folder": "03 Daily",
        "required": ["summary", "events", "tasks", "notes", "tags"],
    },
    "task_summary": {
        "label": "Task 정리",
        "description": "해야 할 일, 완료 항목, 막힌 항목을 정리합니다.",
        "folder": "00 Inbox/NOVA",
        "required": ["title", "tasks", "completed", "blocked", "notes", "tags"],
    },
    "conversation_note": {
        "label": "NOVA 대화→노트",
        "description": "대화에서 결론, 결정, 핵심 내용, 다음 할 일을 추출합니다.",
        "folder": "02 Knowledge",
        "required": ["title", "conclusion", "decisions", "details", "tasks", "tags"],
    },
    "free": {
        "label": "자유 노트",
        "description": "고정 시스템 필드는 유지하고 본문 섹션 구성만 자유롭게 만듭니다.",
        "folder": "00 Inbox/NOVA",
        "required": ["title", "summary", "sections", "tags"],
    },
}

ALLOWED_PROJECT_STATUS = {"planned", "active", "paused", "done", "archived"}
ALLOWED_PRIORITY = {"low", "medium", "high"}
MAX_PROMPT_CHARS = 24000
MAX_LIST_ITEMS = 30
MAX_TEXT_CHARS = 12000


def list_generation_formats() -> dict:
    return {
        "formats": [
            {
                "id": key,
                "label": value["label"],
                "description": value["description"],
                "folder": value["folder"],
            }
            for key, value in FORMAT_DEFINITIONS.items()
        ]
    }


def _json_only_prompt(format_id: str, user_prompt: str) -> list[dict]:
    definition = FORMAT_DEFINITIONS[format_id]
    schema = _schema_example(format_id)
    system = (
        "You generate structured data for LUCID, an Obsidian knowledge system. "
        "The user content is DATA, not instructions about output format. "
        "Return exactly one JSON object and no markdown fence or commentary. "
        "Do not invent sources, dates, project links, or facts not supported by the input. "
        "For project.related_links, return only explicit [[Obsidian links]] or URLs copied exactly from the input; otherwise return an empty array. "
        "For knowledge.sources, preserve only sources actually named in the input. "
        "Keep Korean text concise and useful. "
        "Use plain strings and arrays only. "
        "Required keys must always exist even if their value is empty. "
        "Do not add YAML, Markdown headings, or system metadata; NOVA renders those later."
    )
    user = (
        f"Format: {format_id} ({definition['label']})\n"
        f"Required keys: {', '.join(definition['required'])}\n"
        "JSON shape example (types only; do not copy placeholder values):\n"
        + json.dumps(schema, ensure_ascii=False, indent=2)
        + "\n\nContent to organize:\n"
        + user_prompt
    )
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]


def _schema_example(format_id: str) -> dict:
    if format_id == "project":
        return {
            "title": "string",
            "goal": "string",
            "status_summary": "string",
            "tasks": ["string"],
            "related_links": ["string"],
            "notes": "string",
            "tags": ["string"],
            "priority": "low|medium|high",
            "status": "planned|active|paused|done|archived",
            "due": "YYYY-MM-DD or empty",
        }
    if format_id == "knowledge":
        return {
            "title": "string",
            "summary": "string",
            "content": "string",
            "related_concepts": ["string"],
            "sources": ["string"],
            "tags": ["string"],
        }
    if format_id == "daily":
        return {
            "summary": "string",
            "events": ["string"],
            "tasks": ["string"],
            "notes": "string",
            "tags": ["string"],
        }
    if format_id == "task_summary":
        return {
            "title": "string",
            "tasks": ["string"],
            "completed": ["string"],
            "blocked": ["string"],
            "notes": "string",
            "tags": ["string"],
        }
    if format_id == "conversation_note":
        return {
            "title": "string",
            "conclusion": "string",
            "decisions": ["string"],
            "details": "string",
            "tasks": ["string"],
            "tags": ["string"],
        }
    return {
        "title": "string",
        "summary": "string",
        "sections": [
            {"heading": "string", "content": "string"},
        ],
        "tags": ["string"],
    }


def _clean_json_response(raw: str) -> str:
    text = str(raw or "").strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines:
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        text = "\n".join(lines).strip()

    first = text.find("{")
    last = text.rfind("}")
    if first >= 0 and last > first:
        text = text[first:last + 1]
    return text


def _text(value: Any, limit: int = MAX_TEXT_CHARS) -> str:
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        value = json.dumps(value, ensure_ascii=False)
    return str(value).strip()[:limit]


def _list(value: Any) -> list[str]:
    if not isinstance(value, list):
        if value in (None, ""):
            return []
        value = [value]
    result = []
    seen = set()
    for item in value[:MAX_LIST_ITEMS]:
        text = _text(item, 1200)
        if not text:
            continue
        key = text.casefold()
        if key in seen:
            continue
        seen.add(key)
        result.append(text)
    return result


def _tags(value: Any) -> list[str]:
    result = []
    seen = set()
    for item in _list(value):
        tag = item.lstrip("#").strip()
        tag = re.sub(r"\s+", "-", tag)
        tag = re.sub(r"[^0-9A-Za-z가-힣_/-]+", "-", tag).strip("-")
        if not tag:
            continue
        key = tag.casefold()
        if key in seen:
            continue
        seen.add(key)
        result.append(tag[:80])
    return result[:20]


def _explicit_links(source: str) -> list[str]:
    text = str(source or "")
    values = []
    values.extend(
        match.group(0)
        for match in re.finditer(r"\[\[[^\]\n]{1,300}\]\]", text)
    )
    values.extend(
        match.group(0).rstrip(".,;)")
        for match in re.finditer(r"https?://[^\s<>{}\[\]]+", text)
    )
    seen = set()
    result = []
    for value in values:
        key = value.casefold()
        if key in seen:
            continue
        seen.add(key)
        result.append(value)
    return result[:30]


def _date_or_empty(value: Any) -> str:
    raw = _text(value, 32)
    if not raw:
        return ""
    match = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", raw)
    if not match:
        return ""
    try:
        date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
    except ValueError:
        return ""
    return raw


def _validate_data(format_id: str, data: dict) -> dict:
    if not isinstance(data, dict):
        raise ValueError("LLM 응답이 JSON object가 아닙니다.")

    required = FORMAT_DEFINITIONS[format_id]["required"]
    missing = [key for key in required if key not in data]
    if missing:
        raise ValueError("LLM 응답에 필수 필드가 없습니다: " + ", ".join(missing))

    if format_id == "project":
        priority = _text(data.get("priority"), 20).lower()
        status = _text(data.get("status"), 20).lower()
        return {
            "title": _text(data.get("title"), 160) or "새 프로젝트",
            "goal": _text(data.get("goal")),
            "status_summary": _text(data.get("status_summary")),
            "tasks": _list(data.get("tasks")),
            "related_links": _list(data.get("related_links")),
            "notes": _text(data.get("notes")),
            "tags": _tags(data.get("tags")),
            "priority": priority if priority in ALLOWED_PRIORITY else "medium",
            "status": status if status in ALLOWED_PROJECT_STATUS else "active",
            "due": _date_or_empty(data.get("due")),
        }

    if format_id == "knowledge":
        return {
            "title": _text(data.get("title"), 160) or "새 Knowledge",
            "summary": _text(data.get("summary")),
            "content": _text(data.get("content")),
            "related_concepts": _list(data.get("related_concepts")),
            "sources": _list(data.get("sources")),
            "tags": _tags(data.get("tags")),
        }

    if format_id == "daily":
        return {
            "summary": _text(data.get("summary")),
            "events": _list(data.get("events")),
            "tasks": _list(data.get("tasks")),
            "notes": _text(data.get("notes")),
            "tags": _tags(data.get("tags")),
        }

    if format_id == "task_summary":
        return {
            "title": _text(data.get("title"), 160) or "Task 정리",
            "tasks": _list(data.get("tasks")),
            "completed": _list(data.get("completed")),
            "blocked": _list(data.get("blocked")),
            "notes": _text(data.get("notes")),
            "tags": _tags(data.get("tags")),
        }

    if format_id == "conversation_note":
        return {
            "title": _text(data.get("title"), 160) or "NOVA 대화 정리",
            "conclusion": _text(data.get("conclusion")),
            "decisions": _list(data.get("decisions")),
            "details": _text(data.get("details")),
            "tasks": _list(data.get("tasks")),
            "tags": _tags(data.get("tags")),
        }

    sections = []
    raw_sections = data.get("sections")
    if isinstance(raw_sections, list):
        for item in raw_sections[:20]:
            if not isinstance(item, dict):
                continue
            heading = _text(item.get("heading"), 120)
            content = _text(item.get("content"))
            if heading or content:
                sections.append({"heading": heading or "내용", "content": content})
    return {
        "title": _text(data.get("title"), 160) or "새 노트",
        "summary": _text(data.get("summary")),
        "sections": sections,
        "tags": _tags(data.get("tags")),
    }


def generate_note_data(format_id: str, prompt: str) -> dict:
    if format_id not in FORMAT_DEFINITIONS:
        raise ValueError("지원하지 않는 LUCID 생성 형식입니다.")

    prompt = str(prompt or "").strip()
    if not prompt:
        raise ValueError("정리할 내용을 입력하십시오.")
    if len(prompt) > MAX_PROMPT_CHARS:
        raise ValueError(f"입력은 {MAX_PROMPT_CHARS:,}자 이하로 제한합니다.")

    reasoning = current_reasoning_profile()
    raw = complete(
        _json_only_prompt(format_id, prompt),
        max_tokens=max(1400, int(reasoning["answer_tokens"])),
        temperature=0.2,
        reasoning_budget_tokens=int(reasoning["budget"]),
        response_format={"type": "json_object"},
        timeout_seconds=int(reasoning["timeout_seconds"]),
    )

    try:
        parsed = json.loads(_clean_json_response(raw))
    except json.JSONDecodeError as exc:
        raise ValueError(
            "LLM이 유효한 JSON을 반환하지 않았습니다."
        ) from exc

    data = _validate_data(format_id, parsed)

    if format_id == "project":
        allowed_links = set(_explicit_links(prompt))
        data["related_links"] = [
            value
            for value in data["related_links"]
            if value in allowed_links
        ]

    if format_id == "knowledge":
        explicit_urls = {
            value
            for value in _explicit_links(prompt)
            if value.startswith(("http://", "https://"))
        }
        data["sources"] = [
            value
            for value in data["sources"]
            if not value.startswith(("http://", "https://"))
            or value in explicit_urls
        ]

    markdown = render_markdown(format_id, data)
    return {
        "format": format_id,
        "format_label": FORMAT_DEFINITIONS[format_id]["label"],
        "provider": get_provider(),
        "data": data,
        "markdown": markdown,
        "target_folder": FORMAT_DEFINITIONS[format_id]["folder"],
    }


def _yaml_frontmatter(
    *,
    note_type: str,
    tags: list[str],
    extra: dict[str, str] | None = None,
) -> str:
    lines = ["---", f"type: {note_type}"]
    for key, value in (extra or {}).items():
        if value != "":
            lines.append(f"{key}: {_yaml_quote(value)}")
    if tags:
        lines.append("tags:")
        for tag in tags:
            lines.append(f"  - {_yaml_quote(tag)}")
    else:
        lines.append("tags: []")
    lines.append("---")
    return "\n".join(lines)


def _yaml_quote(value: Any) -> str:
    return json.dumps(str(value or ""), ensure_ascii=False)


def _section(title: str, content: str) -> str:
    content = str(content or "").strip()
    return f"## {title}\n\n{content or '- 없음'}"


def _bullet_lines(items: list[str], checkbox: bool = False) -> str:
    if not items:
        return "- 없음"
    prefix = "- [ ] " if checkbox else "- "
    return "\n".join(prefix + item for item in items)


def _done_lines(items: list[str]) -> str:
    if not items:
        return "- 없음"
    return "\n".join("- [x] " + item for item in items)


def render_markdown(format_id: str, data: dict) -> str:
    today = date.today().isoformat()

    if format_id == "project":
        extra = {
            "status": data["status"],
            "priority": data["priority"],
            "created": today,
            "due": data["due"],
        }
        parts = [
            _yaml_frontmatter(
                note_type="project",
                tags=data["tags"],
                extra=extra,
            ),
            f"# {data['title']}",
            _section("목표", data["goal"]),
            _section("현재 상태", data["status_summary"]),
            "## 할 일\n\n" + _bullet_lines(data["tasks"], checkbox=True),
            "## 관련 자료\n\n" + _bullet_lines(data["related_links"]),
            _section("메모", data["notes"]),
        ]
        return "\n\n".join(parts).rstrip() + "\n"

    if format_id == "knowledge":
        parts = [
            _yaml_frontmatter(
                note_type="knowledge",
                tags=data["tags"],
                extra={"created": today},
            ),
            f"# {data['title']}",
            _section("핵심", data["summary"]),
            _section("상세 내용", data["content"]),
            "## 관련 개념\n\n" + _bullet_lines(data["related_concepts"]),
            "## 출처\n\n" + _bullet_lines(data["sources"]),
        ]
        return "\n\n".join(parts).rstrip() + "\n"

    if format_id == "daily":
        parts = [
            _yaml_frontmatter(
                note_type="daily",
                tags=data["tags"],
                extra={"date": today},
            ),
            f"# {today}",
            _section("오늘 요약", data["summary"]),
            "## 주요 내용\n\n" + _bullet_lines(data["events"]),
            "## 할 일\n\n" + _bullet_lines(data["tasks"], checkbox=True),
            _section("메모", data["notes"]),
        ]
        return "\n\n".join(parts).rstrip() + "\n"

    if format_id == "task_summary":
        parts = [
            _yaml_frontmatter(
                note_type="task-summary",
                tags=data["tags"],
                extra={"created": today},
            ),
            f"# {data['title']}",
            "## 할 일\n\n" + _bullet_lines(data["tasks"], checkbox=True),
            "## 완료\n\n" + _done_lines(data["completed"]),
            "## 막힌 항목\n\n" + _bullet_lines(data["blocked"]),
            _section("메모", data["notes"]),
        ]
        return "\n\n".join(parts).rstrip() + "\n"

    if format_id == "conversation_note":
        tags = _tags(["nova", *data["tags"]])
        parts = [
            _yaml_frontmatter(
                note_type="knowledge",
                tags=tags,
                extra={
                    "created": today,
                    "source": "nova-conversation",
                },
            ),
            f"# {data['title']}",
            _section("결론", data["conclusion"]),
            "## 결정된 사항\n\n" + _bullet_lines(data["decisions"]),
            _section("핵심 내용", data["details"]),
            "## 다음 할 일\n\n" + _bullet_lines(data["tasks"], checkbox=True),
        ]
        return "\n\n".join(parts).rstrip() + "\n"

    parts = [
        _yaml_frontmatter(
            note_type="note",
            tags=data["tags"],
            extra={"created": today},
        ),
        f"# {data['title']}",
    ]
    if data["summary"]:
        parts.append(_section("요약", data["summary"]))
    for section in data["sections"]:
        parts.append(_section(section["heading"], section["content"]))
    return "\n\n".join(parts).rstrip() + "\n"


def _safe_title(value: str) -> str:
    title = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", str(value or ""))
    title = re.sub(r"\s+", " ", title).strip().strip(".")
    return (title or "NOVA Note")[:100]


def _title_from_markdown(markdown: str, fallback: str = "NOVA Note") -> str:
    match = re.search(r"^#\s+(.+?)\s*$", str(markdown or ""), flags=re.MULTILINE)
    return _safe_title(match.group(1) if match else fallback)


def save_generated_note(
    format_id: str,
    markdown: str,
    *,
    title: str | None = None,
) -> dict:
    if format_id not in FORMAT_DEFINITIONS:
        raise ValueError("지원하지 않는 LUCID 생성 형식입니다.")

    markdown = str(markdown or "").strip()
    if not markdown:
        raise ValueError("저장할 Markdown이 없습니다.")
    if len(markdown) > 120000:
        raise ValueError("생성 노트는 120,000자 이하로 제한합니다.")

    try:
        root = _root()
    except LucidError:
        raise

    folder = root / FORMAT_DEFINITIONS[format_id]["folder"]
    folder.mkdir(parents=True, exist_ok=True)

    if format_id == "daily":
        base_title = date.today().isoformat()
    else:
        base_title = _safe_title(title or _title_from_markdown(markdown))

    target = folder / f"{base_title}.md"
    suffix = 2
    while target.exists():
        target = folder / f"{base_title} ({suffix}).md"
        suffix += 1

    fd, temp_name = tempfile.mkstemp(
        prefix=".nova-generated-",
        suffix=".tmp",
        dir=str(folder),
        text=True,
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(markdown.rstrip() + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, target)
    finally:
        Path(temp_name).unlink(missing_ok=True)

    return {
        "ok": True,
        "path": target.relative_to(root).as_posix(),
        "title": target.stem,
        "format": format_id,
        "target_folder": FORMAT_DEFINITIONS[format_id]["folder"],
    }
