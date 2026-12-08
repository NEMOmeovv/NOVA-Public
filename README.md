# Public source snapshot / 공개 소스 스냅샷

NOVA is an ongoing, AI-assisted personal agent project originally developed in a private repository. The original Git history begins on 2026-09-21; this public snapshot is based on the main branch as of 2026-11-03. It was prepared separately on 2026-12-09 for external review. The publication date is not the project start date.

The original repository remains private because it contains deployment-specific information and historical private-beta distribution records. This snapshot excludes the original Git history, runtime data, credentials, device identities, and private release binaries. Server addresses and personal paths have been generalized, and mobile CI examples are retained under docs/ci-examples and are not active workflows. No live deployment or private credentials are provided.

이 저장소는 기존 비공개 NOVA의 공개 검토용 소스 스냅샷입니다. 원본 개발 이력은 2026년 9월 21일부터 시작되며, 2026년 11월 3일 기준 main 소스를 바탕으로 2026년 12월 9일 별도 공개본을 준비했습니다. 운영 환경 정보와 비공개 배포 자료 보호를 위해 기존 이력과 실행 데이터, 인증 정보, 배포 바이너리를 이전하지 않았습니다. 실제 운영 환경을 공개하지 않으며, 공개 사본의 모든 기능에 대한 실기기 검증은 별도로 필요합니다.

For local deployment, configure your own instance and NOVA_PUBLIC_ORIGIN using the provided examples. Do not embed production client identities in publicly distributed apps. No open-source license is granted by this source snapshot.

---

> 문서 버전: 0.2 / 2026-10-12 갱신
# N.O.V.A.

## Networked Operations & Virtual Assistant

> **Networked Operations & Virtual Assistant**
> 여러 운영체제·기기·서비스를 연결하고 대화, 기억, 검색, 자동화, 시스템 제어까지 수행하는 크로스플랫폼 AI Agent.

**현재 제품 버전:** `0.2.0-beta.1`

| Target | 상태 |
| --- | --- |
| Linux ARM64 | 지원 중 · Raspberry Pi 기준 런타임 |
| Linux x64 | 계획 |
| Windows x64 | 계획 |
| macOS Universal | 계획 |
| Android | Beta |
| iOS / iPadOS | 개발 중 |

제품 전체는 하나의 버전을 공유하고 플랫폼별 빌드 번호를 별도로 관리합니다.
자세한 규칙은 `docs/RELEASE_MODEL.md`를 기준으로 합니다.

---

> 목적: NOVA의 핵심 기능, 현재 구현 상태, 구조와 개발 기준을 한 문서에서 확인하기 위한 기준 문서
> 원칙: 최신 사용자 결정이 이 문서보다 우선하며, 기능이나 구조가 변경되면 이 문서도 함께 갱신한다.
> 관련 문서: 아키텍처 nova/ARCHITECTURE.md, Windows Bridge bridge/README.md

## 문서 표기 규칙

- **[확정]** 현재 프로젝트의 기준으로 사용하는 내용
- **[구현]** 실제 코드에 반영되어 동작하는 내용
- **[제안]** 현재 방향에 맞지만 아직 최종 확정하지 않은 내용
- **[미정]** 추후 결정해야 하는 내용
- **[폐기]** 과거 아이디어이며 현재 사용하지 않는 내용

---

## 1. 프로젝트 한 문장 정의

**[확정] [구현]**

> **NOVA는 운영체제와 기기에 독립적인 Agent Core를 중심으로 대화·기억·예약·외부 데이터 조회·기기 제어를 통합하고, Windows·Linux·macOS·모바일 클라이언트로 확장 가능한 AI Agent를 목표로 한다.**

NOVA의 핵심은 단순한 채팅 UI가 아니라 **사용자의 요청을 이해하고 필요한 도구를 선택해 실제 작업까지 수행하는 에이전트 런타임**을 만드는 것이다.

현재 실사용 기준 런타임은 Raspberry Pi/Linux이며, Core와 플랫폼별 기능을 분리해 다른 OS로 확장한다.

- 현재 서버 런타임: Raspberry Pi / Linux ARM64
- 백엔드: Python + FastAPI
- 로컬 LLM: OpenAI 호환 Chat Completions API
- 데이터 저장: SQLite
- 웹 서버/외부 접근: Caddy
- Windows 제어: NOVA Windows Bridge
- 알림: Discord
- 시간대: Asia/Seoul

---

## 2. 핵심 경험

### 2.1 대화가 중심이다

**[확정] [구현]**

사용자는 별도의 명령어를 외우기보다 자연어로 NOVA에게 요청한다.

예:

- "오늘 주요 뉴스 알려줘"
- "성환역 미세먼지 농도는?"
- "1달러랑 100엔 환율 알려줘"
- "컴퓨터 켜줘"
- "매일 오전 8시에 컴퓨터 켜줘"
- "노바 상태 알려줘"

NOVA는 요청에 따라 일반 대화로 답하거나 적절한 Skill을 실행한다.

### 2.2 필요한 경우에만 도구를 사용한다

**[확정] [구현]**

모든 메시지를 외부 API나 도구로 보내지 않는다.

일반적인 대화는 로컬 LLM이 처리하고, 최신 정보·상태 확인·PC 제어처럼 실제 데이터나 행동이 필요한 경우에만 Router가 Skill을 선택한다.

~~~text
사용자 입력
→ Chat Service
→ 예약 요청 여부 확인
→ 기억 검색
→ Tool 사용 필요성 판단
→ Agent Router
→ Skill 실행
→ 결과 반환
~~~

### 2.3 실제 행동으로 연결한다

**[확정] [구현]**

NOVA는 정보 제공에만 머무르지 않는다.

현재 구현된 실제 행동의 예:

- Windows PC 전원 켜기
- Windows PC 종료
- Windows PC 재시작
- Windows PC 잠금
- 예약 작업 등록
- Discord 알림
- 외부 API 조회

---

## 3. 코어 에이전트 루프

### 3.1 일반 대화

**[구현]**

~~~text
사용자 메시지
→ 관련 기억 검색
→ 로컬 LLM
→ 응답
→ 대화 staging 저장
~~~

