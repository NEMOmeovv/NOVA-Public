import json
import re
from datetime import datetime

from .llm import complete
from .services.conversation_context import previous_tool_retry
from .skills.air_quality import resolve_air_location
from .skills.pc_control import is_shutdown_cancel_text, shutdown_delay_from_text
from .skills.registry import planner_manual

ROUTER_PROMPT = """
Decide whether the user's current message requires exactly one NOVA Skill.
Understand the recent conversation semantically before choosing. Do not trigger
from a keyword alone. The canonical Skill Registry is appended below.

If exactly one Skill is needed, output ONLY:
TOOL_CALL {"name":"skill_id","args":{...}}

If no Skill is needed, output ONLY:
NO_TOOL

If the request requires multiple ordered Skills, do not invent a partial
single call. Return NO_TOOL here; maximum-reasoning automation planning handles
ordered Workflows before this legacy single-Skill router.

A message discussing a Skill itself is NO_TOOL.
Follow-ups may use recent conversation context.
"""



def _safe_history(messages: list[dict], max_messages: int = 8, max_chars: int = 6000) -> list[dict]:
    selected = []
    used = 0
    for item in reversed(messages[-max_messages:]):
        role = item.get("role")
        content = str(item.get("content", "")).strip()
        if role not in {"user", "assistant"} or not content:
            continue
        content = re.sub(r"https?://\S+", "[link]", content)
        remaining = max_chars - used
        if remaining <= 0:
            break
        content = content[-min(len(content), remaining, 2500):]
        selected.append({"role": role, "content": content})
        used += len(content)
    selected.reverse()
    return selected


def should_consider_tool(messages: list[dict]) -> bool:
    if not messages:
        return False
    text = str(messages[-1].get("content", "")).lower()

    if previous_tool_retry(messages) is not None:
        return True

    # "서울 미세먼지", "100달러"처럼 짧은 데이터 질의도 즉시 도구로 보냅니다.
    if _direct_data_tool(text) is not None:
        return True
    if _direct_pc_tool(text) is not None:
        return True
    if _direct_lucid_tool(text) is not None:
        return True
    if _direct_atlas_tool(text) is not None:
        return True
    if _lucid_followup_tool(messages) is not None:
        return True
    if _air_followup_tool(messages) is not None:
        return True

    action_cues = (
        "찾", "검색", "불러", "가져", "읽", "요약", "내용", "상태",
        "몇 시", "날짜", "ip", "아이피", "얼마", "어때", "알려",
        "만들", "생성", "저장", "연결",
    )
    domain_cues = (
        "뉴스", "기사", "pc", "컴퓨터", "컴터", "윈도우", "파이", "라즈베리",
        "노바", "서버", "네트워크", "시간", "환율", "달러", "엔화",
        "엔", "유로", "위안", "파운드", "미세먼지", "초미세먼지",
        "루시드", "lucid",
        "공모전", "공모", "대회", "행사", "모집", "지원사업",
        "pm10", "pm2.5", "대기질",
    )
    if any(a in text for a in action_cues) and any(d in text for d in domain_cues):
        return True

    if re.search(r"(?:[1-9]|10)\s*(?:번|번째)", text):
        recent = "\n".join(str(x.get("content", "")) for x in messages[-4:-1])
        if "http" in recent or "뉴스" in recent or "기사" in recent:
            return True
    return False


def _news_limit(text: str, default: int = 5) -> int:
    match = re.search(r"([1-9]|10)\s*개", text)
    if not match:
        return default
    return max(1, min(int(match.group(1)), 10))


def _explicit_year(text: str) -> int | None:
    """Return an explicitly requested year, including Korean 2-digit forms."""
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


def _strip_year_tokens(text: str) -> str:
    cleaned = re.sub(
        r"(?<!\d)20\d{2}\s*(?:년(?:도)?|년도)?(?!\d)",
        " ",
        str(text or ""),
    )
    cleaned = re.sub(
        r"(?<!\d)\d{2}\s*(?:년(?:도)?|년도)(?!\d)",
        " ",
        cleaned,
    )
    return " ".join(cleaned.split()).strip()


