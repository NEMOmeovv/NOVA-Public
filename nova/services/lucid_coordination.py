"""Cross-process coordination for writes to the Raspberry Pi LUCID mirror."""
from __future__ import annotations

import os
import threading
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LOCK_PATH = ROOT / "data" / "lucid_vault.lock"
_LOCAL_LOCK = threading.RLock()

try:
    import fcntl
except ImportError:  # pragma: no cover - Raspberry Pi/Linux always provides fcntl.
    fcntl = None


@contextmanager
def lucid_vault_lock():
    """Serialize local Vault writes and force-pull across NOVA processes."""
    LOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
    with _LOCAL_LOCK:
        fd = os.open(LOCK_PATH, os.O_CREAT | os.O_RDWR, 0o600)
        try:
            if fcntl is not None:
                fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            if fcntl is not None:
                fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)
