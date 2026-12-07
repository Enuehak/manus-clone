# 공개 에이전트 패턴 비교

`/home/ubuntu/ref/`의 얕은 체크아웃을 소스 기준으로 비교했다. 아래의 ‘—’는 해당 기능 전체가 없다는 뜻이 아니라, 검토한 경로에서 직접 확인하지 못했다는 뜻이다. 이 변경은 아이디어만 참고하고 외부 소스는 복제하지 않는다.

| 저장소 (리비전) | 확인한 라이선스 범위 |
|---|---|
| OpenHands/OpenHands (`ac72fb5`) | MIT. 현재 저장소는 Canvas로, 서버 패턴은 Canvas가 고정한 software-agent-sdk `v1.66.0`을 별도 확인 |
| FoundationAgents/OpenManus (`3309bf4`) | MIT |
| browser-use/browser-use (`51b3cf3`) | MIT |
| huggingface/smolagents (`d70f95e`) | Apache-2.0 |
| agent0ai/agent-zero (`a6e41ca`) | MIT |
| cline/cline (`fa6a345`) | 루트 Apache-2.0; 하위 패키지는 자체 LICENSE 확인 필요 |
| Simpleyyt/ai-manus (`23ddf54`) | MIT |
| microsoft/autogen (`8390985`) | `LICENSE-CODE`: MIT, 루트 `LICENSE`: CC BY 4.0 (비코드 자료는 아이디어만) |
| langchain-ai/langgraph (`c56ad51`) | MIT |

| 기능 | OpenHands | OpenManus | browser-use | smolagents | Agent Zero | Cline | ai-manus | AutoGen | LangGraph | 우리 베이스 | 채택 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 오류 복구 | SDK `llm/utils/retry_mixin.py` | `app/agent/base.py` 중복 감지 | `agent/loop.py` 부분 결과/기한 | `agents.py` step에 오류 저장 | `plugins/_error_retry` | `sdk/packages/llms` 빈 응답 재시도 | `agents/base.py` 도구 오류 관찰 | Magentic-One 정체 감지 | `RetryPolicy` 예외 분류 | JSON 및 성공 중복 처리 | 실패·빈 결과 포함 호출 중복 방지와 원인 피드백 |
| 재계획 | — | `handle_stuck_state` 전략 변경 힌트 | — | `agents.py` 주기적 계획 | — | — | `flows/agent_loop.py` replan 결과를 planner로 전달 | `_magentic_one_orchestrator.py` 진행 장부에 따라 재계획 | 조건부 노드 전환 | 고정 계획, 단계 안 재시도 | 원인+근거를 첨부해 대안 단계 요청 |
| 도구 인자 수정 | — | `toolcall.py` JSON 인자 오류 반환 | 1.x REPL로 액션 수정 | `ToolCallingAgent` 도구 예외 관찰 | — | — | `agents/base.py` 도구 결과 반환 | — | — | 별칭·JSON 보정 | 오류를 다음 호출에 돌려주고 변경된 인자만 실행 |
| 브라우저 | SDK `tools/browser_use` | `app/agent/browser.py` | `ax.py` 접근성 요소 ID, `agent/loop.py` 기한 | — | `plugins/_browser/helpers/selector.py` | — | `infrastructure/external/browser/browser_use_browser.py` | — | — | 단일 Playwright 페이지 | 요소 번호·대체 선택자·대기·팝업과 사용자 인계 |
| 문맥 압축 | Canvas condensations, SDK `context/condenser` | — | `_prune_images` | `memory.py` 메시지 재구성 | `plugins/_chat_compaction` | `sdk/packages/core/src/extensions/context` | `compact_memory` | — | `graph/message.py` 메시지 reducer | 최근 증거 제한, 대화 프롬프트 누적 | 초기 목표와 최근 턴 보존, 오래된 도구 관찰 압축 |
| 장기 기억 | — | — | — | 실행 중 `AgentMemory`, 작업 간 저장은 미확인 | `plugins/_memory` 유사도·통합 | — | `domain/models/memory.py` 에이전트 메시지 | — | `checkpoint-sqlite/langgraph/store/sqlite` | FTS5, 짧은 작업 결과 | 관련 대화/결과를 압축해 기존 FTS5로 검색 |
| 자기 검증 | SDK 목표 판정(별도 세션 목표) | — | `finish` 전달 가드 | `final_answer_checks` | — | — | — | 진행 장부의 완료 여부 | — | 모드별 LLM 판정, 일부 실패 시 통과 | 근거 없는 도구 완료와 검증 실패 차단 |