def _clean_news_query(text: str) -> str:
    query = text.strip()
    query = re.sub(r"([1-9]|10)\s*개(?:만)?", " ", query)
    for phrase in (
        "최신뉴스", "최신 뉴스", "관련뉴스", "관련 뉴스",
        "뉴스 찾아줘", "뉴스 찾아", "뉴스 검색해줘", "뉴스 검색",
        "뉴스 보여줘", "뉴스 보여", "기사 찾아줘", "기사 찾아",
        "기사 보여줘", "기사 보여", "요약해서", "요약해줘", "요약",
        "알려줘", "불러와줄래", "불러와줘", "불러줘", "가져와줘",
        "관련", "최신", "뉴스", "기사",
    ):
        query = query.replace(phrase, " ")
    query = " ".join(query.split()).strip()
    if query in {"", "아무", "아무 하나", "아무거나", "아무거나 하나", "하나", "오늘", "주요"}:
        return ""
    return query


def _air_location_from_context(messages: list[dict]) -> dict | None:
    """현재 문장과 최근 사용자 문장에서 가장 가까운 위치 단서를 찾습니다."""
    if not messages:
        return None

    latest = str(messages[-1].get("content", "")).strip()
    location = resolve_air_location(latest)
    if location:
        return location

    # 현재 문장에 위치가 없으면 최근 사용자 발화의 명시적 장소를 재사용합니다.
    for item in reversed(messages[-5:-1]):
        if item.get("role") != "user":
            continue
        content = str(item.get("content", "")).strip()
        if not content or len(content) > 120:
            continue

        # '부천시', '원종동', '성환역'처럼 행정구역/장소 단위를 우선 추출합니다.
        candidates = re.findall(
            r"[가-힣]{2,16}(?:특별자치도|특별자치시|광역시|특별시|도|시|군|구|읍|면|동|리|역)",
            content,
        )
        # '부천', '김해'처럼 짧게 장소명만 말한 경우도 허용합니다.
        if re.fullmatch(r"[가-힣]{2,12}", content):
            candidates.append(content)

        for candidate in reversed(candidates):
            location = resolve_air_location(candidate)
            if location:
                return location

    return None


def _air_followup_tool(messages: list[dict]) -> dict | None:
    if len(messages) < 2:
        return None
    latest = str(messages[-1].get("content", "")).strip()
    if not latest or len(latest) > 40:
        return None
    location = resolve_air_location(latest)
    if not location:
        return None
    recent = " ".join(str(item.get("content", "")) for item in messages[-4:-1]).lower()
    air_words = ("미세먼지", "초미세먼지", "대기질", "pm10", "pm2.5")
    if not any(word in recent for word in air_words):
        return None
    args = {k: v for k, v in location.items() if k not in {"lat", "lon"}}
    return {"name": "air_quality", "args": args}


def _lucid_followup_tool(messages: list[dict]) -> dict | None:
    if len(messages) < 2:
        return None

    latest = str(messages[-1].get("content", "")).strip()
    match = re.search(r"([1-9]|10)\s*(?:번|번째)", latest)
    if not match or not any(word in latest for word in ("읽", "열", "보여", "내용")):
        return None

    index = int(match.group(1))
    for item in reversed(messages[-6:-1]):
        if item.get("role") != "assistant":
            continue
        content = str(item.get("content", ""))
        if "LUCID" not in content and ".md" not in content:
            continue
        line_match = re.search(
            rf"(?m)^\s*{index}\.\s+([^\n]+\.md)\s*$",
            content,
        )
        if line_match:
            return {
                "name": "lucid_read",
                "args": {"path": line_match.group(1).strip()},
            }
    return None