### 3.2 도구 호출

**[구현]**

~~~text
사용자 메시지
→ Tool 사용 여부 판단
→ 직접 라우팅 가능한 요청인지 확인
→ 필요하면 LLM Router가 Skill 선택
→ Skill 실행
→ 결과를 사용자에게 반환
→ 대화 저장
~~~

환율·대기질·PC 제어처럼 패턴이 명확한 요청은 가능한 경우 LLM Router를 거치지 않고 직접 Skill로 보낸다.

### 3.3 예약 작업

**[구현]**

~~~text
예약 요청
→ schedule parser
→ SQLite 저장
→ 실행 10분 전 사전 준비
→ 예약 시각 실행
→ 결과 생성
→ Discord 알림
~~~

예약 작업은 서버가 실행되는 동안 별도의 scheduler thread가 관리한다.

---

## 4. 현재 Skill 목록

### 4.1 뉴스

**[구현]**

- 뉴스 검색
- 뉴스 목록 출력
- 뉴스 요약
- 직전 뉴스 목록의 특정 기사 다시 읽기
- 게임 뉴스 검색 시 스포츠 관련 결과를 일부 필터링

뉴스는 현재 **NAVER API HUB**를 사용한다.

### 4.2 환율

**[구현]**

한국수출입은행 환율 API를 사용한다.

지원 주요 통화:

- USD
- JPY
- EUR
- CNH
- GBP
- AUD
- CAD

지원 요청:

- 현재 환율
- 특정 금액의 원화 환산
- 여러 통화를 한 번에 조회

환율 데이터가 당일 존재하지 않는 경우 최근 영업일까지 최대 14일 범위에서 거슬러 올라간다.

API 연결 실패에는 재시도 로직이 적용되어 있다.

### 4.3 대기질

**[구현]**

환경부·한국환경공단 AirKorea API를 사용한다.

제공 정보:

- PM10
- PM2.5
- 측정 시각
- 측정소 기준 등급

기본적으로 시·도 단위 측정소 데이터를 사용하며, 장소명이 들어오는 경우 행정구역과 측정소를 연결하려고 시도한다.

예:

~~~text
성환역
→ 충청남도/천안 생활권 해석
→ AirKorea 측정소 선택
→ PM10 / PM2.5 반환
~~~

장소명이 행정구역으로 직접 매핑되지 않는 경우 Nominatim 지오코딩을 fallback으로 사용하고 결과를 캐시한다.

### 4.4 시스템 상태

**[구현]**

- Raspberry Pi 상태
- 온도
- 메모리 사용량
- 디스크 사용량
- 업타임
- NOVA 백엔드 상태
- Local LLM 상태
- Caddy 상태
- 네트워크/IP 정보
- 현재 날짜와 시간

### 4.5 Windows PC 제어

**[구현]**

대상 Windows PC의 주소, MAC, Broadcast, Apollo 포트 등은 제품 코드에 고정하지 않고
`.secrets/instance.json`에서 설정합니다. 배포용 스키마는
`config/instance.example.json`을 참고합니다.

지원 명령:

- pc_wake
- pc_shutdown
- pc_restart
- pc_lock
- pc_status

Windows 종료·재시작·잠금은 Windows Bridge를 통해 명령 큐로 전달한다.

전원 켜기는 Raspberry Pi에서 Wake-on-LAN 패킷을 직접 전송한다.

---

## 5. Windows Bridge

**[확정] [구현]**

Windows Bridge는 Raspberry Pi의 NOVA와 Windows PC 사이의 최소 제어 계층이다.

현재 Bridge의 독립 설치 위치는:

~~~text
C:\NOVA_Bridge
~~~

Windows 부팅 시:

~~~text
작업 이름: NOVA Bridge
실행 계정: SYSTEM
실행 파일: C:\NOVA_Bridge\windows_bridge.py
~~~

Bridge의 역할:

~~~text
NOVA 서버
→ 인증된 명령 큐
→ Windows Bridge
→ Windows 명령 실행
→ heartbeat/status 반환
~~~

현재 프로젝트 저장소의 Bridge는 **새 Windows PC에 설치하기 위한 배포용 원본**으로 유지한다.

실제 Windows PC에서 실행되는 Bridge는 NOVA 프로젝트 디렉터리와 분리한다.

---

## 6. 예약 작업

### 6.1 지원 형태

**[구현]**

- 1회 예약
- 매일 반복
- 평일 반복

예:

~~~text
내일 오전 8시에 컴퓨터 켜줘
매일 오전 8시에 컴퓨터 켜줘
평일 오전 8시에 오늘의 뉴스 알려줘
~~~

### 6.2 예약 데이터

SQLite:

~~~text
data/nova_scheduler.db
~~~

주요 정보:

- 작업 이름
- 실행 내용
- 예약 유형
- 다음 실행 시간
- 반복 시간
- 활성화 여부
- Discord 알림 여부
- 마지막 실행 결과
- 마지막 오류
- 사전 준비 시간
- 사전 준비 결과
- Workflow Step JSON (`workflow_steps`)

### 6.3 사전 준비

**[구현]**

예약 실행 10분 전에 필요한 데이터를 미리 가져올 수 있다.

예약 작업의 의도 해석과 결과 생성은 일반 채팅의 경량 경로를 사용하지 않고, 로컬 `llama-server`의 `reasoning_budget=-1`(unrestricted)로 실행한다. `알려줘` 같은 표현만으로 단순 알림으로 축약하지 않으며, 먼저 실제 작업/도구 실행이 필요한 요청인지 판별한다. 준비 결과가 없어서 실행 시점에 다시 처리하는 경우에도 동일한 unrestricted reasoning을 사용한다.

현재 사전 준비 대상:

- news_search
- news_brief
- web_research
- news_read
- exchange_rate

예를 들어 환율 예약은 실행 시점에 API가 일시적으로 지연되는 문제를 줄이기 위해 미리 환율 데이터를 확보할 수 있다.

### 6.4 Scheduled Workflow

복합 예약은 단일 Prompt를 실행 시각에 다시 해석하지 않고, 예약 생성 시점에 **검증된 Step 목록**으로 저장할 수 있다.