그래프 런타임 이전, 벡터 저장소, 새 브라우저 의존성은 채택하지 않는다. CAPTCHA는 감지 시 사람이 처리하며, 외부 풀이 서비스는 추가하지 않는다.

## 20개 저장소별 반영 근거

위 표는 기능 비교이고, 아래 표는 이 브랜치에서 **코드와 결정적 검증이 함께 있는 범위**를 표시한다. 여러 프로젝트에서 같은 패턴을 확인한 경우 구현과 테스트를 공유하며, 각각을 별도 기능으로 세지 않는다. 경로는 참조 저장소 또는 이 저장소의 루트 기준이다.

| 공개 저장소 | 확인 커밋 / 라이선스 | 검토한 소스와 패턴 | 우리 구현과 검증 / 미반영 이유 |
|---|---|---|---|
| All-Hands-AI/OpenHands | `ac72fb50e0d53d3f45f821bfd9c819b3c7e41161` / MIT | Canvas의 서버 SDK `8d806dc2013070807f9666785c4e3f463ea1708a`, `context/condenser`: 오래된 컨텍스트 축약 | 축약 원리 반영: `backend/app/agent/recovery.py`, C. SDK 목표 판정 및 SDK 직접 통합은 미반영. |
| FoundationAgents/OpenManus | `3309bf4e416fb1c74b008f3e86494439a31bad53` / MIT | `app/agent/base.py`: 동일 응답 정체 탐지 | 반복 도구 호출 차단 반영: `backend/app/agent/loop.py`, R. 동일 메시지 개수 휴리스틱은 미반영: 도구와 인자를 비교한다. |
| browser-use/browser-use | `51b3cf3062e88fb3aec5223ef8ec6e47bf58dac9` / MIT | `agent/loop.py`, `ax.py`: 종료 시 부분 결과, 접근성 트리 인덱스 | 기한 반영: `backend/app/agent/recovery.py`, B. 요소 번호·대기·스크롤·팝업 반영: `backend/app/sandbox/browserd.py`, D. REPL 및 접근성 트리 이전은 미반영. |
| huggingface/smolagents | `d70f95ee6f03f670b05db903504b5d4c31d388c2` / Apache-2.0 | `agents.py`: 실행 중 계획 갱신, 최종 검사 | 재계획 반영: `backend/app/agent/loop.py`, R. 주기적 갱신은 미반영: 관측된 실패 후에만 재계획한다. |
| agent0ai/agent-zero | `a6e41ca5330af21371f15fc62798f09f0393eedb` / MIT | `plugins/_memory`, `plugins/_chat_compaction`: 장기 기억 회수와 문맥 정리 | `backend/app/agent/loop.py`, `backend/app/db.py`(기존 FTS5), `backend/app/agent/recovery.py`, M·C. 벡터 저장소는 미반영. |
| cline/cline | `fa6a3452b84b64cf6b04c59aebdb42f1386c540a` / 루트 Apache-2.0 | `sdk/packages/core/src/extensions/context`: 컨텍스트 제한 | `backend/app/agent/recovery.py`, C. 공급자별 빈 응답 재시도는 미반영: 기존 모델 어댑터 유지. |
| Simpleyyt/ai-manus | `23ddf5418f63715650d49c391462aee922b70f39` / MIT | `backend/app/domain/services/flows/agent_loop.py`: 실패 정보를 플래너에 전달해 재계획 | `backend/app/agent/loop.py`, R. 전체 실행 상태 머신 교체는 미반영. |
| microsoft/autogen | `8390985108cb1e3881f5f7297765758d8ad2540c` / MIT 코드, CC BY 4.0 비코드 | Magentic-One의 `_magentic_one_orchestrator.py`: 진행 정체에 따라 전략 재선택 | `backend/app/agent/loop.py`, R. 진행 장부와 팀 오케스트레이터는 미반영. |
| langchain-ai/langgraph | `c56ad515dfc1d8ebf228aad243cb7c150ada7330` / MIT | `libs/langgraph/langgraph/pregel/_retry.py`: 정책별 노드 재시도 | 미반영: 같은 호출을 백오프로 반복하지 않고 인자나 전략을 교체한다. 그래프 실행기 추가 없음. |
| block/goose (현재 체크아웃의 프로젝트: aaif-goose/goose) | `fa09753f35bfbfc42686c79b2f7e59268ceb9e56` / Apache-2.0 | `crates/oi-kit-agent/src/max_turns.rs`: 턴 한도에서 리소스 소진 보고 | `backend/app/agent/loop.py`, `backend/app/agent/recovery.py`, B. 우리 방식은 기존 턴 상한에 시간·추정 토큰 한도를 더한다. |
| SWE-agent/SWE-agent | `3ea751c087f32b16e039a2233dd6eefecef325d5` / MIT | `sweagent/agent/agents.py`: 형식·도구 오류를 템플릿에 넣어 제한 내 재질의 | 오류 피드백 후 다른 행동 선택 반영: `backend/app/agent/loop.py`, R. SWE 전용 셸 오류 템플릿은 미반영. |
| Aider-AI/aider | `5dc9490bb35f9729ef2c95d00a19ccd30c26339c` / Apache-2.0 | `aider/coders/base_coder.py`: 잘못된 편집을 다음 응답에 오류로 전달 | 미반영: 편집 형식별 수정기와 lint/test 자동 반영은 이번 범위 밖이다. |
| crewAIInc/crewAI | `a1628671e92d2983f8636532f59e6c95e4574665` / MIT | `lib/crewai/src/crewai/task.py`: 검증 실패 이유로 제한 내 재실행 | 미반영: 범용 guardrail API는 추가하지 않는다. 기존 자기 검증은 유지하며, R은 도구 실패 뒤의 대안 전략을 검증한다. |
| openai/openai-agents-python | `7c8a356e462b141acbf0a1e65804a4dc88188d0b` / MIT | `src/agents/run_internal/run_loop.py`: `MaxTurnsExceeded`로 작업 종료 | `backend/app/agent/loop.py`, `backend/app/agent/recovery.py`, B. SDK 예외·세션 ABI는 미반영. |
| google/adk-python | `c6e23e1e79444b4d6958646dc655c6af5ad2104c` / Apache-2.0 | `src/google/adk/apps/compaction.py`: 슬라이딩 윈도 및 토큰 상한 내 이벤트 축약 | `backend/app/agent/recovery.py`, C. 별도 LLM 요약 이벤트는 미반영: 추가 호출 없이 이전 관찰을 압축한다. |
| OpenInterpreter/open-interpreter | `cc09c2e27612fd23e3247d7e390d53a3a4bcb4d9` / Apache-2.0 | 현재 Rust/Codex 포크의 `codex-rs/core/src/tools/orchestrator.rs`: 승인 요청 후에만 해당 작업을 수행 | 사람 우선 게이트 원리를 CAPTCHA에 반영: `backend/app/agent/loop.py`, `backend/app/sandbox/browserd.py`, H. 셸 권한 승인 프로토콜은 미반영. |
| pydantic/pydantic-ai | `3c33b26bc671a6c4bd9f064cb03fc380eff27394` / MIT | `pydantic_ai_slim/pydantic_ai/usage.py`: 요청·도구 호출을 예산으로 제한 | `backend/app/agent/recovery.py`, B. 공급자 토큰 사용량 연동은 미반영: 현재는 바이트 추정치. |
| browserbase/stagehand | `e9c01b35120b944ed9fd92c5b86d1797ec577c87` / MIT | `packages/extension/services/actService.ts`: 동작 실패 후 새 페이지 스냅샷으로 재선택 | 명시적 대체 선택자 순회 반영: `backend/app/sandbox/browserd.py`, D. 자동 DOM·LLM 재선택은 미반영. |
| FoundationAgents/MetaGPT | `11cdf466d042aece04fc6cfd13b28e1a70341b1f` / MIT | `metagpt/roles/role.py`: 제한된 think/act 반복 횟수 | `backend/app/agent/loop.py`, `backend/app/agent/recovery.py`, B. 고정 직무와 SOP는 미반영. |
| continuedev/continue | `5522c6f44ca0ac3528b37244818fbfa39b5af470` / Apache-2.0 | `core/llm/countTokens.ts`: 시스템 및 마지막 상호작용을 남기고 오래된 메시지를 정리 | `backend/app/agent/recovery.py`, C. 공급자별 토크나이저는 미반영. |

