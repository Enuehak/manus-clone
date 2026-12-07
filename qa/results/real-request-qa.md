# 실제 Ollama 요청 QA — 2026-12-07

- 기준: `origin/devin/13-ko-share` (`445b9ae`). Ollama 0.40.21, `lfm3:1.7b` (`b36a103fe2f8`, CPU), Vite + FastAPI 로컬 샌드박스. 유료 모델 미사용.
- 입력은 Playwright로 Vue 화면에서 제출했습니다. **첫 응답**은 Enter부터 첫 앱 생성 채팅 문장이 화면에서 관찰될 때까지, **전체**는 Enter부터 종료 안내가 화면에 나타날 때까지입니다. JSON 열은 사용자 본인이 입력한 JSON이나 도구 패널이 아닌, 사용자에게 보이는 **에이전트 채팅**의 내부 JSON 노출 여부입니다.
- 단일 시행 시간이며 여러 요청이 동시에 모델을 사용할 수 있습니다. 수정 전후 시간 차이를 성능 개선율로 해석하지 않았습니다.

| 요청 | 시행 | 성공 여부 및 확인 내용 | 전체 (초) | 첫 응답 (초) | raw JSON | 한국어 즉시 안내 |
|---|---|---|---:|---:|:---:|:---:|
| 셸 | 수정 전 | 성공 — 실제 stdout `QA-SHELL` | 20.890 | 0.142 | 없음 | 표시 |
| 파일 생성·읽기 | 수정 전 | 성공 — `file_write` 후 `file_read`에서 `QA-FILE`; 2단계에서 쓰기·읽기가 반복됨 | 43.890 | 0.144 | 없음 | 표시 |
| 웹 검색 | 수정 전 | 실패 — DuckDuckGo HTML·Lite 모두 HTTP 202 챌린지, 검색 결과 없음; 브라우저의 공식 문서 직접 탐색은 성공 | 38.070 | 0.146 | 없음 | 표시 |
| 브라우저: 제목 `h1` | 수정 전 | 실패 — 현재 예제 페이지에 `h1` 없음; 모델이 선택자 타임아웃 3회 후 본문을 제목으로 잘못 설명 | 73.737 | 0.173 | 없음 | 표시 |
| 브라우저: 문단 `p` | 수정 전 | 성공 — 외부 페이지 탐색 및 실제 문단 추출 | 35.942 | 0.192 | 없음 | 표시 |
| 코드 실행 | 수정 전 | 성공 — Python stdout `391` | 8.834 | 0.113 | 없음 | 표시 |
| 미리보기 포트 | 수정 전 | 성공 — 실제 iframe에 `QA-PREVIEW` 표시 | 35.580 | 0.185 | 없음 | 표시 |
| 같은 미리보기 재요청 | 수정 전 | 실패 — iframe은 표시됐으나 채팅에 다른 세션의 만료된 주소 1개가 포함됨 | 42.017 | 0.092 | 없음 | 표시 |
| 같은 미리보기 재요청 | 1차 수정 후 | 부분 성공 — iframe 표시 및 다른 세션 주소 0개, 최종 답변에 `[expired preview]` 표시 | 28.916 | 0.142 | 없음 | 표시 |
| 이미지 | 수정 전 | 성공 — 로컬 SVG 흐름도 생성 및 다운로드 | 9.902 | 0.119 | 없음 | 표시 |
| 슬라이드 | 수정 전 | 성공 — `slides` 산출물 생성 및 다운로드 | 34.800 | 0.121 | 없음 | 표시 |
| 문서 | 수정 전 | 성공 — `doc` 산출물 생성 및 다운로드 | 15.397 | 0.164 | 없음 | 표시 |
| 도구 타임아웃: 자연어 인자 | 수정 전 | 실패 — 모델이 `timeout=1`을 호출에 포함하지 않음 | 51.355 | 0.161 | 없음 | 표시 |
| 도구 타임아웃: 명시적 JSON 인자 | 수정 전 | 성공 — 도구 1.015초에 타임아웃, 두 번째 호출에서 `QA-RECOVERED` | 30.522 | 0.082 | 없음 | 표시 |
| 모델 오류 재시도 | 수정 전 | 성공 — 최초 실행 모델 호출에 HTTP 400 1회 주입, 이후 실제 Ollama 응답 HTTP 200 및 stdout `QA-RETRY` | 32.208 | 0.157 | 없음 | 표시 |
| 실행 중 새로고침 | 수정 전 | 성공 — 기존 사용자 메시지가 재표시되고 실행 결과 `QA-REFRESH` 확인 | 35.562 | 0.140 | 없음 | 표시 |
| 실행 중 추가 메시지 | 수정 전 | 성공 — 변경 요청 서버 반영 및 실제 stdout `QA-NEW` | 70.671 | 0.213 | 없음 | 표시 |
| 중지 버튼 | 수정 전 | 실패 — 소켓 중지는 확인됐지만 세션 목록의 저장 상태가 `running` | 12.482 | 0.144 | 없음 | 표시 |
| 중지 버튼 | 수정 후 | 성공 — 소켓 중지 후 세션 목록의 저장 상태가 `completed` | 19.309 | 0.144 | 없음 | 표시 |

