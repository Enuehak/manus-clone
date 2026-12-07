# 운영 및 자동 복구

## 실행 중인 앱

- `GET /healthz`는 FastAPI가 요청을 처리할 수 있는지만 확인합니다. DB나 모델 공급자가 잠시 끊겨도 이 때문에 프로세스를 재시작하지 않습니다.
- `GET /readyz` (라우트 경유 `/api/readyz`)는 SQLite 쓰기 트랜잭션과 롤백, DB·데이터·임시 파일시스템 여유, 모델 공급자 연결을 검사합니다. 실패하면 HTTP 503과 `checks.db`, `checks.disk`, `checks.model`을 반환합니다. Ollama는 `/api/tags`에서 설정한 모델이 설치되어 있는지 확인합니다. 다른 공급자는 사용자 데이터 없는 짧은 모델 요청을 보내므로 탐침에도 사용량이 발생할 수 있습니다.
- 백엔드는 기본 60초마다 백그라운드 관리 루프를 실행합니다. 실시간 스트림에 기록된 이벤트가 작업 진행 하트비트입니다. 마지막 기록 이후 기본 2시간 동안 진척이 없는 실행은 취소하고 실패로 표시합니다. 백엔드 시작 시 메모리에 실행이 없는 기존 `running` 작업도 실패로 표시합니다. 명령이나 외부 요청의 중복 실행을 막기 위해 자동 재실행하지 않습니다. `waiting`(사용자 입력 대기)은 그대로 남습니다. 결과를 제출하지 않은 원격 작업은 기존 `WORKER_ASYNC_TIMEOUT` 이후 만료합니다.
- 더 이상 샌드박스가 없는 세션의 미리보기 등록을 제거합니다. 로컬은 전용 임시 디렉터리에서 하루 지난 비활성 작업 공간과 그 안에서 실행 중인 프로세스를 정리합니다. OpenShift는 Pod 기한과 완료·실패 Pod 삭제를 사용하며, Pod 소유 Service/Route도 함께 제거됩니다.
- SQLite는 시작 시 및 기본 매일 `quick_check`를 실행하고 SQLite 온라인 백업으로 스냅샷을 생성합니다. 백업은 기본적으로 DB 옆 `backups/`에 최근 3개를 남깁니다. 공간이 부족하면 이전 백업부터 지워 공간을 확보하되, 새 백업을 검증하기 전에는 마지막 백업을 남깁니다. 기본 주 1회, 작업이 없고 회수 가능한 공간과 디스크 여유가 충분할 때만 `VACUUM`을 시도합니다. DB 손상은 로그로 알리고 임의로 덮어쓰지 않습니다.
- 원시 모델 디버그 로그(`LLM_DEBUG_LOG`, 기본 비활성)는 기록 시 크기 기준으로 회전합니다. 사용자 데이터가 들어갈 수 있으므로 정상 운영에서 켜지 마세요. 샌드박스의 브라우저 로그는 작업 공간과 함께 제거합니다. 서비스 표준 출력은 OpenShift의 컨테이너 로그 또는 systemd journal이 관리합니다.
- `LLM_FALLBACK_MODELS`에 LiteLLM 모델 ID를 쉼표로 나열하면 기본 모델이 연결·서버·시간 초과·제한·인증·모델 미존재 오류를 낼 때 순서대로 시도합니다. 기존 사용자 키나 선택 모델을 바꾸지 않으며, 등록된 사용자 키와 해당 요청은 다른 공급자에게 보내지 않습니다. 운영자가 설정한 기본 경로에 한해, 대체 공급자가 요청 내용을 처리할 수 있으므로 조직의 데이터 정책에 따라 구성하세요. 대체 모델의 자격 증명은 LiteLLM 표준 공급자 환경변수에 둡니다.

| 환경변수 | 기본값 |
| --- | --- |
| `OPS_ENABLED` | `1` (관리 루프만 제어, probes는 유지) |
| `OPS_INTERVAL_SECONDS` / `OPS_STALE_SECONDS` / `OPS_SANDBOX_SECONDS` | `60` / `7200` / `86400` |
| `OPS_MIN_FREE_BYTES` | `67108864` (64 MiB) |
| `OPS_PROVIDER_TIMEOUT` / `OPS_PROVIDER_TTL_SECONDS` | `4` / `60` (probe 전체 시간 제한 / 결과 캐시) |
| `OPS_BACKUP_DIR` / `OPS_BACKUP_SECONDS` / `OPS_BACKUP_KEEP` | DB 옆 `backups/` / `86400` / `3` |
| `OPS_INTEGRITY_SECONDS` / `OPS_VACUUM_SECONDS` | `86400` / `604800`; 각각 `0`으로 비활성화 |
| `OPS_LOG_BYTES` / `OPS_LOG_KEEP` | `5242880` / `2` (현재 파일 외 회전본 개수) |
| `LLM_FALLBACK_MODELS` | 빈 값 (외부 전환 없음) |

