"""한국수출입은행 현재환율 Open API 연동."""

import json
import re
import time
from datetime import date, datetime, timedelta
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from ..api_key_config import read_api_key

API_URL = "https://oapi.koreaexim.go.kr/site/program/financial/exchangeJSON"

CURRENCY_ALIASES = {
    "달러": "USD",
    "미국달러": "USD",
    "usd": "USD",
    "엔": "JPY(100)",
    "엔화": "JPY(100)",
    "jpy": "JPY(100)",
    "유로": "EUR",
    "eur": "EUR",
    "위안": "CNH",
    "위안화": "CNH",
    "cny": "CNH",
    "cnh": "CNH",
    "파운드": "GBP",
    "gbp": "GBP",
    "호주달러": "AUD",
    "aud": "AUD",
    "캐나다달러": "CAD",
    "cad": "CAD",
}

MAJOR_CODES = ("USD", "JPY(100)", "EUR", "CNH", "GBP")


class ExchangeRateError(RuntimeError):
    pass


def _number(value: str | None) -> float | None:
    if not value:
        return None
    try:
        return float(str(value).replace(",", "").strip())
    except ValueError:
        return None


def _request_rates(authkey: str, target: date) -> list[dict]:
    query = urlencode(
        {
            "authkey": authkey,
            "searchdate": target.strftime("%Y%m%d"),
            "data": "AP01",
        }
    )
    req = Request(
        f"{API_URL}?{query}",
        headers={"User-Agent": "NOVA/0.2"},
    )
    last_error = None
    for attempt in range(3):
        try:
            with urlopen(req, timeout=20) as response:
                payload = json.loads(response.read().decode("utf-8"))
            break
        except Exception as exc:
            last_error = exc
            if attempt < 2:
                time.sleep(1.5 * (attempt + 1))
    else:
        raise ExchangeRateError(f"환율 API 연결에 실패했습니다: {last_error}") from last_error

    if not isinstance(payload, list):
        raise ExchangeRateError("환율 API 응답 형식이 올바르지 않습니다.")

    if payload and payload[0].get("result") not in (None, 1):
        code = int(payload[0].get("result", 0))
        messages = {
            2: "환율 API 요청 코드가 올바르지 않습니다.",
            3: "한국수출입은행 API 인증키가 유효하지 않습니다.",
            4: "한국수출입은행 API 일일 호출 한도를 초과했습니다.",
        }
        raise ExchangeRateError(messages.get(code, f"환율 API 오류 코드 {code}"))

    return [row for row in payload if row.get("cur_unit")]


def get_exchange_rates(search_date: date | None = None) -> dict:
    """최근 이용 가능한 영업일의 환율 목록을 반환합니다."""
    authkey = read_api_key("exchange_rate")
    if not authkey:
        raise ExchangeRateError("환율 API Key가 설정되지 않았습니다.")

    start = search_date or datetime.now().date()
    last_empty = None

    for offset in range(0, 15):
        target = start - timedelta(days=offset)
        rows = _request_rates(authkey, target)
        if rows:
            return {
                "date": target.isoformat(),
                "items": rows,
            }
        last_empty = target

    raise ExchangeRateError(
        f"{last_empty.isoformat() if last_empty else start.isoformat()}까지 "
        "조회 가능한 환율 데이터가 없습니다."
    )


def normalize_currency(value: str | None) -> str | None:
    if not value:
        return None
    text = value.strip()
    lowered = text.lower()
    if lowered in CURRENCY_ALIASES:
        return CURRENCY_ALIASES[lowered]
    upper = text.upper()
    if upper == "JPY":
        return "JPY(100)"
    return upper


def _unit_multiplier(cur_unit: str) -> int:
    match = re.search(r"\((\d+)\)", cur_unit)
    return int(match.group(1)) if match else 1


def find_rate(currency: str) -> dict:
    code = normalize_currency(currency)
    data = get_exchange_rates()

    for row in data["items"]:
        if row.get("cur_unit") == code:
            rate = _number(row.get("deal_bas_r"))
            if rate is None:
                raise ExchangeRateError("매매기준율 값이 없습니다.")
            multiplier = _unit_multiplier(code)
            return {
                "date": data["date"],
                "currency": code,
                "currency_name": row.get("cur_nm", ""),
                "deal_bas_r": rate,
                "unit_multiplier": multiplier,
                "krw_per_unit": rate / multiplier,
                "ttb": _number(row.get("ttb")),
                "tts": _number(row.get("tts")),
            }

    raise ExchangeRateError(f"{currency} 환율을 찾지 못했습니다.")


def convert_to_krw(currency: str, amount: float) -> dict:
    rate = find_rate(currency)
    rate["amount"] = amount
    rate["converted_krw"] = amount * rate["krw_per_unit"]
    return rate


def get_major_rates() -> dict:
    data = get_exchange_rates()
    items = []

    for code in MAJOR_CODES:
        for row in data["items"]:
            if row.get("cur_unit") != code:
                continue
            rate = _number(row.get("deal_bas_r"))
            if rate is None:
                continue
            multiplier = _unit_multiplier(code)
            items.append(
                {
                    "currency": code,
                    "currency_name": row.get("cur_nm", ""),
                    "deal_bas_r": rate,
                    "unit_multiplier": multiplier,
                    "krw_per_unit": rate / multiplier,
                }
            )
            break

    return {"date": data["date"], "items": items}


def validate_exchange_rate_key() -> dict:
    try:
        data = get_exchange_rates()
        return {
            "ok": True,
            "message": f"{data['date']} 환율 조회 성공",
        }
    except Exception as exc:
        return {"ok": False, "message": str(exc)}
