import asyncio
import os
from collections import defaultdict, deque
from pathlib import Path

import discord
from discord import app_commands

from .command_registry import command_description
from .memory_store import compact_staging
from .reasoning_config import current_reasoning_budget
from .services.chat_service import process_chat
from .services.lucid_conversation_archive import archive_turn
from .services.shared_slash_command_service import execute_shared_slash_command
from .skills.router import execute_agent_tool

ROOT = Path(__file__).resolve().parents[1]
SECRETS = ROOT / ".secrets"
DATA = ROOT / "data"
PID_PATH = DATA / "discord_bot.pid"
TOKEN_PATH = SECRETS / "discord_bot_token"
OWNER_PATH = SECRETS / "discord_owner_id"
GUILD_PATH = SECRETS / "discord_guild_id"

intents = discord.Intents.none()
intents.dm_messages = True
client = discord.Client(intents=intents)
tree = app_commands.CommandTree(client)
_histories = defaultdict(lambda: deque(maxlen=12))


def _read_required(path: Path) -> str:
    if not path.exists():
        raise RuntimeError(f"missing secret: {path.name}")
    value = path.read_text(encoding="utf-8").strip()
    if not value:
        raise RuntimeError(f"empty secret: {path.name}")
    return value


def _owner_id() -> int:
    return int(_read_required(OWNER_PATH))


def _guild_id() -> int | None:
    if not GUILD_PATH.exists():
        return None
    value = GUILD_PATH.read_text(encoding="utf-8").strip()
    return int(value) if value else None


async def _ensure_owner(interaction: discord.Interaction) -> bool:
    if interaction.user.id == _owner_id():
        return True
    if interaction.response.is_done():
        await interaction.followup.send("권한이 없습니다.", ephemeral=True)
    else:
        await interaction.response.send_message("권한이 없습니다.", ephemeral=True)
    return False


async def _send_long(interaction: discord.Interaction, text: str) -> None:
    chunks = [text[i:i + 1900] for i in range(0, len(text), 1900)] or [""]
    for index, chunk in enumerate(chunks):
        if index == 0 and not interaction.response.is_done():
            await interaction.response.send_message(chunk)
        else:
            await interaction.followup.send(chunk)


async def _run_shared_command(
    interaction: discord.Interaction,
    path: str,
    argument: str = "",
) -> dict:
    return await asyncio.to_thread(
        execute_shared_slash_command,
        path,
        argument,
        request_id=str(interaction.id),
    )


async def _run_nova_context(
    user_id: int,
    channel_id: int,
    prompt: str,
    request_id: str | None = None,
) -> str:
    """Discord도 웹 NOVA와 동일한 채팅 파이프라인을 사용합니다."""
    key = (user_id, channel_id)
    history = list(_histories[key])
    history.append({"role": "user", "content": prompt})

    session_id = f"discord-{user_id}-{channel_id}"
    response, needs_compaction = await asyncio.to_thread(
        process_chat,
        history,
        session_id,
    )
    reply = str(response.get("reply", "")).strip()

    try:
        await asyncio.to_thread(
            archive_turn,
            session_id=session_id,
            title="Discord NOVA",
            user_text=prompt,
            assistant_text=reply,
            request_id=str(
                request_id
                or f"discord-{user_id}-{channel_id}-{len(history)}"
            ),
        )
    except Exception:
        pass

    assistant_turn = {
        "role": "assistant",
        "content": reply,
    }
    if response.get("skill"):
        assistant_turn["skill"] = response["skill"]
        assistant_turn["tool_args"] = response.get("skill_args") or {}
        assistant_turn["skill_context"] = response.get("skill_context") or {}

    _histories[key].append({"role": "user", "content": prompt})
    _histories[key].append(assistant_turn)

    if needs_compaction:
        asyncio.create_task(asyncio.to_thread(compact_staging))

    return reply


@tree.command(name="nova", description=command_description("/nova"))
@app_commands.describe(prompt="NOVA에게 보낼 내용")
async def nova_command(interaction: discord.Interaction, prompt: str):
    if not await _ensure_owner(interaction):
        return
    await interaction.response.defer(thinking=True)
    try:
        reply = await _run_nova_context(
            interaction.user.id,
            interaction.channel_id or 0,
            prompt,
            request_id=str(interaction.id),
        )
    except Exception as exc:
        reply = f"처리 중 오류가 발생했습니다: {type(exc).__name__}"
    await _send_long(interaction, reply)


