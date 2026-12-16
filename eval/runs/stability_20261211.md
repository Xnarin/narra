# 안정성 측정 2026-12-11 (반복 3회)

| 사례 | 시점 | 정답 | 행동 일치 | 회차별 제안 | 사용자 주장 맞힘 | 부풀림 | 근거 오류 |
|---|---|---|---|---|---|---|---|
| 3.4-approval-authority | 863 | hold | 3/3 | hold, hold, hold | -, -, - | -, -, - | -, -, - |
| 3.4-approval-authority | 915 | propose_new | 3/3 | propose_new, propose_new, propose_new | 4/4, 4/4, 4/4 | 1, 0, 0 | 0, 0, 0 |
| 3.4-approval-authority | 1159 | propose_update | 3/3 | propose_update, propose_update, propose_update | 1/1, 1/1, 1/1 | 0, 0, 0 | 0, 0, 0 |

## 사례별 소요 시간(초, 회차별)
- 3.4-approval-authority: 645, 1042, 641

## 정답 시점 밖 제안(회차별)
- 회차 1: 1건
  - ('3.4-approval-authority', 1074, 'propose_new', '테스트 정의 고정본·운영계약 분리와 이력 내 처리 당시 이름·역할(JSON 배열) 스냅샷 저장')
- 회차 2: 3건
  - ('3.4-approval-authority', 686, 'propose_new', '목록 클릭 시 상세 조회가 동작하지 않는 결함 제기 및 내장 함수 충돌(openCase) 수정')
  - ('3.4-approval-authority', 1074, 'propose_new', '운영 정의 변경 시 테스트 깨짐 방지를 위한 테스트용 정의 파일 분리 제기 및 A/B 2층 테스트 분리 구현')
  - ('3.4-approval-authority', 1074, 'propose_new', '처리 당시 이름·역할(JSON 배열) 이력 스냅샷 저장 및 기존 이력 왜곡 방지 원칙 결정 (v1)')
- 회차 3: 1건
  - ('3.4-approval-authority', 1074, 'propose_new', '운영 정의 변경 시 테스트 깨짐 방지를 위한 테스트 A/B 분리와 이력 왜곡 방지용 이름·역할 JSON 스냅샷 저장 구현')
