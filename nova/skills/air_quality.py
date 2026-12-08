"""한국환경공단 에어코리아 대기오염정보 Open API 연동."""

import json
import re
import statistics
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from ..api_key_config import read_api_key

API_URL = (
    "https://apis.data.go.kr/B552584/"
    "ArpltnInforInqireSvc/getCtprvnRltmMesureDnsty"
)

REGION_ALIASES = {
    "서울": "서울",
    "부산": "부산",
    "대구": "대구",
    "인천": "인천",
    "광주": "광주",
    "대전": "대전",
    "울산": "울산",
    "세종": "세종",
    "경기": "경기",
    "경기도": "경기",
    "강원": "강원",
    "강원도": "강원",
    "충북": "충북",
    "충청북도": "충북",
    "충남": "충남",
    "충청남도": "충남",
    "전북": "전북",
    "전라북도": "전북",
    "전남": "전남",
    "전라남도": "전남",
    "경북": "경북",
    "경상북도": "경북",
    "경남": "경남",
    "경상남도": "경남",
    "제주": "제주",
    "제주도": "제주",
    "김해": "경남",
    "창원": "경남",
    "수원": "경기",
    "고양": "경기",
    "성남": "경기",
    "천안": "충남",
    "천안시": "충남",
    "성환": "충남",
    "성환읍": "충남",
}

# 생활권/장소를 실제 AirKorea 측정소로 연결합니다.
# 성환역에는 별도 AirKorea 측정소가 없어 성거읍 측정소를 기준으로 합니다.
# 장소명이 행정구역으로 직접 매핑되지 않을 때 주소를 해석합니다.
# 외부 지오코딩은 저빈도 요청을 전제로 하고, 동일 질의는 캐시합니다.
_NOMINATIM_CACHE: dict[str, tuple[float, dict | None]] = {}
_REVERSE_CACHE: dict[str, tuple[float, dict | None]] = {}
_NOMINATIM_CACHE_TTL = 3600
_NOMINATIM_LAST_REQUEST = 0.0

PROVINCE_ALIASES = {
    "서울특별시": "서울", "서울": "서울",
    "부산광역시": "부산", "부산": "부산",
    "대구광역시": "대구", "대구": "대구",
    "인천광역시": "인천", "인천": "인천",
    "광주광역시": "광주", "광주": "광주",
    "대전광역시": "대전", "대전": "대전",
    "울산광역시": "울산", "울산": "울산",
    "세종특별자치시": "세종", "세종시": "세종", "세종": "세종",
    "경기도": "경기", "경기": "경기",
    "강원특별자치도": "강원", "강원도": "강원", "강원": "강원",
    "충청북도": "충북", "충북": "충북",
    "충청남도": "충남", "충남": "충남",
    "전북특별자치도": "전북", "전라북도": "전북", "전북": "전북",
    "전라남도": "전남", "전남": "전남",
    "경상북도": "경북", "경북": "경북",
    "경상남도": "경남", "경남": "경남",
    "제주특별자치도": "제주", "제주도": "제주", "제주": "제주",
}

AIR_QUERY_NOISE = re.compile(
    r"(?:미세먼지|초미세먼지|대기질|pm\s*10|pm\s*2\.5|농도|농도는|알려줘|알려\s*줘|조회해줘|조회|어때|어때요|의|는|은|좀|좀요|요)$",
    re.IGNORECASE,
)

AIR_TIME_NOISE = re.compile(
    r"(?:(?<=^)|(?<=\s))(?:오늘|지금|현재|실시간|방금|요즘|금일|이시간|이 시간)(?=\s|$)",
    re.IGNORECASE,
)

AIR_PLACE_SUFFIX_NOISE = re.compile(
    r"(?:에서|쪽|근처|주변|지역|일대)$",
    re.IGNORECASE,
)


def _extract_place_query(text: str) -> str:
    value = str(text or "").strip()

    # 시간/시점 표현을 지명으로 넘기지 않습니다.
    value = AIR_TIME_NOISE.sub(" ", value)
    value = re.sub(
        r"^(?:오늘|지금|현재|실시간|방금|요즘|금일)\s*",
        "",
        value,
        flags=re.IGNORECASE,
    )

    # 대기질 질의 표현과 장소 뒤의 조사/범위 표현을 단계적으로 제거합니다.
    for _ in range(8):
        new_value = AIR_QUERY_NOISE.sub("", value).strip(" ,.?？!~")
        new_value = AIR_PLACE_SUFFIX_NOISE.sub("", new_value).strip(" ,.?？!~")
        new_value = re.sub(r"\s+", " ", new_value).strip()
        if new_value == value:
            break
        value = new_value

    return value