- 교체: Skyvern-AI/skyvern의 `1e6ca072d25a666ca2434ad528656e44f4fd4355` 루트 라이선스는 AGPL-3.0이므로 MIT인 Pydantic AI로 교체했다. Roo Code 대신 지정된 대안인 Continue를 선택했다.
- 공개 소스만 비교했다. Manus·Devin·Operator의 비공개 코드나 유출 프롬프트, CAPTCHA 우회/외부 풀이, DeepAI는 사용하지 않았다.
- **R**(동일 호출 차단, 대안 도구·전략), **M**(새 작업의 FTS5 기억 회수), **H**(사람 인계·이른 재개 거부·인계 후 완료): [결정적 전후 측정](../qa/patterns/measure.py).
- **C**(목표와 최신 근거를 보존하는 축약), **B**(시간·추정 토큰 한도), 검색원 전환: [가짜 입력·도구 검사](../qa/patterns/checks.py). 이 검사는 현재 코드에 대한 단언이며 전후 수치로 환산하지 않았다. 실제 값과 미측정 범위는 [측정 결과](../qa/patterns/results.md)를 참조한다.
- **D**(보이는 요소 인덱싱, 인덱스 및 대체 선택자로 대기, 스크롤 전달, 팝업 전환 및 이전 인덱스 폐기): [브라우저 데몬 검사](../tests/test_browserd_unit.py)의 `test_browser_controls`에서 가짜 Playwright 페이지로 검증한다.
- 가입 페이지의 표시된 인증코드 입력란(`autocomplete="one-time-code"` 및 일부 명시적인 OTP 필드 이름)을 감지하면 에이전트가 멈춘다. 사용자가 브라우저에서 직접 입력·제출하고 **인증 완료**를 눌러야 재개되며 입력란이 여전히 보이면 재개를 거부한다. 이는 브라우저 상태 검사이지 사이트의 인증 성공을 독립적으로 보증하지 않는다. 구현: `backend/app/sandbox/browserd.py`, `backend/app/agent/loop.py`, `frontend/src/components/task/ChatColumn.vue`, `frontend/src/views/TaskView.vue`. 검증: `qa/patterns/measure.py` 및 `qa/e2e_test.py`.
- **IMAP 미반영:** 메일 자격증명과 인증코드를 에이전트가 조회·보관하지 않도록 사용자가 직접 입력하는 방식을 택했다. IMAP 전후 수치는 미측정이다.

