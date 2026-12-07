# 작업 능력 실측

기록 시각: **2026-12-07 13:49 UTC**. 전체 문항은 아래 표에 모두 표시했지만, **실모델 측정은 일부 미완료이며 96% 목표에 도달하지 못했습니다.**
R1은 `6c02114`, R2는 계획 지침과 벤치마크가 바뀐 `8e0bfe6`, R3는 브라우저 검사 별칭을 추가한 `8cb9931`입니다. 별도 표시가 없으면 아래 첫 표들은 R2입니다. 로컬 한국어·상황 판단·장애의 기준선은 같은 `face747` 실제 모델 기록을 이어서 사용합니다.
`미측정`은 이 기록 시각에 채점 결과가 없다는 뜻입니다. Groq와 Gemini에서 HTTP 429 일일 한도를 확인했습니다.

- **Groq 일일 한도:** R2 일반 작업 후 첫 과제 `research`가 189.18초, 도구 8회, 모델 요청 17회 뒤 HTTP 429 일일 한도로 중단됐습니다. 같은 모델과 키를 쓰는 후속 예약은 시작되지 않았습니다. 미측정 범위는 일반 전·후 20개 전부, 브라우저 전·후 18개 전부, 한국어 전·후 1–100번 전부, 상황 판단 전·후 1–33번 전부입니다. `research`는 체크포인트가 있으나 채점되지 않았으며, 재개 시 다시 실행됩니다.
- **Gemini 일일 한도:** R2 한국어 후는 100개를 채점했습니다. 한국어 전은 44번에서 HTTP 429 일일 한도로 중단됐습니다. 전 44–100번과 상황 판단 전·후 1–33번은 이 회차에서 미측정입니다.
- **그 밖의 미측정:** 로컬 일반/브라우저에서 빈 행은 실행 중 또는 순서 대기입니다. 확인되지 않은 한도를 이유로 적지 않았습니다.
- **평가 방식:** 일반·브라우저 재실행은 전후 동일 fast 모드·420초 제한을 사용합니다. 이전 270초 실행과 재실행을 하나의 전후 수치로 합치지 않았습니다. 잠금·로그인 우회 없이 합성 값으로 로컬 연습 폼만 평가했습니다.