@tree.command(name="skill", description=command_description("/skill"))
@app_commands.describe(prompt="Skill Agent에게 실행시킬 내용")
async def skill_command(interaction: discord.Interaction, prompt: str):
    if not await _ensure_owner(interaction):
        return
    await interaction.response.defer(thinking=True)
    try:
        reply = await _run_nova_context(
            interaction.user.id,
            interaction.channel_id or 0,
            "/skill " + prompt.strip(),
            request_id=str(interaction.id),
        )
    except Exception as exc:
        reply = f"처리 중 오류가 발생했습니다: {type(exc).__name__}"
    await _send_long(interaction, reply)


@tree.command(name="approve", description=command_description("/approve"))
@app_commands.describe(approval_id="NOVA가 발급한 승인 ID")
async def approve_command(
    interaction: discord.Interaction,
    approval_id: str,
):
    if not await _ensure_owner(interaction):
        return
    await interaction.response.defer(thinking=True)
    try:
        result = await _run_shared_command(
            interaction,
            "/approve",
            approval_id,
        )
        reply = str(result.get("reply") or "승인된 작업을 실행했습니다.")
    except ValueError as exc:
        reply = str(exc)
    except Exception as exc:
        reply = f"승인 실행 중 오류가 발생했습니다: {type(exc).__name__}"
    await _send_long(interaction, reply)


@tree.command(name="reject", description=command_description("/reject"))
@app_commands.describe(approval_id="NOVA가 발급한 승인 ID")
async def reject_command(
    interaction: discord.Interaction,
    approval_id: str,
):
    if not await _ensure_owner(interaction):
        return
    try:
        result = await _run_shared_command(
            interaction,
            "/reject",
            approval_id,
        )
        reply = str(result.get("reply") or "작업을 거절했습니다.")
    except ValueError as exc:
        reply = str(exc)
    await interaction.response.send_message(reply)


@tree.command(name="news", description=command_description("/news"))
@app_commands.describe(query="뉴스 주제", count="기사 개수", summary="기사 요약 포함")
async def news_command(
    interaction: discord.Interaction,
    query: str,
    count: app_commands.Range[int, 1, 10] = 5,
    summary: bool = True,
):
    if not await _ensure_owner(interaction):
        return
    await interaction.response.defer(thinking=True)
    tool = "news_brief" if summary else "news_search"
    tool_args = {"query": query, "limit": count}
    if summary:
        tool_args["_reasoning_budget"] = current_reasoning_budget()
    result = await asyncio.to_thread(
        execute_agent_tool,
        tool,
        tool_args,
    )
    await _send_long(interaction, result["reply"])


schedule_group = app_commands.Group(
    name="schedule",
    description="NOVA 예약 작업과 Workflow를 관리합니다.",
)


@schedule_group.command(name="add", description=command_description("/schedule add"))
@app_commands.describe(
    request='예: 내일 7시에 컴퓨터 켜고 디코로 "준비됐어" 보내줘',
)
async def schedule_add_command(
    interaction: discord.Interaction,
    request: str,
):
    if not await _ensure_owner(interaction):
        return
    await interaction.response.defer(thinking=True)
    try:
        result = await _run_shared_command(
            interaction,
            "/schedule add",
            request,
        )
        reply = str(result.get("reply") or "예약 작업을 저장했습니다.")
    except ValueError as exc:
        reply = f"예약 생성 실패: {exc}"
    except Exception as exc:
        reply = f"예약 생성 중 오류가 발생했습니다: {type(exc).__name__}"
    await _send_long(interaction, reply)


@schedule_group.command(name="list", description=command_description("/schedule list"))
async def schedule_list_command(interaction: discord.Interaction):
    if not await _ensure_owner(interaction):
        return
    result = await _run_shared_command(interaction, "/schedule list")
    await _send_long(interaction, str(result.get("reply") or ""))