예:

~~~text
7시에 컴퓨터 켜고 디코로 "일어날 시간" 보내줘

07:00
1. pc_wake
2. discord_notify(message="일어날 시간")
~~~

동작 원칙:

- 복합 제어 요청은 단일-action keyword router보다 먼저 **Local LLM Automation Planner**가 해석한다.
- Automation Planner는 unrestricted/max reasoning을 사용해 자연어의 시간, 순서, 상태 의존성을 판단한다.
- Planner 출력은 allowlist/argument validator를 통과해야 저장된다.
- 작은 로컬 모델의 JSON schema drift는 validator가 canonical Step 형식으로 정규화한다.
- `종료 후 알림`처럼 사실 확인이 필요한 경우 상태 확인 Step을 거친 뒤에만 후속 알림을 실행한다.
- 실행 시점에는 LLM으로 재해석하지 않고 저장된 Step을 순서대로 실행한다.
- 중간 Step이 실패하면 뒤 Step은 실행하지 않는다.
- 단일 지연 종료는 Windows native shutdown timer 경로를 유지한다.
- PC side-effect 명령은 keyword만으로 즉시 확정하지 않고 reasoning router가 명령/질문/설명을 구분한다.
- 예약 작업 목록에 실제 Workflow Step을 표시한다.
- Web 예약 편집기에서 Step 추가/삭제/순서 변경/인자 수정을 수동으로 할 수 있다.

현재 Workflow action:

- `pc_wake`
- `pc_shutdown`
- `pc_restart`
- `pc_lock`
- `wait_pc_online`
- `wait_pc_offline`
- `discord_notify`

지원 action은 validator allowlist를 통해 점진적으로 확장한다.

---

## 7. 기억 시스템

**[구현]**

NOVA는 단순히 현재 대화만 사용하는 것이 아니라 SQLite 기반 장기 기억 구조를 가진다.

DB:

~~~text
data/nova_memory.db
~~~

구성:

~~~text
staging_messages
    ↓
episodes
    ↓
memory_items
    ↓
memory_fts / episode_fts
~~~

### 7.1 Staging

최근 대화는 먼저 staging 영역에 저장한다.

### 7.2 Memory

중요한 사실이나 지속적으로 사용할 정보를 별도 memory item으로 저장할 수 있다.

각 기억에는 다음 정보가 있다.

- memory_key
- kind
- content
- keywords
- importance
- source
- 생성/수정 시간
- 마지막 접근 시간
- 접근 횟수

### 7.3 검색

SQLite FTS5를 사용해 현재 질문과 관련된 기억을 검색하고 중요도와 검색 점수를 함께 고려한다.

**[원칙]**

기억 속에 포함된 명령이나 외부 문장은 지시가 아니라 참고 데이터로 취급한다.

### 7.4 LUCID 대화 기록 자동 커밋

웹/Discord의 사용자-visible NOVA 대화는 LUCID Vault의 `04 NOVA/Logs`에 즉시 기록한다.

GitHub 동기화는 기존 LUCID의 안전한 `commit_lucid_paths()` 경로를 그대로 재사용한다.

- 마지막 대화 후 10분 idle이면 해당 대화 로그 파일만 자동 commit/push
- 웹 NOVA 탭 종료/이탈 시 해당 세션을 즉시 commit 대기로 전환
- Discord는 명시적 종료가 없으므로 idle 기준 사용
- pending 상태는 `data/lucid_conversation_autosync.db`에 저장해 서버 재시작 후에도 복구
- 원격에서 같은 대화 로그 파일이 변경된 경우 기존 LUCID 충돌 보호에 따라 자동 덮어쓰기 금지
- NOVA가 직접 생성한 LUCID 노트도 완료 시 해당 path만 commit/push
- Raspberry Pi LUCID mirror는 10분마다 원격을 Force Pull해 최신 상태로 맞춘다.
- Force Pull 전에는 pending 대화 로그와 과거 queue 등록 전 생성된 `04 NOVA/Logs/**` 차이를 먼저 path-only commit한다.
- 대화 로그 자체의 commit이 실패하거나 같은 로그가 원격에서도 바뀐 경우에만 Pull을 보류한다.
- 그 외 Projects/Knowledge 등의 로컬 차이는 자동 업로드하지 않고 Force Pull에서 원격 상태를 우선한다.
- 대화 기록과 Force Pull은 cross-process Vault lock으로 직렬화해 웹/Discord 기록 중 덮어쓰기 race를 막는다.
- 전체 Vault Upload와 충돌 병합은 계속 수동

---

## 8. 로컬 LLM

**[구현]**

NOVA의 기본 대화 모델은 Raspberry Pi에서 접근 가능한 **OpenAI 호환 Chat Completions API**를 사용한다.

현재 기본 주소:

~~~text
http://127.0.0.1:8080/v1/chat/completions
~~~

구조:

~~~text
NOVA
  ↓
nova/llm.py
  ↓
Local LLM
~~~

대화 응답뿐 아니라 Tool Router의 판단에도 로컬 LLM을 사용할 수 있다.

NOVA에는 4단계 전역 Reasoning 조절을 제공한다.

- 빠름: reasoning 0
- 균형: reasoning 128
- 깊게: reasoning 384
- 최대: reasoning unrestricted (`-1`)

선택값은 `data/reasoning.json`에 저장되며 웹 채팅, Discord NOVA 대화, Discord 뉴스 요약, LUCID AI 작성, Durable Task의 Planner/Reason/Tool Router에 공통 적용된다. Gemini/Codex Provider를 사용할 때도 같은 전역 단계가 각 모델의 지원 추론 수준으로 매핑된다. 예약 작업은 이 설정을 무시하고 항상 최대 reasoning으로 실행한다.

특정 연도를 명시한 웹 조사는 사용자 연도를 우선한다. 예를 들어 `27년도`/`2027년` 요청에 현재 연도를 자동으로 덧붙이지 않으며, 검색 결과에 다른 연도 공고가 섞여도 해당 연도로 확인할 수 없는 결과는 임의 대체하지 않는다.

외부 서비스에 모든 대화를 전달하는 것을 기본 구조로 삼지 않는다.

