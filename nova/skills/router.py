import json
import re
from concurrent.futures import ThreadPoolExecutor

from .air_quality import AirQualityError, get_air_quality, resolve_air_location
from .exchange_rate import (
    ExchangeRateError,
    convert_to_krw,
    find_rate,
    get_major_rates,
)
from .news_crawler import fetch_last_news_article, get_last_news_item, search_news
from .naver_search import search_naver_web
from .pc_control import (
    cancel_windows_shutdown,
    get_pc_status,
    is_shutdown_cancel_text,
    lock_pc,
    restart_pc,
    schedule_shutdown_pc,
    shutdown_delay_from_text,
    shutdown_pc,
    wait_pc_offline,
    wait_pc_online,
    wake_pc,
)
from .discord_notify import send_discord_notification
from .echo_browser import browser_open, browser_read, browser_status
from .registry import public_registry
from ..services.lucid_coordination import lucid_vault_lock
from ..services.lucid_service import (
    create_lucid_note,
    get_lucid_status,
    read_lucid_note,
    search_lucid_notes,
)
from ..services.lucid_sync_service import (
    LucidSyncError,
    commit_local_changes,
    commit_lucid_paths,
)
from .runtime_info import (
    get_datetime_status,
    get_network_status,
    get_runtime_status,
)
from .system_status import get_system_status
from ..services.approval_service import request_approval
from ..services.atlas_service import (
    status as get_atlas_status,
    diagnose as queue_atlas_diagnostic,
    write_text_file as atlas_write_text_file,
)


SKILL_CATALOG = public_registry()



def list_skills() -> list[dict]:
    return SKILL_CATALOG


def _contains(text: str, phrases: tuple[str, ...]) -> bool:
    lowered = text.lower().strip()
    return any(phrase in lowered for phrase in phrases)


def _format_system(data: dict) -> str:
    return (
        "주인님, Raspberry Pi 상태입니다. "
        f"온도 {data['temperature_c']}°C, "
        f"메모리 {data['memory_used_gb']} / {data['memory_total_gb']} GB, "
        f"디스크 {data['disk_used_percent']}%, "
        f"업타임 {data['uptime_hours']}시간입니다."
    )


def _format_runtime(data: dict) -> str:
    def state(value: bool) -> str:
        return "정상" if value else "응답 없음"

    return (
        "주인님, NOVA 서비스 상태입니다. "
        f"백엔드 {state(data['nova_backend'])}, "
        f"로컬 LLM {state(data['local_llm'])}, "
        f"Caddy {state(data['caddy_admin'])}입니다."
    )


def _format_pc(data: dict) -> str:
    pc = "온라인" if data["pc_reachable"] else "오프라인 또는 감지 불가"
    bridge = "연결됨" if data["bridge_online"] else "연결 안 됨"
    apollo = "실행 중" if data["apollo_online"] else "응답 없음"
    return f"주인님, Windows PC는 {pc}입니다. Bridge는 {bridge}, Apollo는 {apollo}입니다."


def _format_pc_action(action: str, data: dict) -> str:
    messages = {
        "wake_pc": "PC 전원 켜기 신호를 전송했습니다.",
        "shutdown": "PC 종료 명령을 전송했습니다.",
        "restart": "PC 재시작 명령을 전송했습니다.",
        "lock": "PC 잠금 명령을 전송했습니다.",
    }
    return "주인님, " + messages.get(action, "PC 명령을 전송했습니다.")


def _format_network(data: dict) -> str:
    ips = ", ".join(data["ipv4"]) if data["ipv4"] else "확인되지 않음"
    return f"주인님, 호스트명은 {data['hostname']}이고 내부 IPv4는 {ips}입니다."


def _news_query(text: str) -> str:
    query = text.strip()
    for phrase in (
        "뉴스 찾아줘", "뉴스 찾아", "뉴스 검색해줘", "뉴스 검색", "뉴스 탐색해줘", "뉴스 탐색",
        "최신 뉴스", "관련 뉴스", "뉴스",
    ):
        query = query.replace(phrase, " ")
    for suffix in ("알려줘", "보여줘", "찾아줘", "검색해줘", "해줘"):
        query = query.replace(suffix, " ")
    return " ".join(query.split()).strip()


def _published_text(value: str | None) -> str:
    if not value:
        return "날짜 미상"
    try:
        from datetime import datetime
        dt = datetime.fromisoformat(value)
        return dt.strftime("%Y-%m-%d %H:%M")
    except (TypeError, ValueError):
        return str(value)


def _format_news(data: dict) -> str:
    items = data.get("items", [])
    if not items:
        return f"주인님, '{data.get('query','')}' 관련 뉴스를 찾지 못했습니다."
    lines = [f"주인님, '{data['query']}' 관련 최신 뉴스입니다."]
    for index, item in enumerate(items, 1):
        source = f" · {item['source']}" if item.get("source") else ""
        published = _published_text(item.get("published"))
        lines.append(
            f"{index}. {item['title']}{source}\n"
            f"게시: {published}\n"
            f"{item['link']}"
        )
    return "\n".join(lines)


