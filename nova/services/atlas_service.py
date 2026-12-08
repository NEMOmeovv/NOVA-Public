"""NOVA-side ATLAS queue interface."""
from ..bridge_state import atlas_status, enqueue, get_atlas_result, wait_result


def status() -> dict:
    return atlas_status()


def diagnose() -> dict:
    item = enqueue("atlas_probe")
    return {"command_id": item["id"], "status": "queued"}


def result(command_id: str) -> dict:
    response = get_atlas_result(command_id)
    return {"command_id": command_id, "status": "pending"} if response is None else response


def write_text_file(
    path: str,
    content: str,
    *,
    overwrite: bool = False,
) -> dict:
    current = atlas_status()
    if not current.get("online"):
        raise RuntimeError("ATLAS Windows Worker가 연결되어 있지 않습니다.")

    item = enqueue(
        "atlas_pc_file_write",
        {
            "approved": True,
            "path": str(path),
            "content": str(content),
            "overwrite": bool(overwrite),
        },
    )
    response = wait_result(item["id"], timeout=20.0)
    status_value = str(response.get("status") or "")
    if status_value != "completed":
        detail = str(response.get("error") or status_value or "unknown result")
        raise RuntimeError(f"ATLAS 파일 쓰기 실패: {detail}")

    result_data = response.get("result")
    if not isinstance(result_data, dict):
        result_data = {}
    return {
        **result_data,
        "ok": True,
        "command_id": item["id"],
        "status": status_value,
    }
