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
| 같은 미리보기 재요청 | 수정 후 | 성공 — iframe 표시, 다른 세션 주소 0개 | 28.916 | 0.142 | 없음 | 표시 |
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

## 버그 및 회귀 테스트

1. **중지했는데 목록에서는 실행 중** — WS `stop_session`은 태스크를 취소하고 완료 이벤트를 냈지만 `GET /api/v1/sessions`가 읽는 DB 상태는 변경하지 않았습니다. 기존 완료 상태를 저장하고 이미 끝난 태스크에는 종료 이벤트를 다시 내지 않습니다. `tests/test_hardening_coverage.py::test_ws_stop_session_cancels_the_runner_and_leaves`, `::test_ws_stop_session_keeps_the_status_of_an_already_finished_runner`.
2. **다른 작업의 만료 미리보기 주소 노출** — 이전 작업 결과가 같은 프롬프트의 관련 메모리로 선택됐고, 모델이 그 주소를 이번 주소와 함께 채팅에 출력했습니다. 이전 작업 결과를 계획에 전달할 때 만료된 미리보기 URL을 제거합니다. 이번 작업의 도구 결과나 외부 참고 링크는 그대로 유지합니다. 수정 후 iframe은 열렸고 만료 주소는 노출되지 않았으나, 모델은 최종 답변에 `[expired preview]` 표시를 인용했습니다. `tests/test_thinking_and_quality.py::test_preview_links_in_prior_task_memory_are_not_sent_to_the_model`. [수정 전](real-qa-preview-before.png) · [수정 후](real-qa-preview-after.png).

## 시각 검증

프런트 템플릿·스타일 변경은 없습니다. 동일 Playwright 실행에서 1440×900 / DPR 1 / `color_scheme=dark` / `locale=ko-KR`로 [라이브 공개 홈](real-qa-live-home-ko-dark.png)과 [클론 홈](real-qa-clone-home-ko-dark.png)을 촬영했습니다. `qa/tools/compare.py`: **PM 1.96%, SSIM 0.2056** (마스크 4,388px). 라이브는 로그아웃 공개 랜딩이고 클론은 로그인 후 앱에 해당하는 화면입니다. 라이브 `/app`은 `/login`으로 이동해 «로그인 또는 회원가입»을 표시했습니다. 로그인 후 동일 화면의 SSIM은 **미측정**입니다. 라이브 공유 URL은 한국어 재생 완료 배너만 표시했고, 대화/단계/컴퓨터 화면을 불러오지 않아 해당 쌍의 PM/SSIM도 **미측정**입니다. 로그인·챌린지는 우회하지 않았습니다.

## 검증 명령

| 명령 | 출력 |
|---|---|
| `python -m pytest tests -q` | `397 passed, 3 skipped, 4 warnings in 34.76s` |
| `cd frontend && npx vite build` | `✓ 60 modules transformed.` / `✓ built in 866ms` |
| `NO_PROXY='*' bash -o pipefail qa/run_all.sh` | `SUMMARY: 20 passed, 0 failed of 20` (mock 모델·검색 fixture를 사용하는 별도 E2E) |

## 재현

```sh
# Ollama에서 lfm3:1.7b를 내려받고 Vite를 :5173에 실행한 뒤, 백엔드는 backend/에서 실행합니다.
NO_PROXY='*' DATA_DIR=/path/to/isolated-data DEFAULT_MODEL=ollama_chat/lfm3:1.7b \
  OLLAMA_BASE_URL=http://127.0.0.1:11434 SANDBOX_MODE=local python -m uvicorn app.main:app --port 8000
# 저장소 루트에서 실행합니다.
NO_PROXY='*' python qa/real_frontend_requests.py --out /path/to/measurements.jsonl --shots /path/to/shots
# 오류 주입용 프록시를 별도 프로세스로 띄우고, 백엔드 OLLAMA_BASE_URL을 :11435로 변경합니다.
python qa/real_frontend_requests.py --ollama-proxy
NO_PROXY='*' python qa/real_frontend_requests.py --cases retry --out /path/to/retry.jsonl
```