def _format_news_brief(data: dict, reasoning_budget: int = 0) -> str:
    from ..llm import complete

    items = data.get("items", [])
    if not items:
        return f"주인님, '{data.get('query','')}' 관련 뉴스를 찾지 못했습니다."

    count = len(items)
    with ThreadPoolExecutor(max_workers=min(count, 5)) as pool:
        articles = list(pool.map(fetch_last_news_article, range(1, count + 1)))

    source_blocks = []
    for index, article in enumerate(articles, 1):
        body = article.get("body", "").strip()
        if not body:
            body = article.get("summary", "").strip()
        if not body:
            body = "본문 또는 기사 설명문을 확보하지 못함"
        source_blocks.append(
            f"[기사 {index}]\n"
            f"제목: {article.get('title','')}\n"
            f"내용: {body[:260]}"
        )

    prompt = (
        "아래 뉴스 기사들을 순서대로 각각 한국어 1~2문장으로 요약하십시오. "
        "원문을 그대로 잘라 붙이지 말고 핵심 사건, 주체, 변화와 중요한 수치가 있으면 포함해 "
        "자연스럽게 재서술하십시오. 기사에 없는 사실은 추가하지 마십시오. "
        "말줄임표(...)를 사용하지 마십시오. 제목, 출처, 링크는 요약문에 반복하지 마십시오. "
        "summaries 배열에는 기사 순서와 동일하게 요약문만 넣으십시오.\n\n"
        + "\n\n".join(source_blocks)
    )
    schema = {
        "type": "json_schema",
        "schema": {
            "type": "object",
            "properties": {
                "summaries": {
                    "type": "array",
                    "minItems": count,
                    "maxItems": count,
                    "items": {
                        "type": "string",
                        "minLength": 10,
                        "maxLength": 220,
                    },
                }
            },
            "required": ["summaries"],
            "additionalProperties": False,
        },
    }
    requested_reasoning = int(reasoning_budget or 0)
    if requested_reasoning == -1:
        use_reasoning = -1
        output_tokens = 1536
    else:
        use_reasoning = max(0, min(requested_reasoning, 384))
        output_tokens = 768 if use_reasoning >= 384 else (512 if use_reasoning else 240)
    raw = complete(
        [
            {"role": "system", "content": "기사별 요약문만 생성하십시오."},
            {"role": "user", "content": prompt},
        ],
        max_tokens=output_tokens,
        temperature=0.2,
        reasoning_budget_tokens=use_reasoning,
        reasoning_effort=None if use_reasoning else "none",
        chat_template_kwargs={"enable_thinking": bool(use_reasoning)},
        response_format=schema,
        timeout_seconds=540 if use_reasoning == -1 else 180,
    ).strip()

    try:
        parsed = json.loads(raw)
        summaries = [str(x).strip() for x in parsed.get("summaries", [])]
    except (json.JSONDecodeError, AttributeError, TypeError):
        summaries = []

    if len(summaries) != count:
        summaries = []
        for article in articles:
            body = (article.get("body") or article.get("summary") or "").strip()
            sentences = [
                s.strip() for s in re.split(r"(?<=[.!?])\s+", body)
                if len(s.strip()) >= 20
            ]
            fallback = " ".join(sentences[:2]).strip()
            if not fallback:
                fallback = "기사 내용을 요약하지 못했습니다."
            summaries.append(fallback)

    lines = [f"주인님, '{data['query']}' 관련 최신 뉴스 {count}개를 요약했습니다."]
    for index, item in enumerate(items, 1):
        source = item.get("source", "").strip() or "출처 미상"
        published = _published_text(item.get("published"))
        lines.append(
            f"{index}. {item['title']}\n"
            f"게시: {published}\n"
            f"요약: {summaries[index - 1]}\n"
            f"출처: {source}\n"
            f"원문: {item['link']}"
        )
    return "\n\n".join(lines)


def _research_requested_year(text: str) -> int | None:
    source = str(text or "")
    four_digit = re.search(r"(?<!\d)(20\d{2})(?!\d)", source)
    if four_digit:
        return int(four_digit.group(1))
    two_digit = re.search(
        r"(?<!\d)(\d{2})\s*(?:년(?:도)?|년도)(?!\d)",
        source,
    )
    if two_digit:
        return 2000 + int(two_digit.group(1))
    return None


