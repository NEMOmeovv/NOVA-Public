"""NAVER API HUB Search API 연동."""

import html
import json
from datetime import datetime
from email.utils import parsedate_to_datetime
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from ..api_key_config import read_naver_credentials

BASE_URL = "https://naverapihub.apigw.ntruss.com/search/v1"
USER_AGENT = "NOVA/0.3"


class NaverSearchError(RuntimeError):
    pass


def _clean_html(value: str) -> str:
    value = html.unescape(value or "")
    return " ".join(value.replace("<b>", "").replace("</b>", "").split())


def _published(value: str) -> str | None:
    if not value:
        return None
    try:
        return parsedate_to_datetime(value).astimezone().isoformat(timespec="seconds")
    except (TypeError, ValueError):
        return value


def _request(endpoint: str, query: str, display: int = 5, start: int = 1, sort: str = "date") -> dict:
    client_id, client_secret = read_naver_credentials()
    if not client_id or not client_secret:
        raise NaverSearchError("네이버 API HUB Client ID와 Client Secret이 모두 설정되지 않았습니다.")

    params = urlencode({
        "query": query,
        "display": max(1, min(int(display), 100)),
        "start": max(1, min(int(start), 1000)),
        "sort": sort if sort in {"sim", "date"} else "date",
        "format": "json",
    })
    req = Request(
        f"{BASE_URL}/{endpoint}?{params}",
        headers={
            "X-NCP-APIGW-API-KEY-ID": client_id,
            "X-NCP-APIGW-API-KEY": client_secret,
            "User-Agent": USER_AGENT,
        },
    )

    try:
        with urlopen(req, timeout=12) as response:
            raw = response.read().decode("utf-8", "replace")
    except HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")
        if exc.code == 401:
            raise NaverSearchError("네이버 API HUB 인증에 실패했습니다. Client ID/Secret 또는 Application 권한을 확인하십시오.") from exc
        if exc.code == 429:
            raise NaverSearchError("네이버 검색 API 호출 한도를 초과했습니다.") from exc
        raise NaverSearchError(f"네이버 API HUB HTTP 오류 {exc.code}: {body[:300]}") from exc
    except (URLError, TimeoutError) as exc:
        raise NaverSearchError("네이버 API HUB에 연결하지 못했습니다.") from exc

    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise NaverSearchError("네이버 API HUB 응답을 해석하지 못했습니다.") from exc

    if not isinstance(data, dict) or "items" not in data:
        raise NaverSearchError("네이버 검색 API 응답 형식이 예상과 다릅니다.")
    return data


def search_naver_news(query: str, limit: int = 5) -> dict:
    query = query.strip() or "주요 뉴스"
    raw = _request("news", query, display=limit, sort="date")
    items = []

    for item in raw.get("items", []):
        items.append({
            "title": _clean_html(item.get("title", "")),
            "link": item.get("originallink") or item.get("link", ""),
            "naver_link": item.get("link", ""),
            "published": _published(item.get("pubDate", "")),
            "source": "",
            "summary": _clean_html(item.get("description", "")),
        })

    return {
        "provider": "naver",
        "query": query,
        "fetched_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "total": raw.get("total", 0),
        "items": items,
    }


def search_naver_blog(query: str, limit: int = 5) -> dict:
    raw = _request("blog", query, display=limit, sort="date")
    items = []
    for item in raw.get("items", []):
        items.append({
            "title": _clean_html(item.get("title", "")),
            "link": item.get("link", ""),
            "published": _published(item.get("postdate", "")),
            "source": item.get("bloggername", ""),
            "summary": _clean_html(item.get("description", "")),
        })
    return {
        "provider": "naver",
        "type": "blog",
        "query": query,
        "fetched_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "total": raw.get("total", 0),
        "items": items,
    }


def search_naver_web(query: str, limit: int = 5) -> dict:
    raw = _request("webkr", query, display=limit, sort="sim")
    items = []
    for item in raw.get("items", []):
        items.append({
            "title": _clean_html(item.get("title", "")),
            "link": item.get("link", ""),
            "published": None,
            "source": "",
            "summary": _clean_html(item.get("description", "")),
        })
    return {
        "provider": "naver",
        "type": "web",
        "query": query,
        "fetched_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "total": raw.get("total", 0),
        "items": items,
    }


def validate_naver_api_key() -> dict:
    try:
        data = search_naver_news("네이버", limit=1)
        return {
            "ok": True,
            "message": f"네이버 검색 API 연결 성공 (검색 결과 {data.get('total', 0):,}건)",
        }
    except Exception as exc:
        return {"ok": False, "message": str(exc)}