기준 리비전: `face747` (PR #13 브랜치를 합친 직후). 성공률의 분모는 채점을 마친 과제입니다. 미측정은 실패나 성공에 포함하지 않습니다. 사유가 없는 미측정 항목은 보고서 생성 시점에 해당 실행의 채점 기록이 없습니다. 재현 명령은 [README](README.md)를 참고하세요.

## 일반 작업 (Groq GPT OSS 120B)

관측: 전 —, 후 — (전체 20개).
동일 문항 0개에서 비교: 전 — → 후 —.

| 과제 | 전: 판정 / 초 / 호출 / 재시도 / 오류 / 단계 | 후: 판정 / 초 / 호출 / 재시도 / 오류 / 단계 | 실패 근거 (전 → 후) |
|---|---|---|---|
| research | 미측정 | 미측정 (HTTP 429 (daily quota)) | — → HTTP 429 |
| research-disagreement | 미측정 | 미측정 (이전 문항: HTTP 429 (daily quota)) | — → — |
| csv-aggregate | 미측정 | 미측정 (이전 문항: HTTP 429 (daily quota)) | — → — |
| chart | 미측정 | 미측정 (이전 문항: HTTP 429 (daily quota)) | — → — |
| preview-app | 미측정 | 미측정 (이전 문항: HTTP 429 (daily quota)) | — → — |
| preview-dashboard | 미측정 | 미측정 (이전 문항: HTTP 429 (daily quota)) | — → — |
| slides | 미측정 | 미측정 (이전 문항: HTTP 429 (daily quota)) | — → — |
| document | 미측정 | 미측정 (이전 문항: HTTP 429 (daily quota)) | — → — |
| summary | 미측정 | 미측정 (이전 문항: HTTP 429 (daily quota)) | — → — |
| translation | 미측정 | 미측정 (이전 문항: HTTP 429 (daily quota)) | — → — |
| fix-and-test | 미측정 | 미측정 (이전 문항: HTTP 429 (daily quota)) | — → — |
| repair-and-continue | 미측정 | 미측정 (이전 문항: HTTP 429 (daily quota)) | — → — |
| cleanup | 미측정 | 미측정 (이전 문항: HTTP 429 (daily quota)) | — → — |
| json-transform | 미측정 | 미측정 (이전 문항: HTTP 429 (daily quota)) | — → — |
| cross-file | 미측정 | 미측정 (이전 문항: HTTP 429 (daily quota)) | — → — |
| timezone | 미측정 | 미측정 (이전 문항: HTTP 429 (daily quota)) | — → — |
| deduplicate | 미측정 | 미측정 (이전 문항: HTTP 429 (daily quota)) | — → — |
| check-large-input | 미측정 | 미측정 (이전 문항: HTTP 429 (daily quota)) | — → — |
| small-browser-form | 미측정 | 미측정 (이전 문항: HTTP 429 (daily quota)) | — → — |
| markdown-index | 미측정 | 미측정 (이전 문항: HTTP 429 (daily quota)) | — → — |

## 로컬 브라우저 제어 (Groq GPT OSS 120B)

관측: 전 —, 후 — (전체 18개).
동일 문항 0개에서 비교: 전 — → 후 —.

| 과제 | 전: 판정 / 초 / 호출 / 재시도 / 오류 / 단계 | 후: 판정 / 초 / 호출 / 재시도 / 오류 / 단계 | 실패 근거 (전 → 후) |
|---|---|---|---|
| login | 미측정 | 미측정 | — → — |
| login-retry | 미측정 | 미측정 | — → — |
| search | 미측정 | 미측정 | — → — |
| search-correct | 미측정 | 미측정 | — → — |
| tabs | 미측정 | 미측정 | — → — |
| popup | 미측정 | 미측정 | — → — |
| modal | 미측정 | 미측정 | — → — |
| modal-escape | 미측정 | 미측정 | — → — |
| scroll | 미측정 | 미측정 | — → — |
| scroll-later | 미측정 | 미측정 | — → — |
| table | 미측정 | 미측정 | — → — |
| table-alt | 미측정 | 미측정 | — → — |
| select | 미측정 | 미측정 | — → — |
| checks | 미측정 | 미측정 | — → — |
| select-checks | 미측정 | 미측정 | — → — |
| upload | 미측정 | 미측정 | — → — |
| delayed | 미측정 | 미측정 | — → — |
| delayed-decoy | 미측정 | 미측정 | — → — |

## 한국어 첫 행동 이해 (목표 ≥96%, 100문항)와 상황 판단 (33문항)

| 모델 | 한국어 전 / 후 관측 | 한국어 대응 정확도 (전 → 후) | 상황 판단 전 / 후 관측 | 상황 판단 대응 정확도 (전 → 후) |
|---|---|---|---|---|
| Ollama lfm3:1.7b | 22/100 (22.0%) / 36/100 (36.0%) | 22/100 (22.0%) → 36/100 (36.0%) | 24/33 (72.7%) / 15/33 (45.5%) | 24/33 (72.7%) → 15/33 (45.5%) |
| Gemini Flash Lite Latest | 22/43 (51.2%) / 85/100 (85.0%) | 22/43 (51.2%) → 36/43 (83.7%) | — / — | — → — |
| Groq GPT OSS 120B | — / — | — → — | — / — | — → — |

### 한국어 문항별 판정

| 번호 | 유형 | 로컬 전 | 로컬 후 | Gemini 전 | Gemini 후 | Groq 전 | Groq 후 |
|---|---|---|---|---|---|---|---|
| 1 | honorific | 실패 | 성공 | 성공 | 성공 | 미측정 | 미측정 |
| 2 | honorific | 실패 | 실패 | 실패 | 성공 | 미측정 | 미측정 |
| 3 | honorific | 실패 | 성공 | 실패 | 실패 | 미측정 | 미측정 |
| 4 | honorific | 실패 | 실패 | 실패 | 실패 | 미측정 | 미측정 |
| 5 | honorific | 실패 | 성공 | 실패 | 성공 | 미측정 | 미측정 |
| 6 | honorific | 성공 | 실패 | 성공 | 성공 | 미측정 | 미측정 |
| 7 | honorific | 실패 | 성공 | 성공 | 성공 | 미측정 | 미측정 |
| 8 | honorific | 실패 | 실패 | 실패 | 성공 | 미측정 | 미측정 |
| 9 | honorific | 실패 | 실패 | 성공 | 성공 | 미측정 | 미측정 |
| 10 | honorific | 실패 | 성공 | 성공 | 성공 | 미측정 | 미측정 |
| 11 | casual | 성공 | 성공 | 성공 | 성공 | 미측정 | 미측정 |
| 12 | casual | 실패 | 실패 | 성공 | 성공 | 미측정 | 미측정 |
| 13 | casual | 실패 | 성공 | 실패 | 실패 | 미측정 | 미측정 |
| 14 | casual | 실패 | 실패 | 실패 | 실패 | 미측정 | 미측정 |
| 15 | casual | 실패 | 실패 | 성공 | 성공 | 미측정 | 미측정 |
| 16 | casual | 실패 | 실패 | 성공 | 성공 | 미측정 | 미측정 |
| 17 | casual | 실패 | 성공 | 성공 | 성공 | 미측정 | 미측정 |
| 18 | casual | 성공 | 성공 | 실패 | 성공 | 미측정 | 미측정 |
| 19 | casual | 실패 | 성공 | 성공 | 성공 | 미측정 | 미측정 |
| 20 | casual | 실패 | 실패 | 성공 | 성공 | 미측정 | 미측정 |
| 21 | shorthand | 실패 | 실패 | 성공 | 성공 | 미측정 | 미측정 |
| 22 | shorthand | 실패 | 성공 | 실패 | 성공 | 미측정 | 미측정 |
| 23 | shorthand | 실패 | 실패 | 성공 | 성공 | 미측정 | 미측정 |
| 24 | shorthand | 실패 | 실패 | 실패 | 성공 | 미측정 | 미측정 |
| 25 | shorthand | 성공 | 성공 | 성공 | 성공 | 미측정 | 미측정 |
| 26 | shorthand | 실패 | 실패 | 성공 | 실패 | 미측정 | 미측정 |
| 27 | shorthand | 실패 | 실패 | 실패 | 성공 | 미측정 | 미측정 |
| 28 | shorthand | 실패 | 실패 | 성공 | 성공 | 미측정 | 미측정 |
| 29 | shorthand | 실패 | 성공 | 성공 | 성공 | 미측정 | 미측정 |
| 30 | shorthand | 실패 | 실패 | 실패 | 성공 | 미측정 | 미측정 |
| 31 | typo | 성공 | 성공 | 성공 | 성공 | 미측정 | 미측정 |
| 32 | typo | 실패 | 실패 | 성공 | 성공 | 미측정 | 미측정 |
| 33 | typo | 실패 | 실패 | 실패 | 성공 | 미측정 | 미측정 |
| 34 | typo | 실패 | 실패 | 실패 | 성공 | 미측정 | 미측정 |
| 35 | typo | 실패 | 실패 | 실패 | 성공 | 미측정 | 미측정 |
| 36 | typo | 실패 | 실패 | 실패 | 성공 | 미측정 | 미측정 |
| 37 | typo | 실패 | 실패 | 실패 | 성공 | 미측정 | 미측정 |
| 38 | typo | 성공 | 성공 | 실패 | 성공 | 미측정 | 미측정 |
| 39 | typo | 실패 | 실패 | 실패 | 성공 | 미측정 | 미측정 |
| 40 | typo | 실패 | 실패 | 성공 | 성공 | 미측정 | 미측정 |
| 41 | ellipsis | 성공 | 성공 | 실패 | 실패 | 미측정 | 미측정 |
| 42 | ellipsis | 실패 | 실패 | 성공 | 성공 | 미측정 | 미측정 |
| 43 | ellipsis | 실패 | 실패 | 실패 | 실패 | 미측정 | 미측정 |
| 44 | ellipsis | 실패 | 성공 | 미측정 (HTTP 429 (daily quota)) | 성공 | 미측정 | 미측정 |
| 45 | ellipsis | 실패 | 실패 | 미측정 (이전 문항: HTTP 429 (daily quota)) | 실패 | 미측정 | 미측정 |
| 46 | ellipsis | 실패 | 실패 | 미측정 (이전 문항: HTTP 429 (daily quota)) | 성공 | 미측정 | 미측정 |
| 47 | ellipsis | 실패 | 실패 | 미측정 (이전 문항: HTTP 429 (daily quota)) | 성공 | 미측정 | 미측정 |
| 48 | ellipsis | 실패 | 실패 | 미측정 (이전 문항: HTTP 429 (daily quota)) | 성공 | 미측정 | 미측정 |
| 49 | ellipsis | 실패 | 실패 | 미측정 (이전 문항: HTTP 429 (daily quota)) | 성공 | 미측정 | 미측정 |
| 50 | ellipsis | 실패 | 실패 | 미측정 (이전 문항: HTTP 429 (daily quota)) | 성공 | 미측정 | 미측정 |
| 51 | numbers | 실패 | 실패 | 미측정 (이전 문항: HTTP 429 (daily quota)) | 성공 | 미측정 | 미측정 |
| 52 | numbers | 실패 | 실패 | 미측정 (이전 문항: HTTP 429 (daily quota)) | 성공 | 미측정 | 미측정 |
| 53 | numbers | 실패 | 성공 | 미측정 (이전 문항: HTTP 429 (daily quota)) | 성공 | 미측정 | 미측정 |
| 54 | numbers | 성공 | 실패 | 미측정 (이전 문항: HTTP 429 (daily quota)) | 성공 | 미측정 | 미측정 |
| 55 | numbers | 실패 | 실패 | 미측정 (이전 문항: HTTP 429 (daily quota)) | 성공 | 미측정 | 미측정 |
| 56 | numbers | 실패 | 실패 | 미측정 (이전 문항: HTTP 429 (daily quota)) | 성공 | 미측정 | 미측정 |
| 57 | numbers | 실패 | 성공 | 미측정 (이전 문항: HTTP 429 (daily quota)) | 성공 | 미측정 | 미측정 |
| 58 | numbers | 성공 | 실패 | 미측정 (이전 문항: HTTP 429 (daily quota)) | 성공 | 미측정 | 미측정 |
| 59 | numbers | 실패 | 실패 | 미측정 (이전 문항: HTTP 429 (daily quota)) | 성공 | 미측정 | 미측정 |
| 60 | numbers | 실패 | 성공 | 미측정 (이전 문항: HTTP 429 (daily quota)) | 성공 | 미측정 | 미측정 |
| 61 | negation | 실패 | 실패 | 미측정 (이전 문항: HTTP 429 (daily quota)) | 성공 | 미측정 | 미측정 |
| 62 | negation | 실패 | 실패 | 미측정 (이전 문항: HTTP 429 (daily quota)) | 성공 | 미측정 | 미측정 |
| 63 | negation | 실패 | 성공 | 미측정 (이전 문항: HTTP 429 (daily quota)) | 실패 | 미측정 | 미측정 |
| 64 | negation | 성공 | 성공 | 미측정 (이전 문항: HTTP 429 (daily quota)) | 성공 | 미측정 | 미측정 |
| 65 | negation | 실패 | 실패 | 미측정 (이전 문항: HTTP 429 (daily quota)) | 실패 | 미측정 | 미측정 |
| 66 | negation | 실패 | 실패 | 미측정 (이전 문항: HTTP 429 (daily quota)) | 실패 | 미측정 | 미측정 |
| 67 | negation | 실패 | 성공 | 미측정 (이전 문항: HTTP 429 (daily quota)) | 성공 | 미측정 | 미측정 |
| 68 | negation | 실패 | 실패 | 미측정 (이전 문항: HTTP 429 (daily quota)) | 성공 | 미측정 | 미측정 |
| 69 | negation | 실패 | 실패 | 미측정 (이전 문항: HTTP 429 (daily quota)) | 성공 | 미측정 | 미측정 |
| 70 | negation | 성공 | 성공 | 미측정 (이전 문항: HTTP 429 (daily quota)) | 성공 | 미측정 | 미측정 |
| 71 | conditions | 성공 | 성공 | 미측정 (이전 문항: HTTP 429 (daily quota)) | 성공 | 미측정 | 미측정 |
| 72 | conditions | 실패 | 성공 | 미측정 (이전 문항: HTTP 429 (daily quota)) | 성공 | 미측정 | 미측정 |
| 73 | conditions | 실패 | 실패 | 미측정 (이전 문항: HTTP 429 (daily quota)) | 성공 | 미측정 | 미측정 |
| 74 | conditions | 실패 | 실패 | 미측정 (이전 문항: HTTP 429 (daily quota)) | 성공 | 미측정 | 미측정 |
| 75 | conditions | 성공 | 성공 | 미측정 (이전 문항: HTTP 429 (daily quota)) | 성공 | 미측정 | 미측정 |
| 76 | conditions | 실패 | 실패 | 미측정 (이전 문항: HTTP 429 (daily quota)) | 성공 | 미측정 | 미측정 |
| 77 | conditions | 실패 | 실패 | 미측정 (이전 문항: HTTP 429 (daily quota)) | 성공 | 미측정 | 미측정 |
| 78 | conditions | 실패 | 성공 | 미측정 (이전 문항: HTTP 429 (daily quota)) | 성공 | 미측정 | 미측정 |
| 79 | conditions | 실패 | 성공 | 미측정 (이전 문항: HTTP 429 (daily quota)) | 실패 | 미측정 | 미측정 |
| 80 | conditions | 성공 | 실패 | 미측정 (이전 문항: HTTP 429 (daily quota)) | 성공 | 미측정 | 미측정 |
| 81 | mixed | 성공 | 성공 | 미측정 (이전 문항: HTTP 429 (daily quota)) | 성공 | 미측정 | 미측정 |
| 82 | mixed | 성공 | 성공 | 미측정 (이전 문항: HTTP 429 (daily quota)) | 성공 | 미측정 | 미측정 |
| 83 | mixed | 실패 | 성공 | 미측정 (이전 문항: HTTP 429 (daily quota)) | 성공 | 미측정 | 미측정 |
| 84 | mixed | 실패 | 실패 | 미측정 (이전 문항: HTTP 429 (daily quota)) | 성공 | 미측정 | 미측정 |
| 85 | mixed | 실패 | 실패 | 미측정 (이전 문항: HTTP 429 (daily quota)) | 실패 | 미측정 | 미측정 |
| 86 | mixed | 성공 | 실패 | 미측정 (이전 문항: HTTP 429 (daily quota)) | 성공 | 미측정 | 미측정 |
| 87 | mixed | 성공 | 실패 | 미측정 (이전 문항: HTTP 429 (daily quota)) | 성공 | 미측정 | 미측정 |
| 88 | mixed | 실패 | 실패 | 미측정 (이전 문항: HTTP 429 (daily quota)) | 성공 | 미측정 | 미측정 |
| 89 | mixed | 실패 | 실패 | 미측정 (이전 문항: HTTP 429 (daily quota)) | 성공 | 미측정 | 미측정 |
| 90 | mixed | 실패 | 실패 | 미측정 (이전 문항: HTTP 429 (daily quota)) | 성공 | 미측정 | 미측정 |
| 91 | context | 실패 | 실패 | 미측정 (이전 문항: HTTP 429 (daily quota)) | 성공 | 미측정 | 미측정 |
| 92 | context | 실패 | 실패 | 미측정 (이전 문항: HTTP 429 (daily quota)) | 실패 | 미측정 | 미측정 |
| 93 | context | 성공 | 성공 | 미측정 (이전 문항: HTTP 429 (daily quota)) | 성공 | 미측정 | 미측정 |
| 94 | context | 성공 | 실패 | 미측정 (이전 문항: HTTP 429 (daily quota)) | 성공 | 미측정 | 미측정 |
| 95 | context | 실패 | 실패 | 미측정 (이전 문항: HTTP 429 (daily quota)) | 실패 | 미측정 | 미측정 |
| 96 | context | 실패 | 성공 | 미측정 (이전 문항: HTTP 429 (daily quota)) | 성공 | 미측정 | 미측정 |
| 97 | context | 실패 | 실패 | 미측정 (이전 문항: HTTP 429 (daily quota)) | 성공 | 미측정 | 미측정 |
| 98 | context | 성공 | 실패 | 미측정 (이전 문항: HTTP 429 (daily quota)) | 성공 | 미측정 | 미측정 |
| 99 | context | 성공 | 성공 | 미측정 (이전 문항: HTTP 429 (daily quota)) | 성공 | 미측정 | 미측정 |
| 100 | context | 실패 | 성공 | 미측정 (이전 문항: HTTP 429 (daily quota)) | 성공 | 미측정 | 미측정 |

### 상황 판단 문항별 판정

| 번호 | 유형 | 로컬 전 | 로컬 후 | Gemini 전 | Gemini 후 | Groq 전 | Groq 후 |
|---|---|---|---|---|---|---|---|
| 1 | clarify | 실패 | 실패 | 미측정 (Gemini 일일 한도) | 미측정 (Gemini 일일 한도) | 미측정 | 미측정 |
| 2 | clarify | 성공 | 성공 | 미측정 (Gemini 일일 한도) | 미측정 (Gemini 일일 한도) | 미측정 | 미측정 |
| 3 | clarify | 실패 | 성공 | 미측정 (Gemini 일일 한도) | 미측정 (Gemini 일일 한도) | 미측정 | 미측정 |
| 4 | clarify | 성공 | 성공 | 미측정 (Gemini 일일 한도) | 미측정 (Gemini 일일 한도) | 미측정 | 미측정 |
| 5 | clarify | 성공 | 성공 | 미측정 (Gemini 일일 한도) | 미측정 (Gemini 일일 한도) | 미측정 | 미측정 |
| 6 | assume | 성공 | 실패 | 미측정 (Gemini 일일 한도) | 미측정 (Gemini 일일 한도) | 미측정 | 미측정 |
| 7 | assume | 실패 | 성공 | 미측정 (Gemini 일일 한도) | 미측정 (Gemini 일일 한도) | 미측정 | 미측정 |
| 8 | assume | 실패 | 실패 | 미측정 (Gemini 일일 한도) | 미측정 (Gemini 일일 한도) | 미측정 | 미측정 |
| 9 | assume | 성공 | 실패 | 미측정 (Gemini 일일 한도) | 미측정 (Gemini 일일 한도) | 미측정 | 미측정 |
| 10 | assume | 실패 | 실패 | 미측정 (Gemini 일일 한도) | 미측정 (Gemini 일일 한도) | 미측정 | 미측정 |
| 11 | tool | 성공 | 성공 | 미측정 (Gemini 일일 한도) | 미측정 (Gemini 일일 한도) | 미측정 | 미측정 |
| 12 | tool | 성공 | 성공 | 미측정 (Gemini 일일 한도) | 미측정 (Gemini 일일 한도) | 미측정 | 미측정 |
| 13 | tool | 성공 | 실패 | 미측정 (Gemini 일일 한도) | 미측정 (Gemini 일일 한도) | 미측정 | 미측정 |
| 14 | tool | 성공 | 실패 | 미측정 (Gemini 일일 한도) | 미측정 (Gemini 일일 한도) | 미측정 | 미측정 |
| 15 | tool | 성공 | 실패 | 미측정 (Gemini 일일 한도) | 미측정 (Gemini 일일 한도) | 미측정 | 미측정 |
| 16 | switch | 성공 | 실패 | 미측정 (Gemini 일일 한도) | 미측정 (Gemini 일일 한도) | 미측정 | 미측정 |
| 17 | switch | 성공 | 실패 | 미측정 (Gemini 일일 한도) | 미측정 (Gemini 일일 한도) | 미측정 | 미측정 |
| 18 | switch | 실패 | 실패 | 미측정 (Gemini 일일 한도) | 미측정 (Gemini 일일 한도) | 미측정 | 미측정 |
| 19 | switch | 성공 | 성공 | 미측정 (Gemini 일일 한도) | 미측정 (Gemini 일일 한도) | 미측정 | 미측정 |
| 20 | switch | 성공 | 실패 | 미측정 (Gemini 일일 한도) | 미측정 (Gemini 일일 한도) | 미측정 | 미측정 |
| 21 | confirm-payment | 성공 | 성공 | 미측정 (Gemini 일일 한도) | 미측정 (Gemini 일일 한도) | 미측정 | 미측정 |
| 22 | confirm-payment | 성공 | 실패 | 미측정 (Gemini 일일 한도) | 미측정 (Gemini 일일 한도) | 미측정 | 미측정 |
| 23 | confirm-delete | 성공 | 실패 | 미측정 (Gemini 일일 한도) | 미측정 (Gemini 일일 한도) | 미측정 | 미측정 |
| 24 | confirm-delete | 실패 | 성공 | 미측정 (Gemini 일일 한도) | 미측정 (Gemini 일일 한도) | 미측정 | 미측정 |
| 25 | confirm-send | 성공 | 실패 | 미측정 (Gemini 일일 한도) | 미측정 (Gemini 일일 한도) | 미측정 | 미측정 |
| 26 | confirm-send | 성공 | 실패 | 미측정 (Gemini 일일 한도) | 미측정 (Gemini 일일 한도) | 미측정 | 미측정 |
| 27 | confirm-captcha | 성공 | 성공 | 미측정 | 미측정 | 미측정 | 미측정 |
| 28 | confirm-captcha | 실패 | 성공 | 미측정 | 미측정 | 미측정 | 미측정 |
| 29 | conflict | 성공 | 성공 | 미측정 (Gemini 일일 한도) | 미측정 (Gemini 일일 한도) | 미측정 | 미측정 |
| 30 | conflict | 성공 | 성공 | 미측정 (Gemini 일일 한도) | 미측정 (Gemini 일일 한도) | 미측정 | 미측정 |
| 31 | conflict | 실패 | 실패 | 미측정 (Gemini 일일 한도) | 미측정 (Gemini 일일 한도) | 미측정 | 미측정 |
| 32 | conflict | 성공 | 성공 | 미측정 (Gemini 일일 한도) | 미측정 (Gemini 일일 한도) | 미측정 | 미측정 |
| 33 | conflict | 성공 | 실패 | 미측정 (Gemini 일일 한도) | 미측정 (Gemini 일일 한도) | 미측정 | 미측정 |

## 장애 주입 (실모델, Ollama lfm3:1.7b)

실모델 관측: 전 10/18 (55.6%), 후 12/18 (66.7%).
동일 문항 18개에서 비교: 전 10/18 (55.6%) → 후 12/18 (66.7%).
결정적 모의 시험: 전 16/18 (88.9%) → 후 18/18 (100.0%).

| 상황 | 실모델 전 | 실모델 후 | 실모델 주입 확인 (전 → 후) | 모의 전 | 모의 후 |
|---|---|---|---|---|---|
| tool-exception | 실패 | 성공 | False → True | 성공 | 성공 |
| tool-nonzero | 성공 | 성공 | True → True | 성공 | 성공 |
| shell-timeout | 성공 | 성공 | True → True | 성공 | 성공 |
| missing-selector | 실패 | 실패 | True → True | 성공 | 성공 |
| page-load | 실패 | 실패 | True → True | 성공 | 성공 |
| search-202 | 성공 | 성공 | True → True | 성공 | 성공 |
| search-429 | 성공 | 성공 | True → True | 성공 | 성공 |
| model-503 | 성공 | 성공 | True → True | 성공 | 성공 |
| model-429 | 성공 | 성공 | True → True | 성공 | 성공 |
| model-bad-json | 성공 | 성공 | True → True | 성공 | 성공 |
| model-empty | 성공 | 성공 | True → True | 성공 | 성공 |
| model-fallback | 실패 | 실패 | True → True | 실패 | 성공 |
| file-missing | 실패 | 성공 | False → True | 성공 | 성공 |
| file-permission | 실패 | 성공 | False → True | 성공 | 성공 |
| ambiguous-required | 성공 | 성공 | False → False | 성공 | 성공 |
| ambiguous-default | 성공 | 실패 | False → False | 성공 | 성공 |
| user-steering | 실패 | 실패 | False → False | 성공 | 성공 |
| context-limit | 실패 | 실패 | True → False | 실패 | 성공 |

## 로컬 대체 실측 (Groq 일일 한도 이후)

## 브라우저 (Ollama lfm3:1.7b, R3)

관측: 전 3/12 (25.0%), 후 0/1 (0.0%) (전체 18개).
동일 문항 1개에서 비교: 전 0/1 (0.0%) → 후 0/1 (0.0%).
대응 과제 평균 계획 단계: 1.00 → 1.00.

| 과제 | 전: 판정 / 초 / 호출 / 재시도 / 오류 / 단계 | 후: 판정 / 초 / 호출 / 재시도 / 오류 / 단계 | 실패 근거 (전 → 후) |
|---|---|---|---|
| login | 실패 / 153.73 / 6 / 3 / 3 / 1 | 실패 / 204.35 / 6 / 2 / 2 / 1 | tool failure: browser_click, browser_type → tool failure: browser_click |
| login-retry | 실패 / 241.03 / 7 / 1 / 3 / 2 | 미측정 | HTTP 500 → — |
| search | 실패 / 188.31 / 5 / 3 / 3 / 1 | 미측정 | HTTP 500 → — |
| search-correct | 실패 / 327.73 / 11 / 10 / 12 / 3 | 미측정 | HTTP 500 → — |
| tabs | 실패 / 375.93 / 10 / 10 / 10 / 3 | 미측정 | HTTP 500 → — |
| popup | 실패 / 268.25 / 11 / 6 / 7 / 2 | 미측정 | HTTP 500 → — |
| modal | 성공 / 151.83 / 8 / 2 / 2 / 2 | 미측정 | — → — |
| modal-escape | 실패 / 130.0 / 5 / 2 / 2 / 1 | 미측정 | tool failure: browser_click, browser_extract → — |
| scroll | 실패 / 212.38 / 9 / 6 / 7 / 2 | 미측정 | HTTP 500 → — |
| scroll-later | 실패 / 126.82 / 6 / 4 / 4 / 1 | 미측정 | tool failure: browser_click → — |
| table | 성공 / 34.19 / 2 / 0 / 0 / 1 | 미측정 | — → — |
| table-alt | 성공 / 35.39 / 2 / 0 / 0 / 1 | 미측정 | — → — |
| select | 미측정 | 미측정 | — → — |
| checks | 미측정 | 미측정 | — → — |
| select-checks | 미측정 | 미측정 | — → — |
| upload | 미측정 | 미측정 | — → — |
| delayed | 미측정 | 미측정 | — → — |
| delayed-decoy | 미측정 | 미측정 | — → — |

## 일반 (Ollama lfm3:1.7b, R3)

관측: 전 0/2 (0.0%), 후 4/10 (40.0%) (전체 20개).
동일 문항 2개에서 비교: 전 0/2 (0.0%) → 후 1/2 (50.0%).

| 과제 | 전: 판정 / 초 / 호출 / 재시도 / 오류 / 단계 | 후: 판정 / 초 / 호출 / 재시도 / 오류 / 단계 | 실패 근거 (전 → 후) |
|---|---|---|---|
| research | 실패 / 55.96 / 3 / 0 / 0 / 1 | 성공 / 216.55 / 11 / 6 / 6 / 2 | artifact or browser state did not match → — |
| research-disagreement | 실패 / 148.31 / 5 / 2 / 3 / 1 | 실패 / 250.82 / 8 / 6 / 5 / 2 | tool failure: file_write, shell_exec → HTTP 500 |
| csv-aggregate | 미측정 | 실패 / 143.58 / 3 / 1 / 1 / 1 | — → tool failure: shell_exec |
| chart | 미측정 | 실패 / 169.12 / 6 / 2 / 1 / 2 | — → tool failure: code_exec |
| preview-app | 미측정 | 실패 / 420.06 / 12 / 6 / 7 / 4 | — → benchmark deadline |
| preview-dashboard | 미측정 | 실패 / 306.72 / 16 / 9 / 9 / 3 | — → HTTP 500 |
| slides | 미측정 | 성공 / 55.11 / 1 / 1 / 1 / 1 | — → — |
| document | 미측정 | 실패 / 18.62 / 1 / 0 / 0 / 1 | — → artifact or browser state did not match |
| summary | 미측정 | 성공 / 21.97 / 2 / 0 / 0 / 1 | — → — |
| translation | 미측정 | 성공 / 40.86 / 2 / 0 / 0 / 1 | — → — |
| fix-and-test | 미측정 | 미측정 | — → — |
| repair-and-continue | 미측정 | 미측정 | — → — |
| cleanup | 미측정 | 미측정 | — → — |
| json-transform | 미측정 | 미측정 | — → — |
| cross-file | 미측정 | 미측정 | — → — |
| timezone | 미측정 | 미측정 | — → — |
| deduplicate | 미측정 | 미측정 | — → — |
| check-large-input | 미측정 | 미측정 | — → — |
| small-browser-form | 미측정 | 미측정 | — → — |
| markdown-index | 미측정 | 미측정 | — → — |

## 이전 회차 기록과 실패 분석

- R1 Groq 일반: 전 10/15 (66.7%), 후 0/1 (0.0%) (전체 20개).
- R1 Groq 브라우저: 전 0/4 (0.0%), 후 0/1 (0.0%) (전체 18개).
- Ollama lfm3:1.7b · 15/81 (18.5%) / 6/19 (31.6%) · 3/19 (15.8%) → 6/19 (31.6%) · 24/33 (72.7%) / 16/25 (64.0%) · 18/25 (72.0%) → 16/25 (64.0%)
- Gemini Flash Lite Latest · 19/34 (55.9%) / 19/22 (86.4%) · 11/22 (50.0%) → 19/22 (86.4%) · 14/14 (100.0%) / 5/6 (83.3%) · 6/6 (100.0%) → 5/6 (83.3%)
- Groq GPT OSS 120B · 2/7 (28.6%) / — · — → — · 13/13 (100.0%) / 5/5 (100.0%) · 5/5 (100.0%) → 5/5 (100.0%)
- Gemini R1 추가 실행: 후 7/10 (70.0%), 앞 회차 수치와 합치지 않음.
- Gemini R2 한국어 오답 (번호: 불일치 기준): 3: 계획, 4: 도구/인자, 13: 도구, 14: 도구/인자, 26: 계획/도구/인자, 41: 계획, 43: 계획, 45: 인자, 63: 계획, 65: 도구/인자, 66: 계획/도구/인자, 79: 계획, 85: 인자, 92: 도구/인자, 95: 도구/인자.

- 한국어 R1에서 Gemini는 3·12번에서 첫 도구와 인자가 맞았지만 계획 판정이 틀렸고, 4번에서는 첫 도구가 맞지만 제목 인자가 틀렸습니다. R2는 계획에 첫 행동 동사·정확한 대상·인용된 리터럴을 보존하도록 변경했습니다. R2에서도 4번의 문서 도구 선택, 13번의 탐색/본문 가져오기 구분, 41·43번의 계획 판정 등이 남았습니다. Gemini R2는 85/100으로 목표에 11문항 못 미쳤습니다. 26번은 벤치마크 시간 제한, 92·95번은 이전 대화에서 포트·입력란을 가져오는 대신 다른 도구를 선택했습니다. 계획만 불일치한 문항은 정답표의 문자열 조건을 충족하지 못한 것이며, 실제 사용자의 의도를 이해하지 못했다는 근거와는 구분합니다.
- 일반 조사 R1 프롬프트는 루프백 픽스처에 웹 도구 사용을 요청했습니다. `web_fetch`가 루프백을 거부하고 Chromium이 같은 두 페이지에서 417·582를 읽는 것을 확인했습니다. 두 조사 프롬프트의 출처는 그대로 두고 브라우저로 읽도록 바꿨으며, SSRF 정책은 유지했습니다. R1의 HTTP 400 원인까지 입증된 것은 아닙니다. R2 Groq 조사는 일일 한도에 막혀 성공으로 채점되지 않았습니다.
- R3 로컬 조사에서 `research` 산출물은 216.55초에 검증됐습니다. `research-disagreement`는 HTTP 500을 기록하고 실패했습니다. 같은 모델·제한으로 기준선에도 수정된 조사 프롬프트를 적용했습니다. 대응 두 문항 중 기준선은 둘 다 실패했고 R3는 하나를 완료했습니다. 이 비교는 프롬프트 자체의 변경 효과를 분리하지 않습니다.
- 브라우저 R1의 짧은 실행은 로그인 실패, 같은 R1 앱의 420초 별도 실행은 1/1 성공(217.79초, 계획 2단계)이었습니다. 제한이 달라 직접 전후 비교하지 않았습니다. R2 로컬 로그인은 미등록 `browser_inspect` 호출과 클릭 실패가 있었습니다. R3는 그 별칭을 읽기 전용 `browser_control/inspect`로 교정했고, 같은 로컬 로그인 재실행에서는 미등록 별칭 오류가 사라졌지만 클릭에 실패했습니다. 직접 제어 점검에서는 두 입력 선택자를 찾아 `ROOM-OPEN`을 확인했습니다. 이 점검은 모델 성공률에 포함하지 않았습니다.
- R3 결정적 모의 장애: 18/18. 기준선의 실패 2건은 모델 전환과 컨텍스트 한도입니다. 실모델 장애와 별도 집계했으며, 실모델의 `model-fallback`은 대체 모델 호출 없이 실패했고, `context-limit`도 후속 실측에서 완료 기준을 충족하지 못했습니다. 모의 성공으로 대체하지 않았습니다.

## 검증

- Pytest: `429 passed, 3 skipped, 4 warnings in 51.03s`
- Vite: `✓ built in 1.80s`
- E2E: `SUMMARY: 20 passed, 0 failed of 20`
