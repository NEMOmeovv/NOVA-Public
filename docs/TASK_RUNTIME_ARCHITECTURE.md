# NOVA Durable Task Runtime Architecture

> 설계 기준: 2026-10-12
> 목적: Raspberry Pi의 작은 로컬 LLM이 긴 작업에서 대화/도구 출력 때문에 컨텍스트가 붕괴하는 문제를 구조적으로 분리한다.

## 1. 핵심 결론

NOVA의 일반 대화와 장기 작업을 같은 LLM 대화 기록으로 처리하지 않는다.

```text
사용자
  ↓
NOVA Main Conversation
  ├─ 짧은 대화 / 단일 Skill ─────────────→ 기존 Chat Service
  │
  └─ 다단계 작업
        ↓
     Task Manager
        ↓
     Durable Task Runtime
        ├─ Task Plan
        ├─ Step Worker
        ├─ Context Pack
        ├─ Checkpoint
        ├─ Artifact
        └─ Receipt
```

메인 채팅에는 작업의 전체 사고/툴 로그를 다시 넣지 않는다.
메인 채팅은 작업 ID, 현재 상태, 필요한 사용자 입력, 최종 결과만 참조한다.

## 2. 설계 원칙

1. **Context Isolation**: Task마다 독립된 실행 컨텍스트를 가진다.
2. **Durability**: 프로세스 재시작 후 DB 상태에서 이어서 실행할 수 있어야 한다.
3. **Bounded Context**: Task Worker도 전체 작업 이력을 매번 LLM에 넣지 않는다.
4. **Artifact First**: 큰 파일/웹 결과/툴 출력은 프롬프트가 아니라 Artifact로 저장한다.
5. **Receipt First**: 도구 실행은 성공/실패/부작용 여부를 구조화해서 기록한다.
6. **Fail Closed**: 불확실한 외부 쓰기 작업은 자동 재시도하지 않는다.
7. **Pi First**: Task 상태와 판단은 Raspberry Pi NOVA가 소유한다.
8. **ATLAS Boundary**: ATLAS는 외부 시스템 실행 계층이며 Task Runtime 자체가 아니다.

## 3. 런타임 구성

```text
nova/
├─ tasks/
│  ├─ store.py            # SQLite 영속 상태
│  ├─ manager.py          # 생성/중지/재개/취소
│  ├─ classifier.py       # 일반 채팅 vs Task 판별
│  ├─ planner.py          # 작은 구조화 계획 생성
│  ├─ worker.py           # Step 실행 루프
│  ├─ context.py          # Context Pack 조립/압축
│  ├─ executor.py         # Skill/ATLAS/Browser 실행 게이트웨이
│  ├─ checkpoint.py       # 진행 상태 압축
│  └─ models.py           # Task/Step/Receipt 데이터 타입
├─ services/
│  └─ task_service.py
├─ controllers/
│  └─ task_controller.py
└─ web/
   ├─ static/js/tasks.js
   └─ static/css/tasks.css
```

저장소:

```text
data/nova_tasks.db
data/tasks/<task_id>/
├─ artifacts/
├─ workspace/
└─ temp/
```

초기에는 Task Worker 1개만 실행한다.
Pi의 CPU/RAM과 로컬 LLM 경쟁을 줄이기 위해 병렬 Task LLM 실행은 기본적으로 금지한다.

## 4. Task 상태 머신

```text
queued
  ↓
planning
  ↓
running ─────→ waiting_input
  │                 │
  │                 └──→ running
  ├──────────→ waiting_approval
  │                 │
  │                 └──→ running
  ├──────────→ paused
  │                 │
  │                 └──→ running
  ├──────────→ completed
  ├──────────→ failed
  └──────────→ cancelled
```

Task Step은 `pending / running / completed / failed / skipped`만 사용한다.
상태 종류를 불필요하게 늘리지 않는다.

## 5. SQLite 스키마

### tasks

- id: UUID
- session_id: 원래 채팅 세션
- title
- objective: 사용자의 원본 목표
- status
- priority
- current_step
- checkpoint_summary
- lease_owner
- lease_expires_at
- cancel_requested
- retry_count
- error
- created_at / updated_at / started_at / completed_at

### task_steps

- id
- task_id
- seq
- title
- instruction
- kind
- status
- input_refs_json
- output_summary
- attempts
- started_at / completed_at

### task_checkpoints

- id
- task_id
- step_seq
- summary
- decisions_json
- unresolved_json
- artifact_refs_json
- created_at

### task_artifacts

- id
- task_id
- step_id
- type
- title
- path
- mime_type
- size_bytes
- sha256
- summary
- created_at

### task_receipts