def _format_web_research(
    data: dict,
    request_text: str,
    requested_limit: int = 5,
    reasoning_budget: int = 0,
) -> str:
    from datetime import datetime
    from ..llm import complete

    items = data.get("items", [])
    if not items:
        return f"주인님, '{data.get('query','')}' 관련 웹 검색 결과를 찾지 못했습니다."

    requested_year = _research_requested_year(request_text)
    if requested_year is not None:
        year_text = str(requested_year)
        filtered_items = []
        for item in items:
            title = str(item.get("title", ""))
            summary = str(item.get("summary", ""))
            title_years = {
                int(value)
                for value in re.findall(r"(?<!\d)(20\d{2})(?!\d)", title)
            }
            if title_years and requested_year not in title_years:
                continue
            if year_text not in f"{title} {summary}":
                continue
            filtered_items.append(item)
        items = filtered_items
        if not items:
            return (
                f"주인님, 현재 검색 결과에서는 {requested_year}년도에 해당한다고 "
                "확인할 수 있는 공고를 찾지 못했습니다. "
                "다른 연도 자료로 임의 대체하지 않겠습니다."
            )

    requested_limit = max(1, min(int(requested_limit or 5), 10))
    source_blocks = []
    for index, item in enumerate(items, 1):
        source_blocks.append(
            f"[검색결과 {index}]\n"
            f"제목: {item.get('title','')}\n"
            f"설명: {item.get('summary','')[:420]}\n"
            f"URL: {item.get('link','')}"
        )

    today = datetime.now().astimezone().date().isoformat()
    prompt = (
        f"현재 날짜는 {today}입니다.\n"
        f"사용자 요청: {request_text}\n"
        f"검색어: {data.get('query','')}\n\n"
        "아래 웹 검색 결과만 근거로 사용자 요청에 맞는 후보를 선별하십시오. "
        "현재 시점에 이미 마감되었거나 오래된 것으로 보이는 항목은 제외하십시오. "
        "참가 자격이나 마감일이 검색 설명에 없으면 추측하지 말고 '확인 필요'라고 쓰십시오. "
        f"최대 {requested_limit}개를 고르되, 확인 가능한 후보가 부족하면 개수를 억지로 채우지 마십시오. "
        "같은 행사의 중복 페이지는 하나만 선택하십시오. source_index는 반드시 아래 검색결과 번호 중 하나여야 합니다.\n\n"
        + "\n\n".join(source_blocks)
    )

    count = len(items)
    schema = {
        "type": "json_schema",
        "schema": {
            "type": "object",
            "properties": {
                "items": {
                    "type": "array",
                    "minItems": 0,
                    "maxItems": requested_limit,
                    "items": {
                        "type": "object",
                        "properties": {
                            "name": {"type": "string", "minLength": 2, "maxLength": 160},
                            "eligibility": {"type": "string", "minLength": 2, "maxLength": 240},
                            "deadline": {"type": "string", "minLength": 2, "maxLength": 120},
                            "why_relevant": {"type": "string", "minLength": 2, "maxLength": 260},
                            "source_index": {"type": "integer", "minimum": 1, "maximum": count},
                        },
                        "required": [
                            "name", "eligibility", "deadline",
                            "why_relevant", "source_index",
                        ],
                        "additionalProperties": False,
                    },
                }
            },
            "required": ["items"],
            "additionalProperties": False,
        },
    }

    requested_reasoning = int(reasoning_budget or 0)
    if requested_reasoning == -1:
        use_reasoning = -1
        output_tokens = 1536
    else:
        use_reasoning = max(0, min(requested_reasoning, 384))
        output_tokens = 1200 if use_reasoning >= 384 else (900 if use_reasoning else 700)

    raw = complete(
        [
            {
                "role": "system",
                "content": (
                    "웹 검색 결과에 근거해서만 답하십시오. "
                    "현재성, 참가 가능성, 마감 여부를 우선 검토하고 모르는 내용은 추측하지 마십시오."
                ),
            },
            {"role": "user", "content": prompt},
        ],
        max_tokens=output_tokens,
        temperature=0.2,
        reasoning_budget_tokens=use_reasoning,
        reasoning_effort=None if use_reasoning else "none",
        chat_template_kwargs={"enable_thinking": bool(use_reasoning)},
        response_format=schema,
        timeout_seconds=540 if use_reasoning == -1 else 180,
    ).strip()

    try:
        selected = json.loads(raw).get("items", [])
    except (json.JSONDecodeError, AttributeError, TypeError):
        selected = []

    valid = []
    seen_sources = set()
    for candidate in selected:
        try:
            source_index = int(candidate.get("source_index"))
        except (TypeError, ValueError):
            continue
        if source_index < 1 or source_index > count or source_index in seen_sources:
            continue
        seen_sources.add(source_index)
        valid.append((candidate, items[source_index - 1]))

    if not valid:
        lines = [
            f"주인님, '{data.get('query','')}' 웹 검색 결과입니다. "
            "현재성/참가 자격은 각 공고에서 다시 확인해야 합니다."
        ]
        for index, item in enumerate(items[:requested_limit], 1):
            lines.append(
                f"{index}. {item.get('title','')}\n"
                f"{item.get('summary','')[:220]}\n"
                f"{item.get('link','')}"
            )
        return "\n\n".join(lines)

    lines = ["주인님, 현재 웹 검색 결과를 기준으로 확인된 후보입니다."]
    for index, (candidate, source) in enumerate(valid, 1):
        lines.append(
            f"{index}. {candidate.get('name','')}\n"
            f"참가 자격: {candidate.get('eligibility','확인 필요')}\n"
            f"마감: {candidate.get('deadline','확인 필요')}\n"
            f"선정 이유: {candidate.get('why_relevant','')}\n"
            f"출처: {source.get('title','')}\n"
            f"{source.get('link','')}"
        )
    if len(valid) < requested_limit:
        lines.append(
            f"확실하게 추릴 수 있는 후보가 {len(valid)}개라서 "
            f"{requested_limit}개를 억지로 채우지 않았습니다."
        )
    return "\n\n".join(lines)


