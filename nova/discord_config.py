import os
import signal
import subprocess
from pathlib import Path

from .skills.discord_notify import discord_notify_configured

ROOT = Path(__file__).resolve().parents[1]
SECRETS = ROOT / ".secrets"
DATA = ROOT / "data"
TOKEN_PATH = SECRETS / "discord_bot_token"
OWNER_PATH = SECRETS / "discord_owner_id"
GUILD_PATH = SECRETS / "discord_guild_id"
PID_PATH = DATA / "discord_bot.pid"


def _configured(path: Path) -> bool:
    return path.exists() and bool(path.read_text(encoding="utf-8").strip())


def _pid() -> int | None:
    try:
        pid = int(PID_PATH.read_text(encoding="utf-8").strip())
        os.kill(pid, 0)
        return pid
    except (OSError, ValueError, FileNotFoundError):
        try:
            PID_PATH.unlink()
        except FileNotFoundError:
            pass
        return None


def discord_status() -> dict:
    owner_value = OWNER_PATH.read_text(encoding="utf-8").strip() if _configured(OWNER_PATH) else ""
    guild_value = GUILD_PATH.read_text(encoding="utf-8").strip() if _configured(GUILD_PATH) else ""
    return {
        "bot_token": _configured(TOKEN_PATH),
        "owner_id": _configured(OWNER_PATH),
        "guild_id": _configured(GUILD_PATH),
        "owner_value": owner_value,
        "guild_value": guild_value,
        "notify": discord_notify_configured(),
        "running": _pid() is not None,
    }


def _write_secret(path: Path, value: str) -> None:
    SECRETS.mkdir(parents=True, exist_ok=True)
    os.chmod(SECRETS, 0o700)
    path.write_text(value.strip() + "\n", encoding="utf-8")
    os.chmod(path, 0o600)


def save_discord_config(
    bot_token: str | None,
    owner_id: str,
    guild_id: str | None,
) -> dict:
    owner = owner_id.strip()
    if not owner.isdigit():
        raise ValueError("Discord 사용자 ID는 숫자여야 합니다.")

    guild = (guild_id or "").strip()
    if guild and not guild.isdigit():
        raise ValueError("Discord 서버 ID는 숫자여야 합니다.")

    token = (bot_token or "").strip()
    if token:
        _write_secret(TOKEN_PATH, token)
    elif not _configured(TOKEN_PATH):
        raise ValueError("Discord Bot Token이 필요합니다.")

    _write_secret(OWNER_PATH, owner)
    if guild:
        _write_secret(GUILD_PATH, guild)
    elif GUILD_PATH.exists():
        GUILD_PATH.unlink()

    return discord_status()


def stop_discord_bot() -> None:
    pid = _pid()
    if pid is None:
        return
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError:
        pass


def start_discord_bot() -> dict:
    stop_discord_bot()
    DATA.mkdir(parents=True, exist_ok=True)
    log_path = ROOT / "discord.log"
    with log_path.open("ab") as log:
        subprocess.Popen(
            [str(ROOT / "start_discord.sh")],
            cwd=ROOT,
            stdout=log,
            stderr=log,
            start_new_session=True,
        )
    return {"ok": True}
