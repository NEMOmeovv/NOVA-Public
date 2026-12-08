"""Canonical NOVA skill registry.

This is the machine-readable manual the reasoning planner receives.  Semantic
intent is decided by the LLM; this registry only declares what NOVA can
actually do and how each callable skill must be invoked.
"""
from __future__ import annotations

import json
from copy import deepcopy


SKILLS: dict[str, dict] = {
    "news_search": {
        "name": "뉴스 탐색",
        "description": "현재 뉴스 목록을 검색합니다.",
        "args": {
            "query": {"type": "string", "required": False, "description": "검색어. 빈 문자열은 주요 뉴스."},
            "limit": {"type": "integer", "required": False, "minimum": 1, "maximum": 10},
        },
        "side_effect": False,
        "workflow": True,
    },
    "news_brief": {
        "name": "뉴스 요약",
        "description": "현재 뉴스를 검색하고 기사별 핵심을 요약합니다.",
        "args": {
            "query": {"type": "string", "required": False},
            "limit": {"type": "integer", "required": False, "minimum": 1, "maximum": 10},
        },
        "side_effect": False,
        "workflow": True,
    },
    "web_research": {
        "name": "웹 조사",
        "description": "현재 공개 웹 정보를 조사하고 사실 기반으로 정리합니다.",
        "args": {
            "query": {"type": "string", "required": True},
            "limit": {"type": "integer", "required": False, "minimum": 1, "maximum": 10},
        },
        "side_effect": False,
        "workflow": True,
    },
    "news_read": {
        "name": "뉴스 읽기",
        "description": "직전 뉴스 결과의 번호를 읽고 요약합니다.",
        "args": {"index": {"type": "integer", "required": True, "minimum": 1, "maximum": 10}},
        "side_effect": False,
        "workflow": True,
    },
    "system_status": {
        "name": "Raspberry Pi 상태",
        "description": "NOVA Raspberry Pi의 시스템 상태를 확인합니다.",
        "args": {},
        "side_effect": False,
        "workflow": True,
    },
    "runtime_status": {
        "name": "NOVA 서비스 상태",
        "description": "NOVA backend, local LLM, Caddy 상태를 확인합니다.",
        "args": {},
        "side_effect": False,
        "workflow": True,
    },
    "pc_status": {
        "name": "Windows PC 상태",
        "description": "Windows PC, Bridge, Apollo의 현재 연결 상태를 확인합니다.",
        "args": {},
        "side_effect": False,
        "workflow": True,
    },
    "pc_wake": {
        "name": "Windows PC 켜기",
        "description": "Wake-on-LAN 신호를 보내 Windows PC 전원을 켭니다.",
        "args": {},
        "side_effect": True,
        "workflow": True,
    },
    "pc_shutdown": {
        "name": "Windows PC 종료",
        "description": "Windows Bridge를 통해 PC를 즉시 종료합니다.",
        "args": {},
        "side_effect": True,
        "workflow": True,
    },
    "pc_shutdown_schedule": {
        "name": "Windows PC OS 종료 예약",
        "description": "Windows 자체 shutdown timer를 등록합니다. 다른 후속 Step이 없는 단일 종료 예약에 적합합니다.",
        "args": {
            "delay_seconds": {"type": "integer", "required": True, "minimum": 1, "maximum": 315360000}
        },
        "side_effect": True,
        "workflow": False,
    },
    "pc_shutdown_cancel": {
        "name": "Windows PC 종료 예약 취소",
        "description": "Windows에 등록된 shutdown/restart timer를 취소합니다.",
        "args": {},
        "side_effect": True,
        "workflow": True,
    },
    "pc_restart": {
        "name": "Windows PC 재시작",
        "description": "Windows PC를 재시작합니다.",
        "args": {},
        "side_effect": True,
        "workflow": True,
    },
    "pc_lock": {
        "name": "Windows PC 잠금",
        "description": "Windows PC를 잠급니다.",
        "args": {},
        "side_effect": True,
        "workflow": True,
    },
    "wait_pc_online": {
        "name": "PC 온라인 확인 대기",
        "description": "PC가 실제로 온라인이 될 때까지 상태를 확인하며 기다립니다.",
        "args": {
            "timeout_seconds": {"type": "integer", "required": False, "minimum": 5, "maximum": 600}
        },
        "side_effect": False,
        "workflow": True,
        "internal": True,
    },
    "wait_pc_offline": {
        "name": "PC 종료 확인 대기",
        "description": "PC가 실제로 오프라인이 될 때까지 상태를 확인하며 기다립니다.",
        "args": {
            "timeout_seconds": {"type": "integer", "required": False, "minimum": 5, "maximum": 600}
        },
        "side_effect": False,
        "workflow": True,
        "internal": True,
    },
    "discord_notify": {
        "name": "Discord DM 전송",
        "description": "NOVA 소유자에게 Discord 메시지를 전송합니다.",
        "args": {
            "message": {"type": "string", "required": True, "max_length": 1900}
        },
        "side_effect": True,
        "workflow": True,
    },
    "network_status": {
        "name": "네트워크/IP",
        "description": "Raspberry Pi hostname과 내부 IP를 확인합니다.",
        "args": {},
        "side_effect": False,
        "workflow": True,
    },
    "datetime": {
        "name": "현재 시간/날짜",
        "description": "NOVA 서버 기준 현재 로컬 날짜와 시간을 확인합니다.",
        "args": {},
        "side_effect": False,
        "workflow": True,
    },
    "exchange_rate": {
        "name": "환율",
        "description": "현재 환율 또는 원화 환산을 조회합니다.",
        "args": {
            "currency": {"type": "string", "required": False},
            "amount": {"type": "number", "required": False},
        },
        "side_effect": False,
        "workflow": True,
    },
    "air_quality": {
        "name": "대기질",
        "description": "AirKorea 기준 PM10/PM2.5를 조회합니다.",
        "args": {
            "region": {"type": "string", "required": False},
            "station": {"type": "string", "required": False},
            "query": {"type": "string", "required": False},
        },
        "side_effect": False,
        "workflow": True,
    },
    "lucid_status": {
        "name": "LUCID 상태",
        "description": "연결된 LUCID Vault 상태를 확인합니다.",
        "args": {},
        "side_effect": False,
        "workflow": True,
    },
    "lucid_search": {
        "name": "LUCID 검색",
        "description": "LUCID Markdown 노트를 검색합니다.",
        "args": {
            "query": {"type": "string", "required": True},
            "limit": {"type": "integer", "required": False, "minimum": 1, "maximum": 20},
        },
        "side_effect": False,
        "workflow": True,
    },
    "lucid_read": {
        "name": "LUCID 읽기",
        "description": "Vault-relative 경로의 LUCID Markdown 노트를 읽습니다.",
        "args": {"path": {"type": "string", "required": True}},
        "side_effect": False,
        "workflow": True,
    },
    "lucid_create_note": {
        "name": "LUCID 노트 생성",
        "description": "00 Inbox/NOVA 범위에 새 Markdown 노트를 생성합니다.",
        "args": {
            "title": {"type": "string", "required": True},
            "content": {"type": "string", "required": False},
        },
        "side_effect": True,
        "workflow": True,
    },
    "lucid_commit": {
        "name": "LUCID 커밋",
        "description": "안전한 로컬 LUCID 변경을 Git에 커밋하고 push합니다.",
        "args": {},
        "side_effect": True,
        "workflow": True,
    },
    "echo_browser_status": {
        "name": "ECHO 브라우저 상태",
        "description": "ECHO Chromium의 실행 상태와 열린 탭을 확인합니다.",
        "args": {},
        "side_effect": False,
        "workflow": True,
    },
    "echo_browser_open": {
        "name": "웹 페이지 열기",
        "description": "ECHO Chromium에서 지정한 HTTP(S) URL을 새 탭으로 엽니다.",
        "args": {
            "url": {"type": "string", "required": True, "max_length": 2048},
        },
        "side_effect": True,
        "workflow": True,
    },
    "echo_browser_read": {
        "name": "웹 페이지 읽기",
        "description": "ECHO Chromium의 현재 또는 지정 탭에서 화면에 표시되는 텍스트를 읽습니다.",
        "args": {
            "target_id": {"type": "string", "required": False, "max_length": 128},
            "max_chars": {"type": "integer", "required": False, "minimum": 1000, "maximum": 50000},
        },
        "side_effect": False,
        "workflow": True,
    },
    "pc_file_write": {
        "name": "Windows 텍스트 파일 쓰기",
        "description": "Windows PC에 텍스트 파일을 생성하거나 명시적으로 덮어씁니다. 실행마다 사용자 승인이 필요합니다.",
        "args": {
            "path": {"type": "string", "required": True, "max_length": 1024},
            "content": {"type": "string", "required": False, "max_length": 20000},
            "overwrite": {"type": "boolean", "required": False},
        },
        "side_effect": True,
        "workflow": True,
        "approval": "always",
    },
    "atlas_status": {
        "name": "ATLAS 상태",
        "description": "NOVA와 ATLAS worker 연결 상태를 확인합니다.",
        "args": {},
        "side_effect": False,
        "workflow": True,
    },
    "atlas_diagnose": {
        "name": "ATLAS 진단",
        "description": "읽기 전용 ATLAS 진단을 큐에 등록합니다.",
        "args": {},
        "side_effect": False,
        "workflow": True,
    },
}


