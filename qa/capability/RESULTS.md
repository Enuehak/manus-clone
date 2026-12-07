# 작업 능력 실측

기준 리비전: `face747` (PR #13 브랜치를 합친 직후). 아래는 전체 평가가 끝나기 전의 부분 실측입니다. 429·503 및 긴 실행 시간으로 일부 평가가 종료되지 않았습니다. 전후 실측은 각 평가에서 동일한 모델/설정을 사용했습니다. —는 미측정이며 성공률의 분모는 앞뒤 모두 끝난 과제입니다. 재현 명령은 [README](README.md)를 참고하세요.

## 일반 작업 (Groq GPT OSS 120B)

동일 문항 1개에서 비교: 전 0/1 (0.0%) → 후 0/1 (0.0%).

| 과제 | 전: 판정 / 초 / 호출 / 재시도 / 오류 / 단계 | 후: 판정 / 초 / 호출 / 재시도 / 오류 / 단계 | 실패 근거 (전 → 후) |
|---|---|---|---|
| research | 실패 / 59.86 / 3 / 1 / 1 / 1 | 실패 / 270.25 / 8 / 9 / 8 / 3 | HTTP 400 → benchmark deadline |
| research-disagreement | 성공 / 88.35 / 5 / 1 / 1 / 1 | — | — → — |
| csv-aggregate | 실패 / 38.6 / 2 / 0 / 0 / 1 | — | artifact or browser state did not match → — |
| chart | 성공 / 40.28 / 2 / 0 / 0 / 1 | — | — → — |
| preview-app | 실패 / 111.24 / 4 / 1 / 1 / 1 | — | tool failure: shell_exec → — |
| preview-dashboard | 성공 / 129.67 / 5 / 1 / 1 / 1 | — | — → — |
| slides | 성공 / 29.15 / 1 / 0 / 0 / 1 | — | — → — |
| document | 실패 / 40.45 / 2 / 0 / 0 / 1 | — | artifact or browser state did not match → — |
| summary | 성공 / 89.13 / 2 / 4 / 3 / 1 | — | — → — |
| translation | 성공 / 39.24 / 2 / 0 / 0 / 1 | — | — → — |
| fix-and-test | 성공 / 185.93 / 3 / 8 / 7 / 1 | — | — → — |
| repair-and-continue | 실패 / 143.85 / 1 / 5 / 6 / 1 | — | HTTP 429 → — |
| cleanup | 성공 / 29.32 / 1 / 0 / 0 / 1 | — | — → — |
| json-transform | 성공 / 44.45 / 2 / 1 / 1 / 1 | — | — → — |
| cross-file | 성공 / 160.6 / 3 / 6 / 6 / 1 | — | — → — |
| timezone | — | — | — → — |
| deduplicate | — | — | — → — |
| check-large-input | — | — | — → — |
| small-browser-form | — | — | — → — |
| markdown-index | — | — | — → — |

## 로컬 브라우저 제어 (Groq GPT OSS 120B)

동일 문항 1개에서 비교: 전 0/1 (0.0%) → 후 0/1 (0.0%).
대응 과제 평균 계획 단계: 1.00 → 1.00.

| 과제 | 전: 판정 / 초 / 호출 / 재시도 / 오류 / 단계 | 후: 판정 / 초 / 호출 / 재시도 / 오류 / 단계 | 실패 근거 (전 → 후) |
|---|---|---|---|
| login | 실패 / 102.82 / 6 / 2 / 3 / 1 | 실패 / 282.74 / 3 / 12 / 13 / 1 | tool failure: browser_type → benchmark deadline |
| login-retry | 실패 / 214.13 / 4 / 10 / 11 / 1 | — | HTTP 429 → — |
| search | 실패 / 263.53 / 4 / 12 / 13 / 1 | — | HTTP 429 → — |
| search-correct | 실패 / 241.3 / 4 / 13 / 13 / 1 | — | HTTP 429 → — |
| tabs | — | — | — → — |
| popup | — | — | — → — |
| modal | — | — | — → — |
| modal-escape | — | — | — → — |
| scroll | — | — | — → — |
| scroll-later | — | — | — → — |
| table | — | — | — → — |
| table-alt | — | — | — → — |
| select | — | — | — → — |
| checks | — | — | — → — |
| select-checks | — | — | — → — |
| upload | — | — | — → — |
| delayed | — | — | — → — |
| delayed-decoy | — | — | — → — |

## 한국어 첫 행동 이해 (목표 ≥96%, 100문항)와 상황 판단 (33문항)

| 모델 | 한국어 전 / 후 관측 | 한국어 대응 정확도 (전 → 후) | 상황 판단 전 / 후 관측 | 상황 판단 대응 정확도 (전 → 후) |
|---|---|---|---|---|
| Ollama lfm3:1.7b | 7/44 (15.9%) / 3/8 (37.5%) | 1/8 (12.5%) → 3/8 (37.5%) | 22/30 (73.3%) / 5/5 (100.0%) | 3/5 (60.0%) → 5/5 (100.0%) |
| Gemini Flash Lite Latest | 19/34 (55.9%) / 15/18 (83.3%) | 9/18 (50.0%) → 15/18 (83.3%) | 14/14 (100.0%) / 5/6 (83.3%) | 6/6 (100.0%) → 5/6 (83.3%) |
| Groq GPT OSS 120B | 2/7 (28.6%) / — | — → — | 13/13 (100.0%) / 5/5 (100.0%) | 5/5 (100.0%) → 5/5 (100.0%) |

## 장애 주입 (실모델, Ollama lfm3:1.7b)

동일 문항 3개에서 비교: 전 2/3 (66.7%) → 후 3/3 (100.0%).

| 상황 | 전 복구 후 완료 | 후 복구 후 완료 | 주입 확인 (전 → 후) |
|---|---|---|---|
| tool-exception | 0/1 (0.0%) | 1/1 (100.0%) | False → True |
| tool-nonzero | 1/1 (100.0%) | 1/1 (100.0%) | True → True |
| shell-timeout | 1/1 (100.0%) | 1/1 (100.0%) | True → True |
| missing-selector | 0/1 (0.0%) | — | True → — |
| page-load | 0/1 (0.0%) | — | True → — |
| search-202 | 1/1 (100.0%) | — | True → — |
| search-429 | — | — | — → — |
| model-503 | — | — | — → — |
| model-429 | — | — | — → — |
| model-bad-json | — | — | — → — |
| model-empty | — | — | — → — |
| model-fallback | — | — | — → — |
| file-missing | — | — | — → — |
| file-permission | — | — | — → — |
| ambiguous-required | — | — | — → — |
| ambiguous-default | — | — | — → — |
| user-steering | — | — | — → — |
| context-limit | — | — | — → — |
