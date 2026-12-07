# hark/fix-ui-search-1208 보고서 (2026-12-08)

브랜치: `hark/fix-ui-search-1208` (로컬 전용, push·merge·배포·main 변경·GitHub Actions 없음)

## 커밋
| 커밋 | 내용 |
|---|---|
| 96c2f4d | 검색 체인 수정 (이전 세션에서 커밋됨) |
| dd2fe64 | 프론트엔드 UI 수정 + e2e 문구 갱신 |
| cbce26b | 백엔드: 96c2f4d가 만든 pytest 회귀 수정 |
| 3185957 | 없는 작업 화면이 실제로 뜨도록 수정 + 작업 제목 '새 작업' 번역 |
| (이 문서) | 보고서 |

## 측정 결과 (전 → 후)
| 항목 | 기준(baseline) | 수정 후 (실측) |
|---|---|---|
| `npm run build` JS | 436.07 kB | 426.03 kB (gzip 133.67 kB), CSS 141.27 kB, 빌드 오류 0, 경고 1건(share-fixture.json 동적/정적 import 중복; 기준 때도 있었는지는 확인 안 함) |
| e2e `sh qa/run_all.sh` | 45/46 (share_link 실패) | 46/46 통과 (338 s, TaskView 수정 후 최종 실행). 중간 실행: 1차 45/46(Google 문구), 2차 46/46(340 s) |
| pytest `-x -q tests` | 585 passed / 10 skipped, 257.9 s | 612 passed / 2 skipped / 0 failed, 329.58 s (wall 332 s; Chromium 웹 테스트 포함. 3185957의 TaskView 2줄 수정 전에 측정. 같은 기기에서 다른 에이전트의 e2e가 동시에 돌던 중이라 시간은 부하 영향 가능) |

참고: 테스트 수가 585+10에서 612+2로 바뀐 것은 96c2f4d에서 `tests/test_quick_answer.py` 등이 추가되고 이 기기에서 건너뛰는 테스트가 줄었기 때문으로 보임(건너뛴 2건 사유는 개별 확인 안 함).

### 측정 중 발견·수정한 것
1. **e2e `public_login_and_signup_use_the_same_local_dialog` 실패** (1차 실행 45/46): 한국어 조사 수정('Google으로 계속하기' → 'Google로 계속하기')이 의도된 변경이라 테스트 문구만 갱신.
   1차 실행에서 기준 때 실패하던 share_link 테스트는 통과.
2. **pytest `test_manus_v2.py::test_webhook_methods_signature_and_lifecycle` 실패** (316 passed 후 -x로 중단, 2회 재현): e1c879a에서는 통과, 96c2f4d에서 실패 → 검색 커밋의 회귀. 원인: `'Run this task. MOCK_SCRIPT: …"Which input?"'`가 `is_fact_question`에서 '사실 질문'으로 분류돼 첫 단계가 강제 web_search로 바뀌고, 스크립트의 `message_ask_user`가 밀려 'waiting'에 못 감. 수정: `backend/app/agent/answer.py` 영어 작업 동사 목록에 `run|execute` 추가 (한국어 쪽은 이미 '실행' 포함). 수정 후 해당 테스트 + test_quick_answer 20건 통과, 전체 612 passed.
3. **없는 작업 화면이 표시되지 않음** (스크린샷 중 발견): `stores/session.js`의 `newState`가 제목 기본값을 `'New task'`로 넣어 `TaskView.vue`의 `!s.value.title` 조건이 항상 거짓 → 화면이 영영 안 뜸. 조건을 `!title || title === 'New task'`로 수정, 헤더 제목도 `'New task'`면 '새 작업'으로 번역. 수정 후 390/1440 모두 `[data-test=task-not-found]` 1개 렌더 확인.

## 바뀐 파일
프론트엔드 (dd2fe64, 3185957):
- `frontend/src/assets/brand-mark.svg`, `brand-word.svg` (추가: OpenBot 원래 로고), `manus-logo.svg`, `manus-word.svg` (삭제: 복사해 온 Manus 로고)
- `frontend/src/components/ManusBrand.vue`, `Sidebar.vue`, `task/ChatColumn.vue`, `task/ComputerPanel.vue`, `thinking/ThinkingPicker.vue`, `thinking/ToolChip.vue`
- `frontend/src/lib/i18n.js`, `lib/soon.js`(신규), `lib/toolLabel.js`
- `frontend/src/theme.css`
- `frontend/src/views/HomeView.vue`, `MobileHome.vue`, `PublicAuth.vue`, `PublicView.vue`, `TaskView.vue`

