"""Apollo Web API를 이용한 Windows 긴급 복구.

관리자 자격 증명은 요청 처리 중 메모리에서만 사용하며 저장하지 않습니다.
"""

import json
import os
import secrets
import ssl
import subprocess
import time
from pathlib import Path
from http.cookiejar import CookieJar
from urllib.error import HTTPError, URLError
from urllib.request import HTTPCookieProcessor, HTTPSHandler, Request, build_opener

from ..instance_config import apollo_port, windows_host

APOLLO_BASE = f"https://{windows_host()}:{apollo_port()}"
RECOVERY_APP_NAME = "NOVA Emergency Tailscale Recovery"


class ApolloRecoveryError(RuntimeError):
    pass


def _opener():
    context = ssl._create_unverified_context()
    return build_opener(
        HTTPCookieProcessor(CookieJar()),
        HTTPSHandler(context=context),
    )


def _json_request(opener, path: str, method: str = "GET", body: dict | None = None):
    data = None
    headers = {"Accept": "application/json", "User-Agent": "NOVA/0.2"}
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"

    req = Request(APOLLO_BASE + path, data=data, headers=headers, method=method)
    with opener.open(req, timeout=8) as response:
        raw = response.read().decode("utf-8", "replace").strip()
        return json.loads(raw) if raw else {}


def _text_request(opener, path: str) -> str:
    req = Request(
        APOLLO_BASE + path,
        headers={"User-Agent": "NOVA/0.2"},
        method="GET",
    )
    with opener.open(req, timeout=8) as response:
        return response.read().decode("utf-8", "replace")


def _recent_recovery_log(opener) -> str:
    try:
        raw = _text_request(opener, "/api/logs")
    except Exception:
        return ""

    keywords = (
        "NOVA Emergency Tailscale Recovery",
        "sc.exe",
        "Tailscale",
        "Couldn't run",
        "Failed to start",
        "permission",
    )
    lines = [
        line.strip()
        for line in raw.splitlines()[-160:]
        if any(word.lower() in line.lower() for word in keywords)
    ]
    return " | ".join(lines[-8:])[:1200]


def _login(opener, username: str, password: str) -> None:
    try:
        _json_request(
            opener,
            "/api/login",
            method="POST",
            body={"username": username, "password": password},
        )
    except HTTPError as exc:
        if exc.code == 401:
            raise ApolloRecoveryError(
                "Apollo 아이디 또는 비밀번호가 올바르지 않습니다."
            ) from exc
        raise ApolloRecoveryError(
            f"Apollo 로그인 HTTP 오류 {exc.code}"
        ) from exc
    except URLError as exc:
        raise ApolloRecoveryError(
            "Apollo 관리 서버에 연결할 수 없습니다."
        ) from exc


def test_apollo_login(username: str, password: str) -> dict:
    opener = _opener()
    _login(opener, username, password)

    try:
        data = _json_request(opener, "/api/apps")
    except HTTPError as exc:
        raise ApolloRecoveryError(
            f"Apollo 앱 목록 조회 실패: HTTP {exc.code}"
        ) from exc

    apps = data.get("apps") or []
    return {
        "ok": True,
        "host_name": data.get("host_name"),
        "app_count": len(apps),
    }


def recover_tailscale(username: str, password: str) -> dict:
    """Apollo에 임시 앱을 등록해 Tailscale 서비스를 시작합니다."""
    opener = _opener()
    _login(opener, username, password)

    app_body = {
        "name": RECOVERY_APP_NAME,
        "output": "",
        "cmd": r'C:\Windows\System32\sc.exe start Tailscale',
        "exclude-global-prep-cmd": True,
        "elevated": True,
        "auto-detach": True,
        "wait-all": False,
        "exit-timeout": 5,
        "prep-cmd": [],
        "detached": [],
        "image-path": "",
        "uuid": "",
    }

    try:
        _json_request(opener, "/api/apps", method="POST", body=app_body)
        data = _json_request(opener, "/api/apps")
    except HTTPError as exc:
        raise ApolloRecoveryError(
            f"Apollo 복구 앱 등록 실패: HTTP {exc.code}"
        ) from exc

    apps = data.get("apps") or []
    candidates = [
        app for app in apps
        if app.get("name") == RECOVERY_APP_NAME and app.get("uuid")
    ]
    if not candidates:
        raise ApolloRecoveryError("Apollo 복구 앱 UUID를 찾지 못했습니다.")

    app_uuid = candidates[-1]["uuid"]
    launch_error = None
    try:
        _json_request(
            opener,
            "/api/apps/launch?virtualDisplay=1&mode=1280x720x30",
            method="POST",
            body={"uuid": app_uuid},
        )
    except HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace").strip()
        detail = raw
        try:
            payload = json.loads(raw)
            detail = (
                payload.get("error")
                or payload.get("message")
                or payload.get("detail")
                or raw
            )
        except json.JSONDecodeError:
            pass
        launch_error = f"HTTP {exc.code}: {detail[:300]}"

    # 임시 앱은 실행 요청 뒤 즉시 목록에서 제거합니다.
    try:
        _json_request(
            opener,
            "/api/apps/delete",
            method="POST",
            body={"uuid": app_uuid},
        )
    except Exception:
        pass

    if launch_error:
        recent_log = _recent_recovery_log(opener)
        detail = (
            f" Apollo 로그: {recent_log}"
            if recent_log
            else ""
        )
        raise ApolloRecoveryError(
            "Tailscale 복구 명령 실행에 실패했습니다. "
            f"({launch_error}){detail}"
        )

    return {
        "ok": True,
        "message": "Apollo를 통해 Tailscale 서비스 시작 명령을 전달했습니다.",
    }


