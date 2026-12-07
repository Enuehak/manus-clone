# manus-clone (백엔드 + OpenShift 배포)

ai-manus(MIT, github.com/Simpleyyt/ai-manus)의 WS 프로토콜(v2)과 Plan-Act 구조를 참고한 에이전트 백엔드입니다. Manus의 독점 코드·브랜드 자산은 사용하지 않았습니다. 라이선스 고지: `backend/THIRD_PARTY_LICENSE_ai-manus.txt`.

## 구성
- `backend/` FastAPI. WS `/api/v1/ws/chat`로 plan/step/tool/message/thinking/status_update/wait/done 이벤트 스트리밍, `last_event_id`로 재개. 모델은 LiteLLM, 기본값은 키 없는 Ollama `lfm3:1.7b`. `POST /api/models`에 아무 API 키나 넣으면 접두사로 제공자 감지 → 검증 → 암호화 저장.
- `sandbox/` 작업별 컴퓨터 이미지(Ubuntu, Python, Node, Chromium, Xvfb+noVNC, 임의 UID).
- `deploy/openshift/` kustomize 매니페스트 + `setup.sh`. Docker 데몬 없이 작업마다 Pod 하나를 Kubernetes API로 생성·삭제.
- `backend/app/workers/` 분산 워커: 하위 작업을 GitHub Actions(`.github/workflows/worker-dispatch.yml`, 기본 Windows 러너)나 VPS/ssh 워커로 넘기고, 전부 실패하면 로컬·K8s 샌드박스로 폴백. `deploy/worker/` 참고.
- `backend/app/alexa.py` Alexa 커스텀 스킬 웹훅(`POST /api/v1/alexa/webhook`): 누구 캔들에 연결한 알렉사가 이 에이전트에 질문하고 답을 읽어줍니다. 설정·연결은 `deploy/alexa/README.md`.
- `frontend/API_CONTRACT.md` 프런트엔드용 이벤트/엔드포인트 계약.

### Manus API v2 호환 계층

- 백엔드의 `/v2/<method>`를 사용합니다. 프록시를 쓰는 경우 기존 `/api`와 별도로 `/v2`도 백엔드로 전달하세요. 프록시나 외부 URL을 쓰면 `PUBLIC_BASE_URL`을 설정하세요.
- `APP_TOKEN`을 설정한 뒤 **Settings → Models → Manus API v2 keys**에서 키를 발급합니다. 키는 발급 때만 표시되며, 호출 시 `x-manus-api-key` 헤더에 넣습니다. 이 키는 모델 제공자 키와 별개입니다.
- `file.upload` 응답의 `upload_url`에 파일을 PUT한 뒤 `file.id`를 사용합니다. 업로드·다운로드 URL은 만료되기 전까지 인증 수단이므로 프록시 액세스 로그 등에 남기지 마세요.
- 완료와 입력 대기는 `task_stopped` 웹훅의 `stop_reason` (`finish` 또는 `ask`)으로 구분합니다. `webhook.publicKey`의 공개키로 공식 RSA-SHA256 서명을 검증하세요. 일반 질문에는 `task.sendMessage`를 사용하고, `task.confirmAction`은 등록된 승인 동작에만 사용합니다.
- 이 앱은 단일 사용자입니다. Manus의 팀·외부 기기·커넥터·OAuth 서비스에 연결하지 않습니다.

## 한 번에 설치 (Red Hat Developer Sandbox)
1. 이 폴더를 GitHub 저장소로 push → Actions가 `ghcr.io/<owner>/manus-clone-backend`, `-sandbox` 이미지를 빌드합니다. GitHub Packages에서 두 이미지를 **Public**으로 바꾸세요(아니면 pull secret 필요).
2. 콘솔 우측 상단 "Copy login command"로 `oc login` 후:
```bash
OWNER=<github아이디소문자> ./deploy/openshift/setup.sh
```
모델 다운로드까지 끝나면 백엔드 주소와 APP_TOKEN 확인 명령이 출력됩니다.

## 로컬 개발
```bash
pip install -r backend/requirements.txt pytest
cd backend && DATA_DIR=./data SANDBOX_MODE=local DEFAULT_MODEL=ollama_chat/lfm3:1.7b OLLAMA_BASE_URL=http://localhost:11434 uvicorn app.main:app
python -m pytest -q tests   # mock 모델로 실행
```
`SANDBOX_MODE=local`은 격리가 없습니다(개발 전용).

