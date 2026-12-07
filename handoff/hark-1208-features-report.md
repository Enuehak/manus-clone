# hark/features-1208 기능 보고 (2026-12-08 02:16 KST)

브랜치: hark/features-1208 (e1c879a 위 커밋 80edc0b, 27b5c84, 238d7c3). 로컬만, 푸시·배포 안 함.

## 인벤토리 (Playwright 클릭 측정, inv/inv.py, inv/inv2.py)
- 가짜/없음 22개 + 부분 1개 → 가짜 1개(동영상 만들기) + 정적 라벨 1개(Private mode)
- 고친 것: 홈 Cloud/프로젝트/첨부/커넥터, 음성 채팅·마이크(Web Speech API), 레일 Websites/Slides/Video, 알림(안 읽음 점 + 숨긴 탭 완료 알림), Use anywhere, 재시도, 작업 입력창 첨부, 에이전트가 쓴 파일 카드, 폰 8개 컨트롤
- 99% Manus 유사도 수치는 측정하지 않음

## 테스트 (모의 모델)
- pytest 585 passed/10 skipped → 591 passed/10 skipped/0 failed
- e2e 46/46 → 56/56 (qa/e2e_features.py 10개 추가)
- vite build 통과 (기존 CSS minify 경고 `}}` 1개)

## 남은 것
1. 동영상: 도구 없음, ffmpeg 없음 (sandbox/Dockerfile + make_video 도구 필요)
2. 음성: 브라우저 음성 서비스 의존
3. 미배포
4. 커넥터는 내장 도구 그룹 on/off만, 외부 OAuth 없음
5. "Manus's computer" 제목·manus 워드마크 남아 있음
6. 실모델이 upload/<file>을 실제로 읽는지 미검증
7. hark/fix-ui-search-1208과 loop.py, HomeView, MobileHome, ChatColumn, Sidebar, qa 스크립트에서 병합 충돌 예상