def _news_reference_index(text: str) -> int | None:
    match = re.search(r"([1-9]|10)\s*(?:번|번째)", text)
    if match:
        return int(match.group(1))
    words = {
        "첫 번째": 1, "첫번째": 1, "두 번째": 2, "두번째": 2,
        "세 번째": 3, "세번째": 3, "네 번째": 4, "네번째": 4,
        "다섯 번째": 5, "다섯번째": 5,
    }
    for key, value in words.items():
        if key in text:
            return value
    return None


def _direct_pc_tool(text: str) -> dict | None:
    lowered = text.lower().strip()
    pc_words = ("pc", "컴퓨터", "컴터", "본체", "윈도우")
    if not any(word in lowered for word in pc_words):
        return None

    if is_shutdown_cancel_text(lowered):
        return {"name": "pc_shutdown_cancel", "args": {}}

    delay_seconds = shutdown_delay_from_text(lowered)
    if delay_seconds is not None:
        return {
            "name": "pc_shutdown_schedule",
            "args": {"delay_seconds": delay_seconds},
        }

    if any(word in lowered for word in ("재부팅", "재시작", "리부트")):
        return {"name": "pc_restart", "args": {}}
    if any(word in lowered for word in ("켜", "부팅", "전원 켜", "키워")):
        return {"name": "pc_wake", "args": {}}
    if any(word in lowered for word in ("잠가", "잠금", "락")):
        return {"name": "pc_lock", "args": {}}
    if any(word in lowered for word in ("꺼", "종료", "전원 내려")):
        return {"name": "pc_shutdown", "args": {}}
    return None


def _is_news_search_request(text: str) -> bool:
    if "뉴스" not in text:
        return False
    search_cues = ("찾아", "검색", "탐색", "알려", "보여", "불러", "가져", "최신", "주요")
    return any(cue in text for cue in search_cues)


def _summarize_article(article: dict, reasoning_budget: int = 64) -> str:
    from ..llm import complete

    body = article.get("body", "").strip()
    if not body:
        body = article.get("summary", "").strip()
    if not body:
        return (
            f"주인님, 기사 본문을 가져오지 못했습니다.\n"
            f"{article.get('title','')}\n{article.get('final_url') or article.get('link','')}"
        )

    prompt = (
        "다음 뉴스 기사를 한국어로 읽기 쉽게 요약하십시오. "
        "핵심 내용 3~5개와 한 문장 요약을 포함하고, 기사에 없는 내용을 추측하지 마십시오.\n\n"
        f"제목: {article.get('title','')}\n"
        f"출처: {article.get('source','')}\n"
        f"본문:\n{body[:14000]}"
    )
    requested_reasoning = int(reasoning_budget or 0)
    if requested_reasoning == -1:
        use_reasoning = -1
        output_tokens = 1200
        timeout_seconds = 540
    else:
        use_reasoning = max(0, min(requested_reasoning, 384))
        output_tokens = 900 if use_reasoning >= 384 else 700
        timeout_seconds = 300 if use_reasoning >= 384 else 180

    summary = complete(
        [{"role": "system", "content": "당신은 뉴스 요약 도우미입니다."},
         {"role": "user", "content": prompt}],
        max_tokens=output_tokens,
        temperature=0.2,
        reasoning_budget_tokens=use_reasoning,
        reasoning_effort=None if use_reasoning else "none",
        chat_template_kwargs={"enable_thinking": bool(use_reasoning)},
        timeout_seconds=timeout_seconds,
    )
    published = _published_text(article.get("published"))
    return (
        f"주인님, 방금 뉴스 목록의 기사입니다.\n"
        f"{article.get('title','')}\n"
        f"게시: {published}\n\n{summary}\n\n"
        f"원문: {article.get('final_url') or article.get('link','')}"
    )


