"""외부 데이터 API Key 저장소."""

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SECRETS = ROOT / ".secrets"

KEY_FILES = {
    "weather": SECRETS / "weather_api_key",
    "air_quality": SECRETS / "air_quality_api_key",
    "exchange_rate": SECRETS / "exchange_rate_api_key",
}

NAVER_KEY_FILES = {
    "client_id": SECRETS / "naver_client_id",
    "client_secret": SECRETS / "naver_client_secret",
}

GEMINI_KEY_FILE = SECRETS / "gemini_api_key"


def _ensure_secret_dir() -> None:
    SECRETS.mkdir(parents=True, exist_ok=True)
    os.chmod(SECRETS, 0o700)


def _configured(path: Path) -> bool:
    try:
        return path.is_file() and bool(path.read_text(encoding="utf-8").strip())
    except OSError:
        return False


def api_key_status() -> dict:
    status = {name: _configured(path) for name, path in KEY_FILES.items()}
    status["naver"] = all(_configured(path) for path in NAVER_KEY_FILES.values())
    status["gemini"] = _configured(GEMINI_KEY_FILE)
    return status


def _save_value(path: Path, value: str) -> None:
    temp = path.with_suffix(".tmp")
    temp.write_text(value, encoding="utf-8")
    os.chmod(temp, 0o600)
    temp.replace(path)
    os.chmod(path, 0o600)


def save_api_keys(values: dict[str, str | None]) -> dict:
    _ensure_secret_dir()

    for name, value in values.items():
        if name in KEY_FILES:
            if value is None:
                continue
            key = value.strip()
            if key:
                _save_value(KEY_FILES[name], key)
        elif name == "gemini_api_key":
            if value is None:
                continue
            key = value.strip()
            if key:
                _save_value(GEMINI_KEY_FILE, key)
        elif name in {"naver_client_id", "naver_client_secret"}:
            if value is None:
                continue
            key = value.strip()
            if key:
                file_key = name.removeprefix("naver_")
                _save_value(NAVER_KEY_FILES[file_key], key)

    return api_key_status()


def delete_api_key(name: str) -> dict:
    if name == "gemini":
        try:
            GEMINI_KEY_FILE.unlink()
        except FileNotFoundError:
            pass
        return api_key_status()

    if name == "naver":
        for path in NAVER_KEY_FILES.values():
            try:
                path.unlink()
            except FileNotFoundError:
                pass
        return api_key_status()

    if name not in KEY_FILES:
        raise ValueError("지원하지 않는 API Key 종류입니다.")

    try:
        KEY_FILES[name].unlink()
    except FileNotFoundError:
        pass

    return api_key_status()


def read_api_key(name: str) -> str | None:
    if name not in KEY_FILES:
        raise ValueError("지원하지 않는 API Key 종류입니다.")

    try:
        value = KEY_FILES[name].read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return None
    return value or None


def read_naver_credentials() -> tuple[str | None, str | None]:
    values = []
    for path in NAVER_KEY_FILES.values():
        try:
            value = path.read_text(encoding="utf-8").strip()
        except FileNotFoundError:
            value = ""
        values.append(value or None)
    return values[0], values[1]


def read_gemini_api_key() -> str | None:
    try:
        value = GEMINI_KEY_FILE.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return None
    return value or None
