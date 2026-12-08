"""Mount ECHO Sync under NOVA's existing HTTPS/mTLS website.

The independent ECHO repo supplies Google identity and tab storage.
NOVA owns public transport, Caddy mTLS gate, and the stable API namespace.
No NOVA password/session data is sent to ECHO.
"""
from __future__ import annotations

import importlib.util
import logging
import sys
from pathlib import Path
from fastapi import FastAPI

_LOG = logging.getLogger(__name__)
NOVA_ROOT = Path(__file__).resolve().parents[2]
ECHO_APP = NOVA_ROOT / "ECHO" / "sync_server" / "app.py"
ECHO_ROUTE = "/api/echo-sync"


def mount_echo_sync(app: FastAPI) -> bool:
    if not ECHO_APP.is_file():
        _LOG.warning("ECHO Sync repository not found at %s; API not mounted", ECHO_APP)
        return False
    spec = importlib.util.spec_from_file_location("nova_integrated_echo_sync", ECHO_APP)
    if spec is None or spec.loader is None:
        raise RuntimeError("Cannot import ECHO Sync application.")
    module = importlib.util.module_from_spec(spec)
    # Pydantic v2 resolves deferred field annotations by module name.
    # Without sys.modules registration FastAPI builds an incomplete
    # TypeAdapter for TabsSnapshot and every PUT /v2/devices/*/tabs
    # raises 500 (PydanticUserError) before calling the handler.
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
    except Exception:
        sys.modules.pop(spec.name, None)
        raise
    from .controllers.echo_google_browser_controller import live_tabs_for_account
    module.APP.state.nova_browser_tabs_provider = live_tabs_for_account
    app.mount(ECHO_ROUTE, module.APP, name="echo-sync")
    _LOG.info("ECHO Sync API mounted at %s (NOVA HTTPS/mTLS ingress)", ECHO_ROUTE)
    return True