초기 계측기의 미리보기 버튼 선택자 및 Markdown 메시지 일치 오류는 계측기에서 수정했습니다. 표는 iframe/복원 재확인 수치를 사용합니다. 만료 주소 재현 행은 수정 전 화면과 저장 이벤트로 확인했습니다.

## PR #13 후속 수정 — 동일 요청 재측정

모두 Vue 화면에서 제출하고 실제 Ollama `lfm3:1.7b`로 실행했습니다. 타임아웃의 한국어 표현은 별도 입력이며, 공급원 전체 실패는 검색 응답만 HTTP 503으로 주입했습니다. 로그인·챌린지 우회 및 유료 API 호출은 없었습니다.

| 요청 | 전체 전 → 후 (초) | 첫 응답 전 → 후 (초) | raw JSON / 한국어 즉시 안내 | 수정 후 검증 |
|---|---:|---:|---|---|
| Python 공식 문서 검색 | 38.070 → 31.487 | 0.146 → 0.124 | 없음 / 표시 | Bing 검색 결과 8개. 검색 결과 `https://docs.python.org/`와 답변 링크 `https://docs.python.org/3/`는 모두 `https://docs.python.org/3/`에서 HTTP 200 확인 |
| 모든 검색 공급원 실패 (HTTP 503 주입) | 미측정 → 20.685 | 미측정 → 0.191 | 없음 / 표시 | 예상한 검색 실패. 앱 최종 답변에 공급원별 한국어 원인 표시 |
| 자연어 타임아웃 (기존 `timeout=1` 문장) | 51.355 → 39.966 | 0.161 → 0.124 | 없음 / 표시 | 1.030초에 도구 타임아웃, 이어서 `QA-RECOVERED` 출력 |
| 자연어 타임아웃 (`1초 안에`) | 미측정 → 33.418 | 미측정 → 0.162 | 없음 / 표시 | 1.022초에 도구 타임아웃, 이어서 `QA-RECOVERED` 출력 |
| 브라우저 `h1` 추출 | 73.737 → 12.579 | 0.173 → 0.119 | 없음 / 표시 | 없는 `h1`을 1회 호출에서 91ms 만에 보고, 본문을 제목으로 대체하지 않음 |
| 같은 미리보기 재요청 | 28.916 → 31.884 | 0.142 → 0.130 | 없음 / 표시 | iframe에 `QA-PREVIEW`, 최종 답변에 이번 주소만 표시, 이전/축약 주소 0개, `[expired preview]` 없음 |

