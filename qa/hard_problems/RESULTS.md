# 어려운 과제 평가: R1 체크포인트

기준선은 통합 브랜치와 기존 에이전트 역량 변경을 병합한 `821cc15`, 비교 대상은 심층 모드를 변경한 `71aefd9`입니다. 같은 20개 과제, 모델별 동일한 계획·실행 모델과 샘플링 설정, 과제당 300초 벤치마크 제한을 사용했습니다. 변경 후 심층 모드에는 별도로 32회 요청 / 240초 제품 한도가 적용됩니다.

**아래는 체크포인트이며 로컬 전후 20문항 완주 결과가 아닙니다. 실모델 지연 시간 비회귀를 입증하지 못했습니다.** 기준선은 제품 수정 전에 시작했고, 같은 커밋의 별도 작업 트리에서 계속 실행했습니다.

| 심층 모드 모델 | 기준선 | 변경 후 | 동일 문항 비교 |
|---|---:|---:|---|
| Ollama `lfm3:1.7b` | 0/6 성공 (14 미측정) | 0/7 성공 (13 미측정) | 0/6 → 0/6 |
| Gemini Flash Lite Latest | 20 미측정 | 20 미측정 | 양쪽 첫 문항 HTTP 429 일일 한도 |
| Groq GPT OSS 120B | 20 미측정 | 20 미측정 | 양쪽 첫 문항 HTTP 429 일일 한도 |

각 로컬 값은 판정 / 초 / 실제 모델 요청 수입니다. Gemini와 Groq는 두 리비전 모두 첫 문항에서 해당 일일 한도가 확인되어 나머지 문항은 실행하지 않았습니다.

| 과제 | 로컬 기준선 | 로컬 변경 후 |
|---|---|---|
| congruences | 실패 / 300.018 / 24 (HTTP 500) | 실패 / 240.066 / 6 (HTTP 500) |
| paths | 실패 / 300.110 / 6 (HTTP 500) | 실패 / 240.064 / 7 (필수 산출물 없음) |
| probability | 실패 / 300.030 / 12 (HTTP 500) | 실패 / 240.077 / 9 (HTTP 500) |
| schedule | 실패 / 300.036 / 9 (HTTP 500) | 실패 / 240.066 / 11 (HTTP 500) |
| merge-intervals | 실패 / 237.613 / 11 (HTTP 500) | 실패 / 240.095 / 10 (HTTP 500) |
| bounded-change | 실패 / 300.072 / 8 (benchmark deadline) | 실패 / 240.075 / 10 (answer missing or incorrect) |
| topological-order | 미측정 | 실패 / 240.114 / 9 (HTTP 500) |
| shortest-grid | 미측정 | 미측정 |
| rolling-median | 미측정 | 미측정 |
| fix-rle | 미측정 | 미측정 |
| fix-rotation | 미측정 | 미측정 |
| fix-totals | 미측정 | 미측정 |
| latest-ledger | 미측정 | 미측정 |
| ledger-median | 미측정 | 미측정 |
| weighted-sla | 미측정 | 미측정 |
| signed-sources | 미측정 | 미측정 |
| source-overlap | 미측정 | 미측정 |
| source-policy | 미측정 | 미측정 |
| korean-ledger | 미측정 | 미측정 |
| korean-priorities | 미측정 | 미측정 |

## Fast / Balanced 지연 시간

서로 다른 DB 세션에서 각 모드에 같은 파일 작성·검증 작업을 결정적 모의 모델로 실행했습니다. 처음 2회는 예열용으로 제외했습니다. 모델 호출 수는 두 모드 모두 동일했습니다.

| 모드 | 측정 수 (양쪽 각각) | 기준선 중앙값 | 변경 후 중앙값 | 모델 호출 |
|---|---:|---:|---:|---:|
| fast | 40 | 50.576 ms | 51.681 ms | 5 → 5 |
| balanced | 40 | 53.197 ms | 46.731 ms | 8 → 8 |

실모델에서 실제로 기록된 시간은 다음과 같습니다. 이 표에는 실패한 작업 시간도 포함됩니다. 여러 평가가 같은 Ollama 서버를 공유했고 HTTP 500이 발생했습니다. 이 숫자는 호출 수와 부하가 통제된 성능 비교가 아닙니다.

| 모드 / 과제 | 기준선 (초) | 변경 후 (초) |
|---|---:|---:|
| fast / congruences | 47.463 | 232.973 |
| fast / fix-rotation | 66.339 | 229.724 |
| fast / weighted-sla | 42.224 | 186.789 |
| balanced / congruences | 160.843 | 189.028 |
| balanced / fix-rotation | 300.074 | 300.079 |
| balanced / weighted-sla | 300.028 | 300.110 |

## 검증

- `python -m pytest tests -q`: `541 passed, 1 skipped, 5 warnings in 76.51s (0:01:16)`
- `npx vite build`: `✓ built in 4.44s`
- `sh qa/run_all.sh`: `SUMMARY: 42 passed, 0 failed of 42`. 첫 시도의 점유 포트는 앞 회차에서 남은 서버를 종료해 해결했습니다. 스크립트 자체는 변경하지 않았습니다.