# Semantic usage guidance. This is part of the Skill Catalog itself: it tells a
# reasoning model what a successful call actually proves, and when another
# Skill is required before making a stronger claim to the user.
SKILL_GUIDANCE: dict[str, dict] = {
    "news_search": {
        "when_to_use": "사용자가 현재 뉴스 목록이나 최신 기사 후보를 찾으려 할 때.",
        "success_means": "검색 결과 목록을 확보했습니다.",
        "caveats": ["검색 성공만으로 개별 기사 본문을 읽거나 사실 검증한 것은 아닙니다."],
        "recommended_followup": ["기사 내용을 확인해야 하면 news_read 또는 news_brief를 사용합니다."],
    },
    "news_brief": {
        "when_to_use": "현재 뉴스 여러 건의 핵심 내용을 한 번에 요약해야 할 때.",
        "success_means": "검색된 기사들의 본문/설명 기반 요약을 생성했습니다.",
        "caveats": ["검색되지 않은 사건까지 포괄한다는 의미는 아닙니다."],
        "recommended_followup": [],
    },
    "web_research": {
        "when_to_use": "현재 공개 웹 정보 조사나 최신 사실 확인이 필요할 때.",
        "success_means": "공개 웹에서 관련 자료를 검색해 결과를 확보했습니다.",
        "caveats": ["결과 품질은 검색 가능한 공개 자료의 품질과 최신성에 의존합니다."],
        "recommended_followup": [],
    },
    "news_read": {
        "when_to_use": "직전 뉴스 결과 중 특정 번호의 기사를 자세히 읽어야 할 때.",
        "success_means": "지정한 뉴스 항목의 본문 또는 확보 가능한 기사 내용을 읽었습니다.",
        "caveats": ["직전 뉴스 검색 문맥이 필요합니다."],
        "recommended_followup": [],
    },
    "system_status": {
        "when_to_use": "Raspberry Pi의 온도, 메모리, 디스크 등 시스템 상태를 확인할 때.",
        "success_means": "현재 Raspberry Pi 시스템 지표를 읽었습니다.",
        "caveats": ["Windows PC 상태와는 별개입니다."],
        "recommended_followup": [],
    },
    "runtime_status": {
        "when_to_use": "NOVA backend, local LLM, Caddy 등 서비스 가동 상태를 확인할 때.",
        "success_means": "NOVA 런타임 서비스의 현재 응답 상태를 확인했습니다.",
        "caveats": ["외부 PC나 ATLAS 상태까지 모두 보장하지 않습니다."],
        "recommended_followup": ["외부 PC는 pc_status, ATLAS는 atlas_status를 사용합니다."],
    },
    "pc_status": {
        "when_to_use": "Windows PC가 현재 reachable한지, Bridge/Apollo가 연결됐는지 확인할 때.",
        "success_means": "PC reachability와 Bridge/Apollo 상태를 조회했습니다.",
        "caveats": ["reachable은 사용자가 보는 데스크톱 화면이 정상이라는 뜻까지 보장하지 않습니다."],
        "recommended_followup": [],
    },
    "pc_wake": {
        "when_to_use": "사용자가 Windows PC 전원을 켜거나 부팅하라고 요청할 때.",
        "success_means": "Wake-on-LAN 패킷을 전송했습니다.",
        "caveats": ["성공은 PC가 실제로 켜졌다는 뜻이 아닙니다."],
        "recommended_followup": ["후속 작업이 PC 부팅 완료에 의존하면 wait_pc_online을 사용합니다."],
    },
    "pc_shutdown": {
        "when_to_use": "사용자가 Windows PC를 즉시 종료하라고 요청할 때.",
        "success_means": "Windows Bridge에 종료 명령을 전달했습니다.",
        "caveats": ["성공은 PC가 실제로 완전히 꺼졌다는 뜻이 아닙니다."],
        "recommended_followup": ["후속 작업이 실제 종료 완료에 의존하면 wait_pc_offline을 사용합니다."],
    },
    "pc_shutdown_schedule": {
        "when_to_use": "다른 후속 Step 없이 Windows 자체 종료 타이머만 등록하면 될 때.",
        "success_means": "Windows shutdown timer 등록 성공 응답을 확인했습니다.",
        "caveats": ["후속 Workflow를 연결하는 용도로 사용하지 않습니다.", "workflow=false입니다."],
        "recommended_followup": ["후속 행동이 필요하면 Scheduler Workflow에서 pc_shutdown을 사용합니다."],
    },
    "pc_shutdown_cancel": {
        "when_to_use": "Windows에 등록된 종료/재시작 타이머를 취소할 때.",
        "success_means": "Windows의 shutdown abort 명령 결과를 확인했습니다.",
        "caveats": ["취소할 타이머가 없으면 성공으로 가장하지 않아야 합니다."],
        "recommended_followup": [],
    },
    "pc_restart": {
        "when_to_use": "사용자가 Windows PC 재시작/재부팅을 요청할 때.",
        "success_means": "Windows Bridge에 재시작 명령을 전달했습니다.",
        "caveats": ["성공은 재부팅 완료를 의미하지 않습니다."],
        "recommended_followup": ["재부팅 완료 뒤 행동이 필요하면 상태 확인 Step을 함께 계획합니다."],
    },
    "pc_lock": {
        "when_to_use": "사용자가 Windows PC 세션 잠금을 요청할 때.",
        "success_means": "Windows 잠금 명령을 전달했습니다.",
        "caveats": [],
        "recommended_followup": [],
    },
    "wait_pc_online": {
        "when_to_use": "PC 켜기/재부팅 후 실제 reachable 상태를 확인해야 다음 행동을 할 수 있을 때.",
        "success_means": "PC가 실제 reachable 상태인 것을 확인했습니다.",
        "caveats": ["내부 상태 확인용 Skill이며 단독 사용자 요청보다는 Workflow 의존성 확인에 적합합니다."],
        "recommended_followup": [],
    },
    "wait_pc_offline": {
        "when_to_use": "PC 종료 후 실제 오프라인 상태를 확인해야 다음 행동을 할 수 있을 때.",
        "success_means": "PC가 연속 확인에서 실제 unreachable 상태임을 확인했습니다.",
        "caveats": ["내부 상태 확인용 Skill이며 단순 종료 명령 성공과 구분해야 합니다."],
        "recommended_followup": [],
    },
    "discord_notify": {
        "when_to_use": "사용자가 Discord로 메시지/알림을 보내라고 요청할 때.",
        "success_means": "Discord webhook 또는 소유자 DM 전송 요청이 성공했습니다.",
        "caveats": ["이 Skill 자체는 앞선 작업의 성공 여부를 검증하지 않습니다."],
        "recommended_followup": ["앞선 작업 완료를 알릴 때는 먼저 해당 작업의 상태 확인 Skill로 사실을 검증합니다."],
    },
    "network_status": {
        "when_to_use": "NOVA Raspberry Pi의 hostname 또는 내부 IP를 확인할 때.",
        "success_means": "현재 네트워크 식별 정보를 읽었습니다.",
        "caveats": [],
        "recommended_followup": [],
    },
    "datetime": {
        "when_to_use": "NOVA 서버 기준 현재 날짜/시간이 작업 판단에 필요할 때.",
        "success_means": "현재 로컬 날짜와 시간을 확인했습니다.",
        "caveats": [],
        "recommended_followup": [],
    },
    "exchange_rate": {
        "when_to_use": "현재 환율 조회 또는 금액을 원화로 환산할 때.",
        "success_means": "현재 제공 가능한 환율 데이터를 조회했습니다.",
        "caveats": ["시장 체결가와 완전히 동일하다는 의미는 아닙니다."],
        "recommended_followup": [],
    },
    "air_quality": {
        "when_to_use": "지역의 현재 PM10/PM2.5 등 대기질을 확인할 때.",
        "success_means": "AirKorea 기반 측정소 데이터를 확보했습니다.",
        "caveats": ["측정소와 사용자의 정확한 위치가 다를 수 있습니다."],
        "recommended_followup": [],
    },
    "lucid_status": {
        "when_to_use": "LUCID Vault 연결/상태를 확인할 때.",
        "success_means": "현재 LUCID 연결 상태를 조회했습니다.",
        "caveats": [],
        "recommended_followup": [],
    },
    "lucid_search": {
        "when_to_use": "LUCID에서 관련 Markdown 노트나 과거 기록을 찾을 때.",
        "success_means": "검색어와 관련된 LUCID 후보 문서를 찾았습니다.",
        "caveats": ["검색 결과만으로 문서 전체 내용을 읽은 것은 아닙니다."],
        "recommended_followup": ["정확한 내용이 필요하면 lucid_read를 사용합니다."],
    },
    "lucid_read": {
        "when_to_use": "알고 있는 Vault-relative 경로의 LUCID 노트를 읽을 때.",
        "success_means": "지정한 Markdown 노트 내용을 읽었습니다.",
        "caveats": ["정확한 Vault-relative path가 필요합니다."],
        "recommended_followup": [],
    },
    "lucid_create_note": {
        "when_to_use": "사용자가 LUCID에 새 노트를 만들거나 기록하라고 요청할 때.",
        "success_means": "허용된 00 Inbox/NOVA 범위에 Markdown 노트를 생성했습니다.",
        "caveats": ["임의의 Vault 경로에 쓰는 기능이 아닙니다."],
        "recommended_followup": ["원격 보존이 필요하면 lucid_commit을 별도 판단합니다."],
    },
    "lucid_commit": {
        "when_to_use": "LUCID의 안전한 로컬 변경을 Git에 커밋하고 push하라고 요청할 때.",
        "success_means": "허용된 LUCID 변경을 commit/push 경로로 처리했습니다.",
        "caveats": ["충돌이나 원격 실패가 있으면 성공으로 간주하지 않습니다."],
        "recommended_followup": [],
    },
    "echo_browser_status": {
        "when_to_use": "ECHO Chromium이 실행 중인지 또는 어떤 웹 탭이 열려 있는지 확인할 때.",
        "success_means": "현재 ECHO Chromium 상태와 열린 탭 목록을 조회했습니다.",
        "caveats": ["탭 목록 조회만으로 페이지 본문을 읽은 것은 아닙니다."],
        "recommended_followup": ["페이지 내용이 필요하면 echo_browser_read를 사용합니다."],
    },
    "echo_browser_open": {
        "when_to_use": "사용자가 특정 URL이나 웹 페이지를 실제 ECHO 브라우저에서 열어 달라고 요청할 때.",
        "success_means": "ECHO Chromium에 지정 URL의 새 탭을 열었습니다.",
        "caveats": ["페이지가 완전히 로드되거나 원하는 내용이 존재하는지는 별도 확인이 필요합니다."],
        "recommended_followup": ["열린 페이지 내용을 확인하려면 echo_browser_read를 이어서 사용합니다."],
    },
    "echo_browser_read": {
        "when_to_use": "ECHO Chromium에서 이미 열린 페이지의 표시 텍스트를 직접 읽어야 할 때.",
        "success_means": "지정한 탭의 현재 화면 문서 텍스트를 읽었습니다.",
        "caveats": ["로그인/동적 로딩 상태에 따라 일부 텍스트가 아직 없을 수 있습니다.", "임의 JavaScript를 실행하는 Skill이 아닙니다."],
        "recommended_followup": ["새 URL이라면 먼저 echo_browser_open을 사용합니다."],
    },
    "pc_file_write": {
        "when_to_use": "사용자가 Windows PC에 .txt/.md/.json/.csv/.log 같은 텍스트 파일을 생성하거나 명시적으로 덮어쓰라고 요청할 때.",
        "success_means": "사용자 승인 후 ATLAS Windows Worker가 허용된 경로에 텍스트 파일 쓰기를 완료했습니다.",
        "caveats": ["실행마다 사용자 승인이 필요합니다.", "승인 전에는 Windows에 어떤 파일도 쓰지 않습니다.", "허용된 사용자 폴더 밖에는 쓸 수 없습니다."],
        "recommended_followup": [],
    },
    "atlas_status": {
        "when_to_use": "NOVA와 ATLAS worker 연결 상태를 확인할 때.",
        "success_means": "ATLAS 연결 상태를 조회했습니다.",
        "caveats": ["개별 외부 서비스의 정상 동작까지 모두 보장하는 것은 아닙니다."],
        "recommended_followup": ["문제 진단이 필요하면 atlas_diagnose를 사용합니다."],
    },
    "atlas_diagnose": {
        "when_to_use": "ATLAS 연결 문제를 읽기 전용으로 진단할 때.",
        "success_means": "ATLAS 진단 작업을 요청했습니다.",
        "caveats": ["진단 요청 성공과 모든 외부 연결 정상은 같은 의미가 아닙니다."],
        "recommended_followup": [],
    },
}