- 검색: DuckDuckGo가 챌린지를 반환하면 같은 공급원을 재시도하지 않고 Bing → Wikipedia를 시도합니다. HTML에 결과가 없거나 서비스가 일시적으로 응답하지 않을 때는 기존 Lite 경로도 유지했습니다. 공급원별 최대 3초로 제한하고, 모두 실패하면 최종 답변에서 이유를 표시합니다. 회귀 테스트: `test_web_search_challenge_switches_to_bing_without_retrying_duckduckgo`, `test_web_search_times_out_and_uses_wikipedia`, `test_ws_all_search_providers_failed_reports_korean_reason_in_final_chat`.
- 실행 시간 제한: 셸 기본 60초, 코드 기본 30초를 유지하며, 사용자 입력의 명시적 시간 제한은 모델이 도구 인자를 생략해도 적용됩니다. 회귀 테스트: `test_execution_tools_have_distinct_defaults_and_shell_respects_explicit_timeout`, `test_user_timeout_is_enforced_when_model_omits_argument`.
- 없는 요소: 브라우저가 명시된 선택자를 즉시 검사하고, 찾을 수 없으면 해당 단계에서 모델을 다시 호출하지 않고 그대로 보고합니다. 회귀 테스트: `test_ws_missing_browser_selector_is_terminal_without_waiting_or_substituting_body`.
- 미리보기: 이전 주소·축약 주소·표시용 문구를 제거하고 최종 답변의 주소는 이번 실행의 `preview_port` 도구 결과에서 가져옵니다. 회귀 테스트: `test_final_preview_report_shows_only_current_tool_url`.

재측정에서 모델은 같은 미리보기 요청의 서버 실행에 `code_exec` 대신 `shell_exec`를 골랐고, `preview_port`로 동일한 iframe을 열었습니다. 위 표의 성공은 서버를 시작한 도구가 아니라 이번 미리보기와 응답 주소를 확인한 결과입니다. 스크린샷: [검색 성공](real-qa-follow-up-search.png) · [검색 실패 안내](real-qa-follow-up-search-error.png) · [없는 h1](real-qa-follow-up-browser.png) · [새 미리보기 주소](real-qa-follow-up-preview.png).

### 리뷰 수정 후 재측정 — `4083f01`

로컬 샌드박스의 새 DB에서 동일한 요청을 Playwright로 Vue 화면에 순서대로 제출했습니다. 모델 선택 이벤트는 모두 `ollama_chat/lfm3:1.7b`였습니다. 미리보기는 같은 DB에 같은 프롬프트를 새 세션으로 두 번 제출했으며, 별도 포트에서 mock E2E도 같은 VM에서 실행했습니다.

| 요청 | 결과 | 전체 (초) | 첫 응답 (초) | raw JSON / 한국어 즉시 안내 | 실제 확인 |
|---|---|---:|---:|---|---|
| Python 공식 문서 검색 | 부분 성공 | 10.903 | 0.117 | 없음 / 표시 | Bing 8건에 공식 문서 `https://docs.python.org/`가 있었지만 최종 답변은 검색 결과 중 공식 홈페이지 `https://www.python.org/`만 인용했습니다. 계측기는 실제 검색 결과 링크와 일치해 성공으로 기록했습니다. |
| 자연어 타임아웃 (`timeout=1`) | 성공 | 15.381 | 0.129 | 없음 / 표시 | 1.015초에 도구 타임아웃, 후속 호출에서 `QA-RECOVERED` 출력 |
| 자연어 타임아웃 (`1초 안에`) | 성공 | 35.570 | 0.134 | 없음 / 표시 | 1.012초에 도구 타임아웃, 후속 호출에서 `QA-RECOVERED` 출력 |
| 브라우저 `h1` 추출 | 예상한 실패 처리 성공 | 11.649 | 0.128 | 없음 / 표시 | 1회 추출에서 1,078ms 만에 요소가 없다고 보고, 본문을 제목으로 대체하지 않음 |
| 미리보기 첫 요청 | 실패 | 22.165 | 0.128 | 없음 / 표시 | 모델이 인자 없는 `shell_exec`를 호출해 서버를 시작하지 않았습니다. 이번 주소와 수명 안내는 표시됐지만 iframe 요청은 HTTP 502, 작업 종료 후 같은 주소는 HTTP 404였습니다. |
| 같은 미리보기 재요청 | 실패 | 19.227 | 0.114 | 없음 / 표시 | 모델이 인자 없는 `shell_exec`만 호출하고 `preview_port`를 생략했습니다. 이전 주소와 `[expired preview]`는 없었지만 새 주소와 iframe도 없었습니다. |

