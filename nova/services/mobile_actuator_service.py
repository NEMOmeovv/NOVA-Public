"""Short-lived, user-consented NOVA Android actuator queue.

The Android app owns its secret and on-device ON/OFF setting.  This queue does
not process arbitrary shell commands, coordinates, text input, or screenshots.
It is transient by design: server restart drops pending jobs.
"""
from __future__ import annotations

import hashlib
import hmac
import re
import threading
import time
import uuid
from collections import deque

_lock = threading.RLock()
_devices: dict[str, dict] = {}
_jobs: dict[str, dict] = {}
_queues: dict[str, deque] = {}
_DEVICE_TTL = 25
_JOB_TTL = 120
_ALLOWED = {"home", "back"}


class ActuatorError(ValueError):
    pass


def _valid(device_id: str, token: str) -> None:
    if not re.fullmatch(r"[a-f0-9]{32}", device_id):
        raise ActuatorError("invalid device id")
    if not re.fullmatch(r"[a-f0-9]{64}", token):
        raise ActuatorError("invalid device token")


def _authorized(device_id: str, token: str) -> dict:
    _valid(device_id, token)
    device = _devices.get(device_id)
    if device is None or not hmac.compare_digest(device["token_hash"], hashlib.sha256(token.encode()).digest()):
        raise ActuatorError("device not registered or token mismatch")
    return device


def heartbeat(device_id: str, token: str, enabled: bool, accessibility: bool) -> dict:
    _valid(device_id, token)
    now = time.monotonic()
    digest = hashlib.sha256(token.encode()).digest()
    with _lock:
        previous = _devices.get(device_id)
        if previous and not hmac.compare_digest(previous["token_hash"], digest):
            raise ActuatorError("device token mismatch")
        _devices[device_id] = {
            "id": device_id, "token_hash": digest,
            "enabled": bool(enabled), "accessibility": bool(accessibility),
            "last_seen": now,
        }
        if not enabled or not accessibility:
            for job in _jobs.values():
                if job["device_id"] == device_id and job["status"] in ("queued", "awaiting_confirmation"):
                    job["status"] = "cancelled"
            _queues.pop(device_id, None)
        return {"ok": True, "ready": bool(enabled and accessibility)}


def devices() -> list[dict]:
    now = time.monotonic()
    with _lock:
        return [
            {
                "id": d["id"],
                "online": now - d["last_seen"] <= _DEVICE_TTL,
                "enabled": d["enabled"],
                "accessibility": d["accessibility"],
                "ready": now - d["last_seen"] <= _DEVICE_TTL and d["enabled"] and d["accessibility"],
            }
            for d in _devices.values()
        ]


def submit(device_id: str, action: str) -> dict:
    if action not in _ALLOWED:
        raise ActuatorError("only home/back actions supported in this phase")
    with _lock:
        device = _devices.get(device_id)
        if device is None or not all((
            device["enabled"], device["accessibility"],
            time.monotonic() - device["last_seen"] <= _DEVICE_TTL,
        )):
            raise ActuatorError("device offline or Android control disabled")
        job_id = uuid.uuid4().hex
        job = {
            "id": job_id, "device_id": device_id,
            "action": action, "status": "queued",
            "created": time.monotonic(),
        }
        _jobs[job_id] = job
        _queues.setdefault(device_id, deque()).append(job_id)
        return {"id": job_id, "status": "queued"}


def poll(device_id: str, token: str) -> dict | None:
    with _lock:
        d = _authorized(device_id, token)
        if not d["enabled"] or not d["accessibility"]:
            return None
        if time.monotonic() - d["last_seen"] > _DEVICE_TTL:
            return None
        queue = _queues.setdefault(device_id, deque())
        while queue:
            job = _jobs[queue.popleft()]
            if job["status"] != "queued":
                continue
            if time.monotonic() - job["created"] > _JOB_TTL:
                job["status"] = "expired"
                continue
            job["status"] = "awaiting_confirmation"
            return {"id": job["id"], "action": job["action"]}
        return None


def complete(device_id: str, token: str, job_id: str, status: str) -> dict:
    if status not in ("completed", "rejected", "failed", "cancelled"):
        raise ActuatorError("invalid result status")
    with _lock:
        _authorized(device_id, token)
        job = _jobs.get(job_id)
        if job is None or job["device_id"] != device_id:
            raise ActuatorError("job not found")
        if job["status"] != "awaiting_confirmation":
            raise ActuatorError("job not awaiting device response")
        job["status"] = status
        return {"id": job_id, "status": status}


def result(job_id: str) -> dict | None:
    with _lock:
        job = _jobs.get(job_id)
        if job is None:
            return None
        if job["status"] == "queued" and time.monotonic() - job["created"] > _JOB_TTL:
            job["status"] = "expired"
        return {"id": job["id"], "status": job["status"], "action": job["action"], "device_id": job["device_id"]}