def _direct_data_tool(text: str) -> dict | None:
    """환율/대기질처럼 명확한 데이터 요청은 LLM 라우터를 거치지 않습니다."""
    lowered = text.lower().strip()

    air_words = ("미세먼지", "초미세먼지", "대기질", "pm10", "pm2.5")
    if any(word in lowered for word in air_words):
        location = resolve_air_location(text)
        if location:
            args = {k: v for k, v in location.items() if k != "lat" and k != "lon"}
            return {"name": "air_quality", "args": args}
        # 실행 단계에서 한 번 더 원문을 해석할 수 있도록 보존합니다.
        return {"name": "air_quality", "args": {"region": "", "query": text}}

    currency_words = {
        "미국달러": "USD", "달러": "USD", "usd": "USD",
        "엔화": "JPY", "엔": "JPY", "jpy": "JPY",
        "유로": "EUR", "eur": "EUR",
        "위안화": "CNH", "위안": "CNH", "cny": "CNH", "cnh": "CNH",
        "파운드": "GBP", "gbp": "GBP",
    }
    if "환율" in lowered or any(word in lowered for word in currency_words):
        # "1달러, 100엔 환율"처럼 여러 통화를 한 번에 요청할 수 있습니다.
        requests = []
        words = sorted(currency_words.items(), key=lambda item: len(item[0]), reverse=True)
        for word, code in words:
            pattern = re.compile(
                rf"(\d+(?:\.\d+)?)\s*{re.escape(word)}"
                rf"|{re.escape(word)}\s*(\d+(?:\.\d+)?)"
            )
            for match in pattern.finditer(lowered):
                amount_text = match.group(1) or match.group(2)
                amount = float(amount_text) if amount_text else None
                request = {"currency": code}
                if amount is not None:
                    request["amount"] = amount
                if request not in requests:
                    requests.append(request)

        if len(requests) > 1:
            return {"name": "exchange_rate", "args": {"requests": requests}}

        if requests:
            return {"name": "exchange_rate", "args": requests[0]}

        return {"name": "exchange_rate", "args": {"currency": ""}}

    return None


def _direct_pc_tool(text: str) -> dict | None:
    lowered = text.lower().strip()
    if not any(word in lowered for word in ("pc", "컴퓨터", "컴터", "본체", "윈도우")):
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


def _direct_lucid_tool(text: str) -> dict | None:
    lowered = text.lower().strip()
    if "루시드" not in lowered and "lucid" not in lowered:
        return None

    if any(word in lowered for word in ("상태", "연결", "접속")):
        return {"name": "lucid_status", "args": {}}

    if any(word in lowered for word in ("커밋", "commit", "푸시", "push")):
        return {"name": "lucid_commit", "args": {}}

    if any(word in lowered for word in ("찾아", "검색")):
        query = text
        for phrase in (
            "루시드에서", "루시드", "LUCID에서", "LUCID",
            "찾아줘", "찾아", "검색해줘", "검색",
            "노트", "내용", "좀",
        ):
            query = query.replace(phrase, " ")
        query = " ".join(query.split()).strip()
        if query:
            return {"name": "lucid_search", "args": {"query": query, "limit": 8}}

    if ".md" in lowered and any(word in lowered for word in ("읽어", "열어", "보여")):
        match = re.search(r'([0-9A-Za-z가-힣_ ./()\-]+\.md)', text)
        if match:
            return {
                "name": "lucid_read",
                "args": {"path": match.group(1).strip()},
            }

    # 현재 단계에서는 새 노트 생성만 허용합니다.
    # "이 대화 저장"은 별도 개인정보 필터가 준비될 때까지 자동 처리하지 않습니다.
    if "대화" not in lowered and any(word in lowered for word in ("만들어", "생성해", "추가해")):
        match = re.search(
            r'(?:루시드에|LUCID에)\s*[\'\"]?(.+?)[\'\"]?\s*'
            r'(?:노트|필기)(?:를|을)?\s*(?:만들어|생성해|추가해)',
            text,
            flags=re.IGNORECASE,
        )
        if match:
            title = match.group(1).strip().strip("'\" ")
            if title:
                return {
                    "name": "lucid_create_note",
                    "args": {"title": title, "content": ""},
                }

    return None


def _direct_atlas_tool(text: str) -> dict | None:
    lowered = text.lower().strip()
    if not ("아틀라스" in lowered or "atlas" in lowered):
        return None
    if any(word in lowered for word in ("진단", "연결 테스트", "연결 확인", "테스트해")):
        return {"name": "atlas_diagnose", "args": {}}
    if any(word in lowered for word in ("상태", "연결", "온라인", "작동")):
        return {"name": "atlas_status", "args": {}}
    return None