### 미리보기 완료 및 검색 인용 재검증

- **미리보기 원인:** 저장된 요청 본문은 `bcbcb66`의 성공 실행과 `4083f01`의 실패 실행이 같았습니다. 성공 실행은 `shell_exec`에 `command`를 넣고 `preview_port`를 호출했습니다. 실패 두 건은 정규화된 `shell_exec` 인자가 빈 객체였고, 백엔드는 빈 명령을 실행해 종료 코드 0을 반환했습니다. `4c6a139`의 종료 안내는 도구 실행 이후에 생성되므로 첫 실패의 도구 선택에 도달할 수 없었고, 첫 실행 전에 DB에도 이전 종료 안내가 없었습니다. 두 번째 실행에는 직전 안내가 메모리에 남아 있었지만, 그 안내가 두 번째 모델 응답을 바꿨는지는 확인하지 못했습니다. 첫 실패의 원시 모델 응답은 저장되지 않았으므로 모델이 인자를 생략한 것인지 잘못 구성한 것인지는 단정할 수 없습니다.
- **수정:** `shell_exec`와 `code_exec`는 내용이 없으면 필요한 인자를 알려 주고 재시도할 수 있게 합니다. 요청에 실행할 코드 블록과 노출할 포트가 명시된 경우, 모델이 건너뛰면 에이전트가 사용자가 제공한 코드를 실행하고 HTTP 응답을 확인한 뒤 `preview_port`를 호출합니다. 검증된 명시적 미리보기는 완료 후 30초 동안 열리며, 수명 안내와 주소는 다음 작업 메모리에 저장하지 않습니다.
- **검색:** 모델이 직접 쓴 URL 대신 실제 도구 결과 URL을 사용합니다. 문서 요청이면 결과 중 문서 호스트나 경로를 우선합니다. Bing에 문서 URL이 있어도 홈페이지나 임의 URL을 인용하던 사례를 회귀 테스트로 재현했습니다.

중간 검증에서는 잘못된 검색어로 얻은 첫 결과 묶음만 검사해 나중에 찾은 공식 문서 인용을 놓친 경우와, 모델이 실제 검색 대신 이전 작업의 포트를 열려고 한 경우를 관찰했습니다. 이제 검증은 모든 검색 결과를 확인하고, 사용자가 `web_search`를 명시했는데 모델이 검색을 건너뛰면 에이전트가 요청 본문으로 검색합니다.

동일 입력을 Vue/Playwright와 실제 Ollama `lfm3:1.7b`로 최종 재실행했습니다. 미리보기는 완료 후 HTTP 응답과 iframe 내용(`QA-PREVIEW`)을 모두 검증했고, 검색은 Bing의 실제 결과 `https://docs.python.org/` 인용을 검증했습니다.

| 요청 / 회차 | 결과 | 전체 (초) | 첫 응답 (초) | raw JSON | 한국어 즉시 안내 |
|---|---|---:|---:|---|---|
| 미리보기 1 | 성공 | 16.081 | 0.126 | 없음 | 표시 |
| 검색 1 | 성공 | 16.409 | 0.114 | 없음 | 표시 |
| 미리보기 2 | 성공 | 14.675 | 0.127 | 없음 | 표시 |
| 검색 2 | 성공 | 10.648 | 0.102 | 없음 | 표시 |
| 미리보기 3 | 성공 | 13.712 | 0.128 | 없음 | 표시 |
| 검색 3 | 성공 | 18.148 | 0.120 | 없음 | 표시 |