@schedule_group.command(name="delete", description=command_description("/schedule delete"))
@app_commands.describe(number="/schedule list에 표시되는 예약 번호")
async def schedule_delete_command(
    interaction: discord.Interaction,
    number: app_commands.Range[int, 1, 9999],
):
    if not await _ensure_owner(interaction):
        return
    try:
        result = await _run_shared_command(
            interaction,
            "/schedule delete",
            str(int(number)),
        )
    except ValueError as exc:
        await interaction.response.send_message(str(exc), ephemeral=True)
        return
    await interaction.response.send_message(str(result.get("reply") or ""))


@schedule_group.command(name="toggle", description=command_description("/schedule toggle"))
@app_commands.describe(
    number="/schedule list에 표시되는 예약 번호",
    enabled="True=켜기, False=끄기",
)
async def schedule_toggle_command(
    interaction: discord.Interaction,
    number: app_commands.Range[int, 1, 9999],
    enabled: bool,
):
    if not await _ensure_owner(interaction):
        return
    try:
        result = await _run_shared_command(
            interaction,
            "/schedule toggle",
            f"{int(number)} {'true' if enabled else 'false'}",
        )
    except ValueError as exc:
        await interaction.response.send_message(str(exc), ephemeral=True)
        return
    await interaction.response.send_message(str(result.get("reply") or ""))


tree.add_command(schedule_group)


@tree.command(name="status", description=command_description("/status"))
async def status_command(interaction: discord.Interaction):
    if not await _ensure_owner(interaction):
        return
    result = await _run_shared_command(interaction, "/status")
    await _send_long(interaction, str(result.get("reply") or ""))


@tree.command(name="pc_status", description=command_description("/pc_status"))
async def pc_status_command(interaction: discord.Interaction):
    if not await _ensure_owner(interaction):
        return
    result = await _run_shared_command(interaction, "/pc_status")
    await _send_long(interaction, str(result.get("reply") or ""))


@tree.command(name="pc_wake", description=command_description("/pc_wake"))
async def pc_wake_command(interaction: discord.Interaction):
    if not await _ensure_owner(interaction):
        return
    result = await _run_shared_command(interaction, "/pc_wake")
    await interaction.response.send_message(str(result.get("reply") or ""))


@tree.command(name="pc_shutdown", description=command_description("/pc_shutdown"))
@app_commands.describe(confirm="실제로 종료할지 확인")
async def pc_shutdown_command(interaction: discord.Interaction, confirm: bool):
    if not await _ensure_owner(interaction):
        return
    result = await _run_shared_command(
        interaction,
        "/pc_shutdown",
        "confirm" if confirm else "",
    )
    await interaction.response.send_message(
        str(result.get("reply") or ""),
        ephemeral=not confirm,
    )


@client.event
async def on_message(message: discord.Message):
    if message.author.bot:
        return
    if message.guild is not None:
        return
    if not isinstance(message.channel, discord.DMChannel):
        return
    if message.author.id != _owner_id():
        return

    prompt = message.content.strip()
    if not prompt:
        return

    try:
        async with message.channel.typing():
            reply = await _run_nova_context(
                message.author.id,
                message.channel.id,
                prompt,
                request_id=str(message.id),
            )
    except Exception as exc:
        reply = f"처리 중 오류가 발생했습니다: {type(exc).__name__}"

    chunks = [reply[i:i + 1900] for i in range(0, len(reply), 1900)] or [""]
    for chunk in chunks:
        await message.channel.send(chunk)


_synced = False


@client.event
async def on_ready():
    global _synced
    if _synced:
        return

    guild_id = _guild_id()
    if guild_id:
        guild = discord.Object(id=guild_id)
        tree.copy_global_to(guild=guild)
        commands = await tree.sync(guild=guild)
    else:
        commands = await tree.sync()

    _synced = True
    print(
        f"[NOVA Discord] logged in as {client.user} "
        f"commands={len(commands)} guild={guild_id or 'global'}",
        flush=True,
    )


def main() -> None:
    token = _read_required(TOKEN_PATH)
    _owner_id()
    DATA.mkdir(parents=True, exist_ok=True)
    PID_PATH.write_text(str(os.getpid()) + "\n", encoding="utf-8")
    try:
        client.run(token)
    finally:
        try:
            PID_PATH.unlink()
        except FileNotFoundError:
            pass


if __name__ == "__main__":
    main()