def _normalize_location_token(value: str | None) -> str:
    text = re.sub(r"\s+", "", str(value or "")).strip()
    text = re.sub(r"(?:특별자치도|특별자치시|광역시|특별시|자치구)$", "", text)
    text = re.sub(r"(?:시|군|구|읍|면|동|리)$", "", text)
    return text


def _geocode_place(query: str) -> dict | None:
    query = _extract_place_query(query)
    if not query:
        return None
    global _NOMINATIM_LAST_REQUEST
    now = time.time()
    cached = _NOMINATIM_CACHE.get(query)
    if cached and now - cached[0] < _NOMINATIM_CACHE_TTL:
        return cached[1]

    wait = 1.05 - (now - _NOMINATIM_LAST_REQUEST)
    if wait > 0:
        time.sleep(wait)

    params = urlencode({
        "q": f"{query}, 대한민국",
        "format": "json",
        "limit": "1",
        "addressdetails": "1",
        "accept-language": "ko",
    })
    req = Request(
        f"https://nominatim.openstreetmap.org/search?{params}",
        headers={"User-Agent": "NOVA/0.3 (personal assistant)"},
    )
    try:
        _NOMINATIM_LAST_REQUEST = time.time()
        with urlopen(req, timeout=8) as response:
            data = json.loads(response.read().decode("utf-8", "replace"))
    except Exception:
        data = []

    result = None
    if isinstance(data, list) and data:
        item = data[0]
        address = item.get("address") or {}
        province = address.get("province") or address.get("state")
        region = PROVINCE_ALIASES.get(province or "")
        if region:
            reverse_address = _reverse_geocode(item.get("lat"), item.get("lon")) or {}
            merged_address = dict(address)
            merged_address.update(reverse_address)
            result = {
                "query": query,
                "region": region,
                "lat": item.get("lat"),
                "lon": item.get("lon"),
                "address": merged_address,
                "display_name": item.get("display_name", query),
            }
    _NOMINATIM_CACHE[query] = (now, result)
    return result


def _reverse_geocode(lat: str | None, lon: str | None) -> dict | None:
    if not lat or not lon:
        return None
    cache_key = f"{lat},{lon}"
    now = time.time()
    cached = _REVERSE_CACHE.get(cache_key)
    if cached and now - cached[0] < _NOMINATIM_CACHE_TTL:
        return cached[1]

    global _NOMINATIM_LAST_REQUEST
    wait = 1.05 - (now - _NOMINATIM_LAST_REQUEST)
    if wait > 0:
        time.sleep(wait)

    params = urlencode({
        "lat": lat,
        "lon": lon,
        "format": "json",
        "zoom": "10",
        "addressdetails": "1",
        "accept-language": "ko",
    })
    req = Request(
        f"https://nominatim.openstreetmap.org/reverse?{params}",
        headers={"User-Agent": "NOVA/0.3 (personal assistant)"},
    )
    result = None
    try:
        _NOMINATIM_LAST_REQUEST = time.time()
        with urlopen(req, timeout=8) as response:
            data = json.loads(response.read().decode("utf-8", "replace"))
        result = data.get("address") if isinstance(data, dict) else None
    except Exception:
        result = None
    _REVERSE_CACHE[cache_key] = (time.time(), result)
    return result


def _pick_station_from_geocode(items: list[dict], location: dict) -> dict | None:
    address = location.get("address") or {}
    components = [
        value for key, value in address.items()
        if key not in {"country", "country_code", "postcode", "ISO3166-2-lvl4"} and value
    ]
    normalized = {_normalize_location_token(value) for value in components}
    normalized.discard("")

    exact = []
    for item in items:
        station = str(item.get("stationName", "")).strip()
        station_norm = _normalize_location_token(station)
        if station_norm and station_norm in normalized:
            exact.append(item)
    if exact:
        return exact[0]

    # 같은 행정구역의 측정소명이 '오정구 → 오정동'처럼 다른 행정단위 접미사를 쓰는 경우.
    for token in sorted(normalized, key=len, reverse=True):
        if len(token) < 2:
            continue
        matches = [
            item for item in items
            if token in _normalize_location_token(str(item.get("stationName", "")))
        ]
        if matches:
            return matches[0]
    return None