회귀 테스트: `test_preview_recovers_from_empty_shell_and_is_served_after_completion`, `test_preview_does_not_report_an_unserved_port`, `test_search_report_prefers_grounded_documentation_over_model_homepage`, `test_explicit_web_search_recovers_when_model_chooses_preview`.

| 최종 검증 명령 | 출력 |
|---|---|
| 가상환경 활성화 후 `python -m pytest tests -q` | `416 passed, 2 skipped, 6 warnings in 49.23s` |
| `cd frontend && npx vite build` | `✓ 60 modules transformed.` / `✓ built in 862ms` |
| `NO_PROXY='*' bash -o pipefail qa/run_all.sh --shots <별도 경로>` | `SUMMARY: 20 passed, 0 failed of 20` (mock 모델·검색 fixture) |

### 첫 번째 리뷰 수정 후 재실행 (`1ce6fe8`)

| 요청 / 회차 | 결과 | 전체 (초) | 첫 응답 (초) | raw JSON | 한국어 즉시 안내 |
|---|---|---:|---:|---|---|
| 미리보기 1 | 실패 — 180초 제한 내 종료 화면 없음 | 미측정 | 0.123 | 없음 | 표시 |
| 검색 1 | 성공 | 7.818 | 0.131 | 없음 | 표시 |
| 미리보기 2 | 실패 — 열린 주소 없음 | 12.941 | 0.086 | 없음 | 표시 |
| 검색 2 | 성공 | 12.897 | 0.132 | 없음 | 표시 |
| 미리보기 3 | 성공 | 24.967 | 0.132 | 없음 | 표시 |
| 검색 3 | 실패 — Bing 결과에서 공식 문서 주소 인용 미확인 | 13.915 | 0.160 | 없음 | 표시 |

- pytest: `422 passed, 2 skipped, 6 warnings in 53.98s`; mock E2E: `SUMMARY: 20 passed, 0 failed of 20`.

### 두 번째 리뷰 수정 후 재실행 (`2c65449`)

| 요청 / 회차 | 결과 | 전체 (초) | 첫 응답 (초) | raw JSON | 한국어 즉시 안내 |
|---|---|---:|---:|---|---|
| 미리보기 1 | 성공 | 12.543 | 0.121 | 없음 | 표시 |
| 검색 1 | 성공 | 11.084 | 0.122 | 없음 | 표시 |
| 미리보기 2 | 성공 | 15.687 | 0.136 | 없음 | 표시 |
| 검색 2 | 실패 — 180초 제한 내 종료 화면 없음 | 미측정 | 0.129 | 없음 | 표시 |
| 미리보기 3 | 성공 | 12.458 | 0.164 | 없음 | 표시 |
| 검색 3 | 성공 | 14.247 | 0.159 | 없음 | 표시 |

실제 Ollama `lfm3:1.7b`로 Vue/Playwright에서 동일 입력을 실행했습니다. 미리보기 세 건 모두 작업 완료 후 HTTP 200과 iframe의 `QA-PREVIEW`를 확인했습니다. 검색 성공 두 건은 Bing의 실제 결과 `https://docs.python.org/`를 인용했습니다. 검색 2에서는 Bing이 8건을 반환했지만, 계획에 검색과 무관한 포트 작업이 들어갔고 이어진 셸 명령 두 건이 각각 60초 제한에 걸렸습니다. 180초 안에 최종 답변을 보지 못했습니다.

- pytest: `426 passed, 2 skipped, 6 warnings in 55.97s`.
- Vite: `✓ 60 modules transformed.` / `✓ built in 862ms` (`1c6c829`에서 실행, 이후 프런트 빌드 입력 변경 없음).
- mock E2E: `SUMMARY: 20 passed, 0 failed of 20`.
- 미해결: 새 로컬 작업에 포트를 넘길 때 이전 샌드박스가 종료되어, 그 샌드박스가 노출한 다른 포트도 닫힙니다. 포트별 수명은 독립적이지 않습니다.

## 버그 및 회귀 테스트