- id
- task_id
- step_id
- tool_name
- action_class
- args_json
- status
- result_summary
- artifact_id
- error
- duration_ms
- created_at

큰 원문 tool output은 DB에 통째로 저장하지 않는다.
필요하면 파일 Artifact로 저장하고 Receipt에는 짧은 summary + 참조만 둔다.

## 6. Context Pack

Task Worker가 LLM을 호출할 때 전달하는 입력은 항상 아래 구조로 새로 조립한다.

```text
[Task Objective]
사용자가 최종적으로 원하는 결과

[Constraints]
사용자가 정한 조건 / 보안 / 형식 / 금지사항

[Latest Checkpoint]
이전 단계까지 확정된 사실과 결정

[Current Step]
지금 수행할 단 하나의 단계

[Relevant Artifacts]
현재 단계에 필요한 파일/검색결과의 요약 또는 일부

[Recent Receipts]
직전 실행 결과 중 현재 단계에 직접 필요한 것만

[Unresolved]
아직 확인하지 못한 항목
```

**절대 넣지 않는 것**

- 전체 메인 채팅 로그
- Task의 모든 이전 tool output
- 이미 checkpoint에 압축된 과거 step 원문
- 관련 없는 장기 기억
- 브라우저 전체 DOM/페이지 원문

## 7. Context Budget

초기값은 코드 상수 또는 환경설정으로 둔다.

- Task objective + constraints: 최대 2,000자
- latest checkpoint: 최대 4,000자
- current step: 최대 1,500자
- relevant artifact excerpts: 합계 최대 6,000자
- recent receipts: 합계 최대 2,000자
- 전체 Task Context Pack: 기본 12,000자 이하

한도를 넘으면 오래된 Receipt부터 제거하고, Artifact는 원문 대신 summary를 사용한다.
그래도 넘으면 checkpoint를 다시 압축한다.

메인 채팅의 현재 12,000자 제한과 Task Worker의 12,000자는 서로 독립이다.
Task 수행 로그가 메인 채팅의 12,000자를 잠식해서는 안 된다.

## 8. Task 판별

모든 요청을 Task로 보내지 않는다.

### 기존 Chat Service 유지

- 일반 대화
- 한 번의 Skill 호출로 끝나는 조회
- 짧은 상태 확인
- 간단한 LUCID 검색/읽기
- PC 켜기/끄기처럼 단일 명령

### Durable Task로 위임

다음 중 하나 이상이면 Task 후보로 본다.

- 여러 파일을 읽고 수정해야 함
- 2개 이상의 외부 도구/Skill을 순차 실행
- 조사 → 비교 → 결과물 생성처럼 단계가 명확함
- 작업 중간 결과를 저장해야 함
- 실패 후 재개가 필요함
- 브라우저/컴퓨터를 여러 번 조작해야 함
- 사용자가 "계속 작업", "완성해", "전체 점검"처럼 결과 중심으로 위임함

판별 순서:

```text
명시적 규칙
→ 간단한 heuristic
→ 애매할 때만 소형 LLM classifier
```

Task 판별 때문에 모든 채팅마다 별도 LLM 호출을 추가하지 않는다.

## 9. Planner

Planner는 전체 작업을 완벽히 예측하려 하지 않는다.
초기에는 3~8개의 거친 Step만 만든다.

출력 예:

```json
{
  "goal": "NOVA Task Runtime 설계 문서 완성",
  "steps": [
    {"seq": 1, "title": "현재 구조 확인", "kind": "read"},
    {"seq": 2, "title": "OpenMuse 패턴 대조", "kind": "research"},
    {"seq": 3, "title": "NOVA용 구조 설계", "kind": "reason"},
    {"seq": 4, "title": "문서 저장 및 검증", "kind": "write"}
  ]
}
```

Step 완료 후 계획 전체를 매번 다시 생성하지 않는다.
현재 Step 실패, 새로운 사용자 입력, 중요한 전제 변경이 있을 때만 부분 재계획한다.

## 10. Executor / Tool Gateway

Task Worker는 Skill을 직접 호출하지 않고 Executor를 거친다.

```text
Task Worker
  ↓
Executor
  ├─ NOVA Skills
  ├─ LUCID
  ├─ ATLAS
  ├─ ECHO Browser Connector (후속)
  └─ Computer Worker (후속)
```

Tool metadata를 점진적으로 추가한다.

- read_only
- idempotent
- side_effect
- requires_confirmation
- uncertain_write
- resource_class

재시도 규칙:

- read_only: 제한된 자동 재시도 허용
- idempotent: 결과 확인 후 제한된 재시도
- side_effect: 기본적으로 재시도 금지
- uncertain_write: 사용자/Provider 상태 확인 전 절대 재전송 금지