세션에 설정한 작업/원격 작업 제한 시간이 길다면 `OPS_STALE_SECONDS`를 가장 긴 단일 작업 제한 시간보다 크게 설정하세요. SQLite 기반 백엔드는 프로세스와 복제본을 각각 하나만 실행합니다.

## OpenShift Developer Sandbox

배포에 startup·liveness·readiness probe, 요청량·한도, `restartPolicy: Always`가 설정됩니다. 기본 백업은 백엔드가 자기 PVC에서 수행하므로 추가 Pod 쿼터를 사용하지 않습니다. 선택적 `manus-db-backup` CronJob은 기본 일시 중지입니다. 필요할 때 쿼터와 동일 노드 RWO PVC 동시 마운트를 확인한 후 `oc patch cronjob/manus-db-backup --type=merge -p '{"spec":{"suspend":false}}'`로 활성화하세요. CronJob은 별도 `/data/cron-backups`에 기록하고 백엔드의 데이터 PVC에 있으므로 PVC 자체를 잃으면 양쪽 모두 유실됩니다. 장애 복구용으로 접근이 제한된 별도 저장소에도 보관하세요.

- 먼저 `oc get pods,jobs,cronjobs`, `oc get events --sort-by=.lastTimestamp`, `oc describe pod <pod>`를 확인합니다. 백엔드는 `oc logs deployment/<backend>`, 재시작 직전 로그는 `oc logs <pod> --previous`에서 확인합니다. 표준 매니페스트에서 배포 이름은 `backend` / `ollama`, live 매니페스트에서는 `mc-backend` / `mc-ollama`입니다.
- 준비 상태의 모델 검사만 실패하면 `oc exec deploy/<ollama> -- ollama list`에서 모델 설치 여부와 `OLLAMA_BASE_URL`을 확인합니다. DB 또는 디스크 검사 실패 시 PVC 마운트 권한과 `df -h /data`를 확인합니다. 임의로 DB의 WAL/SHM 파일을 지우지 마세요.
- 이미지를 변경한 뒤 `oc rollout status deployment/<backend>`를 확인합니다. 문제가 새 이미지에서만 발생하면 `oc rollout undo deployment/<backend>`를 사용합니다. 실패한 작업은 원래 외부 변경이 적용됐는지 확인한 뒤에만 다시 제출하세요.

## 로컬 systemd

저장소를 `~/repos/manus-clone`에 둔 뒤 `.venv`에 백엔드 의존성을 설치하고 `npm ci --prefix frontend` 및 `npm run build --prefix frontend`를 실행합니다. 다른 설치 경로면 유닛의 `WorkingDirectory`와 `ExecStart`를 맞춥니다.

```sh
install -d ~/.config/systemd/user
install -m 644 deploy/systemd/manus-{backend,frontend}.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now manus-frontend.service manus-backend.service
journalctl --user -u manus-backend.service -u manus-frontend.service
```

두 서비스는 `Restart=always`로 실행합니다. 프런트엔드는 로컬 전용 Vite preview(`127.0.0.1:4180`), 백엔드는 `127.0.0.1:8000`에 바인딩됩니다. `node`가 systemd PATH에 없으면 `~/.config/manus-clone/frontend.env`에 PATH를 지정합니다. 백엔드 비밀값이 필요하면 `~/.config/manus-clone/backend.env`를 권한 0600으로 관리하고 커밋하지 않습니다. 사용자가 로그아웃한 뒤에도 서비스가 필요하면 호스트 관리자와 `loginctl enable-linger` 설정을 확인하세요.

## SQLite 수동 복구

1. 스냅샷을 안전한 위치에 복사하고 `sqlite3 /path/to/snapshot.sqlite3 'PRAGMA integrity_check;'` 결과가 `ok`인지 확인합니다. 복구 대상에는 DB 외에도 아티팩트와 기존 암호화 키가 필요합니다. 이 백업은 SQLite만 포함합니다.
2. 백엔드와 백업 CronJob을 중지합니다. OpenShift에서는 `oc scale deployment/<backend> --replicas=0` 후 기존 Pod가 종료된 것을 확인하고 승인된 PVC 마운트용 작업에서 복구합니다. 로컬에서는 `systemctl --user stop manus-backend.service`를 사용합니다.
3. 기존 DB·WAL·SHM을 함께 격리 보관한 다음 검증된 백업을 DB 경로에 복사합니다. 이전 WAL/SHM을 복구 DB와 섞지 말고, 원래 DB에 적용된 파일 소유권·권한을 맞춥니다.
4. 백엔드를 다시 시작하고 `/readyz`, 기존 세션과 아티팩트 조회를 확인합니다. 정상 확인 후 필요하면 CronJob을 재활성화합니다.