# Retrieval hints are used only to shortlist potentially relevant Skills before
# the reasoning planner reads the detailed manual. They do NOT decide intent or
# execution; final selection/order still belongs to the LLM planner.
RETRIEVAL_TERMS: dict[str, tuple[str, ...]] = {
    "news_search": ("뉴스", "기사", "최신뉴스"),
    "news_brief": ("뉴스", "기사", "요약"),
    "web_research": ("검색", "조사", "웹", "찾아"),
    "news_read": ("뉴스", "기사", "읽어", "번째", "번"),
    "system_status": ("라즈베리", "시스템 상태", "온도", "메모리", "디스크"),
    "runtime_status": ("노바 상태", "nova 상태", "서버 상태", "서비스 상태", "llm 상태"),
    "pc_status": ("컴퓨터 상태", "컴터 상태", "pc 상태", "윈도우 상태"),
    "pc_wake": (
        "컴퓨터 켜", "컴터 켜", "pc 켜", "본체 켜", "부팅", "wake",
        "켜", "켜지", "전원 올",
    ),
    "pc_shutdown": (
        "컴퓨터 꺼", "컴퓨터 끄", "컴터 꺼", "컴터 끄", "pc 꺼", "pc 끄",
        "본체 꺼", "본체 끄", "컴퓨터 종료", "컴터 종료", "shutdown",
        "전원 내려", "종료", "끄", "꺼지",
    ),
    "pc_shutdown_schedule": ("종료 예약", "shutdown 예약"),
    "pc_shutdown_cancel": ("종료 예약 취소", "shutdown 취소", "꺼지는 거 취소"),
    "pc_restart": ("재시작", "재부팅", "리부트"),
    "pc_lock": ("컴퓨터 잠금", "컴터 잠가", "pc 잠금", "락"),
    "wait_pc_online": ("켜지면", "켜진 뒤", "온라인 확인"),
    "wait_pc_offline": ("꺼지면", "꺼진 뒤", "껐다고", "종료되면", "종료 확인"),
    "discord_notify": ("디코", "디스코드", "discord", "메시지 보내", "dm 보내", "전송"),
    "network_status": ("네트워크", "ip", "아이피", "호스트명"),
    "datetime": ("현재 시간", "지금 시간", "날짜", "몇 시"),
    "exchange_rate": ("환율", "달러", "엔화", "엔", "유로", "파운드", "위안"),
    "air_quality": ("미세먼지", "초미세먼지", "대기질", "pm10", "pm2.5"),
    "lucid_status": ("루시드 상태", "lucid 상태", "볼트 상태"),
    "lucid_search": ("루시드", "lucid", "볼트", "노트 검색", "찾아"),
    "lucid_read": ("루시드", "lucid", ".md", "노트 읽", "열어"),
    "lucid_create_note": ("루시드", "lucid", "노트 만들", "노트 생성", "기록"),
    "lucid_commit": ("루시드 커밋", "lucid commit", "루시드 푸시", "lucid push"),
    "echo_browser_status": ("브라우저 상태", "에코 브라우저", "echo 브라우저", "열린 탭", "브라우저 탭"),
    "echo_browser_open": ("웹 페이지 열", "사이트 열", "브라우저로 열", "url 열", "링크 열", "접속해", "접속해줘"),
    "echo_browser_read": ("페이지 읽", "웹페이지 읽", "사이트 읽", "본문 읽", "열린 페이지", "페이지 내용"),
    "pc_file_write": (
        "파일 만들어", "파일 생성", "txt 만들어", "텍스트 파일", "메모장 파일",
        "파일 써", "파일 작성", ".txt", ".md", ".json", ".csv", ".log",
    ),
    "atlas_status": ("아틀라스", "atlas", "연결 상태"),
    "atlas_diagnose": ("아틀라스 진단", "atlas 진단", "연결 테스트"),
}