AIR_LOCATION_ALIASES = {
    "성환역": {"region": "충남", "station": "성거읍", "label": "성환역 인근"},
    "성환읍": {"region": "충남", "station": "성거읍", "label": "성환읍 인근"},
    "성환": {"region": "충남", "station": "성거읍", "label": "성환 인근"},
    "천안시": {
        "region": "충남",
        "stations": ["성황동", "백석동", "성성동", "성거읍"],
        "label": "천안시 측정소",
    },
    "천안": {
        "region": "충남",
        "stations": ["성황동", "백석동", "성성동", "성거읍"],
        "label": "천안시 측정소",
    },
}

class AirQualityError(RuntimeError):
    pass


def normalize_region(value: str | None) -> str | None:
    if not value:
        return None
    text = value.strip()
    if text in REGION_ALIASES:
        return REGION_ALIASES[text]
    for key, region in sorted(REGION_ALIASES.items(), key=lambda item: len(item[0]), reverse=True):
        if key in text:
            return region
    return None


def resolve_air_location(text: str | None) -> dict | None:
    if not text:
        return None
    value = text.strip()
    for alias, location in sorted(AIR_LOCATION_ALIASES.items(), key=lambda item: len(item[0]), reverse=True):
        if alias in value:
            return {"query": alias, **location}

    place_query = _extract_place_query(value)
    if not place_query:
        return None

    # 도/광역시 자체를 요청한 경우에만 즉시 광역 조회합니다.
    # 일반 시/구/동은 먼저 지오코딩해서 실제 인근 측정소를 찾습니다.
    compact = re.sub(r"\s+", "", place_query)
    explicit_region = PROVINCE_ALIASES.get(compact)
    if explicit_region:
        return {"query": place_query, "region": explicit_region}

    geocoded = _geocode_place(place_query)
    if geocoded:
        return geocoded

    # 한국 도시명은 OSM에서 '김해'보다 '김해시'가 더 잘 잡히는 경우가 있습니다.
    # 짧은 한글 지명이면 시/군/구 후보를 자동 재시도합니다.
    if re.fullmatch(r"[가-힣]{2,10}", place_query):
        for suffix in ("시", "군", "구"):
            geocoded = _geocode_place(place_query + suffix)
            if geocoded:
                geocoded["query"] = place_query
                return geocoded

    # 외부 지오코딩이 실패했을 때만 기존 지역 별칭을 최종 fallback으로 사용합니다.
    region = normalize_region(place_query)
    if region:
        return {"query": place_query, "region": region}
    return None


def _numeric(value) -> float | None:
    if value in (None, "", "-", "null"):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _grade_pm10(value: float | None) -> str:
    if value is None:
        return "정보 없음"
    if value <= 30:
        return "좋음"
    if value <= 80:
        return "보통"
    if value <= 150:
        return "나쁨"
    return "매우 나쁨"


def _grade_pm25(value: float | None) -> str:
    if value is None:
        return "정보 없음"
    if value <= 15:
        return "좋음"
    if value <= 35:
        return "보통"
    if value <= 75:
        return "나쁨"
    return "매우 나쁨"


def _request_region(region: str) -> list[dict]:
    service_key = read_api_key("air_quality")
    if not service_key:
        raise AirQualityError("대기질 API Key가 설정되지 않았습니다.")

    query = urlencode(
        {
            "serviceKey": service_key,
            "returnType": "json",
            "numOfRows": "100",
            "pageNo": "1",
            "sidoName": region,
            "ver": "1.3",
        }
    )
    req = Request(
        f"{API_URL}?{query}",
        headers={"User-Agent": "NOVA/0.2"},
    )

    try:
        with urlopen(req, timeout=20) as response:
            raw = response.read().decode("utf-8", "replace")
    except HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")
        if "SERVICE_KEY_IS_NOT_REGISTERED_ERROR" in body:
            raise AirQualityError(
                "공공데이터포털 대기질 API Key가 이 서비스에 등록되지 않았습니다."
            ) from exc
        raise AirQualityError(
            f"대기질 API HTTP 오류 {exc.code}"
        ) from exc

    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise AirQualityError("대기질 API 응답을 해석하지 못했습니다.") from exc

    response = data.get("response") or {}
    header = response.get("header") or {}
    result_code = str(header.get("resultCode", ""))
    if result_code not in {"00", "0"}:
        message = header.get("resultMsg") or "알 수 없는 오류"
        raise AirQualityError(
            f"대기질 API 오류 {result_code}: {message}"
        )

    body = response.get("body") or {}
    items = body.get("items") or []
    return items if isinstance(items, list) else []