## 분산 워커 (선택)
`WORKER_MODE=off`가 기본이며 이때는 기존 로컬/K8s 샌드박스만 씁니다. 켜면 `spawn_subagents` 작업이 워커 풀에 먼저 배정됩니다.
```bash
# GitHub Actions (토큰에 actions:write 필요, 저장소 시크릿 WORKER_CALLBACK_SECRET·변수 MC_WORKER_LLM_MODEL)
WORKER_MODE=auto GITHUB_WORKER_REPO=<owner/repo> GITHUB_WORKER_TOKEN=ghp_xxx \
GITHUB_WORKER_RUNNER_OS=windows-latest WORKER_CALLBACK_BASE=https://<백엔드주소> WORKER_CALLBACK_SECRET=<32바이트+>
# VPS/ssh 워커 (토큰은 DB에 Fernet 암호화, 상태 API에는 마스킹만 노출)
WORKER_POOL='[{"id":"vps1","url":"https://worker.example","token":"...","max_concurrency":4}]'
```
- 원격 팬아웃은 `MAX_SUBAGENTS`(로컬 Pod 보호용)에 묶이지 않습니다. 기본값은 풀 전체 동시성, `DISTRIBUTED_MAX_WORKERS=N`으로 상한 지정.
- 결과는 콜백(`POST /api/v1/workers/callback/{job_id}`, HMAC 서명)으로 늦게 도착해도 세션에 `worker` 이벤트로 반영됩니다.
- 상세·미검증 항목: `handoff/distributed-workers.md`.

## Alexa 커스텀 스킬 (누구 캔들 → 알렉사 → 에이전트)
누구 캔들에 알렉사를 연결한 뒤, Alexa Developer Console에서 커스텀 스킬을 만들고 웹훅 주소만 넣으면
"알렉사, 마누스 열어" / "알렉사, 마누스에게 오늘 날씨 물어봐"로 이 에이전트를 부를 수 있습니다.
연결 순서는 **[`deploy/alexa/README.md`](deploy/alexa/README.md)** (인텐트 모델 JSON 2개 포함).

- 엔드포인트: `POST /api/v1/alexa/webhook` — 앱 토큰 없이 동작하고, `ALEXA_SKILL_ID`가 설정된 경우 그 스킬 ID가 아니면 403.
- `LaunchRequest` 안내 후 세션 유지 · `IntentRequest` 6초 안에 한두 문장 `PlainText` 답 · `SessionEndedRequest` 200.
- 빠른 답이 `ALEXA_ANSWER_TIMEOUT`(기본 6초) 안에 안 나오면 같은 질문으로 백그라운드 에이전트 작업을 시작하고
  "앱에서 확인해 달라"고 말합니다(`ALEXA_BACKGROUND_RUN=auto|always|off`, 기본 `auto`).
- 음성 질문·답은 앱 세션 기록에 `🎤 ...` 제목으로 남습니다.

| 환경변수 | 기본값 | 뜻 |
|---|---|---|
| `ALEXA_SKILL_ID` | (빈 값) | 허용할 스킬 ID. 비우면 아무 스킬이나 호출 가능(로컬 개발용) |
| `ALEXA_ANSWER_TIMEOUT` | `6` | 빠른 답에 쓸 초. `0`이면 빠른 답을 건너뜀 |
| `ALEXA_BACKGROUND_RUN` | `auto` | `auto`: 빠른 답이 없을 때만 백그라운드 작업 · `always`: 항상 · `off`: 안 함 |
| `ALEXA_AUDIO` | `fixed` | 답을 MP3 `<audio>`로 응답. `fixed`: 내장 한국어 안내 문구만(개인 정보가 외부 TTS로 나가지 않음) · `auto`: 모델이 만든 한국어 답도 · `always` · `off`(PlainText) |
| `ALEXA_TTS_TIMEOUT` | `2.5` | 음성 합성에 쓸 최대 초. 넘기거나 실패하면 PlainText로 응답 |
| `TTS_ENGINE` | `auto` | `auto`/`edge`(edge-tts, 문장을 외부 서비스로 전송) · `off` |
| `TTS_VOICE_KO` | `ko-KR-SunHiNeural` | edge-tts 한국어 음성 |
| `PUBLIC_BASE_URL` | (빈 값) | Alexa가 MP3를 받아 갈 HTTPS 주소. 비우면 `X-Forwarded-Proto/Host`를 사용, HTTPS가 아니면 PlainText |

## 한계 (솔직하게)
- 기본 1.7B CPU 모델은 데모용입니다. 복잡한 다단계 작업은 API 키를 추가해야 제대로 됩니다.
- 쿼터(CPU 3코어 가정) 때문에 샌드박스 Pod는 동시에 약 2개(0.5 CPU/1Gi)까지입니다.
- Developer Sandbox는 12시간 뒤 Pod를 삭제/축소합니다. 데이터는 PVC에 남고 Deployment가 다시 띄웁니다.
- Alexa 웹훅은 **요청 서명(SignatureCertChainUrl/Signature)을 검증하지 않습니다**. 방어선은 HTTPS, `ALEXA_SKILL_ID`, 비공개 주소뿐입니다.
  알렉사는 응답을 나중에 밀어줄 수 없어서 긴 작업은 "앱에서 확인" 안내로 끝납니다(`deploy/alexa/README.md` §5).
- 미구현 목록은 `PROGRESS.md` 참고.
