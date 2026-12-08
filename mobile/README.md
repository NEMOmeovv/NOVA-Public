# NOVA Mobile

NOVA Agent Core에 연결하는 Android / iOS / iPadOS Companion Client입니다.

모바일 앱은 별도의 Agent Core를 포함하지 않고, 사용자가 운영하는 NOVA Core의 Web UI와 API에 보안 연결합니다.

## Versioning

제품 버전은 저장소 루트의 `release/manifest.json`을 기준으로 합니다.

```text
NOVA 0.2.0-beta.1
Android build 3
iOS/iPadOS build 5
```

`scripts/sync-version.mjs`가 Android/iOS 네이티브 버전을 제품 버전에 맞춥니다.

## Local Build Configuration

실제 NOVA 서버 주소는 Git에 저장하지 않습니다.

```text
config/mobile.example.json
→ config/mobile.local.json
```

예:

```json
{
  "server_url": "https://nova.example.com:8443",
  "deploy_url": "http://NOVA_SERVER_LAN_IP:8766/api/app-builds/deploy/android"
}
```

또는 환경변수로 설정할 수 있습니다.

- `NOVA_MOBILE_SERVER_URL`
- `NOVA_MOBILE_DEPLOY_URL`
- `NOVA_MOBILE_CONFIG`

설정 생성:

```bash
npm run configure
```

이 명령은 제품 버전도 함께 동기화하고 `capacitor.config.json`을 로컬에서 생성합니다.

## mTLS Device Identity

실제 앱용 인증서는 저장소에 포함하지 않습니다.

로컬 전용:

```text
secure/android_client.p12
secure/ios_client.p12
```

네이티브 프로젝트에 주입:

```bash
npm run certs:android
npm run certs:ios
```

Android/iOS 네이티브 코드는 서버 호스트를 하드코딩하지 않고 생성된 Capacitor 설정에서 읽습니다.

## Android

### 기본 개발 위치

소스 작업의 기준점은 Raspberry Pi의 `~/NOVA`이다. Android 네이티브 코드도 이 저장소에서 직접 수정하며, Windows PC에 복사해서 편집하는 흐름을 기본으로 사용하지 않는다.

Raspberry Pi는 ARM64이므로 Android 공식 호스트 빌드 도구와의 호환성 문제를 피하기 위해 **컴파일 검증은 GitHub Actions Linux x64 runner**에서 수행한다. 이 CI APK는 placeholder mTLS identity를 사용하므로 설치용 배포본이 아니라 컴파일 검증용이다.

동기화:

```bash
npm run android:sync
```

Release 빌드:

```powershell
npm run android:release
```

정식 내부 배포:

```powershell
npm run android:publish
```

`android:publish`는 NOVA 제품 버전을 임의로 변경하지 않습니다.
루트 `release/manifest.json`의 Android build 번호만 증가시킨 뒤 빌드·배포합니다.

### Android CI Build

워크플로:

```text
.github/workflows/android-build.yml
```

검증 흐름:

```text
Raspberry Pi 기준 작업본
→ Git commit / push
→ GitHub Actions Linux x64
→ Node + JDK 21 + Android SDK 36
→ Capacitor sync
→ Gradle assembleDebug
→ 1일 보존 validation APK artifact
```

CI에서는 실제 `secure/android_client.p12`나 Android signing key를 사용하지 않는다. `scripts/build-android-ci.sh`가 빌드 시점에 하루짜리 placeholder PKCS#12 identity를 생성하므로 **CI artifact는 실제 NOVA 서버의 mTLS를 통과하지 못한다.**

실제 휴대폰에 설치할 내부 배포본은 동일한 소스에서 실제 기기 identity와 기존 signing key를 사용해 서명해야 한다.

## iOS / iPadOS

동기화:

```bash
npm run ios:sync
npm run certs:ios
```

iOS 네이티브 빌드와 Apple 코드 서명은 macOS + Xcode 환경이 필요합니다.

개인키와 앱용 mTLS 인증서는 공개 저장소/CI 산출물에 포함하지 않는 것을 기본 원칙으로 합니다.

## 관련 문서

