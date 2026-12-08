"""LUCID Controller.

LUCID file access uses the Raspberry Pi local Vault copy.
"""

from fastapi import APIRouter, HTTPException, Query, Request

from ..models.schemas import (
    LucidConfigRequest,
    LucidCreateNoteRequest,
    LucidGenerateNoteRequest,
    LucidGitHubTokenRequest,
    LucidReadRequest,
    LucidSearchRequest,
    LucidSaveGeneratedNoteRequest,
    LucidSyncApplyRequest,
    LucidUploadRequest,
    LucidWebReadRequest,
)
from ..services.lucid_conversation_autosync import autosync_status
from ..services.lucid_coordination import lucid_vault_lock
from ..services.lucid_note_generation import (
    generate_note_data,
    list_generation_formats,
    save_generated_note,
)
from ..services.lucid_service import (
    LucidError,
    clear_lucid_path,
    create_lucid_note,
    get_lucid_graph,
    get_lucid_status,
    list_lucid_documents,
    list_lucid_notes,
    read_lucid_note,
    read_lucid_web_file,
    save_lucid_path,
    search_lucid_notes,
    test_lucid_connection,
)
from ..services.lucid_sync_service import (
    LucidSyncError,
    apply_lucid_sync,
    clear_lucid_github_token,
    compare_lucid,
    commit_lucid_paths,
    force_pull_entire_vault,
    force_sync_lucid,
    get_lucid_sync_status,
    push_entire_vault,
    save_lucid_github_token,
    test_lucid_github_connection,
)
from .dependencies import require_user

router = APIRouter(prefix="/api/lucid", tags=["lucid"])


def _handle_error(exc: Exception) -> HTTPException:
    if isinstance(exc, ValueError):
        return HTTPException(status_code=400, detail=str(exc))
    return HTTPException(status_code=502, detail=str(exc))


@router.get("/status")
def lucid_status(request: Request):
    require_user(request)
    return get_lucid_status()


@router.post("/config")
def lucid_config(body: LucidConfigRequest, request: Request):
    require_user(request)
    try:
        return save_lucid_path(body.vault_path)
    except (ValueError, LucidError) as exc:
        raise _handle_error(exc) from exc


@router.post("/test")
def lucid_test(request: Request):
    require_user(request)
    return test_lucid_connection()


@router.get("/sync/status")
def lucid_sync_status(request: Request):
    require_user(request)
    data = get_lucid_sync_status()
    data["conversation_autocommit"] = autosync_status()
    return data


@router.post("/sync/token")
def lucid_sync_token(body: LucidGitHubTokenRequest, request: Request):
    require_user(request)
    try:
        return save_lucid_github_token(body.token)
    except (ValueError, LucidSyncError) as exc:
        raise _handle_error(exc) from exc


@router.delete("/sync/token")
def lucid_sync_token_clear(request: Request):
    require_user(request)
    return clear_lucid_github_token()


@router.post("/sync/test")
def lucid_sync_test(request: Request):
    require_user(request)
    try:
        return test_lucid_github_connection()
    except LucidSyncError as exc:
        raise _handle_error(exc) from exc


@router.post("/sync")
def lucid_sync(request: Request):
    """Backward-compatible alias for force pull."""
    require_user(request)
    try:
        with lucid_vault_lock():
            return force_sync_lucid()
    except (ValueError, LucidError, LucidSyncError) as exc:
        raise _handle_error(exc) from exc


@router.post("/sync/compare")
def lucid_sync_compare(request: Request):
    require_user(request)
    try:
        return compare_lucid()
    except (ValueError, LucidError, LucidSyncError) as exc:
        raise _handle_error(exc) from exc


@router.post("/sync/apply")
def lucid_sync_apply(body: LucidSyncApplyRequest, request: Request):
    require_user(request)
    try:
        return apply_lucid_sync(
            expected_head=body.expected_head,
            resolutions=[item.model_dump() for item in body.resolutions],
        )
    except (ValueError, LucidError, LucidSyncError) as exc:
        raise _handle_error(exc) from exc


@router.post("/sync/push")
def lucid_sync_push(body: LucidUploadRequest, request: Request):
    require_user(request)
    try:
        return push_entire_vault(body.message)
    except (ValueError, LucidError, LucidSyncError) as exc:
        raise _handle_error(exc) from exc


@router.post("/sync/pull")
def lucid_sync_pull(request: Request):
    require_user(request)
    try:
        with lucid_vault_lock():
            return force_pull_entire_vault()
    except (ValueError, LucidError, LucidSyncError) as exc:
        raise _handle_error(exc) from exc


@router.get("/documents")
def lucid_documents(request: Request):
    require_user(request)
    try:
        return list_lucid_documents()
    except LucidError as exc:
        raise _handle_error(exc) from exc


@router.post("/documents/read")
def lucid_document_read(body: LucidWebReadRequest, request: Request):
    require_user(request)
    try:
        return read_lucid_web_file(body.path, body.max_chars)
    except (ValueError, LucidError) as exc:
        raise _handle_error(exc) from exc


@router.get("/graph")
def lucid_graph(request: Request):
    require_user(request)
    try:
        return get_lucid_graph()
    except LucidError as exc:
        raise _handle_error(exc) from exc


@router.delete("/config")
def lucid_clear(request: Request):
    require_user(request)
    try:
        return clear_lucid_path()
    except LucidError as exc:
        raise _handle_error(exc) from exc


@router.get("/notes")
def lucid_notes(
    request: Request,
    limit: int = Query(default=50, ge=1, le=200),
):
    require_user(request)
    try:
        return list_lucid_notes(limit=limit)
    except LucidError as exc:
        raise _handle_error(exc) from exc


@router.post("/search")
def lucid_search(body: LucidSearchRequest, request: Request):
    require_user(request)
    try:
        return search_lucid_notes(body.query, body.limit)
    except (ValueError, LucidError) as exc:
        raise _handle_error(exc) from exc


@router.post("/read")
def lucid_read(body: LucidReadRequest, request: Request):
    require_user(request)
    try:
        return read_lucid_note(body.path, body.max_chars)
    except (ValueError, LucidError) as exc:
        raise _handle_error(exc) from exc


@router.post("/notes")
def lucid_create(body: LucidCreateNoteRequest, request: Request):
    require_user(request)
    try:
        with lucid_vault_lock():
            result = create_lucid_note(body.title, body.content)
            sync = commit_lucid_paths(
                [result["path"]],
                message=f"NOVA: create {result['path']}",
            )
            result["sync"] = sync
            return result
    except (ValueError, LucidError, LucidSyncError) as exc:
        raise _handle_error(exc) from exc


@router.get("/ai/formats")
def lucid_ai_formats(request: Request):
    require_user(request)
    return list_generation_formats()


@router.post("/ai/generate")
def lucid_ai_generate(body: LucidGenerateNoteRequest, request: Request):
    require_user(request)
    try:
        return generate_note_data(body.format, body.prompt)
    except (ValueError, RuntimeError, LucidError) as exc:
        raise _handle_error(exc) from exc


@router.post("/ai/save")
def lucid_ai_save(body: LucidSaveGeneratedNoteRequest, request: Request):
    require_user(request)
    try:
        with lucid_vault_lock():
            result = save_generated_note(
                body.format,
                body.markdown,
                title=body.title,
            )
            sync = commit_lucid_paths(
                [result["path"]],
                message=f"NOVA: save generated LUCID note {result['path']}",
            )
            result["sync"] = sync
            return result
    except (ValueError, LucidError, LucidSyncError) as exc:
        raise _handle_error(exc) from exc