1. **중지했는데 목록에서는 실행 중** — WS `stop_session`은 태스크를 취소하고 완료 이벤트를 냈지만 `GET /api/v1/sessions`가 읽는 DB 상태는 변경하지 않았습니다. 기존 완료 상태를 저장하고 이미 끝난 태스크에는 종료 이벤트를 다시 내지 않습니다. `tests/test_hardening_coverage.py::test_ws_stop_session_cancels_the_runner_and_leaves`, `::test_ws_stop_session_keeps_the_status_of_an_already_finished_runner`.
2. **다른 작업의 만료 미리보기 주소 노출** — 이전 작업 결과가 같은 프롬프트의 관련 메모리로 선택됐고, 모델이 그 주소를 이번 주소와 함께 채팅에 출력했습니다. 이전 작업 결과를 계획에 전달할 때 만료된 미리보기 URL을 제거합니다. 이번 작업의 도구 결과나 외부 참고 링크는 그대로 유지합니다. 수정 후 iframe은 열렸고 만료 주소는 노출되지 않았으나, 모델은 최종 답변에 `[expired preview]` 표시를 인용했습니다. `tests/test_thinking_and_quality.py::test_preview_links_in_prior_task_memory_are_not_sent_to_the_model`. [수정 전](real-qa-preview-before.png) · [수정 후](real-qa-preview-after.png).

## 시각 검증

프런트 템플릿·스타일 변경은 없습니다. 동일 Playwright 실행에서 1440×900 / DPR 1 / `color_scheme=dark` / `locale=ko-KR`로 [라이브 공개 홈](real-qa-live-home-ko-dark.png)과 [클론 홈](real-qa-clone-home-ko-dark.png)을 촬영했습니다. `qa/tools/compare.py`: **PM 1.96%, SSIM 0.2056** (마스크 4,388px). 라이브는 로그아웃 공개 랜딩이고 클론은 로그인 후 앱에 해당하는 화면입니다. 라이브 `/app`은 `/login`으로 이동해 «로그인 또는 회원가입»을 표시했습니다. 로그인 후 동일 화면의 SSIM은 **미측정**입니다. 라이브 공유 URL은 한국어 재생 완료 배너만 표시했고, 대화/단계/컴퓨터 화면을 불러오지 않아 해당 쌍의 PM/SSIM도 **미측정**입니다. 로그인·챌린지는 우회하지 않았습니다.

## 검증 명령 (`4083f01`)

| 명령 | 출력 |
|---|---|
| `python -m pytest tests -q` | `412 passed, 2 skipped, 4 warnings in 51.87s` (동일 HEAD의 리뷰 수정 검증 결과) |
| `cd frontend && npx vite build` | `✓ 60 modules transformed.` / `✓ built in 857ms` |
| `NO_PROXY='*' bash -o pipefail qa/run_all.sh --shots <별도 경로>` | `SUMMARY: 20 passed, 0 failed of 20` (mock 모델·검색 fixture를 사용하는 별도 E2E) |

## 재현

```sh
# Ollama에서 lfm3:1.7b를 내려받고 Vite를 :5173에 실행한 뒤, 가상환경을 활성화한 셸에서 백엔드를 시작합니다.
NO_PROXY='*' DATA_DIR=/path/to/isolated-data DEFAULT_MODEL=ollama_chat/lfm3:1.7b \
  OLLAMA_BASE_URL=http://127.0.0.1:11434 SANDBOX_MODE=local python -m uvicorn app.main:app --port 8000
# 저장소 루트에서 실행합니다.
NO_PROXY='*' python qa/real_frontend_requests.py --out /path/to/measurements.jsonl --shots /path/to/shots
# 후속 수정만 확인하려면 --cases search timeout timeout-ko browser preview 를 지정합니다.
# 오류 주입용 프록시를 별도 프로세스로 띄우고, 백엔드 OLLAMA_BASE_URL을 :11435로 변경합니다.
python qa/real_frontend_requests.py --ollama-proxy
NO_PROXY='*' python qa/real_frontend_requests.py --cases retry --out /path/to/retry.jsonl
```
