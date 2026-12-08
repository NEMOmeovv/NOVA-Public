# NOVA Platform Architecture

NOVA는 특정 Raspberry Pi 또는 특정 사용자의 PC에 종속된 프로그램이 아니라
여러 운영체제에서 같은 Agent Core를 실행하고 플랫폼별 기능을 Adapter로 제공하는
크로스플랫폼 AI Agent를 목표로 한다.

## Product Layers

```text
NOVA
├─ Agent Core
│  ├─ Conversation / Context
│  ├─ Memory
│  ├─ Scheduler
│  ├─ Skills / Tools
│  ├─ LLM Provider
│  └─ API
│
├─ Platform Adapter
│  ├─ Windows
│  ├─ Linux
│  └─ macOS
│
├─ Interfaces
│  ├─ Web
│  ├─ Desktop UI / Avatar / Pet
│  └─ Mobile
│     ├─ Android
│     └─ iOS / iPadOS
│
└─ Packaging
   ├─ windows-x64
   ├─ linux-x64
   ├─ linux-arm64
   └─ macos-universal
```

## Agent Core

가능한 한 OS에 독립적으로 유지한다.

- 대화 처리
- 기억
- 스케줄러
- Skill routing
- 외부 API
- LLM Provider
- LUCID 연동
- 인증 및 API

현재 Python/FastAPI 구현이 이 계층의 기준이다.

## Platform Adapter

운영체제에 따라 구현이 다른 기능만 분리한다.

### Windows

- 종료 / 재시작 / 잠금
- Windows Service / Scheduled Task
- Apollo / Moonlight 연동
- 데스크톱 알림 및 향후 Desktop Pet

### Linux

- systemd
- 서버/홈 노드 실행
- Raspberry Pi 하드웨어 상태
- Linux 데스크톱 제어 확장

### macOS

- launchd
- 잠금/종료 등 macOS 시스템 액션
- 메뉴바/데스크톱 인터페이스 확장

## Interfaces

Web UI는 Core가 제공하는 기본 관리 인터페이스다.

향후 Desktop UI는 다음 기능을 담당할 수 있다.

- 시스템 트레이 / 메뉴바
- NOVA Avatar
- Desktop Pet
- 알림
- 음성 입력 / TTS
- Core 상태 표시

Mobile Client는 원격 NOVA Core에 연결하는 Companion Client로 유지한다.

## Deployment Modes

### Home Node

```text
Linux ARM64 / Linux x64
→ NOVA Core 상시 실행
→ Windows/macOS/Android/iOS에서 연결
```

현재 Raspberry Pi 구성이 이 모드다.

NOVA Core와 NOVA Mobile의 **기준 개발 작업본도 Raspberry Pi `~/NOVA`** 로 유지한다. Windows `Windows target`은 Windows 전용 실행/검증이 필요한 경우의 대상 노드이며 기본 소스 편집 위치가 아니다. Android 컴파일 검증은 Pi의 ARM64 호스트 제약을 피해 GitHub Actions Linux x64 runner에 위임한다.

### Desktop Agent

```text
Windows 또는 macOS
→ NOVA Core + Platform Adapter
→ Desktop UI / Avatar
```

### Remote Companion

```text
Android / iOS / iPadOS
→ 원격 NOVA Core에 보안 연결
```

## Build Identity

제품 버전은 공통이며 빌드 번호만 플랫폼별로 관리한다.

예:

```text
NOVA 0.2.0-beta.1
Windows x64      build 12
Linux ARM64      build 17
macOS Universal  build 8
Android          build 4
iOS/iPadOS       build 5
```

플랫폼 패키지가 제품 버전과 다른 독립적인 의미 버전을 갖지 않도록 한다.


## Public Distribution Security Requirement

현재 모바일 Beta는 기기 전용 mTLS identity를 빌드 시 앱에 포함한다.
개인 배포에서는 강한 접근 제어를 제공하지만 공개 배포 모델로는 적합하지 않다.

공개 배포 전에는 다음 구조로 전환한다.