def retrieval_terms(skill_id: str) -> tuple[str, ...]:
    return RETRIEVAL_TERMS.get(skill_id, ())


def skill_ids(*, workflow_only: bool = False) -> list[str]:
    if workflow_only:
        return [skill_id for skill_id, spec in SKILLS.items() if spec.get("workflow")]
    return list(SKILLS)


def public_registry(
    *,
    workflow_only: bool = False,
    only_ids: list[str] | tuple[str, ...] | set[str] | None = None,
) -> list[dict]:
    result = []
    allowed = set(only_ids) if only_ids is not None else None
    for skill_id in skill_ids(workflow_only=workflow_only):
        if allowed is not None and skill_id not in allowed:
            continue
        spec = SKILLS[skill_id]
        guidance = SKILL_GUIDANCE.get(skill_id, {})
        result.append(
            {
                "id": skill_id,
                "name": spec["name"],
                "description": spec["description"],
                "when_to_use": guidance.get("when_to_use", spec["description"]),
                "args": deepcopy(spec.get("args", {})),
                "success_means": guidance.get(
                    "success_means",
                    "Skill 실행이 오류 없이 완료되었습니다.",
                ),
                "caveats": deepcopy(guidance.get("caveats", [])),
                "recommended_followup": deepcopy(
                    guidance.get("recommended_followup", [])
                ),
                "side_effect": bool(spec.get("side_effect")),
                "workflow": bool(spec.get("workflow")),
                "internal": bool(spec.get("internal")),
                "approval": str(spec.get("approval") or "none"),
            }
        )
    return result


