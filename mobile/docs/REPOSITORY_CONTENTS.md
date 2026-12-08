# NOVA Mobile Repository Contents

모바일 개발에 필요한 재현 가능한 소스와 문서는 NOVA 저장소의 `mobile/` 아래에서 함께 관리합니다.

## Git에 포함되는 항목

### 공통

- `README.md`
- `docs/`
- `package.json`
- `package-lock.json`
- `www/`
- `config/mobile.example.json`
- `scripts/`

### Android

- Gradle 프로젝트
- AndroidManifest
- Java 소스
- 앱 리소스
- App Icon / Splash
- Gradle Wrapper
- 네트워크/파일 provider 설정

### iOS / iPadOS

- Xcode project
- Swift 소스
- Info.plist
- Assets
- Storyboard
- Capacitor SPM 설정

## Git에 넣지 않는 항목

다음은 소스가 아니라 개인 인스턴스·보안 정보·재생성 가능한 빌드 산출물입니다.

- `secure/`
- `config/mobile.local.json`
- 생성된 `capacitor.config.json`
- mTLS `.p12`
- Android signing keystore
- deploy token
- `node_modules/`
- Android SDK
- Gradle build output
- Xcode DerivedData
- APK / IPA / DMG 등 최종 산출물

## 생성 파일

Capacitor가 생성하는 아래 파일은 빌드 시 재생성할 수 있으므로 원본 소스로 취급하지 않습니다.

예:

- `android/app/src/main/assets/capacitor.config.json`
- Capacitor plugin metadata
- generated web assets
- iOS generated Capacitor config
- Cordova compatibility generated files

빌드 준비 명령:

```bash
cd mobile
npm install
npm run configure
npm run sync
```

## 기준

원본 모바일 개발 폴더에서 사용하던 재현 가능한 코드·스크립트·리소스는
`NOVA/mobile`에 통합합니다.

비밀키, 인증서, 개인 서버 주소, SDK 캐시, 빌드 결과는 저장소에 넣지 않습니다.