```text
공용 NOVA Client 설치
→ 사용자의 NOVA Core에 Enrollment 요청
→ 사용자 승인
→ 기기별 client identity 발급
→ Android Keystore / Apple Keychain에 저장
→ 이후 mTLS 연결
```

목표:

- APK/IPA/데스크톱 설치 파일에 개인 인증서 미포함
- 사용자마다 동일한 공식 Client binary 사용
- 기기 폐기 시 서버에서 해당 identity만 revoke
- 앱 업데이트와 기기 identity 수명주기 분리

현재 build-time identity 방식은 Private Beta 단계의 임시 구현으로 취급한다.


## Pre-Stable Identifier Note

현재 Android/iOS Application ID는 기존 Private Beta 앱의 업데이트 연속성을 위해
`com.nemomeovv.nova`를 유지한다.

공개 배포 전에는 공식 프로젝트 도메인/조직 식별자를 확정한 뒤 Bundle/Application ID를
최종 결정한다. 이 변경은 기존 앱과 별도 설치로 인식될 수 있으므로 Stable 이전에 한 번만
수행하는 것을 원칙으로 한다.

## Android Native Actuator / ATLAS Integration (2026-10-12)

NOVA Android APK adds a native control plugin and AccessibilityService, separate from the NOVA Agent Core. The native Android ON/OFF switch is stored on the phone and is OFF by default. Access via NOVA Web remains authenticated; remote commands require a second on-device approval and support only Home/Back at this checkpoint.

ARTEMIS is a host-side Python/ADB/VLM agent with an Android Accessibility Helper. The native NOVA actuator is a **first step toward an ARTEMIS-compatible executor**, not a complete ARTEMIS port. On-device vision/planning, background job execution and iOS-specific automation are pending.

The server uses a transient job queue and device-local random credentials for each Android installation. It does not collect screen content in this phase. Build 4 is an unverified source checkpoint until actual Android Gradle compilation, signed APK assembly and hardware validation.

## ATLAS External Connections Web Boundary (2026-10-12)

NOVA provides three authenticated product views with a shared owner session:

- `/` — NOVA Agent, main dashboard, product device registration
- `/lucid` — LUCID knowledge/memory workspace
- `/atlas` — ATLAS connection and execution administration

The ATLAS view owns API/AI provider credential configuration UX, Windows Worker status, Android native actuator controls, and a capability catalog. The API administration namespace is now `/api/atlas/connections/*`; `/api/api-keys/*` remains a backward-compatible API during transition. `catalog` and `overview` endpoints report researched, planned, and configured features separately.

**IMPORTANT:** UI and HTTP routing migration is complete, but the credentials and provider implementations still live in NOVA's legacy `.secrets` store and skills. Migrating physical execution/secret ownership to the independent ATLAS repository requires Pi GitHub credentials, explicit migration and rollback testing. Do not copy private secrets into Git or break existing NOVA skills.

Android accessibility ON/OFF remains a device-local NOVA APK native concern, while ATLAS is responsible for the remote execution policy and management UI. LUCID retains all personal memory originals.

## OpenMausBot MCP connection staging (2026-10-12)

- ATLAS web > Tools & MCP > OpenMausBot connection setup. The implementation is currently hosted in the NOVA compatibility gateway.
- The NOVA /api/atlas/mausbot endpoints configure an owner-only credential and probe fixed loopback health endpoints: 127.0.0.1 ports 8799, 18799, 28799.
- Official OpenMausBot MCP transport is stdio. It runs via pnpm from a source checkout, with a paired session credential for modifying operations.
- The MCP process, bot commands and task delegation are NOT started by this implementation. Only a read-only GET /api/health probe is present.
- Secrets live in NOVA/.secrets/atlas_mausbot.json with owner-only file permissions, and are not echoed to the browser.
- No external URLs or arbitrary shell commands can be configured in this stage.
- On a separate later step, the adapter will be migrated into the independent ATLAS repository after GitHub access is configured.