def approve_moonlight_pin(
    username: str,
    password: str,
    pin: str,
    name: str = "NOVA Raspberry Pi",
) -> dict:
    opener = _opener()
    _login(opener, username, password)

    clean_pin = pin.strip()
    if len(clean_pin) != 4 or not clean_pin.isdigit():
        raise ApolloRecoveryError("Moonlight PIN은 4자리 숫자여야 합니다.")

    try:
        result = _json_request(
            opener,
            "/api/pin",
            method="POST",
            body={"pin": clean_pin, "name": name.strip() or "NOVA Raspberry Pi"},
        )
    except HTTPError as exc:
        raise ApolloRecoveryError(
            f"Apollo PIN 승인 실패: HTTP {exc.code}"
        ) from exc

    if not result.get("status"):
        raise ApolloRecoveryError("Apollo가 Moonlight PIN 승인을 거부했습니다.")

    return {"ok": True, "message": "Moonlight 페어링 PIN을 승인했습니다."}


def _moonlight_env() -> dict:
    env = os.environ.copy()
    env["QT_QPA_PLATFORM"] = "offscreen"
    runtime_dir = Path("/tmp/nova-moonlight-runtime")
    runtime_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(runtime_dir, 0o700)
    env["XDG_RUNTIME_DIR"] = str(runtime_dir)
    return env


def _short_output(text: str) -> str:
    lines = []
    for line in text.splitlines():
        cleaned = line.strip()
        if not cleaned:
            continue
        # 인증서/키 덤프처럼 지나치게 긴 한 줄은 사용자 메시지에서 제외합니다.
        if len(cleaned) > 320:
            continue
        lines.append(cleaned)
    return " | ".join(lines[-12:])[:1400]


def pair_moonlight(username: str, password: str) -> dict:
    """Pi의 Moonlight를 Apollo와 자동 페어링합니다."""
    pin = f"{secrets.randbelow(10000):04d}"
    env = _moonlight_env()

    # 먼저 Apollo 관리자 세션을 확보합니다. 자격 증명은 저장하지 않습니다.
    opener = _opener()
    _login(opener, username, password)

    process = subprocess.Popen(
        [
            "moonlight-qt",
            "pair",
            "--pin",
            pin,
            windows_host(),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        env=env,
    )

    try:
        # Apollo는 Moonlight의 getservercert 요청이 도착한 뒤에야
        # /api/pin을 수락합니다. 부팅 직후에는 이 단계가 느릴 수 있으므로
        # 고정 지연 대신 실제 승인 가능 상태가 될 때까지 재시도합니다.
        approved = False
        deadline = time.monotonic() + 20.0
        last_pin_error = ""

        while time.monotonic() < deadline:
            if process.poll() is not None:
                break

            try:
                result = _json_request(
                    opener,
                    "/api/pin",
                    method="POST",
                    body={"pin": pin, "name": "NOVA Raspberry Pi"},
                )
                if result.get("status"):
                    approved = True
                    break
            except HTTPError as exc:
                last_pin_error = f"HTTP {exc.code}"
            except Exception as exc:
                last_pin_error = type(exc).__name__

            time.sleep(0.5)

        if not approved:
            process.kill()
            output, _ = process.communicate(timeout=3)
            detail = _short_output(output)
            extra = f" ({last_pin_error})" if last_pin_error else ""
            raise ApolloRecoveryError(
                "Apollo의 Moonlight 페어링 대기 상태를 확인하지 못했습니다."
                + extra
                + (f" {detail}" if detail else "")
            )

        try:
            output, _ = process.communicate(timeout=20)
        except subprocess.TimeoutExpired:
            process.kill()
            output, _ = process.communicate(timeout=3)
            raise ApolloRecoveryError(
                "Moonlight 페어링 응답 시간이 초과되었습니다. "
                + _short_output(output)
            )

        if process.returncode != 0:
            raise ApolloRecoveryError(
                "Moonlight 페어링 프로세스가 실패했습니다. "
                + _short_output(output)
            )

        verify = subprocess.run(
            ["moonlight-qt", "list", windows_host()],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            env=env,
            timeout=15,
        )
        verify_text = verify.stdout or ""
        if "not been paired" in verify_text.lower():
            raise ApolloRecoveryError("페어링 승인 후에도 Moonlight가 미연결 상태입니다.")

        return {
            "ok": True,
            "message": "Raspberry Pi의 Moonlight와 Apollo 페어링이 완료되었습니다.",
            "apps": _short_output(verify_text),
        }
    finally:
        if process.poll() is None:
            process.kill()