def planner_manual(
    *,
    workflow_only: bool = False,
    only_ids: list[str] | tuple[str, ...] | set[str] | None = None,
) -> str:
    """Compact JSON manual embedded in the reasoning planner prompt."""
    return json.dumps(
        public_registry(workflow_only=workflow_only, only_ids=only_ids),
        ensure_ascii=False,
        separators=(",", ":"),
    )


def validate_skill_call(skill_id: str, args: dict | None) -> dict:
    if skill_id not in SKILLS:
        raise ValueError(f"unknown skill: {skill_id}")
    if not isinstance(args, dict):
        raise ValueError(f"{skill_id} args must be an object")

    spec = SKILLS[skill_id]
    arg_specs = spec.get("args", {})
    unknown = set(args) - set(arg_specs)
    if unknown:
        raise ValueError(f"{skill_id} unknown args: {sorted(unknown)}")

    clean = {}
    for name, arg_spec in arg_specs.items():
        required = bool(arg_spec.get("required"))
        if name not in args:
            if required:
                raise ValueError(f"{skill_id} missing required arg: {name}")
            continue

        value = args[name]
        expected = arg_spec.get("type")
        if expected == "string":
            if not isinstance(value, str):
                raise ValueError(f"{skill_id}.{name} must be a string")
            max_length = int(arg_spec.get("max_length", 12000))
            clean[name] = value[:max_length]
        elif expected == "integer":
            if isinstance(value, bool):
                raise ValueError(f"{skill_id}.{name} must be an integer")
            value = int(value)
            if "minimum" in arg_spec and value < int(arg_spec["minimum"]):
                raise ValueError(f"{skill_id}.{name} below minimum")
            if "maximum" in arg_spec and value > int(arg_spec["maximum"]):
                raise ValueError(f"{skill_id}.{name} above maximum")
            clean[name] = value
        elif expected == "number":
            if isinstance(value, bool):
                raise ValueError(f"{skill_id}.{name} must be a number")
            clean[name] = float(value)
        elif expected == "boolean":
            if not isinstance(value, bool):
                raise ValueError(f"{skill_id}.{name} must be a boolean")
            clean[name] = value
        else:
            clean[name] = value
    return clean