def _format_exchange_rate(data: dict) -> str:
    if "conversions" in data:
        lines = [
            f"주인님, {data['date']} 한국수출입은행 매매기준율 기준입니다."
        ]
        for item in data["conversions"]:
            code = item["currency"].replace("(100)", "")
            if "amount" in item:
                lines.append(
                    f"- {item['amount']:g} {code}: 약 {item['converted_krw']:,.0f}원 "
                    f"(1 {code} ≈ {item['krw_per_unit']:,.4f}원)"
                )
            elif item.get("unit_multiplier") == 100:
                lines.append(
                    f"- {code}: 100 {code}당 {item['deal_bas_r']:,.2f}원"
                )
            else:
                lines.append(
                    f"- {code}: 1 {code}당 {item['krw_per_unit']:,.2f}원"
                )
        return "\n".join(lines)

    if "converted_krw" in data:
        amount = data["amount"]
        code = data["currency"].replace("(100)", "")
        return (
            f"주인님, {data['date']} 한국수출입은행 매매기준율 기준으로 "
            f"{amount:g} {code}는 약 {data['converted_krw']:,.0f}원입니다. "
            f"기준 환율은 1 {code}당 약 {data['krw_per_unit']:,.4f}원입니다."
        )

    if "currency" in data:
        code = data["currency"].replace("(100)", "")
        multiplier = data.get("unit_multiplier", 1)
        if multiplier == 100:
            rate_text = (
                f"100 {code}당 {data['deal_bas_r']:,.2f}원 "
                f"(1 {code}당 약 {data['krw_per_unit']:,.4f}원)"
            )
        else:
            rate_text = f"1 {code}당 {data['krw_per_unit']:,.2f}원"
        return (
            f"주인님, {data['date']} 한국수출입은행 매매기준율은 "
            f"{rate_text}입니다."
        )

    lines = [
        f"주인님, {data['date']} 한국수출입은행 주요 매매기준율입니다."
    ]
    for item in data.get("items", []):
        code = item["currency"].replace("(100)", "")
        if item.get("unit_multiplier") == 100:
            lines.append(
                f"- {code}: 100 {code}당 {item['deal_bas_r']:,.2f}원"
            )
        else:
            lines.append(
                f"- {code}: 1 {code}당 {item['krw_per_unit']:,.2f}원"
            )
    return "\n".join(lines)


def _format_air_quality(data: dict) -> str:
    scope = data.get("scope") or (
        f"{data['station']} 측정소"
        if data.get("station")
        else f"{data['region']} 측정소 {data['station_count']}곳 평균"
    )
    measured = f" · {data['data_time']}" if data.get("data_time") else ""
    pm10 = (
        f"{data['pm10']:g}㎍/㎥ ({data['pm10_grade']})"
        if data.get("pm10") is not None
        else "정보 없음"
    )
    pm25 = (
        f"{data['pm25']:g}㎍/㎥ ({data['pm25_grade']})"
        if data.get("pm25") is not None
        else "정보 없음"
    )
    return (
        f"주인님, {scope} 기준 대기질입니다{measured}.\n"
        f"PM10 미세먼지: {pm10}\n"
        f"PM2.5 초미세먼지: {pm25}"
    )


def _format_datetime(data: dict) -> str:
    weekday_map = {
        "Monday": "월요일", "Tuesday": "화요일", "Wednesday": "수요일",
        "Thursday": "목요일", "Friday": "금요일", "Saturday": "토요일",
        "Sunday": "일요일",
    }
    weekday = weekday_map.get(data["weekday"], data["weekday"])
    return (
        f"주인님, 현재 {data['date']} {weekday} "
        f"{data['time']} {data['timezone']}입니다."
    )


def run_readonly_skill(text: str) -> dict | None:
    if "뉴스" in text:
        query = _news_query(text)
        if query:
            data = search_news(query, limit=5)
            return {"skill": "news_search", "reply": _format_news(data), "data": data}

    if _contains(text, ("몇 시", "현재 시간", "지금 시간", "오늘 며칠", "오늘 날짜", "날짜 알려")):
        data = get_datetime_status()
        return {"skill": "datetime", "reply": _format_datetime(data), "data": data}

    if _contains(text, ("pc 상태", "컴퓨터 상태", "윈도우 상태")):
        data = get_pc_status()
        return {"skill": "pc_status", "reply": _format_pc(data), "data": data}

    if _contains(text, ("네트워크 상태", "파이 ip", "내부 ip", "아이피 주소", "ip 주소")):
        data = get_network_status()
        return {"skill": "network_status", "reply": _format_network(data), "data": data}

    if _contains(text, ("노바 상태", "nova 상태", "서버 상태", "서비스 상태", "llm 상태")):
        data = get_runtime_status()
        return {"skill": "runtime_status", "reply": _format_runtime(data), "data": data}

    if _contains(text, ("라즈베리파이 상태", "라즈베리 상태", "파이 상태", "시스템 상태")):
        data = get_system_status()
        return {"skill": "system_status", "reply": _format_system(data), "data": data}

    return None


