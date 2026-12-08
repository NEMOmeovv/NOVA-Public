import json
from pathlib import Path
from urllib import error, request

ROOT = Path(__file__).resolve().parents[2]
SECRETS = ROOT / ".secrets"
TOKEN_PATH = SECRETS / "discord_bot_token"
OWNER_PATH = SECRETS / "discord_owner_id"
WEBHOOK_PATH = SECRETS / "discord_webhook_url"
API_BASE = "https://discord.com/api/v10"


def _read_secret(path: Path) -> str:
    if not path.exists():
        return ""
    return path.read_text(encoding="utf-8").strip()


def discord_notify_configured() -> bool:
    webhook = _read_secret(WEBHOOK_PATH)
    token = _read_secret(TOKEN_PATH)
    owner = _read_secret(OWNER_PATH)
    return bool(webhook or (token and owner))


def _json_request(url: str, payload: dict, headers: dict) -> dict:
    req = request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", **headers},
        method="POST",
    )
    try:
        with request.urlopen(req, timeout=12) as response:
            raw = response.read().decode("utf-8", errors="replace")
            return json.loads(raw) if raw else {"status": response.status}
    except error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Discord HTTP {exc.code}: {detail[:300]}") from exc


def _send_webhook(message: str, webhook: str) -> dict:
    payload = {
        "content": message[:2000],
        "username": "NOVA",
        "allowed_mentions": {"parse": []},
    }
    return _json_request(
        webhook,
        payload,
        {"User-Agent": "NOVA/0.1"},
    )


def _send_dm(message: str, token: str, owner_id: str) -> dict:
    headers = {
        "Authorization": f"Bot {token}",
        "User-Agent": "NOVA/0.1",
    }
    dm = _json_request(
        API_BASE + "/users/@me/channels",
        {"recipient_id": owner_id},
        headers,
    )
    channel_id = str(dm.get("id", "")).strip()
    if not channel_id:
        raise RuntimeError("Discord DM channel could not be created")

    sent = 0
    for start in range(0, len(message), 1900):
        chunk = message[start:start + 1900]
        _json_request(
            API_BASE + f"/channels/{channel_id}/messages",
            {"content": chunk, "allowed_mentions": {"parse": []}},
            headers,
        )
        sent += 1
    return {"ok": True, "mode": "dm", "messages": sent}


def send_discord_notification(message: str) -> dict:
    webhook = _read_secret(WEBHOOK_PATH)
    if webhook:
        _send_webhook(message, webhook)
        return {"ok": True, "mode": "webhook"}

    token = _read_secret(TOKEN_PATH)
    owner = _read_secret(OWNER_PATH)
    if token and owner:
        return _send_dm(message, token, owner)

    raise RuntimeError("Discord notification is not configured")
