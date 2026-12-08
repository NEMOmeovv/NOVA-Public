import re
from html.parser import HTMLParser
from threading import Lock
from urllib import request

from .naver_search import search_naver_news


USER_AGENT = "Mozilla/5.0 NOVA/0.3"
_last_news_lock = Lock()
_last_news_items = []


def _relevant_item(item: dict, query: str) -> bool:
    lowered_query = query.lower()
    title = item.get("title", "").lower()
    summary = item.get("summary", "").lower()
    text = title + " " + summary

    if "게임" in lowered_query:
        sports_markers = (
            "아시안게임", "올림픽", "축구", "야구", "농구", "배구",
            "대표팀", "선수", "경기 결과", "ag]",
        )
        gaming_markers = (
            "게임사", "게임즈", "게이밍", "mmorpg", " rpg", "콘솔",
            "스팀", "넥슨", "엔씨", "크래프톤", "플레이스테이션",
            "엑스박스", "닌텐도", "e스포츠", "dlss",
        )
        if any(marker in text for marker in sports_markers):
            if not any(marker in text for marker in gaming_markers):
                return False
    return True


def search_news(query: str, limit: int = 5) -> dict:
    query = query.strip()
    generic = query.lower() in {"", "아무", "아무거나", "주요", "오늘", "최신"}
    search_query = "주요 뉴스" if generic else query

    if not generic and query.lower() in {"게임", "게임업계"}:
        search_query = "게임업계 신작 게임 업데이트"

    data = search_naver_news(search_query, limit=min(max(limit * 2, limit), 10))
    items = []

    for item in data.get("items", []):
        if not generic and not _relevant_item(item, query):
            continue
        items.append(item)
        if len(items) >= limit:
            break

    with _last_news_lock:
        _last_news_items.clear()
        _last_news_items.extend(items)

    return {
        "provider": "naver",
        "query": "주요 뉴스" if generic else query,
        "fetched_at": data.get("fetched_at"),
        "items": items,
    }


def get_last_news_item(index: int) -> dict | None:
    with _last_news_lock:
        if index < 1 or index > len(_last_news_items):
            return None
        return dict(_last_news_items[index - 1])


class _ArticleParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self._skip = 0
        self._in_p = False
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "noscript", "svg"}:
            self._skip += 1
        elif tag == "p" and self._skip == 0:
            self._in_p = True

    def handle_endtag(self, tag):
        if tag in {"script", "style", "noscript", "svg"} and self._skip:
            self._skip -= 1
        elif tag == "p":
            self._in_p = False

    def handle_data(self, data):
        if self._skip == 0 and self._in_p:
            text = re.sub(r"\s+", " ", data).strip()
            if len(text) >= 20:
                self.parts.append(text)


def fetch_last_news_article(index: int) -> dict:
    item = get_last_news_item(index)
    if item is None:
        raise ValueError("news item not found")

    body = item.get("summary", "").strip()
    final_url = item.get("link", "")

    if final_url:
        try:
            req = request.Request(final_url, headers={"User-Agent": USER_AGENT})
            with request.urlopen(req, timeout=15) as response:
                final_url = response.geturl()
                raw = response.read(2_000_000)
                charset = response.headers.get_content_charset() or "utf-8"

            parser = _ArticleParser()
            parser.feed(raw.decode(charset, errors="replace"))
            parsed = "\n".join(parser.parts)
            if parsed.strip():
                body = parsed
        except Exception:
            pass

    return {
        **item,
        "final_url": final_url,
        "body": body[:16000],
    }