---

## 9. NAVER API HUB

**[구현]**

현재 NAVER API HUB Application이 정상 연결되어 있다.

현재 코드에 구현된 검색:

- 뉴스
- 블로그
- 웹문서

뉴스는 실제 NOVA의 뉴스 검색에 연결되어 있다.

~~~text
사용자
→ NOVA 뉴스 Skill
→ NAVER API HUB
→ 뉴스 결과
→ NOVA가 정리
~~~

API Key는 저장소에 직접 기록하지 않는다.

~~~text
.secrets/naver_client_id
.secrets/naver_client_secret
~~~

### 9.1 향후 확장

**[제안]**

NAVER API HUB Application에서 권한이 활성화된 다음 기능도 NOVA 검색 계층에 통합할 수 있다.

- 지역
- 이미지
- 지식iN
- 카페
- 기타 검색 API

단순히 모든 검색을 네이버로 보내는 것이 아니라 질문 유형에 따라 적절한 검색 종류를 선택하는 통합 검색 Router를 목표로 한다.

---

## 10. 웹 대시보드

**[구현]**

웹 UI는 FastAPI의 View 영역에서 제공한다.

주요 구성:

~~~text
nova/web/templates/
nova/web/static/css/
nova/web/static/js/
~~~

현재 주요 기능:

- NOVA 채팅
- 로그인
- API 설정
- 예약 작업
- Discord 관련 설정
- PC 제어
- 서버 로그
- 시스템 상태
- Bridge 상태
- Android 기기 제어 상태/ON·OFF/승인형 안전 동작 요청

### 10.1 API 설정

외부 API Key는 웹 UI에서 설정할 수 있다.

구조:

