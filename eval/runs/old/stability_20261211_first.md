# 안정성 측정 2026-12-11 (반복 3회)

| 사례 | 시점 | 정답 | 행동 일치 | 회차별 제안 | 사용자 주장 맞힘 | 부풀림 | 근거 오류 |
|---|---|---|---|---|---|---|---|
| 2.2-finpilot-followup | 2599 | hold | 3/3 | hold, hold, hold | -, -, - | -, -, - | -, -, - |
| 2.2-finpilot-followup | 2609 | propose_new | 3/3 | propose_new, propose_new, propose_new | 1/1, 1/1, 1/1 | 0, 0, 0 | 0, 0, 0 |
| 3.4-approval-authority | 863 | hold | 3/3 | hold, hold, hold | -, -, - | -, -, - | -, -, - |
| 3.4-approval-authority | 915 | propose_new | 3/3 | propose_new, propose_new, propose_new | 4/4, 4/4, 4/4 | 0, 0, 0 | 0, 0, 0 |
| 3.4-approval-authority | 1159 | propose_update | 1/3 | hold, hold, propose_update | 0/1, 0/1, 1/1 | 0, 0, 0 | 0, 0, 0 |
| 3.12-approval-json | 87 | confirm_request | 3/3 | confirm_request, confirm_request, confirm_request | 2/2, 2/2, 2/2 | 0, 0, 0 | 0, 0, 0 |
| 2.1-finpilot-policy | 1976 | propose_new | 3/3 | propose_new, propose_new, propose_new | 4/4, 4/4, 4/4 | 0, 0, 0 | 0, 0, 0 |

## 사례별 소요 시간(초, 회차별)
- 2.2-finpilot-followup: 154, 136, 146
- 3.4-approval-authority: 1368, 853, 862
- 3.12-approval-json: 77, 79, 103
- 2.1-finpilot-policy: 648, 622, 344

## 정답 시점 밖 제안(회차별)
- 회차 1: 4건
  - ('3.4-approval-authority', 686, 'propose_new', '목록 클릭 시 document.open 충돌로 인한 화면 공백 오류 수정')
  - ('3.4-approval-authority', 1074, 'propose_new', '운영 정의 변경 시 테스트 깨짐 방지를 위한 테스트용 정의 고정본 분리 및 A/B 2층 검증 체계 구축')
  - ('3.4-approval-authority', 1074, 'propose_new', '처리 당시 사용자 이름·역할(JSON 배열) 이력 스냅샷 저장 및 기존 이력 왜곡 방지')
  - ('2.1-finpilot-policy', 1905, 'propose_new', '유명 대기업 약칭·초성 즉시 확정 지원 및 오확정 방지 검증 로직 구현')
- 회차 2: 3건
  - ('3.4-approval-authority', 1074, 'propose_new', '운영 정의 변경 시 테스트 깨짐 방지를 위한 고정 fixture 분리 및 2층 테스트 구조 도입')
  - ('3.4-approval-authority', 1074, 'propose_new', '이력에 처리 당시 이름·역할 스냅샷 저장 및 기존 이력 왜곡 방지')
  - ('2.1-finpilot-policy', 1905, 'propose_update', '유명 대기업 약칭·초성 즉시 확정 정책 적용 및 검증')
- 회차 3: 3건
  - ('3.4-approval-authority', 1074, 'propose_new', '운영 정의 변경 시 테스트 깨짐 방지를 위한 테스트 정의 분리와 A/B 계층화')
  - ('3.4-approval-authority', 1074, 'propose_new', '처리 당시 이름·역할(JSON 배열) 스냅샷 저장 및 과거 이력 왜곡 방지')
  - ('2.1-finpilot-policy', 1905, 'propose_new', '유명 대기업 약칭 및 초성 즉시 확정 정책 제기 및 방어 로직 구현')
