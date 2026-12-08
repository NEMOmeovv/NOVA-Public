"""Shared slash-command catalog for NOVA web and Discord."""
from __future__ import annotations

from typing import Any


COMMANDS: tuple[dict[str, Any], ...] = (
    {
        "path": "/nova",
        "description": "NOVA에게 질문하거나 명령합니다.",
        "usage": "/nova <내용>",
        "badge": "CHAT",
    },
    {
        "path": "/skill",
        "description": "Skill Agent로 실행 요청을 처리합니다.",
        "usage": "/skill <실행할 내용>",
        "badge": "AGENT",
    },
    {
        "path": "/news",
        "description": "최신 뉴스를 검색하고 요약합니다.",
        "usage": "/news <주제>",
        "badge": "NEWS",
    },
    {
        "path": "/schedule add",
        "description": "자연어로 예약 작업 또는 Workflow를 추가합니다.",
        "usage": "/schedule add <예약 요청>",
        "badge": "SCHEDULE",
    },
    {
        "path": "/schedule list",
        "description": "현재 예약 작업과 Workflow를 확인합니다.",
        "usage": "/schedule list",
        "badge": "SCHEDULE",
    },
    {
        "path": "/schedule delete",
        "description": "표시 번호로 예약 작업을 삭제합니다.",
        "usage": "/schedule delete <번호>",
        "badge": "SCHEDULE",
    },
    {
        "path": "/schedule toggle",
        "description": "예약 작업을 켜거나 끕니다.",
        "usage": "/schedule toggle <번호> <true|false>",
        "badge": "SCHEDULE",
    },
    {
        "path": "/approve",
        "description": "대기 중인 1회성 Skill 실행을 승인합니다.",
        "usage": "/approve <승인 ID>",
        "badge": "APPROVAL",
    },
    {
        "path": "/reject",
        "description": "대기 중인 Skill 실행 요청을 거절합니다.",
        "usage": "/reject <승인 ID>",
        "badge": "APPROVAL",
    },
    {
        "path": "/status",
        "description": "NOVA 서비스 상태를 확인합니다.",
        "usage": "/status",
        "badge": "STATUS",
    },
    {
        "path": "/pc_status",
        "description": "Windows PC 상태를 확인합니다.",
        "usage": "/pc_status",
        "badge": "PC",
    },
    {
        "path": "/pc_wake",
        "description": "Windows PC를 켭니다.",
        "usage": "/pc_wake",
        "badge": "PC",
    },
    {
        "path": "/pc_shutdown",
        "description": "Windows PC를 종료합니다. 실행 전 확인이 필요합니다.",
        "usage": "/pc_shutdown confirm",
        "badge": "PC",
    },
)

_BY_PATH = {str(item["path"]): item for item in COMMANDS}


def command_meta(path: str) -> dict[str, Any]:
    return dict(_BY_PATH[path])


def command_description(path: str) -> str:
    return str(_BY_PATH[path]["description"])


def public_command_catalog() -> list[dict[str, str]]:
    return [
        {
            "command": str(item["path"]),
            "description": str(item["description"]),
            "usage": str(item["usage"]),
            "badge": str(item["badge"]),
        }
        for item in COMMANDS
    ]


def parse_slash_command(text: str) -> tuple[str, str] | None:
    raw = str(text or "").strip()
    if not raw.startswith("/"):
        return None

    lowered = raw.lower()
    for path in sorted(_BY_PATH, key=len, reverse=True):
        lowered_path = path.lower()
        if lowered == lowered_path:
            return path, ""
        if lowered.startswith(lowered_path + " "):
            return path, raw[len(path):].strip()
    return None
