# NOVA Mobile Private Beta Workflow

이 문서는 NOVA Mobile을 별도 폴더에서 개발하던 시기의 실제 빌드·배포 절차를
NOVA 통합 저장소 기준으로 정리해 보존한 문서입니다.

현재 모바일 소스 위치:

```text
NOVA/mobile/
```

## 구조

- NOVA Core의 기존 Web UI를 Android/iOS WebView에서 표시
- 외부 접근: HTTPS + mTLS
- Android/iOS 앱별 PKCS#12 client identity 사용
- FastAPI 로그인/세션 재사용
- 앱 설치 후 OS에 인증서를 별도로 설치할 필요 없음

현재 Private Beta에서는 앱별 mTLS identity를 빌드에 포함합니다.
공개 배포 전에는 enrollment 기반 기기 인증 방식으로 전환하는 것을 목표로 합니다.

## 보안

- Android와 iOS 앱 identity는 서로 분리
- 앱 또는 기기 폐기 시 해당 client identity만 revoke 가능
- 브라우저용 기기 인증서와 앱 인증서는 별도 관리
- APK/IPA에는 Private Beta 단계에서 mTLS 개인키가 포함되므로 공개 파일로 취급하지 않음

다음 파일은 Git에서 제외합니다.

```text
mobile/secure/
mobile/android/app/src/main/res/raw/*.p12
mobile/android/app/src/main/assets/secure/*.p12
mobile/ios/App/App/*.p12
```

## 초기 준비

```powershell
cd mobile
npm install
npm run configure
```

실제 서버 주소는 다음 로컬 설정에 둡니다.

```text
mobile/config/mobile.local.json
```

Git에는 예시만 저장합니다.

```text
mobile/config/mobile.example.json
```

## Android

동기화:

```powershell
npm run android:sync
npm run certs:android
```

Debug 빌드:

```powershell
npm run android:build
```

Release 빌드:

```powershell
npm run android:release
```

내부 배포:

```powershell
npm run android:publish
```

현재 통합 버전 체계에서는 `android:publish`가 제품 버전을 임의로 변경하지 않습니다.
루트 `release/manifest.json`의 Android build 번호를 증가시켜 빌드·배포합니다.

배포만 다시 실행:

```powershell
npm run android:deploy
```

USB 연결 기기에 설치:

```powershell
npm run android:install
```

Android 서명 관련 로컬 전용 파일:

```text
mobile/secure/android-release.keystore
mobile/secure/android-signing.properties
```

이 키를 잃으면 동일 Application ID의 기존 설치본을 업데이트할 수 없으므로 별도 백업이 필요합니다.

## Android 앱 업데이트

앱은 User-Agent에 버전/build 정보를 전달합니다.

서버의 Android build가 더 높으면 Web UI에 업데이트 배너가 표시됩니다.
현재 앱은 mTLS 연결을 사용해 APK를 내려받고 Android 설치 화면으로 연결할 수 있습니다.

## iOS / iPadOS

동기화:

```powershell
npm run ios:sync
npm run certs:ios
```

Capacitor WKWebView 인증 challenge에서 앱의 PKCS#12 identity를 제출합니다.

실제 iOS/iPadOS 컴파일·서명·IPA 생성에는 macOS + Xcode가 필요합니다.

로컬 전용 identity:

```text
mobile/secure/ios_client.p12
```

## 서버 주소 변경

기존에는 `capacitor.config.json`을 직접 수정했지만,
현재는 다음 로컬 설정을 변경합니다.

```json
{
  "server_url": "https://nova.example.com:8443",
  "deploy_url": "http://NOVA_SERVER_LAN_IP:8766/api/app-builds/deploy/android"
}
```

그 후:

```powershell
npm run configure
npm run sync
```

를 실행합니다.

## 이전 구조에서 변경된 점

| 이전 | 현재 |
| --- | --- |
| 별도 `NOVA-Mobile` 폴더 | `NOVA/mobile` 통합 |
| 모바일 독립 버전 | NOVA 제품 버전 공유 |
| 서버 URL 하드코딩 | 로컬 build config 주입 |
| Android가 patch 버전 자동 증가 | 플랫폼 build 번호만 증가 |
| 앱 identity build-time 주입 | Private Beta 한정, 공개 배포 전 enrollment로 전환 예정 |