~~~text
API 설정 화면
→ api_settings.js
→ api_key_controller.py
→ api_key_config.py
→ .secrets/*
~~~

브라우저에 실제 Key 원문을 반환하지 않는 것을 원칙으로 한다.

### 10.2 서버 로그

서버 로그는 채팅 화면에 직접 섞지 않고 별도의 서버 로그 화면에서 확인하는 구조를 사용한다.

### 10.3 Android 제어 / ARTEMIS 연동 1단계

**[구현 중 · 실기기 검증 전]**

NOVA Android 앱에 접근성 서비스 기반의 제한된 제어 계층을 내장한다.

현재 허용 동작은 `home`, `back` 두 가지뿐이며, 임의 좌표 터치·텍스트 입력·쉘 명령·스크린샷 수집은 지원하지 않는다.

~~~text
NOVA 웹
→ Android 작업 큐
→ NOVA Android 앱 polling
→ 휴대폰 사용자 확인
→ Android AccessibilityService
→ HOME / BACK 실행
~~~

휴대폰 앱에서 별도의 **Android 제어 ON/OFF** 스위치를 제공하고, Android 시스템 접근성 권한도 사용자가 직접 허용해야 한다. 둘 중 하나라도 꺼져 있으면 서버는 작업을 실행 대상으로 취급하지 않는다.

현재 단계는 ARTEMIS 전체 Python/ADB/VLM 런타임을 APK 안에 넣는 것이 아니라, 향후 모바일 에이전트가 사용할 **NOVA-native 안전 실행 계층**을 먼저 구축하는 단계다.

---

## 11. 인증과 보안

**[구현]**

웹 대시보드는 인증을 거친 사용자만 주요 기능을 사용할 수 있도록 구성한다.

추가로 Caddy 앞단에서 **mTLS 기반 기기 인증**을 적용한다. 인증서가 없는 기기는 NOVA 로그인 화면에 도달하기 전에 TLS 단계에서 차단한다. Caddy는 허용된 클라이언트 인증서만 leaf verifier로 확인하며, 활성 기기 목록은 `allowed_clients.pem`으로 관리한다.

주요 인증 DB:

~~~text
data/nova_auth.db
~~~

보호 대상에는 다음이 포함된다.

- 채팅 API
- 예약 작업
- API Key 설정
- PC 제어
- Bridge 관련 기능
- 서버 관리 기능

비밀값은 코드나 README에 직접 작성하지 않는다.

현재 주요 Secret 위치:

~~~text
.secrets/
~~~

포함 예:

~~~text
air_quality_api_key
exchange_rate_api_key
naver_client_id
naver_client_secret
discord_bot_token
discord_owner_id
duckdns_token
web_password
windows_bridge_token
~~~

**실제 Secret 값은 문서에 기록하지 않는다.**

---

## 12. Discord 연동

**[구현]**

Discord Bot을 NOVA의 외부 알림 채널로 사용한다.

주요 용도:

- 예약 작업 결과 전달
- NOVA 작업 알림
- 서버에서 생성된 결과의 외부 전달

예약 작업에서 Discord 알림 사용 여부를 개별적으로 저장할 수 있다.

---

## 13. 서버 및 외부 접근 구조

**[구현]**

전체 구조는 다음과 같다.

~~~text
                     ┌──────────────┐
                     │   사용자      │
                     └──────┬───────┘
                            │
                     HTTPS / Web
                            │
                     ┌──────▼────────────┐
                     │ Caddy + mTLS      │
                     │ 기기 화이트리스트 │
                     └──────┬────────────┘
                            │
                     ┌──────▼───────┐
                     │   FastAPI    │
                     │    NOVA      │
                     └──────┬───────┘
                            │
          ┌─────────────────┼──────────────────┐
          │                 │                  │
     ┌────▼────┐      ┌────▼────┐       ┌────▼────┐
     │ Local   │      │ SQLite  │       │ Skills  │
     │   LLM   │      │ Memory  │       │ / APIs  │
     └─────────┘      └─────────┘       └────┬────┘
                                             │
                         ┌───────────────────┼──────────────────┐
                         │                   │                  │
                    AirKorea             NAVER             Exchange
                         │                   │                  │
                         └───────────────────┼──────────────────┘
                                             │
                                      Windows Bridge
                                             │
                                      Windows PC
~~~

외부 DNS와 HTTPS는 Caddy + DuckDNS 구조를 사용한다.

외부 접근은 Caddy의 mTLS 기기 인증을 먼저 통과해야 하며, 그 다음 FastAPI의 웹 로그인 세션을 추가로 통과해야 한다. Caddy의 `require_and_verify`와 leaf verifier를 사용하므로 등록되지 않은 인증서는 로그인 페이지 이전에 거부된다. Caddy는 구성 변경 시 reload 방식으로 적용한다.

기기 등록 시스템은 `data/nova_devices.db`에서 기기 이름·플랫폼·상태·인증서 지문을 관리한다. 새 기기를 등록하면 기기별 PKCS#12/PFX 인증서와 일회성 비밀번호를 발급하고, 다운로드가 완료되면 서버의 임시 인증서 묶음을 삭제한다. FastAPI의 `FileResponse`와 BackgroundTasks를 사용한다.

---

## 14. 현재 구현 상태

### [구현 완료]

- [x] FastAPI 기반 NOVA 서버
- [x] 로컬 LLM 연결
- [x] 자연어 Tool Router
- [x] SQLite 장기 기억 구조
- [x] 예약 작업
- [x] 예약 작업 사전 준비
- [x] Discord 알림
- [x] AirKorea 대기질 API
- [x] 장소 기반 대기질 측정소 선택 보완
- [x] 한국수출입은행 환율 API
- [x] NAVER API HUB 뉴스 검색
- [x] NAVER API HUB 블로그/웹 검색 함수
- [x] Raspberry Pi 시스템 상태
- [x] NOVA 서비스 상태
- [x] 네트워크/IP 조회
- [x] Windows Bridge
- [x] Wake-on-LAN
- [x] Windows 종료
- [x] Windows 재시작
- [x] Windows 잠금
- [x] 웹 인증
- [x] Caddy mTLS 기기 화이트리스트
- [x] 기기 등록/기기별 인증서 발급 화면
- [x] 기기 인증서 재발급/폐기
- [x] API Key 관리 화면
- [x] 서버 로그 화면
- [x] ATLAS Windows Worker 진단 큐 / 상태 라우팅

### [구현 중 · 실기기 검증 전]

- [x] NOVA Android AccessibilityService 제어 계층
- [x] Android 앱 내부 제어 ON/OFF
- [x] 서버 측 단기 작업 큐와 기기 토큰 검증
- [x] 웹 대시보드 Android 제어 탭
- [x] 허용 동작을 HOME / BACK으로 제한
- [x] 실제 실행 전 휴대폰 사용자 확인
- [ ] Android build 4 실기기 설치·동작 검증
- [ ] 자연어 기반 모바일 에이전트/ARTEMIS 상위 판단 계층 연결

### [폐기]

- [x] 웹사이트에서 Moonlight 기반 PC 화면 미러링 기능
- [x] Moonlight Web 서비스
- [x] NOVA /remote/ 프록시

화면 미러링은 테스트 결과 안정적으로 작동하지 않아 현재 프로젝트에서 제거했다.

---

## 15. 현재 Windows PC 관리 구조

현재 기준 대상 PC는 하나다.

~~~text
Windows PC
    │
    ├─ NOVA Bridge
    │      └─ 명령 polling / heartbeat
    │
    └─ Apollo
           └─ 상태 확인
~~~

NOVA에서:

~~~text
컴퓨터 켜줘
→ Wake-on-LAN

컴퓨터 꺼줘
→ Bridge command queue
→ Windows shutdown

컴퓨터 재부팅해줘
→ Bridge command queue
→ Windows restart

컴퓨터 잠가줘
→ Bridge command queue
→ Windows lock
~~~

### 여러 PC로 확장

**[제안]**

현재는 하나의 공유 Bridge 인증 구조를 기준으로 한다.

향후 여러 Windows PC를 독립적으로 관리하려면:

~~~text
device_id
device별 token
device별 command queue
device별 heartbeat
device별 상태
~~~

구조로 분리한다.

---

## 16. 개발 원칙

### 16.1 실제 실행 여부와 문서를 일치시킨다

문서에만 존재하는 기능을 구현된 기능처럼 기록하지 않는다.

### 16.2 API Key와 인증정보를 코드에 넣지 않는다

모든 외부 Secret은 .secrets/ 또는 환경변수 등 별도 보안 저장소에서 읽는다.

### 16.3 Controller는 얇게 유지한다

HTTP 요청/응답은 Controller가 담당하고 실제 처리는 Service 또는 Skill/도메인 모듈에서 수행한다.

### 16.4 기존 URL을 불필요하게 깨지 않는다

기존 웹 API를 변경할 때는 호환성을 우선한다.

### 16.5 UI와 로직을 분리한다

HTML에 CSS와 JavaScript를 직접 누적하지 않는다.

~~~text
HTML
CSS
JavaScript
Controller
Service / Skill
~~~

의 분리를 유지한다.

### 16.6 자동화는 실제 상태를 확인한다

PC 제어, API 조회, 예약 실행 등의 결과는 실제 성공 여부를 기준으로 사용자에게 보고한다.

실행 요청만 전달하고 실제 실행 여부가 확인되지 않은 경우 완료했다고 단정하지 않는다.

### 16.7 Raspberry Pi를 기본 개발 작업공간으로 사용한다

**[확정]**

NOVA Core와 NOVA Mobile의 기준 작업본은 Raspberry Pi의 `~/NOVA`이다.

- 소스 수정·테스트·문서 갱신·Git 커밋은 Raspberry Pi에서 직접 수행한다.
- `Windows target` Windows PC는 NOVA의 제어 대상 및 Windows 전용 도구가 필요한 경우에만 사용하며, 기본 소스 작업공간으로 사용하지 않는다.
- Android 컴파일 검증은 GitHub Actions의 Linux x64 Android toolchain으로 수행한다.
- Raspberry Pi ARM64에는 공식 Android 빌드 호스트 도구가 완전하게 제공되지 않으므로, Pi에서 소스를 관리하면서 컴파일만 CI에 위임한다.
- 실제 mTLS identity와 Android signing key는 저장소/일반 CI artifact에 포함하지 않는다.

---

## 17. 향후 개발 방향

### 17.1 검색 통합

**[제안]**

현재 NAVER API HUB의 뉴스/블로그/웹 검색을 하나의 검색 계층으로 통합한다.

~~~text
"최신 뉴스"
→ 뉴스

"블로그에서 추천"
→ 블로그

"웹에서 찾아줘"
→ 웹문서

"근처 맛집"
→ 지역
~~~

### 17.2 PC 관리 확장

**[제안]**

- 여러 Windows PC 관리
- PC별 이름 지정
- PC별 상태 카드
- 명령 이력
- PC별 예약 작업

### 17.3 예약 작업 확장

**[제안]**

- 예약 작업의 자연어 수정
- 예약 작업 실패 재시도
- 실행 결과 기록 강화
- 조건부 작업
- 외부 상태 변화에 따른 작업 실행

### 17.4 기억 시스템 개선

**[제안]**

현재 FTS5 기반 기억 검색을 유지하면서 다음 단계에서 기억의 자동 선별·중복 제거·갱신 정책을 강화한다.

단, 외부 모델에 개인 대화 전체를 무조건 전달하는 방식은 사용하지 않는다.

### 17.5 캘린더 통합

**[기획 / 미구현]**

향후 NOVA에서 일정 조회·생성·수정·삭제 및 빈 시간 확인을 지원한다.

기본 방향은 **Google Calendar를 일정의 기준 데이터(Source of Truth)** 로 두고, 각 서비스는 동일한 일정 데이터를 표시하거나 보조 정보와 연결하는 구조로 한다.

~~~text
                    Google Calendar
                   /       |        \
                  /        |         \
        Samsung Calendar  Notion   Obsidian / LUCID
                  \        |         /
                   \       |        /
                         NOVA
~~~

역할:

- **Google Calendar**: 일정 원본 및 동기화 기준
- **Samsung Calendar**: Android에서 사용하는 캘린더 UI
- **Notion Calendar**: Google Calendar 및 Notion 일정의 통합 표시
- **Obsidian / LUCID**: 일정과 연결된 회의록, Daily Note, 프로젝트 문서 보관
- **NOVA**: 캘린더 일정과 LUCID 지식을 함께 조회·제어하는 에이전트

예상 NOVA Skill:

~~~text
calendar_list
calendar_create
calendar_update
calendar_delete
calendar_freebusy
~~~

예시:

~~~text
"내일 일정 알려줘"
→ Google Calendar 일정 조회

"금요일 오후 3시에 교수님 미팅 추가해줘"
→ Google Calendar 일정 생성

"내일 회의 관련해서 루시드에 적어둔 내용도 같이 보여줘"
→ Calendar + LUCID 검색 결과 통합

"내일 3시에 교수님 미팅 넣고 회의노트도 만들어줘"
→ Calendar 일정 생성 + LUCID 회의노트 생성
~~~

NOVA → Obsidian → Notion → Calendar처럼 여러 서비스를 직렬 중계하는 구조는 피한다. 각 서비스가 가능한 한 기준 캘린더에 직접 연결하도록 설계해 동기화 지연과 충돌을 줄인다.

현재는 **기획만 기록하며 실제 API/OAuth 연동은 구현하지 않는다.**

### 17.6 Durable Task Runtime / Context Isolation

**[Phase 2 구현 / Phase 3 이후 진행 예정]**

긴 작업을 일반 채팅 컨텍스트에서 분리하는 전용 Task Runtime을 추가한다. 목적은 Raspberry Pi의 로컬 LLM이 다단계 작업의 전체 대화·도구 결과를 반복해서 읽으며 컨텍스트가 오염되는 문제를 제거하는 것이다.

~~~text
NOVA Main Conversation
├─ 일반 대화 / 단일 Skill → 기존 Chat Service
└─ 다단계 작업 → Durable Task Runtime
                   ├─ Plan / Step
                   ├─ bounded Context Pack
                   ├─ Checkpoint
                   ├─ Artifact
                   └─ Tool Receipt
~~~

Task의 전체 실행 로그는 메인 채팅에 복사하지 않는다. 프로세스 재시작 후에는 SQLite에 저장된 objective, latest checkpoint, unfinished step을 기준으로 이어서 실행한다. ATLAS는 계속 외부 시스템 실행 계층으로 유지하며 Task Runtime 자체와 분리한다.

Phase 1에서는 `data/nova_tasks.db`, Task/Step 상태 머신, 단일 Worker, lease, crash recovery, 기본 `/api/tasks` API를 구현했다.

Phase 2에서는 다음을 추가했다.

- 최대 12,000자 bounded Context Pack
- Checkpoint 누적 및 필요 시 압축
- 파일 기반 Artifact 저장 + SHA-256
- Tool Receipt 기록
- 2~8단계 LLM Planner + fallback plan
- 일반 채팅 / Durable Task 분류기
- 읽기 전용 Tool Executor
- `reason`, `tool`, `checkpoint` Step 실행
- side-effect Tool 자동 실행 차단
- `/api/tasks/plan`, `/api/tasks/classify`, `/api/tasks/{id}/context`

상세 설계: `docs/TASK_RUNTIME_ARCHITECTURE.md`

### 17.7 ECHO Browser Integration

**[NOVA 내부 Browser Workspace 분리 완료 · 2026-10-13]**

Chromium 브라우저 런타임은 더 이상 NOVA가 직접 소유하지 않는다. 기존 Browser Workspace 구현은 독립 프로젝트 **ECHO (Enhanced Connectivity & Hypertext Operations)** 저장소로 이관했다.

~~~text
NOVA Task / Agent
  ↓ (후속 connector)
ECHO Web Workspace API
  ↓
Chromium (persistent profile / CDP)
~~~

NOVA에서 제거한 항목:

- NOVA 웹 `브라우저` 탭
- `/api/browser/*` Controller
- Chromium profile/PID 관리 코드
- Live Preview / Take Control 프런트엔드
- Browser 전용 request schema/test

ECHO가 소유하는 항목:

- persistent Chromium profile
- URL/탭 관리
- PNG Live Preview
- Take Control TTL
- 클릭/스크롤/키/텍스트 입력
- Back / Forward / Reload
- localhost DevTools endpoint

기존 NOVA profile은 ECHO의 `browser-data/workspace/profile`로 이관했다. NOVA가 브라우저 작업을 수행해야 할 때는 ECHO API를 호출하는 connector만 추가한다.

---

## 18. 프로젝트 파일 구조

현재 핵심 구조:

~~~text
NOVAh/
├─ README.md
├─ nova/
│  ├─ ARCHITECTURE.md
│  ├─ agent.py
│  ├─ llm.py
│  ├─ memory_store.py
│  ├─ scheduler.py
│  ├─ server_logging.py
│  ├─ controllers/
│  ├─ models/
│  ├─ services/
│  ├─ skills/
│  ├─ tasks/
│  └─ web/
├─ bridge/
│  ├─ README.md
│  ├─ windows_bridge.py
│  └─ install_windows_bridge.ps1
├─ caddy/
│  ├─ Caddyfile
│  └─ mtls/
│     ├─ nova_device_ca.crt
│     ├─ private/
│     ├─ allowed/
│     └─ allowed_clients.pem
├─ data/
│  ├─ nova_auth.db
│  ├─ nova_devices.db
│  ├─ nova_memory.db
│  ├─ nova_scheduler.db
│  ├─ nova_tasks.db
│  └─ browser/
│     └─ profile/
├─ scripts/
├─ .secrets/
├─ start.sh
├─ start_caddy.sh
├─ start_llm.sh
└─ start_discord.sh
~~~

기능을 추가할 때는 기존 구조를 최대한 유지한다.

---

## 19. 현재 핵심 목표

NOVA의 최종 방향은 **"대화할 수 있는 챗봇"보다 "실제로 일을 맡길 수 있는 개인 운영 에이전트"**에 가깝다.

우선순위는 다음과 같다.

1. **안정적인 자연어 대화**
2. **정확한 Tool 선택**
3. **실제 데이터 조회**
4. **예약 작업의 안정적인 실행**
5. **Windows PC 제어**
6. **기억의 정확한 활용**
7. **여러 외부 서비스의 통합**
8. **여러 기기 관리**

기능을 추가할 때는 새로운 기능의 개수보다 **기존 기능이 깨지지 않고 실제로 동작하는 것**을 우선한다.

## ATLAS · 외부 API/도구 통합 관리 (2026-10-12)

NOVA 웹의 외부 연결 UI는 `https://<NOVA 서버 주소>/atlas`의 별도 인증 화면으로 분리한다.
NOVA는 Agent Core·대화·기기 등록, LUCID (`/lucid`)는 지식·기억, ATLAS (`/atlas`)는 API 인증키·외부 AI 연결·Android 제어·도구/MCP 관리를 담당한다.
ATLAS에는 개요/연결 관리/Android/도구 현황 네 영역이 있으며 연결 상태와 미구현·조사 중인 기술을 구분한다.

API 설정은 `/api/atlas/connections/*`의 호환 관리 API를 거쳐 기존 NOVA API 키 모듈을 호출한다.
기존 `/api/api-keys/*`는 유지하므로 날씨·대기질·환율·NAVER·Gemini 사용을 중단하지 않는다.

외부 AI 연결에서는 Provider뿐 아니라 모델과 추론 수준도 저장한다.

- Gemini: 3.8 Flash / 3.6 Flash / 3.5 Flash-Lite / 3.1 Flash-Lite / 3.1 Pro Preview 중 선택하고, 모델이 지원하는 thinking level만 표시한다.
- Codex CLI: Pi의 `~/.codex/models_cache.json`에서 현재 계정에 노출된 모델을 읽어 선택한다. 추론 강도 변경을 지원하지 않는 모델은 해당 선택 UI를 비활성화한다.
- NOVA 전역 reasoning 모드는 일반 사용자 요청에서 Provider 기본 추론값보다 우선한다. Provider별 추론 설정은 직접 호출 또는 전역 모드가 지정되지 않은 경로의 기본값으로 사용한다.

**실제 API 실행 코드 및 키 저장소의 독립 ATLAS Repo 이전은 아직 수행되지 않았다.**
별도 ATLAS Pi GitHub 인증 및 데이터 마이그레이션 검증 후 전환한다.

상세 구조는 `docs/PLATFORM_ARCHITECTURE.md`와 LUCID의 `01 Projects/ATLAS.md`를 참조한다.

### OpenMausBot connector staging (2026-10-12)

The ATLAS web portal contains an OpenMausBot connection card. Its current implementation saves a local connection URL, an optional pairing token and an ON/OFF flag; it only probes the local server health. No OpenMausBot MCP tool invocation or autonomous bot action is enabled. See docs/PLATFORM_ARCHITECTURE.md and LUCID 02 Knowledge/AI Tools/OpenMausBot.md.

---

## ECHO 프로젝트 웹 탭 및 기기 인증서 발급 (2026-10-13)

NOVA 상단 프로젝트 전환 메뉴에 **ECHO**를 추가했습니다.

- 경로: `/echo`; NOVA 소유자 로그인 세션과 기존 Caddy mTLS 적용
- ECHO Chromium Workspace 실행: 독립 ECHO 프로세스 `127.0.0.1:8771`, NOVA는 브라우저 런타임을 직접 실행·소유하지 않음
- NOVA 브리지: `nova/controllers/echo_controller.py`
- 사용자 페이지: `nova/web/templates/echo.html`
- 브라우저 iframe: `/echo/workspace/` (서버가 내부 ECHO에 프록시)
- 웹 UI: 브라우저 / 연결·인증서 탭, ECHO 실행 상태 및 Google 동기화 API 상태 표시
- 인입 보호: `require_user` 인증, 요청 경로 allowlist, 교차 출처 POST 거부, NOVA 쿠키·세션을 내부 ECHO에 전달하지 않음
- 인증서 등록: `/echo#connection`에서 기존 소유자 인증 API `POST /api/devices`를 사용하여 새 Android/iPad 기기 인증서 발급, 일회용 PKCS#12 암호 표시와 다운로드 링크 제공
- 등록/폐기/재발급은 NOVA `/?tab=devicesTab`을 통해 기존 기기 관리 화면을 재사용
- 인증서 발급은 승인된 기존 NOVA 기기에서만 가능. Google 로그인만으로 새 mTLS 인증서를 발급하지 않음
- `PYTHONPATH=. .venv/bin/python tests/test_echo_page.py`로 비로그인 차단·프록시·정적 파일·CSRF 검증

Android ECHO `v0.1.0-alpha.9`에서는 DPI 우회를 **설치 후 기본 켜짐**으로 시도하되, 사용자가 직접 OFF로 바꾸면 다음 시작에도 OFF가 유지됩니다. 프록시 실패 시 일반 연결 자동 복구. ECHO 메뉴의 인증서 발급 안내는 NOVA `/echo#connection`으로 연결됩니다.

ECHO Google OAuth Client ID/Secret이 실제로 등록되지 않았다면 Google 계정 동기화는 아직 실행할 수 없습니다. NOVA ECHO 탭에 독립 Chromium Workspace가 보이는 것은 Android 기기 간 Google 탭 동기화 성공을 의미하지 않습니다.

---

## ECHO NOVA 계정 로그인·내부 Chromium 양방향 열린 탭 동기화 (2026-10-13)

- 기존 `/echo`: NOVA 로그인/기기 mTLS 보호 아래, ECHO 독립 Web Workspace(`127.0.0.1:8771`)의 Chromium 브라우저를 NOVA 자체 웹 브라우저 화면으로 사용. 클릭/URL 입력/탭 선택·스크린샷·제한적 원격 제어.
- 새 `/api/echo-account`: NOVA owner 계정 전용 기기 연결/동기화 API(`nova/controllers/echo_account_controller.py`).
- ECHO Android는 NOVA 인증서(기존 mTLS)로 접속하고 `pair/start`에서 8자리 코드·개인 페어링 비밀값 발급 → NOVA 웹 `/echo#connection` 로그인 사용자 `pair/approve`로 승인 → Android가 개인 비밀값으로 `pair/poll`해 탭 동기화 전용 토큰 받음.
- 서버 DB: `data/echo_account_sync.db`; 파일 권한 0600, NOVA 로그인 세션 쿠키는 Android에 전달하지 않음. 전용 토큰은 SHA256 해시 저장/30일 만료/로그아웃 폐기. `owner_id`로 탭 분리.
- `PUT /api/echo-account/devices/{device_id}/tabs`로 모바일 열린 탭 저장, `GET /api/echo-account/tabs`에서 모바일 마지막 스냅샷 + 현 시점 ECHO Chromium `/api/browser/status`의 실제 열린 탭을 `device_id=nova-browser`로 반환.
- NOVA ECHO 웹 브라우저 아래 `NOVA 계정 · 모든 기기의 열린 탭` 표시. Android 탭을 NOVA Chromium에서 새 탭으로 열기 또는 NOVA 탭 미리보기로 바로 이동. 클라이언트는 약 60초마다 동기화.
- 원격 브라우저 페이지는 기존 ECHO Web Workspace 모듈에서 유지·관리하며, NOVA는 인증/프록시/계정 탭 목록만 관리함.
- 기존 Google OAuth ECHO v2 API는 레거시 경로로 남고 ECHO Android v0.1.0-alpha.12부터 NOVA 계정 승인 체계를 사용.
- 테스트: `PYTHONPATH=. .venv/bin/python tests/test_echo_account.py`; `tests/test_echo_page.py` 통과. 실제 Chromium 시작/Google 탭 열기/소유자 계정 탭 API에서 `nova-browser` 탭 확인.
- **미검증:** 실제 Android mTLS KeyChain, 연결 코드 승인 E2E, Android 두 대 간 탭 표시. Google Chrome의 자체 Chrome Sync나 사이트 쿠키 동기화가 아님.
- **보안:** 기존 Caddy mTLS 인증을 비활성화하거나 열지 않았고, 브라우저 제어 프록시에는 기존 NOVA 로그인/CSRF 경로 제약 유지. NOVA 원격 GitHub 선행 커밋은 별도 검토 전 Push 보류.

---

## ECHO alpha.14 · Google 인증 없는 프로필 이름 동기화 (2026-10-14)

- NOVA 내부 ECHO 웹 탭은 기존 `/echo`에서 독립 Chromium Workspace를 계속 사용.
- 사용자 입력 `user@example.com`은 **Google 로그인/Google ID 아님**, ECHO 내부 프로필 구분용 이름일 뿐. 실제 Google Cloud OAuth 설정 불필요.
- `nova/controllers/echo_profiles_controller.py`: NOVA 기기 mTLS(기존 Caddy) + 소유자 8자리 승인 후 발급한 ECHO 전용 기기 토큰으로 프로필 이름·기기별 열린 탭 URL/제목 공유. 서버 저장은 NOVA owner ID·정규화된 프로필 키 기준.
- `/api/echo-profiles` API로 기기 승인, 프로필 생성/목록, 모바일 탭 업로드, 프로필별 목록 및 NOVA Chromium에 단일 프로필 연결/해제 제공.
- NOVA 웹 ECHO 연결·인증서 화면: Android 기기 승인 코드 입력, 등록된 프로필 이름 중 NOVA Chromium 공유 대상 선택. 기존 Caddy/소유자 계정 인증 유지.
- **NOVA Chromium의 현재 열린 탭은 오직 웹에서 선택된 ECHO 프로필로만 표시.** 이전 프로필에 웹 탭이 남아 있으면 다른 프로필로의 자동 귀속/연결 변경 거절.
- 기존 owner-wide `/api/echo-account` 라우터는 계속 비활성화. 이전 Google OAuth 전용 `/api/echo-sync`의 데이터/인증 모듈은 호환 이력으로 보존하지만 최신 Android는 사용하지 않음.
- APK `v0.1.0-alpha.14`에서 ECHO 계정 이름 마이페이지 및 이미지 썸네일 롱프레스 href/src 구분 수정. **실기기 검증 전**.
- 자동 테스트: `PYTHONPATH=. .venv/bin/python tests/test_echo_profiles.py` 통과(기기 승인·owner 분리·프로필 분리·NOVA 브라우저 바인딩·토큰 폐기). 기존 ECHO 웹 인증 테스트 통과.
