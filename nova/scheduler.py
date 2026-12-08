import json
import re
import sqlite3
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
DB_PATH = ROOT / "data" / "nova_scheduler.db"
TZ = ZoneInfo("Asia/Seoul")
PREP_LEAD_MINUTES = 10
SCHEDULE_REASONING_BUDGET = -1  # llama-server: unrestricted reasoning
SCHEDULE_MAX_TOKENS = 1536
SCHEDULE_ROUTER_MAX_TOKENS = 768
SCHEDULE_LLM_TIMEOUT_SECONDS = 540
NEWS_REASONING_BUDGET = -1  # unrestricted for scheduled news synthesis
PREPARABLE_TOOLS = {"news_search", "news_brief", "web_research", "news_read", "exchange_rate"}

_stop_event = threading.Event()
_prepare_thread = None
_delivery_thread = None


def _connect():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def init_scheduler_db():
    with _connect() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS scheduled_tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                prompt TEXT NOT NULL,
                schedule_type TEXT NOT NULL,
                next_run_at TEXT NOT NULL,
                time_of_day TEXT,
                enabled INTEGER NOT NULL DEFAULT 1,
                notify_discord INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                last_run_at TEXT,
                last_result TEXT,
                last_error TEXT,
                prepare_at TEXT,
                prepared_at TEXT,
                prepared_result TEXT,
                prepare_error TEXT
            )
            """
        )
        columns = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(scheduled_tasks)").fetchall()
        }
        migrations = {
            "prepare_at": "ALTER TABLE scheduled_tasks ADD COLUMN prepare_at TEXT",
            "prepared_at": "ALTER TABLE scheduled_tasks ADD COLUMN prepared_at TEXT",
            "prepared_result": "ALTER TABLE scheduled_tasks ADD COLUMN prepared_result TEXT",
            "prepare_error": "ALTER TABLE scheduled_tasks ADD COLUMN prepare_error TEXT",
            "workflow_steps": "ALTER TABLE scheduled_tasks ADD COLUMN workflow_steps TEXT NOT NULL DEFAULT '[]'",
        }
        for name, statement in migrations.items():
            if name not in columns:
                conn.execute(statement)

        rows = conn.execute(
            """
            SELECT id, next_run_at FROM scheduled_tasks
            WHERE enabled=1 AND (prepare_at IS NULL OR prepare_at='')
            """
        ).fetchall()
        for row in rows:
            conn.execute(
                "UPDATE scheduled_tasks SET prepare_at=? WHERE id=?",
                (_prepare_time_for(row["next_run_at"]), row["id"]),
            )
        conn.commit()


def _now() -> datetime:
    return datetime.now(TZ)


def _iso(dt: datetime) -> str:
    return dt.astimezone(TZ).isoformat(timespec="seconds")


def _prepare_time_for(next_run_at: str) -> str:
    run_dt = datetime.fromisoformat(next_run_at).astimezone(TZ)
    prepare_dt = run_dt - timedelta(minutes=PREP_LEAD_MINUTES)
    if prepare_dt < _now():
        prepare_dt = _now()
    return _iso(prepare_dt)


def _row_to_dict(row) -> dict:
    data = dict(row) if row is not None else {}
    raw_steps = data.get("workflow_steps")
    if isinstance(raw_steps, str):
        try:
            parsed = json.loads(raw_steps or "[]")
            data["workflow_steps"] = parsed if isinstance(parsed, list) else []
        except json.JSONDecodeError:
            data["workflow_steps"] = []
    elif not isinstance(raw_steps, list):
        data["workflow_steps"] = []
    return data


def list_tasks() -> list[dict]:
    """예약 목록을 사용자에게 보이는 순서대로 반환합니다.

    DB의 실제 id는 삭제 후에도 계속 증가하지만, display_number는
    현재 목록 기준으로 항상 1, 2, 3... 순서로 다시 매깁니다.
    """
    with _connect() as conn:
        rows = conn.execute(
            "SELECT * FROM scheduled_tasks ORDER BY id ASC"
        ).fetchall()

    tasks = []
    for display_number, row in enumerate(rows, start=1):
        task = _row_to_dict(row)
        task["display_number"] = display_number
        tasks.append(task)
    return tasks


def get_task_by_display_number(display_number: int) -> dict | None:
    """사용자에게 보이는 예약 번호를 실제 DB 레코드로 변환합니다."""
    if display_number < 1:
        return None

    tasks = list_tasks()
    index = display_number - 1
    return tasks[index] if index < len(tasks) else None


def display_number_for_id(task_id: int) -> int | None:
    """실제 DB id에 대응하는 현재 표시 번호를 찾습니다."""
    for task in list_tasks():
        if task["id"] == task_id:
            return task["display_number"]
    return None


def get_task(task_id: int) -> dict | None:
    with _connect() as conn:
        row = conn.execute(
            "SELECT * FROM scheduled_tasks WHERE id=?",
            (task_id,),
        ).fetchone()
    return _row_to_dict(row) if row else None


def _next_daily(hour: int, minute: int, start: datetime | None = None) -> datetime:
    base = start or _now()
    candidate = base.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if candidate <= base:
        candidate += timedelta(days=1)
    return candidate


def _next_weekday(hour: int, minute: int, start: datetime | None = None) -> datetime:
    candidate = _next_daily(hour, minute, start)
    while candidate.weekday() >= 5:
        candidate += timedelta(days=1)
    return candidate


def _normalize_next_run(
    schedule_type: str,
    run_at: str | None,
    time_of_day: str | None,
) -> tuple[str, str | None]:
    kind = schedule_type.strip().lower()
    if kind not in {"once", "daily", "weekdays"}:
        raise ValueError("지원하지 않는 예약 유형입니다.")

    if kind == "once":
        if not run_at:
            raise ValueError("1회 예약은 실행 날짜/시간이 필요합니다.")
        dt = datetime.fromisoformat(run_at)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=TZ)
        else:
            dt = dt.astimezone(TZ)
        if dt <= _now():
            raise ValueError("실행 시간은 현재보다 뒤여야 합니다.")
        return _iso(dt), dt.strftime("%H:%M")

    if not time_of_day or not re.fullmatch(r"\d{2}:\d{2}", time_of_day):
        raise ValueError("반복 예약은 HH:MM 시간이 필요합니다.")
    hour, minute = map(int, time_of_day.split(":"))
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError("올바른 시간을 입력하십시오.")

    if run_at:
        start = datetime.fromisoformat(run_at)
        if start.tzinfo is None:
            start = start.replace(tzinfo=TZ)
        else:
            start = start.astimezone(TZ)
        start = start - timedelta(seconds=1)
    else:
        start = _now()

    if kind == "daily":
        next_run = _next_daily(hour, minute, start)
    else:
        next_run = _next_weekday(hour, minute, start)
    return _iso(next_run), f"{hour:02d}:{minute:02d}"


def create_task(
    title: str,
    prompt: str,
    schedule_type: str,
    run_at: str | None = None,
    time_of_day: str | None = None,
    notify_discord: bool = True,
    workflow_steps: list[dict] | None = None,
) -> dict:
    from .services.scheduled_workflow import validate_workflow_steps, workflow_summary

    steps = validate_workflow_steps(workflow_steps, source_text=prompt)
    prompt = prompt.strip()
    if not prompt and steps:
        prompt = workflow_summary(steps)
    title = title.strip() or prompt[:32] or "예약 작업"
    if not prompt:
        raise ValueError("실행할 작업 내용 또는 Workflow Step을 입력하십시오.")

    next_run_at, normalized_time = _normalize_next_run(
        schedule_type,
        run_at,
        time_of_day,
    )
    now = _iso(_now())
    prepare_at = _prepare_time_for(next_run_at)
    with _connect() as conn:
        cur = conn.execute(
            """
            INSERT INTO scheduled_tasks
            (title, prompt, schedule_type, next_run_at, time_of_day,
             enabled, notify_discord, created_at, updated_at, prepare_at,
             workflow_steps)
            VALUES (?, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?)
            """,
            (
                title[:80],
                prompt[:12000],
                schedule_type,
                next_run_at,
                normalized_time,
                1 if notify_discord else 0,
                now,
                now,
                prepare_at,
                json.dumps(steps, ensure_ascii=False, separators=(",", ":")),
            ),
        )
        conn.commit()
        task_id = int(cur.lastrowid)
    return get_task(task_id)


def update_task(
    task_id: int,
    title: str,
    prompt: str,
    schedule_type: str,
    run_at: str | None,
    time_of_day: str | None,
    notify_discord: bool,
    workflow_steps: list[dict] | None = None,
) -> dict:
    from .services.scheduled_workflow import validate_workflow_steps, workflow_summary

    if get_task(task_id) is None:
        raise ValueError("예약 작업을 찾지 못했습니다.")
    steps = validate_workflow_steps(workflow_steps, source_text=prompt)
    prompt = prompt.strip()
    if not prompt and steps:
        prompt = workflow_summary(steps)
    if not prompt:
        raise ValueError("실행할 작업 내용 또는 Workflow Step을 입력하십시오.")
    next_run_at, normalized_time = _normalize_next_run(
        schedule_type,
        run_at,
        time_of_day,
    )
    prepare_at = _prepare_time_for(next_run_at)
    with _connect() as conn:
        conn.execute(
            """
            UPDATE scheduled_tasks
            SET title=?, prompt=?, schedule_type=?, next_run_at=?,
                time_of_day=?, notify_discord=?, updated_at=?,
                prepare_at=?, prepared_at=NULL, prepared_result=NULL,
                prepare_error=NULL, workflow_steps=?
            WHERE id=?
            """,
            (
                (title.strip() or prompt[:32] or "예약 작업")[:80],
                prompt[:12000],
                schedule_type,
                next_run_at,
                normalized_time,
                1 if notify_discord else 0,
                _iso(_now()),
                prepare_at,
                json.dumps(steps, ensure_ascii=False, separators=(",", ":")),
                task_id,
            ),
        )
        conn.commit()
    return get_task(task_id)


def set_task_enabled(task_id: int, enabled: bool) -> dict:
    task = get_task(task_id)
    if task is None:
        raise ValueError("예약 작업을 찾지 못했습니다.")

    next_run_at = task["next_run_at"]
    if enabled and task["schedule_type"] in {"daily", "weekdays"}:
        hour, minute = map(int, task["time_of_day"].split(":"))
        fn = _next_daily if task["schedule_type"] == "daily" else _next_weekday
        next_run_at = _iso(fn(hour, minute))
    elif enabled and task["schedule_type"] == "once":
        if datetime.fromisoformat(next_run_at) <= _now():
            raise ValueError("이미 지난 1회 예약은 다시 켤 수 없습니다.")
    prepare_at = _prepare_time_for(next_run_at) if enabled else task.get("prepare_at")
    with _connect() as conn:
        conn.execute(
            """
            UPDATE scheduled_tasks
            SET enabled=?, next_run_at=?, updated_at=?, prepare_at=?,
                prepared_at=?, prepared_result=?, prepare_error=?
            WHERE id=?
            """,
            (
                1 if enabled else 0,
                next_run_at,
                _iso(_now()),
                prepare_at,
                None if enabled else task.get("prepared_at"),
                None if enabled else task.get("prepared_result"),
                None if enabled else task.get("prepare_error"),
                task_id,
            ),
        )
        conn.commit()
    return get_task(task_id)


def delete_task(task_id: int) -> bool:
    with _connect() as conn:
        cur = conn.execute(
            "DELETE FROM scheduled_tasks WHERE id=?",
            (task_id,),
        )
        conn.commit()
    return cur.rowcount > 0


def _looks_like_pc_shutdown_task(task: dict) -> bool:
    text = f"{task.get('title', '')} {task.get('prompt', '')}".lower()
    pc_cues = ("pc", "컴퓨터", "본체", "윈도우", "windows")
    shutdown_cues = ("꺼", "끄", "종료", "shutdown", "전원 내려")
    return (
        any(word in text for word in pc_cues)
        and any(word in text for word in shutdown_cues)
    )


def cancel_pc_shutdown_tasks() -> list[dict]:
    """Delete legacy NOVA Scheduler tasks that would shut down the Windows PC.

    New delayed shutdown requests use Windows shutdown.exe directly, but this
    cleanup keeps cancellation compatible with reservations created by the
    older generic Scheduler path.
    """
    cancelled = []
    for task in list_tasks():
        if not _looks_like_pc_shutdown_task(task):
            continue
        if delete_task(int(task["id"])):
            cancelled.append(task)
    return cancelled


def _parse_clock(text: str) -> tuple[int, int, tuple[int, int]] | None:
    match = re.search(
        r"(?:(오전|오후)\s*)?(\d{1,2})\s*시(?:\s*(\d{1,2})\s*분)?",
        text,
    )
    if not match:
        match = re.search(r"\b([01]?\d|2[0-3]):([0-5]\d)\b", text)
        if not match:
            return None
        hour, minute = int(match.group(1)), int(match.group(2))
        return hour, minute, match.span()

    ampm, hour_text, minute_text = match.groups()
    hour = int(hour_text)
    minute = int(minute_text or 0)
    if hour > 23 or minute > 59:
        return None
    if ampm == "오전":
        if hour == 12:
            hour = 0
    elif ampm == "오후":
        if hour < 12:
            hour += 12
    return hour, minute, match.span()


def _explicit_date(text: str, now: datetime) -> date | None:
    iso_match = re.search(r"(20\d{2})-(\d{1,2})-(\d{1,2})", text)
    if iso_match:
        year, month, day = map(int, iso_match.groups())
        return datetime(year, month, day, tzinfo=TZ).date()

    match = re.search(
        r"(?:(20\d{2})\s*년\s*)?(\d{1,2})\s*월\s*(\d{1,2})\s*일",
        text,
    )
    if not match:
        return None

    year_text, month_text, day_text = match.groups()
    year = int(year_text) if year_text else now.year
    month, day = int(month_text), int(day_text)
    target = datetime(year, month, day, tzinfo=TZ).date()
    if not year_text and target < now.date():
        target = datetime(year + 1, month, day, tzinfo=TZ).date()
    return target


def _extract_action(text: str, time_span: tuple[int, int]) -> str:
    action = text[time_span[1]:].strip()
    action = re.sub(r"^(?:에|부터)\s*", "", action)
    action = re.sub(r"^[,.:;\-]+\s*", "", action)
    return action.strip()


def parse_schedule_request(text: str) -> dict | None:
    original = text.strip()
    lowered = original.lower()
    clock = _parse_clock(original)
    if clock is None:
        return None
    hour, minute, span = clock
    now = _now()
    after_clock = original[span[1]:]
    explicit_date = _explicit_date(original, now)
    schedule_words = ("매일", "평일", "내일", "오늘", "예약", "리마인드")
    has_time_action = bool(
        re.match(r"^\s*에(?!\s*대해)", after_clock)
    )
    if (
        not any(word in lowered for word in schedule_words)
        and explicit_date is None
        and not has_time_action
    ):
        return None

    action = _extract_action(original, span)
    if not action:
        return None

    time_of_day = f"{hour:02d}:{minute:02d}"
    notify = True

    if "평일" in original:
        kind = "weekdays"
        start = now
        if "내일부터" in original:
            start = (now + timedelta(days=1)).replace(
                hour=0, minute=0, second=0, microsecond=0
            )
        next_run, _ = _normalize_next_run(kind, _iso(start), time_of_day)
    elif "매일" in original:
        kind = "daily"
        start = now
        if "내일부터" in original:
            start = (now + timedelta(days=1)).replace(
                hour=0, minute=0, second=0, microsecond=0
            )
        next_run, _ = _normalize_next_run(kind, _iso(start), time_of_day)
    else:
        kind = "once"
        date_value = _explicit_date(original, now)
        if date_value is None:
            if "내일" in original:
                date_value = (now + timedelta(days=1)).date()
            elif "오늘" in original:
                date_value = now.date()
            else:
                candidate = now.replace(
                    hour=hour, minute=minute, second=0, microsecond=0
                )
                if candidate <= now:
                    candidate += timedelta(days=1)
                date_value = candidate.date()
        run_dt = datetime(
            date_value.year,
            date_value.month,
            date_value.day,
            hour,
            minute,
            tzinfo=TZ,
        )
        if run_dt <= now:
            raise ValueError("예약 시간이 이미 지났습니다.")
        next_run, _ = _normalize_next_run(kind, _iso(run_dt), time_of_day)

    cleaned_title = re.sub(
        r"^(?:오늘|내일|내일부터|매일|평일)\s*",
        "",
        original,
    ).strip()
    title = action[:32] if action else cleaned_title[:32]
    return {
        "title": title or "예약 작업",
        "prompt": action,
        "schedule_type": kind,
        "run_at": next_run,
        "time_of_day": time_of_day,
        "notify_discord": notify,
    }


def _format_next(task: dict) -> str:
    dt = datetime.fromisoformat(task["next_run_at"]).astimezone(TZ)
    if task["schedule_type"] == "daily":
        return f"매일 {task['time_of_day']}"
    if task["schedule_type"] == "weekdays":
        return f"평일 {task['time_of_day']}"
    return dt.strftime("%Y-%m-%d %H:%M")


def format_task(task: dict) -> str:
    from .services.scheduled_workflow import workflow_summary

    state = "켜짐" if task["enabled"] else "꺼짐"
    display_number = task.get("display_number")
    if display_number is None:
        display_number = display_number_for_id(task["id"]) or task["id"]

    workflow = workflow_summary(task.get("workflow_steps") or [])
    workflow_line = f"\nWorkflow: {workflow}" if workflow else ""
    return (
        f"#{display_number} {task['title']} · {_format_next(task)} · {state}\n"
        f"작업: {task['prompt']}{workflow_line}"
    )


def handle_schedule_chat(text: str) -> dict | None:
    stripped = text.strip()

    if re.search(r"예약(?:\s*작업)?\s*(?:목록|리스트|보여|알려)", stripped):
        tasks = list_tasks()
        if not tasks:
            return {"reply": "주인님, 등록된 예약 작업이 없습니다.", "data": []}
        body = "\n\n".join(format_task(task) for task in tasks)
        return {"reply": "주인님, 현재 예약 작업입니다.\n\n" + body, "data": tasks}

    match = re.search(r"(\d+)\s*번?\s*예약.*?(삭제|지워|제거)", stripped)
    if match:
        display_number = int(match.group(1))
        task = get_task_by_display_number(display_number)
        if task is None or not delete_task(task["id"]):
            raise ValueError("해당 예약 작업을 찾지 못했습니다.")
        return {
            "reply": f"주인님, #{display_number} 예약 작업을 삭제했습니다.",
            "data": {
                "id": task["id"],
                "display_number": display_number,
                "deleted": True,
            },
        }

    match = re.search(r"(\d+)\s*번?\s*예약.*?(켜|활성|꺼|비활성|중지)", stripped)
    if match:
        display_number = int(match.group(1))
        visible_task = get_task_by_display_number(display_number)
        if visible_task is None:
            raise ValueError("해당 예약 작업을 찾지 못했습니다.")

        word = match.group(2)
        enabled = word in {"켜", "활성"}
        task = set_task_enabled(visible_task["id"], enabled)
        task["display_number"] = display_number
        state = "켰습니다" if enabled else "껐습니다"
        return {
            "reply": f"주인님, #{display_number} 예약 작업을 {state}.",
            "data": task,
        }

    parsed = parse_schedule_request(stripped)
    if parsed is None:
        return None

    from .services.scheduled_workflow import (
        plan_scheduled_workflow,
        should_plan_scheduled_workflow,
    )

    workflow_steps = (
        plan_scheduled_workflow(parsed["prompt"])
        if should_plan_scheduled_workflow(parsed["prompt"])
        else []
    )
    if workflow_steps:
        parsed["workflow_steps"] = workflow_steps
        if any(step.get("action") == "discord_notify" for step in workflow_steps):
            # The workflow already owns its Discord message. Avoid a duplicate
            # completion DM unless the user later enables it manually in UI.
            parsed["notify_discord"] = False

    task = create_task(**parsed)
    if workflow_steps:
        suffix = "저장된 Step을 순서대로 실행합니다."
    else:
        suffix = (
            f"실행 {PREP_LEAD_MINUTES}분 전부터 미리 준비하고, "
            "정해진 시각에 결과를 전달합니다."
        )
    return {
        "reply": (
            f"주인님, 예약했습니다.\n"
            f"{format_task(task)}\n"
            f"{suffix}"
        ),
        "data": task,
    }


def _claim_prepare_tasks() -> list[dict]:
    now = _now()
    now_iso = _iso(now)
    claimed = []
    with _connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        rows = conn.execute(
            """
            SELECT * FROM scheduled_tasks
            WHERE enabled=1
              AND prepare_at IS NOT NULL
              AND prepare_at<=?
              AND next_run_at>?
              AND prepared_at IS NULL
              AND (workflow_steps IS NULL OR workflow_steps='' OR workflow_steps='[]')
            ORDER BY prepare_at ASC, id ASC
            """,
            (now_iso, now_iso),
        ).fetchall()
        for row in rows:
            task = _row_to_dict(row)
            conn.execute(
                """
                UPDATE scheduled_tasks
                SET prepared_at=?, prepare_error=NULL, updated_at=?
                WHERE id=? AND prepared_at IS NULL
                """,
                (now_iso, now_iso, task["id"]),
            )
            claimed.append(task)
        conn.commit()
    return claimed


def _claim_due_tasks() -> list[dict]:
    now = _now()
    now_iso = _iso(now)
    claimed = []
    with _connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        rows = conn.execute(
            """
            SELECT * FROM scheduled_tasks
            WHERE enabled=1 AND next_run_at<=?
            ORDER BY next_run_at ASC
            """,
            (now_iso,),
        ).fetchall()

        for row in rows:
            task = _row_to_dict(row)
            if task["schedule_type"] == "once":
                enabled = 0
                next_run_at = task["next_run_at"]
            else:
                hour, minute = map(int, task["time_of_day"].split(":"))
                if task["schedule_type"] == "daily":
                    next_dt = _next_daily(hour, minute, now)
                else:
                    next_dt = _next_weekday(hour, minute, now)
                enabled = 1
                next_run_at = _iso(next_dt)

            next_prepare_at = (
                _prepare_time_for(next_run_at)
                if enabled
                else task.get("prepare_at")
            )
            conn.execute(
                """
                UPDATE scheduled_tasks
                SET enabled=?, next_run_at=?, last_run_at=?, updated_at=?,
                    prepare_at=?, prepared_at=NULL, prepared_result=NULL,
                    prepare_error=NULL
                WHERE id=?
                """,
                (
                    enabled,
                    next_run_at,
                    now_iso,
                    now_iso,
                    next_prepare_at,
                    task["id"],
                ),
            )
            claimed.append(task)
        conn.commit()
    return claimed


def _run_prompt(
    prompt: str,
    quality: bool = False,
    prepare_only: bool = False,
) -> str | None:
    from .agent import _direct_data_tool, decide_tool
    from .llm import chat
    from .memory_store import retrieve_context
    from .skills.router import execute_agent_tool

    messages = [{"role": "user", "content": prompt}]
    # 예약 작업도 일반 채팅과 동일하게 명확한 데이터 도구를 우선 사용합니다.
    tool_call = _direct_data_tool(prompt)
    if tool_call is None:
        try:
            # Scheduled work is intentionally not gated by the lightweight
            # chat heuristic. The 10-minute preparation window exists so the
            # model can fully interpret the request before execution.
            tool_call = decide_tool(
                messages,
                reasoning_budget_tokens=SCHEDULE_REASONING_BUDGET,
                max_tokens=SCHEDULE_ROUTER_MAX_TOKENS,
                timeout_seconds=SCHEDULE_LLM_TIMEOUT_SECONDS,
            )
        except Exception:
            tool_call = None

    tool_failed = False
    if tool_call is not None:
        name = tool_call["name"]
        if prepare_only and name not in PREPARABLE_TOOLS:
            return None
        try:
            args = dict(tool_call["args"])
            if quality and name in {"news_brief", "web_research"}:
                args["_reasoning_budget"] = NEWS_REASONING_BUDGET
            result = execute_agent_tool(name, args)
            return result["reply"]
        except Exception:
            tool_failed = True
            if prepare_only:
                raise

    # 도구를 실제로 시도했다가 실패한 경우에는 가짜 '알림' 문구를 만들지 않습니다.
    if tool_failed:
        return "주인님, 예약 작업을 실행했지만 요청한 데이터를 가져오지 못했습니다."

    reminder_cues = (
        "리마인드", "잊지 말", "알림해", "알림 줘", "상기시켜", "기억시켜",
    )
    if any(word in prompt for word in reminder_cues):
        return "주인님, 예약 알림입니다.\n" + prompt

    memories = retrieve_context(prompt, limit=5)
    return chat(
        messages,
        memories=memories,
        reasoning_budget_tokens=SCHEDULE_REASONING_BUDGET,
        max_tokens=SCHEDULE_MAX_TOKENS,
        timeout_seconds=SCHEDULE_LLM_TIMEOUT_SECONDS,
    )


def _save_run_result(task_id: int, result: str | None, error: str | None):
    with _connect() as conn:
        conn.execute(
            """
            UPDATE scheduled_tasks
            SET last_result=?, last_error=?, updated_at=?
            WHERE id=?
            """,
            (
                result[:12000] if result else None,
                error[:2000] if error else None,
                _iso(_now()),
                task_id,
            ),
        )
        conn.commit()


def _save_prepared_result(
    task_id: int,
    expected_run_at: str,
    result: str | None,
    error: str | None,
):
    with _connect() as conn:
        conn.execute(
            """
            UPDATE scheduled_tasks
            SET prepared_result=?, prepare_error=?, updated_at=?
            WHERE id=? AND enabled=1 AND next_run_at=?
            """,
            (
                result[:12000] if result else None,
                error[:2000] if error else None,
                _iso(_now()),
                task_id,
                expected_run_at,
            ),
        )
        conn.commit()


def _prepare_task(task: dict):
    if task.get("workflow_steps"):
        return
    result = None
    error = None
    try:
        result = _run_prompt(
            task["prompt"],
            quality=True,
            prepare_only=True,
        )
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
    _save_prepared_result(
        task["id"],
        task["next_run_at"],
        result,
        error,
    )


def _execute_task(task: dict):
    from .skills.discord_notify import send_discord_notification

    result = None
    error = None
    display_number = display_number_for_id(task["id"]) or task["id"]

    try:
        workflow_steps = task.get("workflow_steps") or []
        if workflow_steps:
            from .services.scheduled_workflow import execute_scheduled_workflow

            workflow_result = execute_scheduled_workflow(
                workflow_steps,
                trace_id=f"scheduler:{task['id']}",
            )
            if workflow_result.get("approval_required"):
                approval = workflow_result.get("approval") or {}
                approval_id = str(approval.get("approval_id") or "")
                summary = str(approval.get("summary") or "").strip()
                result = "Workflow가 사용자 승인을 기다리고 있습니다."
                if summary:
                    result += "\n" + summary
                if approval_id:
                    result += (
                        f"\n승인 ID: {approval_id}"
                        f"\nDiscord: /approve {approval_id}"
                        f"\n거절: /reject {approval_id}"
                    )
            else:
                result = f"Workflow 완료: {workflow_result['summary']}"
        # Legacy PC shutdown reservations are no longer executed by the generic
        # Scheduler. New shutdown reservations use the verified Windows OS
        # timer through pc_shutdown_schedule instead.
        elif _looks_like_pc_shutdown_task(task):
            result = (
                "기존 Scheduler 방식의 PC 종료 예약은 안전을 위해 실행하지 않았습니다. "
                "Windows 전원 스킬로 다시 예약하십시오."
            )
        else:
            prepared = str(task.get("prepared_result") or "").strip()
            if prepared:
                result = prepared
            else:
                result = _run_prompt(task["prompt"], quality=True)
        if task["notify_discord"]:
            message = (
                f"[NOVA 예약 작업 #{display_number}] {task['title']}\n\n"
                f"{result}"
            )
            send_discord_notification(message)
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
        try:
            if task["notify_discord"]:
                send_discord_notification(
                    f"[NOVA 예약 작업 #{display_number}] 실행 실패\n{error}"
                )
        except Exception:
            pass
    _save_run_result(task["id"], result, error)


def _prepare_worker():
    while not _stop_event.wait(2):
        try:
            tasks = _claim_prepare_tasks()
            for task in tasks:
                _prepare_task(task)
        except Exception:
            time.sleep(2)


def _delivery_worker():
    while not _stop_event.wait(1):
        try:
            due = _claim_due_tasks()
            for task in due:
                _execute_task(task)
        except Exception:
            time.sleep(1)


def start_scheduler():
    global _prepare_thread, _delivery_thread
    init_scheduler_db()
    if (
        _prepare_thread is not None
        and _prepare_thread.is_alive()
        and _delivery_thread is not None
        and _delivery_thread.is_alive()
    ):
        return
    _stop_event.clear()
    _prepare_thread = threading.Thread(
        target=_prepare_worker,
        name="nova-scheduler-prepare",
        daemon=True,
    )
    _delivery_thread = threading.Thread(
        target=_delivery_worker,
        name="nova-scheduler-delivery",
        daemon=True,
    )
    _prepare_thread.start()
    _delivery_thread.start()


def stop_scheduler():
    _stop_event.set()
    if _prepare_thread is not None:
        _prepare_thread.join(timeout=2)
    if _delivery_thread is not None:
        _delivery_thread.join(timeout=2)