def get_air_quality(
    region: str,
    station: str | None = None,
    stations: list[str] | None = None,
    label: str | None = None,
    address: dict | None = None,
    query: str | None = None,
) -> dict:
    location = resolve_air_location(region)
    if address:
        location = {
            "query": query or region,
            "region": normalize_region(region) or region,
            "address": address,
        }
    normalized = location["region"] if location else normalize_region(region)
    if not normalized:
        raise AirQualityError(
            "지역을 인식하지 못했습니다. 예: 서울, 경기, 경남, 부산"
        )

    if location:
        station = station or location.get("station")
        stations = stations or location.get("stations")
        label = label or location.get("label")

    items = _request_region(normalized)

    # 지오코딩된 장소는 해당 시도의 실제 측정소 목록에서 행정구역명이 맞는
    # 측정소를 우선 선택합니다. 예: 원종동 → 오정구 → 오정동 측정소.
    if location and location.get("address") and not station and not stations:
        matched = _pick_station_from_geocode(items, location)
        if matched:
            station = str(matched.get("stationName", "")).strip()
            label = label or f"{location.get('query', '요청 위치')} 인근 ({station} 측정소)"
    if not items:
        raise AirQualityError(f"{normalized} 대기질 데이터가 없습니다.")

    selected = items
    if stations:
        wanted = [str(value).strip() for value in stations if str(value).strip()]
        selected = [
            item for item in items
            if str(item.get("stationName", "")).strip() in wanted
        ]
        if not selected:
            raise AirQualityError("요청한 측정소의 대기질 데이터가 없습니다.")
    elif station:
        station_text = station.strip()
        matched = [
            item for item in items
            if station_text == str(item.get("stationName", "")).strip()
            or station_text in str(item.get("stationName", ""))
        ]
        if not matched:
            raise AirQualityError(
                f"'{station_text}' 측정소를 찾지 못했습니다. 실제 AirKorea 측정소명을 확인해 주세요."
            )
        selected = matched

    pm10_values = [
        value for value in (_numeric(x.get("pm10Value")) for x in selected)
        if value is not None
    ]
    pm25_values = [
        value for value in (_numeric(x.get("pm25Value")) for x in selected)
        if value is not None
    ]

    pm10 = round(statistics.mean(pm10_values), 1) if pm10_values else None
    pm25 = round(statistics.mean(pm25_values), 1) if pm25_values else None

    latest_times = sorted(
        {
            str(x.get("dataTime", "")).strip()
            for x in selected
            if x.get("dataTime")
        },
        reverse=True,
    )

    if label:
        scope = label
    elif station and selected is not items:
        scope = f"{station} 측정소"
    elif stations and selected is not items:
        scope = f"{len(selected)}개 측정소"
    else:
        scope = f"{normalized} 측정소 {len(selected)}곳 평균"

    return {
        "region": normalized,
        "station": station if station and len(selected) == 1 else None,
        "station_count": len(selected),
        "scope": scope,
        "data_time": latest_times[0] if latest_times else None,
        "pm10": pm10,
        "pm10_grade": _grade_pm10(pm10),
        "pm25": pm25,
        "pm25_grade": _grade_pm25(pm25),
        "items": selected,
    }


def validate_air_quality_key() -> dict:
    try:
        data = get_air_quality("서울")
        return {
            "ok": True,
            "message": (
                f"에어코리아 조회 성공 "
                f"(측정소 {data['station_count']}곳)"
            ),
        }
    except Exception as exc:
        return {"ok": False, "message": str(exc)}
