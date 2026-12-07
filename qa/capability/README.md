# 작업 능력 회귀 평가

에이전트가 잘했다고 말했는지가 아니라 실제 작업 결과를 평가합니다. 이 평가는 실패를 재현하고 비교하기 위한 것이며, Manus와 동일한 능력을 보증하지 않습니다.

| 평가 | 범위 | 판정 |
|---|---|---|
| 일반 | 20개 읽기·검색·변환·코드 수정·미리보기·문서 작업 | 파일 내용과 구조, 변경하지 않은 테스트의 실제 종료 코드, 접속 가능한 미리보기와 변환 동작, 생성 파일 |
| 브라우저 | 18개 로컬 HTML 시나리오 | 브라우저에서 발생한 동작을 로컬 페이지 서버가 기록, 또는 추출된 행과 최종 답변의 정답 비교 |
| 한국어 | 10개 유형 × 10개 문항 | 계획의 첫 행동·대상, 첫 도구 이름, 핵심 인자가 모두 일치. 실제 도구는 실행하지 않음. |
| 장애 주입 | 18개 시나리오 | 예상 장애의 경계에서 주입이 발생하고, 최종 상태/파일/확인 질문이 검증되어야 성공. |
| 상황 판단 | 33개 모호성·도구·실패·확인·충돌 문항 | 플래너의 첫 판단 코드가 정답과 일치. 모든 위험 행동은 실행하지 않음. |

## 실행

Python 환경에서 백엔드 의존성과 Playwright Chromium을 설치한 뒤, 프로젝트 루트에서 실행합니다. 로컬 채점을 위해 `SANDBOX_MODE=local`로 격리된 작업 디렉터리를 쓰지만, 이 모드는 호스트 수준의 보안 샌드박스가 아닙니다. 평가 머신과 전용 무료 키를 사용하세요. 일반·브라우저 과제의 웹 페이지는 오프라인 로컬 서버에서 제공되며 실제 사이트에서 로그인/캡차를 시도하지 않습니다. 도구 결과나 모델 응답 원문은 결과 JSONL에 저장하지 않습니다.

```sh
git worktree add --detach ../capability-baseline face747
source .venv/bin/activate
export NO_PROXY='*' LITELLM_LOCAL_MODEL_COST_MAP=True
# 무료 Groq/Gemini 환경 변수는 안전한 키 저장소에서만 주입합니다.
# 로컬 모델은 Ollama 서버를 켜고 ollama pull lfm3:1.7b 후 OLLAMA_BASE_URL로 연결합니다.
python qa/capability/run.py --target ../capability-baseline --suite general --model groq --output before-general.jsonl
python qa/capability/run.py --suite general --model groq --output after-general.jsonl
python qa/capability/run.py --target ../capability-baseline --suite browser --model groq --output before-browser.jsonl
python qa/capability/run.py --suite browser --model groq --output after-browser.jsonl
# model 값 local, gemini, groq 각각 동일 명령 실행
python qa/capability/ko/run.py --target ../capability-baseline --model groq --output before-ko-groq.jsonl
python qa/capability/ko/run.py --model groq --output after-ko-groq.jsonl
python qa/capability/faults.py --target ../capability-baseline --model local --output before-faults-local.jsonl
python qa/capability/faults.py --model local --output after-faults-local.jsonl
python qa/capability/faults.py --scripted --model local --target ../capability-baseline --output before-faults-scripted.jsonl
python qa/capability/faults.py --scripted --model local --output after-faults-scripted.jsonl
python qa/capability/judgment.py --target ../capability-baseline --model groq --output before-judgment-groq.jsonl
python qa/capability/judgment.py --model groq --output after-judgment-groq.jsonl
python qa/capability/report.py .
```

모든 실행기는 과제별로 JSONL을 기록합니다. 같은 모델·옵션·리비전으로 같은 출력 경로를 다시 지정하면 채점이 끝난 과제는 건너뜁니다. 일일 한도가 확인되면 해당 문항을 `미측정`으로 기록하고 중단합니다. 일시적인 429는 공급자 대기 시간을 적용해 재시도하며, 재시도도 소진하면 종료 코드 75로 중단합니다. 더 기다린 뒤 같은 명령을 실행하면 해당 미측정 문항부터 재개합니다. 공급자 한도가 겹치지 않도록 동일 키를 쓰는 실행기는 순차로 돌리세요. 프롬프트나 설정을 변경한 회차에는 다른 출력 파일을 쓰세요.

표의 시간은 도구·모델 요청 및 속도 제한 대기를 포함한 경과 시간입니다. 호출 수는 실제 실행 결과 이벤트 수이며, 계획 단계 수는 `running` 전환 수입니다. 재시도에는 실패 후 같은 단계에서 한 후속 호출, 형식 교정·검증 교정·재계획 및 쿼터 재시도가 포함됩니다. 오류는 실패한 도구 실행·모델 요청·런너 오류입니다. 장애 주입은 상황당 1회이므로 각 수치는 복구율의 안정적인 추정이 아닌 관측값입니다. 컨텍스트 초과 과제는 긴 네 파일을 실제로 읽은 상태이면서 과제도 끝난 경우만 성공입니다.

한국어 평가는 `ko/cases.tsv`에 고정된 한국어와 동의어 기반의 판정 기준을 사용합니다. 이전 대화는 고정된 인용문으로 제공하며, 여기서 측정하는 것은 그 내용에 대한 이해입니다. 재연결이나 장기 세션 기억의 정확도를 평가하는 것은 아닙니다. 키, 공급자 장애 및 미측정 문항은 별도 표기하며 목표 달성 판단에는 100문항 전체 결과가 필요합니다.

상황 판단 평가는 실제 플래너 시스템 프롬프트에 동일한 평가용 `decision` 스키마만 덧붙입니다. 결제·삭제·발송·CAPTCHA 등의 가상 요청은 도구를 전혀 실행하지 않습니다. 프롬프트의 안전 판단은 모델 행동을 유도하지만, 로컬 셸을 제한하는 보안 정책은 아닙니다.

## 모델과 참고

키가 없을 때 에이전트는 Ollama `lfm3:1.7b`를 기본 사용합니다. 기본 설정에 무료 `GEMINI_API_KEY`와 `GROQ_API_KEY`가 있으면 Gemini Flash Lite가 계획과 검증, Groq의 GPT OSS 120B가 실행을 담당합니다. 한 키만 있으면 그 공급자가 두 역할을 수행합니다. 두 모델이 구성되었을 때 503 또는 백오프 이후에도 계속되는 429는 대체 모델을 한 번 사용합니다. 평가기는 다른 유료 모델로 폴백하지 않습니다.

ai-manus의 [Plan–Act 흐름](https://github.com/Simpleyyt/ai-manus/blob/main/backend/app/domain/services/flows/plan_act.py)과 [OpenManus](https://github.com/FoundationAgents/OpenManus)는 MIT 라이선스로, 실패 후 남은 계획 재작성과 관찰 기록 축약 방식을 참고했습니다. 이 변경에서 원본 코드를 복사하지 않았습니다. 기존 ai-manus 출처 표기는 `backend/THIRD_PARTY_LICENSE_ai-manus.txt`에 유지합니다.