## 저장소 자동 유지보수 및 알림

- **Nightly regression checks**는 매일 03:37 UTC에 기본 브랜치의 pytest, Vite 빌드, Playwright e2e를 실행합니다. 실패 시 `autonomy-regression` 이슈를 열거나 기존 열린 이슈에 실패 실행 링크를 댓글로 남기고, 다음 성공 시 닫습니다. Actions의 실행 로그와 Issues 라벨에서 확인합니다. 검증과 결과 보고는 한 번에 한 잡씩 실행되며 이미지 빌드와 워커 디스패치는 호출하지 않습니다.
- **Dependabot**은 매주 수요일 pip, npm, GitHub Actions, Docker 갱신 PR을 엽니다. 자동 머지는 활성화하지 않습니다. **Secret scan**은 PR, `main` 푸시, 매주 화요일 순회 때 Git 이력을 스캔하며 발견 값을 로그에서 가립니다. 탐지된 실제 자격 증명은 우선 폐기·교체하세요.
- **Post-deployment smoke**는 배포 시스템이 GitHub에 성공 `deployment_status`를 게시하고 저장소 변수 `LIVE_URL`이 설정된 경우에만 실행합니다. 배포 환경은 `LIVE_ENVIRONMENT`(기본 `production`)와 일치해야 합니다. 기존 이미지 워크플로는 빌드만 하므로 배포 이벤트를 대신 게시하지 않습니다. `setup.sh`로 OpenShift를 배포할 때는 셸 환경에 `LIVE_URL`을 설정하면 롤아웃 직후 동일한 스모크 테스트를 실행합니다. `LIVE_URL`에는 프런트엔드와 `/api`를 제공하는 공개 HTTPS URL을 넣습니다. 실패는 Actions 또는 배포 스크립트 출력에서 확인합니다.
- 로컬에서 `.venv`와 Node 22 이상을 활성화한 뒤 `python -m pytest tests -q`, `(cd frontend && npx vite build)`, `sh qa/run_all.sh`, `actionlint`를 실행합니다. 브라우저가 없으면 먼저 `python -m playwright install chromium`을 실행합니다. e2e 로그와 스크린샷 경로는 스크립트가 출력합니다.

## 자가 개선 및 사이트 품질

- 설정 → Self-improvement에서 교훈을 끄거나 삭제하고, 버그 상태와 개선 시도 기록을 볼 수 있습니다. 교훈과 버그 기록에는 프롬프트, 명령 인자, 예외 메시지, 브라우저 URL을 저장하지 않습니다.
- Nightly의 mock 평가 점수는 `autonomy-eval`에 저장합니다. Site quality는 매일 05:13 UTC 또는 수동 실행 시 `qa/live/`의 기준 이미지와 mock 앱을 비교합니다. JSON·Markdown·차이 이미지는 `site-quality`에서 확인합니다. SSIM 0.98 미달은 동일 이슈에 갱신하고, 이전 측정 대비 0.002 이상 하락은 실행을 실패 처리합니다.
- 내장 코드 개선은 기본 꺼짐입니다. Docker 데몬에 접근 가능한 전용 운영 환경에서 `docker build -f sandbox/self-improve.Dockerfile -t manus-self-improve-local .`로 검사 이미지를 만드세요. 그 후 `SELF_IMPROVE_ENABLED=1`, `SELF_IMPROVE_SANDBOX_IMAGE=manus-self-improve-local`, `SELF_IMPROVE_REPOSITORY=owner/repo`, `SELF_IMPROVE_BASE=<base-branch>`를 설정합니다. 앱은 읽기 가능한 공개 저장소를 대상으로 별도 Git 사본과 오프라인 검사 컨테이너를 사용하며, 실행 중인 앱 디렉터리는 수정하지 않습니다.
- GitHub 자격 증명은 인증을 켠 앱의 `PUT /api/v1/settings/self-improve/github-key`에 `{"token":"…"}`으로 등록합니다. 비워서 폐기할 수 있습니다. 키가 없으면 검증된 변경을 `DATA_DIR/improvement-patches`에만 저장합니다. `SELF_IMPROVE_AUTOMERGE=1`인 경우에도 필수 상태 검사를 확인한 브랜치에서만 GitHub auto-merge를 요청합니다. GitHub 쪽에서 브랜치 보호와 필수 CI를 계속 유지하세요.
- 최대 하루 2회(UTC), 1시간 간격으로 시도하며 연속 3회 실패 후 중단합니다. 중단 시 감사 기록과 설정을 점검하기 전까지 기능을 끄세요. 운영자가 원인을 해결하고 다시 시도하려면 백업 후 감사 기록을 보존한 채 최근 실패 상태를 검토하세요. Docker 접근이 없는 OpenShift 기본 배포에서는 이 기능을 켜지 않습니다.