테스트: `qa/e2e_test.py` (Google 버튼 문구 1줄)
백엔드: `backend/app/agent/answer.py` (1줄)

## 고친 것
- theme.css 짝 안 맞는 중괄호
- Pretendard 한글 글꼴 적용(자체 호스팅 woff2)
- 복사된 Manus 로고 → OpenBot 원래 brand-mark/brand-word SVG
- 한국어 번역 보강(조사 '로' 교정 포함)
- 입력창 실행 중 정지 버튼
- 없는 작업 URL 화면('작업을 찾을 수 없습니다' + 홈으로) — 위 3번 수정으로 실제 동작
- 토스트를 컴퓨터 패널 밖으로 이동
- 미구현 버튼(음성, 마이크, 커넥터, 홈 첨부, 클라우드, 프로젝트 선택 등)에 '곧 지원' 토스트
- 답변 아래 다시 시도
- 터치 영역 44px
- 긴 단어 줄바꿈(word-break)
- 탭 이름
- 알 수 없는 도구 칩 표시
- 링크 복사 결과 안내

## 스크린샷 (수정 후)
전체 12장(390x844, 1440x900 × 홈·서랍·모델 메뉴·로그인 창·공개 홈·없는 작업): `/workspace/work/openbot/logs-1208/after-shots/`
핵심 6장: `/workspace/files/openbot/`
- `hark-1208-after-390-home.png`
- `hark-1208-after-390-drawer.png`
- `hark-1208-after-390-model-menu.png`
- `hark-1208-after-390-task-not-found.png`
- `hark-1208-after-1440-login-dialog.png`
- `hark-1208-after-1440-public-home.png`

데스크톱 '서랍'은 레일에 마우스를 올린 상태(데스크톱엔 별도 서랍 없음).

## 남은 문제 (미해결)
- **브랜드 문구·manus.im 링크**: 화면 곳곳에 'Manus' 문구('Manus에 오신 것을 환영합니다', '내 Manus', 'Manus 2.0 소개', 'Manus의 컴퓨터', 'Manus 계정의 로그인 정보')와 manus.im 링크가 남아 있음. 바꿀지·무엇으로 바꿀지는 소유자 결정 필요.
- 설정 화면 키 문자열이 모바일에서 줄바꿈이 어색함.
- '정상' 배지 대비 2.96:1 (WCAG AA 4.5:1 미달).
- 키 없는 휴대폰에서 사고 단계 선택기가 안 보임.
- 키 추가 완료 메시지가 영어.
- 검색 창이 휴대폰에서 화면 가운데에 뜸(하단 시트 아님).
- 없는 작업 URL을 열면 빈 세션 행이 만들어짐(백엔드가 join 때 세션 생성 추정; 화면은 이제 '찾을 수 없음'으로 뜨지만 행 자체는 남음).
- 공개 홈 소개 영상 썸네일의 'Introducing Manus 2.0' 글자 위에 재생 버튼이 겹침(스크린샷에서 확인).
- '새로운' 배지 번역 어색함('신규'/'NEW'가 자연스러움) — 문구 결정 필요.
- 빌드 경고: share-fixture.json 동적·정적 import 중복(기능 영향 없음으로 보임, 기준과 비교 안 함).

## 실행 환경 메모
- arm64 샌드박스에서 Playwright Chromium이 `libatk-1.0.so.0`을 못 찾음 → `LD_LIBRARY_PATH=/tmp/libs/usr/lib/aarch64-linux-gnu:/tmp/libs/lib/aarch64-linux-gnu`로 실행. `qa/run_all.sh`는 x86_64 경로(`/workspace/.libs/root`)만 처리함.
- 다른 에이전트(`/workspace/work/openbot/features/manus-clone`)와 겹치지 않게 포트 `BACKEND_PORT=8130 DEV_PORT=5283 PREVIEW_PORT=4290 FIXTURE_PORT=8939` 사용. 그 디렉터리는 건드리지 않음.
- 로그: `/workspace/work/openbot/logs-1208/` (pytest3.out, e2e*.out)