OpenMuse의 "불확실한 외부 write를 숨겨진 retry로 다시 보내지 않는다"는 규칙을 그대로 따른다.

## 11. Checkpoint

Checkpoint는 Task의 "작업 기억"이다.

생성 시점:

- Step 완료 시
- 사용자 입력을 기다리기 직전
- 승인 대기 직전
- Task pause 직전
- Context Pack이 한도에 가까워질 때

Checkpoint에는 다음만 남긴다.

- 지금까지 확인된 사실
- 이미 확정된 선택
- 현재 산출물
- 실패/제약
- 다음에 해야 할 일
- 관련 Artifact ID

예:

```text
Task #abc123 checkpoint
- NOVA 현재 채팅은 최대 12,000자 recent context 사용
- 장기 작업을 별도 Task Runtime으로 분리하기로 결정
- SQLite + 단일 worker + lease 구조 사용
- OpenMuse 코드 자체 의존성은 사용하지 않음
- 다음 단계: Task DB schema 구현
- artifacts: [architecture.md]
```

프로세스가 죽어도 objective + latest checkpoint + unfinished step만으로 재개 가능해야 한다.

## 12. Lease / Crash Recovery

SQLite에 lease를 둔다.

```text
worker가 queued/running Task claim
→ lease_owner 기록
→ lease_expires_at 갱신
→ Step 실행
→ heartbeat로 lease 연장
```

NOVA 재시작 후:

1. 만료된 running Task 검색
2. 마지막 completed Step 확인
3. latest checkpoint 로드
4. in-flight Receipt 확인
5. 안전하면 queued로 복구
6. uncertain write가 있으면 waiting_approval 또는 failed로 멈춤

초기 worker concurrency는 1이다.

## 13. 메인 채팅과의 연결

메인 Conversation에 Task 내부 로그를 복사하지 않는다.

채팅 응답에는 구조화된 참조만 둔다.

```json
{
  "reply": "작업을 시작했습니다.",
  "task": {
    "id": "abc123",
    "status": "running",
    "title": "NOVA Task Runtime 구현"
  }
}
```

사용자가 "그거 어디까지 했어?"라고 하면 최근 대화에 붙은 `task_id`를 사용해 Task DB에서 현재 상태를 읽는다.

메인 채팅에 넣는 이벤트는 다음만 허용한다.

- Task 생성
- 사용자 입력 필요
- 승인 필요
- 중요한 실패
- 완료 요약

## 14. LUCID / Memory 역할

LUCID와 기존 NOVA Memory는 Task Runtime을 대체하지 않는다.

- NOVA Memory: 장기 사용자 정보와 과거 대화의 압축 기억
- LUCID: 사용자가 관리하는 지식/문서 원본
- Task Checkpoint: 현재 장기 작업의 실행 상태
- Artifact: 작업 중 생성/수집한 큰 결과물

Task 시작 시 관련 Memory/LUCID를 소량 retrieve할 수 있지만, 이후에는 Task Checkpoint가 실행의 기준이 된다.

## 15. Scheduler 통합

현재 scheduler의 단순 알림/조회는 그대로 둔다.

후속 단계에서 긴 예약 작업만 Durable Task Runtime으로 위임한다.

```text
짧은 예약
→ 기존 scheduler _run_prompt

긴 예약
→ Task Manager.create(source="scheduler")
→ Durable Task Worker
→ 완료 시 Discord/Web 결과 전달
```

Scheduler와 Task Runtime DB를 처음부터 합치지 않는다.

## 16. Browser / Computer 확장

브라우저와 작업 컴퓨터는 Task Runtime과 분리된 실행 자원으로 둔다.
브라우저 런타임 자체는 독립 프로젝트 ECHO가 소유한다.

후속 구조:

```text
Task Runtime
  ├─ ECHO Browser Connector
  │   └─ ECHO Web Workspace
  │       └─ persistent Chromium profile
  └─ Computer Worker
      └─ isolated workspace
```

Browser 세션과 Task는 ID로 연결하며 전체 브라우저 로그를 Task prompt에 넣지 않는다.
페이지 읽기 결과는 요약/Artifact로 저장한다.

NOVA는 Task 소유권과 상태만 유지하고 Chromium profile, CDP, 탭/입력 구현은 ECHO에 위임한다.

## 17. Web UI

기존 Dashboard에 "작업" 탭을 추가한다.

최소 UI:

- 실행 중 Task
- 상태 / 진행 Step
- Pause / Resume / Cancel
- 사용자 입력 요청
- 최근 Receipt
- Artifact 목록
- 완료 결과
- Retry