def execute_agent_tool(
    name: str,
    args: dict,
    *,
    approval_granted: bool = False,
    trace_id: str | None = None,
) -> dict:
    if name == "web_research":
        query = str(args.get("query", "")).strip()
        request_text = str(args.get("request", query)).strip() or query
        try:
            limit = int(args.get("limit", 5))
        except (TypeError, ValueError):
            limit = 5
        limit = max(1, min(limit, 10))
        try:
            reasoning_budget = int(args.get("_reasoning_budget", 0))
        except (TypeError, ValueError):
            reasoning_budget = 0
        data = search_naver_web(query, limit=min(max(limit * 2, limit), 10))
        reply = _format_web_research(
            data,
            request_text=request_text,
            requested_limit=limit,
            reasoning_budget=reasoning_budget,
        )
        return {"skill": name, "reply": reply, "data": data}

    if name == "echo_browser_status":
        data = browser_status()
        tabs = data.get("tabs") or []
        state = "실행 중" if data.get("running") else "정지"
        reply = f"주인님, ECHO Chromium은 {state}이고 열린 탭은 {len(tabs)}개입니다."
        return {"skill": name, "reply": reply, "data": data}

    if name == "echo_browser_open":
        url = str(args.get("url", "")).strip()
        data = browser_open(url)
        target = data.get("target") or {}
        title = str(target.get("title") or "").strip()
        opened_url = str(target.get("url") or url)
        reply = f"주인님, ECHO Chromium에서 {opened_url} 페이지를 열었습니다."
        if title:
            reply += f" 탭 제목은 '{title}'입니다."
        return {"skill": name, "reply": reply, "data": data}

    if name == "echo_browser_read":
        target_id = str(args.get("target_id", "")).strip() or None
        max_chars = int(args.get("max_chars", 20000))
        data = browser_read(target_id, max_chars=max_chars)
        target = data.get("target") or {}
        title = str(target.get("title") or target.get("url") or "웹 페이지")
        text = str(data.get("text") or "").strip()
        reply = f"주인님, ECHO Chromium의 '{title}' 페이지를 읽었습니다."
        if text:
            reply += "\n\n" + text
        if data.get("truncated"):
            reply += "\n\n[페이지가 길어 일부만 읽었습니다.]"
        return {"skill": name, "reply": reply, "data": data}

    if name == "pc_file_write":
        path = str(args.get("path", "")).strip()
        content = str(args.get("content", ""))
        overwrite = bool(args.get("overwrite", False))
        if not path:
            raise ValueError("Windows file path is required")

        if not approval_granted:
            preview = " ".join(content.split())[:160]
            action = "덮어쓰기" if overwrite else "새 파일 생성"
            summary = (
                f"Windows PC {action}: {path}\n"
                f"내용 길이: {len(content)}자"
            )
            if preview:
                summary += f"\n미리보기: {preview}"
            approval = request_approval(
                name,
                {
                    "path": path,
                    "content": content,
                    "overwrite": overwrite,
                },
                summary=summary,
                trace_id=trace_id,
            )
            return {
                "skill": name,
                "reply": (
                    "주인님, Windows 파일 쓰기는 실행 전 승인이 필요합니다. "
                    "승인하면 저장된 작업 내용 그대로 한 번만 실행됩니다."
                ),
                "data": {
                    "approval_required": True,
                    "approval": approval,
                },
            }

        data = atlas_write_text_file(
            path,
            content,
            overwrite=overwrite,
        )
        reply = f"주인님, Windows PC에 텍스트 파일을 작성했습니다. 경로는 {data.get('path', path)}입니다."
        return {"skill": name, "reply": reply, "data": data}

    if name == "atlas_status":
        data = get_atlas_status()
        msg = "ATLAS Windows Worker가 연결돼 있습니다." if data["online"] else "ATLAS Windows Worker가 현재 연결되지 않았습니다."
        return {"skill": name, "reply": "주인님, " + msg, "data": data}

    if name == "atlas_diagnose":
        data = queue_atlas_diagnostic()
        return {"skill": name, "reply": f"주인님, ATLAS 진단 작업을 등록했습니다. 작업 ID는 {data['command_id']}입니다.", "data": data}
    if name in {"news_search", "news_brief"}:
        query = str(args.get("query", "")).strip()
        try:
            limit = int(args.get("limit", 5))
        except (TypeError, ValueError):
            limit = 5
        limit = max(1, min(limit, 10))
        data = search_news(query, limit=limit)
        if name == "news_brief":
            try:
                reasoning_budget = int(args.get("_reasoning_budget", 0))
            except (TypeError, ValueError):
                reasoning_budget = 0
            reply = _format_news_brief(data, reasoning_budget=reasoning_budget)
        else:
            reply = _format_news(data)
        return {"skill": name, "reply": reply, "data": data}

    if name == "news_read":
        try:
            index = int(args.get("index", 0))
        except (TypeError, ValueError):
            raise ValueError("invalid news index")
        article = fetch_last_news_article(index)
        try:
            reasoning_budget = int(args.get("_reasoning_budget", 64))
        except (TypeError, ValueError):
            reasoning_budget = 64
        return {
            "skill": name,
            "reply": _summarize_article(article, reasoning_budget=reasoning_budget),
            "data": article,
        }

    if name == "exchange_rate":
        currency = str(args.get("currency", "")).strip()
        amount_raw = args.get("amount")
        requests = args.get("requests")

        try:
            if isinstance(requests, list) and requests:
                conversions = []
                for request in requests:
                    code = str(request.get("currency", "")).strip()
                    if not code:
                        continue
                    value = request.get("amount")
                    if value not in (None, ""):
                        conversions.append(convert_to_krw(code, float(value)))
                    else:
                        conversions.append(find_rate(code))
                data = {
                    "date": conversions[0]["date"] if conversions else None,
                    "conversions": conversions,
                }
            elif currency and amount_raw not in (None, ""):
                amount = float(amount_raw)
                data = convert_to_krw(currency, amount)
            elif currency:
                data = find_rate(currency)
            else:
                data = get_major_rates()

            return {
                "skill": name,
                "reply": _format_exchange_rate(data),
                "data": data,
            }
        except (ExchangeRateError, ValueError) as exc:
            return {
                "skill": name,
                "reply": f"주인님, 환율 조회에 실패했습니다. {exc}",
                "data": {"error": str(exc)},
            }

    if name == "air_quality":
        region = str(args.get("region", "")).strip()
        station = str(args.get("station", "")).strip() or None
        query = str(args.get("query", "")).strip() or None
        address = args.get("address")
        if not isinstance(address, dict):
            address = None
        stations = args.get("stations")
        if not isinstance(stations, list):
            stations = None
        label = str(args.get("label", "")).strip() or None

        # 라우터가 지역 인자를 놓쳤더라도 사용자 원문(query)을 한 번 더 해석합니다.
        # 지역 관련 요청은 곧바로 되묻기보다 가능한 위치 후보를 먼저 조사합니다.
        if not region and query:
            recovered = resolve_air_location(query)
            if recovered:
                region = str(recovered.get("region", "")).strip()
                station = station or (str(recovered.get("station", "")).strip() or None)
                stations = stations or recovered.get("stations")
                if not isinstance(stations, list):
                    stations = None
                label = label or (str(recovered.get("label", "")).strip() or None)
                recovered_address = recovered.get("address")
                if isinstance(recovered_address, dict):
                    address = address or recovered_address
                query = str(recovered.get("query", "")).strip() or query

        if not region:
            return {
                "skill": name,
                "reply": (
                    "주인님, 위치를 특정할 단서가 없습니다. "
                    "동·역·시·구 중 하나만 알려주시면 인근 측정소까지 찾아 조회하겠습니다."
                ),
                "data": {"error": "location unresolved"},
            }
        try:
            data = get_air_quality(
                region,
                station=station,
                stations=stations,
                label=label,
                address=address,
                query=query,
            )
            return {
                "skill": name,
                "reply": _format_air_quality(data),
                "data": data,
            }
        except AirQualityError as exc:
            return {
                "skill": name,
                "reply": f"주인님, 대기질 조회에 실패했습니다. {exc}",
                "data": {"error": str(exc)},
            }

    if name == "lucid_status":
        data = get_lucid_status()
        if not data.get("reachable"):
            detail = data.get("error") or "LUCID Vault에 접근할 수 없습니다."
            reply = f"주인님, LUCID 연결을 확인하지 못했습니다. {detail}"
        else:
            reply = (
                f"주인님, LUCID 연결은 정상입니다. "
                f"Markdown {data.get('markdown_files', 0)}개, "
                f"Drawing {data.get('drawing_files', 0)}개를 확인했습니다. "
                f"현재 쓰기는 {data.get('write_scope', '00 Inbox/NOVA')}에만 허용됩니다."
            )
        return {"skill": name, "reply": reply, "data": data}

    if name == "lucid_search":
        query = str(args.get("query", "")).strip()
        try:
            limit = int(args.get("limit", 8))
        except (TypeError, ValueError):
            limit = 8
        data = search_lucid_notes(query, limit=max(1, min(limit, 20)))
        results = data.get("results", [])
        if not results:
            reply = f"주인님, LUCID에서 '{query}' 관련 노트를 찾지 못했습니다."
        else:
            lines = [f"주인님, LUCID에서 '{query}' 관련 노트를 찾았습니다."]
            for index, item in enumerate(results, 1):
                line = f"{index}. {item.get('path', '')}"
                snippet = str(item.get("snippet", "")).strip()
                if snippet:
                    line += f"\n   {snippet}"
                lines.append(line)
            reply = "\n".join(lines)
        return {"skill": name, "reply": reply, "data": data}

    if name == "lucid_read":
        path = str(args.get("path", "")).strip()
        data = read_lucid_note(path)
        content = str(data.get("content", "")).strip()
        reply = (
            f"주인님, LUCID 노트 '{data.get('path', path)}' 내용입니다.\n\n"
            f"{content}"
        )
        if data.get("truncated"):
            reply += "\n\n[길어서 일부만 표시했습니다.]"
        return {"skill": name, "reply": reply, "data": data}

    if name == "lucid_create_note":
        title = str(args.get("title", "")).strip()
        content = str(args.get("content", "")).strip()
        sync_data = None
        sync_error = None
        with lucid_vault_lock():
            data = create_lucid_note(title, content)
            path = str(data.get("path", "")).strip()
            if path:
                try:
                    sync_data = commit_lucid_paths(
                        [path],
                        message=f"NOVA: create {path}",
                    )
                except LucidSyncError as exc:
                    sync_error = str(exc)

        data["sync"] = sync_data
        if sync_error:
            data["sync_error"] = sync_error

        reply = (
            f"주인님, LUCID에 새 노트를 만들었습니다. "
            f"경로는 {path}입니다."
        )
        if sync_data and sync_data.get("changed"):
            reply += " 작업이 끝나 GitHub 커밋까지 완료했습니다."
        elif sync_error:
            reply += f" 로컬 저장은 완료했지만 GitHub 커밋은 중단했습니다: {sync_error}"

        return {"skill": name, "reply": reply, "data": data}

    if name == "lucid_commit":
        try:
            data = commit_local_changes(message="NOVA: commit local LUCID changes")
            reply = f"주인님, {data.get('message', 'LUCID 변경을 커밋했습니다.')}"
            if data.get("commit"):
                reply += f" commit {str(data['commit'])[:8]}"
            return {"skill": name, "reply": reply, "data": data}
        except LucidSyncError as exc:
            return {
                "skill": name,
                "reply": f"주인님, LUCID 커밋을 중단했습니다. {exc}",
                "data": {"error": str(exc)},
            }

    if name == "system_status":
        data = get_system_status()
        return {"skill": name, "reply": _format_system(data), "data": data}

    if name == "runtime_status":
        data = get_runtime_status()
        return {"skill": name, "reply": _format_runtime(data), "data": data}

    if name == "discord_notify":
        message = str(args.get("message", "")).strip()
        if not message:
            raise ValueError("Discord message is required")
        data = send_discord_notification(message)
        return {
            "skill": name,
            "reply": "주인님, Discord 메시지를 전송했습니다.",
            "data": data,
        }

    if name == "wait_pc_online":
        timeout_seconds = int(args.get("timeout_seconds", 180))
        data = wait_pc_online(timeout_seconds=timeout_seconds)
        return {
            "skill": name,
            "reply": "주인님, PC가 온라인 상태인 것을 확인했습니다.",
            "data": data,
        }

    if name == "wait_pc_offline":
        timeout_seconds = int(args.get("timeout_seconds", 180))
        data = wait_pc_offline(timeout_seconds=timeout_seconds)
        return {
            "skill": name,
            "reply": "주인님, PC가 오프라인 상태인 것을 확인했습니다.",
            "data": data,
        }

    if name == "pc_wake":
        try:
            data = wake_pc()
            return {"skill": name, "reply": _format_pc_action("wake_pc", data), "data": data}
        except Exception as exc:
            return {"skill": name, "reply": f"주인님, PC 전원 켜기 신호 전송에 실패했습니다. {exc}", "data": {"error": str(exc)}}

    if name == "pc_shutdown":
        data = shutdown_pc()
        return {"skill": name, "reply": _format_pc_action("shutdown", data), "data": data}

    if name == "pc_shutdown_schedule":
        delay_seconds = int(args.get("delay_seconds", 0))
        data = schedule_shutdown_pc(delay_seconds)
        return {
            "skill": name,
            "reply": (
                "주인님, Windows 종료 예약 명령을 실행했고 "
                "Windows의 성공 응답을 확인했습니다."
            ),
            "data": data,
        }

    if name == "pc_shutdown_cancel":
        data = cancel_windows_shutdown()
        if data.get("cancelled"):
            reply = "주인님, Windows에 걸려 있던 종료 예약을 실제로 취소했습니다."
        else:
            reply = "주인님, Windows 자체에는 취소할 종료 예약이 없었습니다."
        return {"skill": name, "reply": reply, "data": data}

    if name == "pc_restart":
        data = restart_pc()
        return {"skill": name, "reply": _format_pc_action("restart", data), "data": data}

    if name == "pc_lock":
        data = lock_pc()
        return {"skill": name, "reply": _format_pc_action("lock", data), "data": data}

    if name == "pc_status":
        data = get_pc_status()
        return {"skill": name, "reply": _format_pc(data), "data": data}

    if name == "network_status":
        data = get_network_status()
        return {"skill": name, "reply": _format_network(data), "data": data}

    if name == "datetime":
        data = get_datetime_status()
        return {"skill": name, "reply": _format_datetime(data), "data": data}

    raise ValueError(f"unknown tool: {name}")
