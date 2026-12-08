# NOVA Web 구조

FastAPI에 전통적인 MVC 개념을 적용해 역할별로 분리한 구조입니다.

## 수정할 때 어디를 보면 되는가

- 화면 HTML 구조: `web/templates/`
- 색상/레이아웃: `web/static/css/`
- 버튼/화면 동작: `web/static/js/`
- URL/API 처리: `controllers/`
- API 요청 데이터 형태: `models/schemas.py`
- 채팅 처리 흐름: `services/chat_service.py`
- 장기 작업 런타임: `tasks/`, `services/task_service.py`, `controllers/task_controller.py`
- Browser execution: independent ECHO project; NOVA keeps only future connector/task integration
- 앱 시작/Controller 연결: `main.py`

## MVC 대응

- Model
  - `models/schemas.py`
  - `account_store.py`
  - `memory_store.py`
  - `scheduler.py`
- View
  - `web/templates/*.html`
  - `web/static/css/*.css`
  - `web/static/js/*.js`
- Controller
  - `controllers/*_controller.py`

## 원칙

Controller에는 HTTP 입출력만 두고 긴 처리 로직은 Service/도메인 모듈에 둡니다.
기존 API URL은 호환성을 위해 유지합니다.
CSS나 JavaScript를 HTML 안에 직접 넣지 않습니다.
새 기능은 가능하면 기능별 Controller를 추가한 뒤 main.py에서 include_router 합니다.

## 외부 API Key

- 웹 UI: `web/templates/index.html`의 `API 설정` 탭
- 브라우저 동작: `web/static/js/api_settings.js`
- API 라우트: `controllers/api_key_controller.py`
- 안전한 파일 저장: `api_key_config.py`
- 실제 키 파일: `.secrets/*_api_key`

웹 API는 키 원문을 반환하지 않고 설정 여부만 반환합니다.
