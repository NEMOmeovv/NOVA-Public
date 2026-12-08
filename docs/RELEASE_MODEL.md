# NOVA Release Model

NOVA는 특정 개인 환경에 종속된 스크립트 모음이 아니라, 여러 운영체제와 기기에서 실행 가능한 AI Agent 제품을 목표로 한다.

## 제품 버전

제품 전체는 하나의 SemVer 계열 버전을 사용한다.

예:

```text
0.2.0-dev.3
0.2.0-beta.1
0.2.0
```

- `dev`: 기능 개발 중
- `beta`: 실사용 테스트 단계
- `stable`: 일반 배포 기준
- Git tag는 `v0.2.0-beta.1` 형식을 사용한다.

## 플랫폼별 빌드

제품 버전은 공유하고 플랫폼별 빌드 번호는 독립적으로 증가시킨다.

```text
NOVA 0.2.0-beta.1

Windows x64       build 12
Linux x64         build 10
Linux ARM64       build 17
macOS Universal   build 8
Android           build 3
iOS / iPadOS      build 3
```

## 배포 아티팩트 이름

```text
NOVA-0.2.0-beta.1-windows-x64.exe
NOVA-0.2.0-beta.1-linux-x64.tar.gz
NOVA-0.2.0-beta.1-linux-arm64.tar.gz
NOVA-0.2.0-beta.1-macos-universal.dmg
NOVA-0.2.0-beta.1-android.apk
NOVA-0.2.0-beta.1-ios.ipa
```

## Product Code와 Instance Config 분리

Git에 포함:
- Agent Core
- Web UI
- 플랫폼 어댑터
- 설치/빌드 스크립트
- 예시 설정
- 문서
- 공개 스키마

Git에 포함하지 않음:
- API Key
- 로그인 정보
- 개인 IP 및 호스트 설정
- 기기별 인증서/개인키
- SQLite 데이터베이스
- 개인 기억 데이터
- 로그
- 빌드 산출물

## 플랫폼 목표

| Target | 상태 | 방향 |
| --- | --- | --- |
| Linux ARM64 | 지원 중 | Raspberry Pi 서버/Agent Core |
| Linux x64 | 계획 | 일반 Linux 서버/데스크톱 |
| Windows x64 | 계획 | Agent + Desktop Client |
| macOS Universal | 계획 | Apple Silicon + Intel |
| Android | Beta | Capacitor 모바일 클라이언트 |
| iOS/iPadOS | 개발 중 | Capacitor 모바일 클라이언트 |

## 장기 구조

```text
NOVA Core
  ├─ Platform Adapter: Windows
  ├─ Platform Adapter: Linux
  ├─ Platform Adapter: macOS
  └─ Client: Android / iOS
```

Wake-on-LAN, 종료, 잠금, 서비스 제어처럼 OS별 구현이 필요한 기능은 Platform Adapter에 둔다.