## 20개 두뇌의 실제 배선 (2026-12-08)

위 표의 채택 항목은 문서가 아니라 코드로 남아 있다. `backend/app/agent/patterns.py`가 20개 저장소를
각각 하나의 훅(`module:attr`)으로 가리키고, `tests/test_guardrails_metacog.py::test_all_twenty_patterns_point_at_code_that_exists`가
20개 훅을 import로 해석해 누락이면 실패한다. 새 저장소를 추가하면 그 훅도 같이 생겨야 한다.

| 묶음 | 이번에 새로 붙은 것 | 파일 |
|---|---|---|
| 자기검증·가짜 완료 차단 | `file_write`는 다시 읽어 내용을 대조하고, 코드 파일은 `py_compile`/`node --check`를 통과해야 단계가 끝난다. 목표 판정(`GOAL_CHECK`)이 완료 직전에 한 번 돌고, 실패하면 보완 단계를 **한 번만** 쓴다 | `guard.py`, `metacog.py`, `loop.py` |
| 위험·인증 경계 | 결제·계정 삭제·비밀번호 변경·OTP/캡차/PASS는 `needs_user_action` 이벤트로 멈추고 `wait` 상태가 된다. 추측으로 진행하지 않는다 | `guard.py`, `loop.py`, `events.py` |
| 실패 처리 | 일시 오류(타임아웃·502/503/504·연결 끊김)만 같은 호출을 **1회** 재시도하고, 그 밖의 오류는 인자·도구·전략을 바꾼다. 끝내 실패하면 그대로 실패로 보고한다 | `guard.py`, `loop.py` |
| 메타인지 | 실행 전·실패 시·완료 직전에 확인/추정/미확인을 갈라 사고 스트림에 남기고, 성공 가능성과 막힌 원인을 평가해 `continue / change_tool / escalate / ask_user` 중 하나를 고른다. 상향은 `instant→fast→balanced→deep→max` 한 단계씩 | `metacog.py`, `loop.py` |
| 맥락 보존 | 요청·사용자 제약·실행 중 지시·도구로 확인된 사실을 핀으로 고정해 매 호출에 다시 넣고, 오래된 관찰만 요약한다 | `context.py` |
| 5단계 사고 | `instant / fast / balanced / deep / max` (기존 `fast/balanced/deep` 요청은 그대로 동작) | `thinking.py`, `frontend/src/stores/prefs.js` |
| 체험단 워크플로우 | 얼굴 케어 무료 배송형 전용, 선결제 페이백·성인·질환·얼굴 노출 제외, 인증 화면은 사용자에게 인계 | `playbooks.py`, `tools.py`(`chaehomdan`) |

