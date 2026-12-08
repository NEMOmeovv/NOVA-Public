"""Local file-permission hardening for NOVA runtime data.

This intentionally avoids disk encryption or ownership changes. NOVA runs as a
single Unix user, so runtime/private files are restricted to that owner while
keeping normal web, Git, Planner, and LUCID workflows unchanged.
"""

from __future__ import annotations

import os
import stat
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PRIVATE_DIRS = (
    ROOT / "data",
    ROOT / ".secrets",
    ROOT / "logs",
)


def _strip_group_world_access(path: Path) -> None:
    """Remove group/world permission bits without following symlinks."""
    if path.is_symlink() or not path.exists():
        return

    current = stat.S_IMODE(path.stat().st_mode)
    if path.is_dir():
        desired = 0o700
    else:
        # Preserve owner execute when a private runtime file legitimately has it.
        desired = current & 0o700
        # Normal data files should always remain owner-readable/writable.
        desired |= 0o600
    if current != desired:
        path.chmod(desired)


def _secure_tree(root: Path) -> None:
    if not root.exists():
        return
    _strip_group_world_access(root)
    for path in root.rglob("*"):
        if path.is_symlink():
            continue
        _strip_group_world_access(path)


def apply_runtime_file_security() -> dict:
    """Apply conservative owner-only permissions and a private process umask."""
    previous_umask = os.umask(0o077)

    secured = []
    for directory in PRIVATE_DIRS:
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        _secure_tree(directory)
        secured.append(str(directory))

    # LUCID is intentionally excluded here. It is a user-facing Vault with
    # its own Git workflow, while this helper only hardens NOVA runtime/private
    # state that should never need group/world access.

    return {
        "ok": True,
        "umask": "077",
        "previous_umask": f"{previous_umask:03o}",
        "secured": secured,
    }
