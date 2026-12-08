# NOVA Windows Bridge

Windows PC를 NOVA 서버에 연결하는 최소 실행 브리지입니다.

## 파일

- windows_bridge.py
  - 실제 Bridge 코드
- install_windows_bridge.ps1
  - 새 Windows PC에 설치하는 관리자용 설치 스크립트
- windows_bridge_config.example.json
  - NOVA 서버 주소 예시
- windows_bridge_token.example
  - 실제 토큰을 저장하지 않는 예시 파일

## Windows 설치

1. 이 `bridge` 폴더를 새 Windows PC로 복사합니다.
2. PowerShell을 **관리자 권한**으로 엽니다.
3. 해당 폴더에서 다음을 실행합니다.

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\install_windows_bridge.ps1
```

4. NOVA 서버 URL을 입력합니다.
5. NOVA의 Windows Bridge 토큰을 입력합니다.

설치 위치는 항상:

```text
C:\NOVA_Bridge
```

입니다.
## 설치 후 동작

- 작업 이름: `NOVA Bridge`
- 실행: Windows 부팅 시
- 실행 계정: SYSTEM
- Bridge 코드: `C:\NOVA_Bridge\windows_bridge.py`
- 설정: `C:\NOVA_Bridge\windows_bridge_config.json`
- 토큰: `C:\NOVA_Bridge\windows_bridge_token`
- 로그: `C:\NOVA_Bridge\windows_bridge.log`

Bridge는 서버에 heartbeat를 보내고 명령을 polling합니다.
현재 서버에서 지원하는 Windows 명령은 shutdown입니다.

## 보안

실제 토큰은 이 저장소에 넣지 않습니다.
Windows 설치 과정에서 직접 입력하고, 토큰 파일은 SYSTEM/Administrators만 읽도록 권한을 제한합니다.

현재 NOVA 서버의 Bridge 인증 구조는 하나의 공유 토큰을 사용합니다.
여러 Windows PC를 동시에 독립적으로 관리하려면 향후 device_id별 토큰과 명령 큐 분리가 필요합니다.

## 서버 주소 변경

새 Windows PC가 다른 네트워크에 있으면 설치 시 현재 접근 가능한 NOVA 서버 주소를 입력합니다.
LAN 주소 대신 Tailscale 주소를 사용할 수도 있습니다.