Task 상세 화면은 전체 LLM 내부 프롬프트를 노출하는 디버거가 아니라,
사용자가 확인할 수 있는 계획/실행 결과 중심으로 구성한다.

## 18. 구현 순서

### Phase 1 — Core

**[구현 완료 · 2026-10-12]**

1. [x] `nova/tasks/store.py`
2. [x] SQLite schema
3. [x] Task/Step state machine
4. [x] lease + crash recovery
5. [x] 기본 Task API
6. [x] 단일 worker
7. [x] 회귀/백그라운드 worker 테스트

Phase 1에서는 `noop` / `checkpoint` Step만 실행했으며, Phase 2에서 `reason` / `tool` 실행과 Receipt 규칙을 추가했다. 현재 자동 Tool 실행은 읽기 전용만 허용하고 side-effect Tool은 차단한다.

복구 중 `side_effect` 또는 `uncertain_write` Receipt가 실행 중인 채 발견되면 자동 재실행하지 않고 `waiting_approval`로 멈춘다.

### Phase 2 — Context Isolation

**[구현 완료 · 2026-10-12]**

1. [x] Context Pack builder — 기본 12,000자 상한
2. [x] checkpoint 생성/압축
3. [x] Artifact/Receipt 저장
4. [x] LLM Planner + fallback plan
5. [x] Task classifier
6. [x] Task plan/classify/context API
7. [x] `reason` / `tool` / `checkpoint` Step 실행
8. [x] 읽기 전용 Tool Executor + side-effect 차단

메인 채팅에서 모든 요청을 자동 Task로 넘기는 동작은 아직 활성화하지 않는다.
Phase 3에서 Task UI와 실제 사용 흐름을 붙인 뒤 명시적 위임 또는 높은 신뢰도의 분류 결과에만 자동 위임한다.

이 단계가 끝나면 긴 작업의 실행 로그는 메인 채팅 context가 아니라 Task DB, Checkpoint, Artifact, Receipt에 유지된다.

### Phase 3 — Existing NOVA Integration

1. Skill Executor metadata
2. LUCID Task 연동
3. Scheduler 장기 작업 위임
4. ATLAS action receipt 연동
5. Dashboard Task UI

### Phase 4 — Agent Computer

**[Browser runtime ECHO 이관 · 2026-10-13]**

1. [x] persistent Chromium runtime → ECHO Web Workspace로 이관
2. [ ] isolated Computer Worker
3. [x] Take Control — ECHO에서 5분 TTL, 클릭/스크롤/키/텍스트 입력
4. [~] screenshot/PDF/file Artifact — ECHO PNG preview 구현, NOVA Task Artifact 연결 예정
5. [~] 브라우저 복구/세션 재연결 — ECHO persistent profile 구현, NOVA connector 미구현
6. [ ] NOVA Task Runtime ↔ ECHO Browser Connector

ECHO Web Workspace가 `127.0.0.1:8771`에서 독립 서비스로 실행되며 Chromium DevTools는 ECHO 내부의 `127.0.0.1:9223`에만 바인딩한다. NOVA는 더 이상 `/api/browser/*` 또는 Browser UI를 직접 제공하지 않는다.

## 19. 1차 구현에서 하지 않을 것

- CopilotKit 도입
- AG-UI 의존
- PostgreSQL 도입
- Docker 필수화
- 여러 Task Worker 병렬 실행
- 거대한 DAG 엔진
- Vector DB 신규 도입
- Task마다 별도 LLM 프로세스
- 모든 기존 Scheduler 기능 재작성

현재 NOVA의 Python/FastAPI/SQLite 구조를 유지하면서 필요한 실행 계층만 추가한다.

## 20. 완료 조건

Task Runtime 1차 완료는 아래를 모두 만족할 때다.

1. 10단계 테스트 Task가 메인 채팅 history를 늘리지 않고 완료된다.
2. NOVA 프로세스를 Step 중간에 종료해도 재시작 후 이어진다.
3. 1MB 이상의 tool output이 LLM prompt에 직접 들어가지 않는다.
4. 완료된 Step 원문 없이 checkpoint만으로 다음 Step을 수행할 수 있다.
5. read-only 실패는 안전하게 재시도된다.
6. uncertain write는 자동 재실행되지 않는다.
7. Task를 pause/cancel하면 이후 Step이 실행되지 않는다.
8. "그거 어디까지 했어?"에 메인 채팅이 Task DB 상태를 정확히 답한다.

---

이 설계의 핵심은 **더 큰 컨텍스트 창을 쓰는 것**이 아니라,
**컨텍스트가 커질 이유 자체를 없애는 것**이다.