- `docs/PRIVATE_BETA_WORKFLOW.md` — 기존 NOVA-Mobile 개발/빌드/배포 절차 보존
- `docs/REPOSITORY_CONTENTS.md` — 모바일 저장소 포함/제외 파일 기준

## Android 제어 / ARTEMIS 연동 1단계

현재 Android 앱에는 NOVA-native `AccessibilityService` 기반 안전 실행 계층이 추가되어 있다.

- 앱 내부 Android 제어 ON/OFF
- Android 시스템 접근성 권한 확인
- 서버 heartbeat / 짧은 작업 큐
- 웹 대시보드에서 대상 기기와 HOME/BACK 요청
- 실제 실행 전 휴대폰 사용자 확인
- 임의 탭, 텍스트 입력, 쉘, 스크린샷은 현재 차단

이 단계는 ARTEMIS 전체 런타임을 APK에 내장한 것이 아니라, 이후 자연어/비전 판단 계층이 사용할 최소 제어 인터페이스를 먼저 구축한 것이다.

## Security

다음 파일은 Git에 포함하지 않습니다.

- mTLS private identity
- Android signing key
- iOS signing certificate/profile
- deploy token
- 실제 NOVA server URL
- build output
- local Android SDK
- node_modules


## iOS / iPadOS CI Build

이 프로젝트 저장소의 GitHub Actions에서 macOS/Xcode를 사용해
unsigned iOS/iPadOS IPA를 컴파일할 수 있습니다.

워크플로:

```text
.github/workflows/ios-build.yml
```

빌드 흐름:

```text
NOVA/release/manifest.json
→ mobile 버전 동기화
→ mobile server 설정 생성
→ Capacitor iOS sync
→ Xcode Release device build
→ unsigned IPA 생성
→ GitHub Actions artifact 업로드
```

GitHub에는 실제 `ios_client.p12`를 올리지 않습니다.
CI에서는 빈 placeholder identity만 넣어 **컴파일 가능 여부를 검증**합니다.

실제 기기에 설치할 빌드는 artifact를 내려받은 뒤 로컬에서 실제 mTLS identity를
주입하고 Apple 코드 서명을 수행해야 합니다.

GitHub Actions에서 사용하는 실제 서버 주소는 저장소 코드가 아니라
Repository Variable `NOVA_MOBILE_SERVER_URL`로 설정합니다.

로컬 macOS에서 같은 unsigned 빌드를 만들려면:

```bash
cd mobile
npm ci
npm run ios:unsigned
```

로컬 `secure/ios_client.p12`가 있으면 빌드된 App에 실제 identity가 포함됩니다.

## Android Native Control — Build 4 (implementation checkpoint)

Android NOVA APK contains a native AccessibilityService actuator interface:

- `NovaControlService.java`: system-approved AccessibilityService. Starts disabled.
- `NovaAndroidControlPlugin.java`: Capacitor plugin exposed to the NOVA Web UI, stores a device-local ON/OFF switch.
- `AndroidManifest.xml`, `res/xml/nova_control_accessibility.xml`: accessibility permission declaration.
- NOVA Web UI has an **Android 제어** tab: local ON/OFF (APK only) and remote job requests.
- Remote action flow: authenticated NOVA website → queued action → active NOVA APK polls → device owner confirms each job → native safe action → result.
- Scope: only `home` / `back` for first iteration. No screenshots, text typing, coordinate tapping, or arbitrary remote scripts.
- `ATLAS` host architecture remains separate; this is a native Android actuator foundation and **not** a packaged ARTEMIS Python/ADB/LLM runtime.

**Android OS requirement:** enable the NOVA Accessibility service explicitly in Android settings. Android may require enabling restricted settings for sideloaded apps. NOVA's in-app switch must also be on. Turning it off blocks actions.

**Runtime limitation:** The current WebView bridge polls while the NOVA APK is open in the foreground. It is not an always-on background phone controller.

**Build status:** Android source prepared with manifest build number **4**. This has passed Python queue/API regression tests, JS syntax checks and XML parsing; it has **not** been compiled into a verified installable APK or tested on a physical phone yet. Source-only GitHub Actions `android-build-check.yml` intentionally uses a nonfunctional certificate placeholder. Any CI APK from that workflow cannot authenticate to the private NOVA instance. The installable APK requires a real device mTLS identity and appropriate signing.
