# Alexa 커스텀 스킬 연결 (누구 캔들 → 알렉사 → manus-clone)

누구 캔들에 알렉사를 연결한 계정(`jakeha2024@naver.com`)으로, Alexa Developer Console에서 **커스텀 스킬**을
하나 만들어 이 백엔드의 웹훅에 붙입니다. 스킬을 "개발 중" 상태로 두면 그 계정(에코/누구 캔들)에서만 쓸 수 있고,
심사는 필요 없습니다.

## 0. 준비
- 백엔드가 떠 있고 HTTPS Route가 있어야 합니다 (OpenShift: `oc get route backend -o jsonpath='{.spec.host}'`).
  배포 직후 브라우저로 `https://<route-host>/api/v1/alexa/webhook` 를 열면 `{"ok": true, ...}` 가 나오는지로
  Route가 백엔드까지 닿는지 먼저 확인하세요 (알렉사만 POST를 보냅니다).
- 웹훅 주소: `https://<route-host>/api/v1/alexa/webhook`
- (권장) 백엔드에 `ALEXA_SKILL_ID`를 설정합니다. 값은 스킬을 만든 뒤 콘솔 상단/`Skill ID`에서 확인합니다
  (`amzn1.ask.skill.xxxxxxxx-...`). 설정하면 이 스킬이 아닌 요청은 **403**으로 거절됩니다.
  비워 두면 아무 스킬이나 이 주소를 호출할 수 있습니다(로컬 개발용으로만).
  ```bash
  oc set env deploy/backend ALEXA_SKILL_ID=amzn1.ask.skill.xxxxxxxx
  oc rollout status deploy/backend
  ```

## 1. 스킬 만들기
1. https://developer.amazon.com/alexa/console/ask → **Create Skill**
2. 이름: `Manus` (호출 이름과 달라도 됩니다) · Primary locale: **Korean (KR)** · 모델: **Custom**
3. 호스팅: **Provision your own** (Alexa-hosted 아님 — 우리 서버가 답합니다)

## 2. 호출 이름·인텐트 모델
1. 왼쪽 **Build → Interaction Model → JSON Editor** → 아래 파일 내용을 통째로 붙여넣고 **Save Model** →
   **Build Model** (1~2분).
   - 한국어: [`interaction-model.ko-KR.json`](interaction-model.ko-KR.json) — 호출 이름 **마누스**
   - 영어를 같이 쓰려면 **Settings → Language**에서 English (US) 추가 후
     [`interaction-model.en-US.json`](interaction-model.en-US.json) — 호출 이름 **manus clone**
2. 모델은 자유 발화용 `AskAgentIntent` 하나(`query`, `AMAZON.SearchQuery`)와 기본 인텐트
   (Help/Stop/Cancel/Fallback)로 되어 있습니다. 웹훅은 슬롯 이름 `query`/`utterance`/`text`/`question` 중
   아무거나, 없으면 채워진 아무 슬롯이나 질문으로 읽습니다. `CatchAllIntent`로 직접 만들어도 동작합니다.

## 3. 엔드포인트
1. **Build → Endpoint**
2. **Service Endpoint Type: HTTPS**
3. Default Region: `https://<route-host>/api/v1/alexa/webhook`
4. 인증서: OpenShift Route의 인증서가 공인 CA면
   **"My development endpoint has a certificate from a trusted certificate authority"** 를 고릅니다.
   사설/자체 서명이면 Amazon이 호출을 거절하므로 Route에 공인 인증서를 붙이거나
   (개발용으로만) "sub-domain of a domain that has a wildcard certificate" 항목을 검토합니다.
5. **Save Endpoints**.

## 4. 시험
1. **Test** 탭 → **Development** 로 전환.
2. `알렉사, 마누스 열어` → "마누스입니다. 무엇이든 물어보세요."
3. `알렉사, 마누스에게 오늘 서울 날씨 물어봐` → 6초 안에 한두 문장 답.
4. 누구 캔들에서도 같은 계정으로 연결되어 있으면 "알렉사" 호출로 그대로 동작합니다.
   (누구 앱의 `ADD ALEXA` 연동 계정과 Developer Console 계정이 같아야 합니다.)

## 5. 동작과 한계 (정직하게)
| 항목 | 동작 |
|---|---|
| LaunchRequest | 안내 후 세션 유지(`shouldEndSession: false`) → 바로 질문 가능 |
| IntentRequest | 빠른 응답: 도구 없이 LLM 한 번, `ALEXA_ANSWER_TIMEOUT`(기본 6초) 안에 답 → `PlainText` 낭독 |
| 응답이 늦거나 실패 | `ALEXA_BACKGROUND_RUN=auto`면 같은 질문으로 **백그라운드 에이전트 작업**을 시작하고 "앱에서 확인해 달라"고 말함 (`always`는 항상, `off`는 시작 안 함) |
| SessionEndedRequest | 200 + `shouldEndSession: true` (말할 내용 없음) |
| 빈 질문 | "무엇을 물어보시겠어요?" 후 세션 유지 |
| 기록 | 음성 질문·답은 앱 세션 목록에 `🎤 ...` 제목으로 남음(이어서 보기·재생 가능) |

- **요청 서명 검증은 없습니다.** Alexa는 `SignatureCertChainUrl`/`Signature` 헤더로 요청을 서명하지만,
  이 백엔드는 그것을 확인하지 않습니다(인증서 체인을 매 요청 가져와야 해서 지금은 넣지 않았습니다).
  지금의 방어선은 ① HTTPS ② `ALEXA_SKILL_ID` 일치 ③ 공개 Route 주소를 아는 사람만 호출 가능, 세 가지입니다.
  주소가 새면 누구나 이 에이전트에 질문을 넣을 수 있으니 `ALEXA_SKILL_ID`를 꼭 설정하세요.
- 알렉사는 **응답을 나중에 밀어줄 수 없습니다**(Proactive Events 별도 등록 필요). 그래서 긴 작업은
  "앱에서 확인" 안내로 끝나고, 결과는 앱에서 봅니다.
- 스피커 답변은 최대 500자로 자르고, 마크다운·URL·코드·도구 호출 JSON은 낭독하지 않도록 걸러냅니다.
- `ALEXA_BACKGROUND_RUN=auto`에서 모델이 느리면 음성 질문마다 샌드박스가 하나 뜹니다
  (OpenShift에서는 Pod 1개 = 0.5 CPU). 자원이 아까우면 `off`로 두고 빠른 답만 쓰세요.