def decide_tool(
    messages: list[dict],
    reasoning_budget_tokens: int = 64,
    max_tokens: int = 160,
    timeout_seconds: int = 180,
) -> dict | None:
    latest = str(messages[-1].get("content", "")).strip() if messages else ""

    retry = previous_tool_retry(messages)
    if retry is not None:
        return retry

    direct = _direct_data_tool(latest)
    if direct is not None:
        if direct.get("name") == "air_quality" and not str(direct.get("args", {}).get("region", "")).strip():
            location = _air_location_from_context(messages)
            if location:
                direct["args"] = {
                    key: value
                    for key, value in location.items()
                    if key not in {"lat", "lon"}
                }
        return direct
    # PC side effects are intentionally NOT short-circuited here.
    # _direct_pc_tool is only a cheap should_consider_tool gate; the reasoning
    # router below must interpret whether the user is actually commanding the
    # PC or merely asking/discussing its state.
    lucid_direct = _direct_lucid_tool(latest)
    if lucid_direct is not None:
        return lucid_direct
    atlas_direct = _direct_atlas_tool(latest)
    if atlas_direct is not None:
        return atlas_direct
    lucid_followup = _lucid_followup_tool(messages)
    if lucid_followup is not None:
        return lucid_followup
    followup = _air_followup_tool(messages)
    if followup is not None:
        return followup

    router_prompt = (
        ROUTER_PROMPT
        + f"\nCurrent local date: {datetime.now().astimezone().date().isoformat()}."
        + "\nSkill Registry:\n"
        + planner_manual()
    )
    raw = complete(
        [{"role": "system", "content": router_prompt}] + _safe_history(messages),
        max_tokens=max_tokens,
        temperature=0.1,
        reasoning_budget_tokens=reasoning_budget_tokens,
        timeout_seconds=timeout_seconds,
    ).strip()

    if not raw.startswith("TOOL_CALL"):
        return None

    payload = raw[len("TOOL_CALL"):].strip()
    try:
        call = json.loads(payload)
    except json.JSONDecodeError:
        return None

    name = str(call.get("name", "")).strip()
    args = call.get("args", {})
    if not isinstance(args, dict):
        args = {}

    latest = str(messages[-1].get("content", "")).strip() if messages else ""

    if name == "news_search" and "요약" in latest:
        name = "news_brief"

    if name == "web_research":
        query = str(args.get("query", "")).strip() or latest
        requested_year = _explicit_year(latest) or _explicit_year(query)
        if requested_year is not None:
            query = _strip_year_tokens(query)
            query = f"{requested_year} {query}".strip()
        elif any(
            word in latest
            for word in ("현재", "가능", "모집", "공모전", "지원사업", "행사", "대회")
        ):
            query = f"{datetime.now().astimezone().year} {query}"
        args["query"] = query
        args["request"] = latest
        try:
            limit = int(args.get("limit", _news_limit(latest)))
        except (TypeError, ValueError):
            limit = _news_limit(latest)
        args["limit"] = max(1, min(limit, 10))

    if name in {"news_search", "news_brief"}:
        cleaned_query = _clean_news_query(latest)
        if cleaned_query or not str(args.get("query", "")).strip():
            args["query"] = cleaned_query
        try:
            limit = int(args.get("limit", _news_limit(latest)))
        except (TypeError, ValueError):
            limit = _news_limit(latest)
        args["limit"] = max(1, min(limit, 10))

    if name == "news_read" and not args.get("index"):
        match = re.search(r"([1-9]|10)\s*(?:번|번째)", latest)
        if match:
            args["index"] = int(match.group(1))

    if name == "air_quality":
        # LLM이 '부천' 같은 시/동을 누락하거나 광역단위로 뭉개도
        # 현재 문장과 최근 대화의 위치 단서를 다시 해석해 보정합니다.
        location = _air_location_from_context(messages)
        if location:
            enriched = {
                key: value
                for key, value in location.items()
                if key not in {"lat", "lon"}
            }
            args.update(enriched)

    return {"name": name, "args": args}
