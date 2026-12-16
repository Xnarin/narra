# 제출용 실행 기록 (LangSmith 공개 링크)

공개 전에 `python -m narra.traces check`로 이메일·키·사용자 경로·가릴 이름을 검사했다(모두 문제 없음).

| 장면 | 링크 | 설명 |
|---|---|---|
| 제안(새 카드) | https://smith.langchain.com/public/046ba33a-12bb-446a-9b17-dc42a1112719/r | approval 915행. 판정 시점까지 세션만 가상 파일로 두고 grep·read_file로 선례를 찾아 판단 유형을 정한 카드 판정 |
| 갱신(이어 붙이기) | https://smith.langchain.com/public/5dc2190d-e5bd-4cb9-9404-d4b171ff8025/r | approval 1159행. 승인한 카드에 '만든 검증이 실제로 오타를 막음' 결과를 이어 붙임(사용자가 일부러 오타를 넣어 시험한 것은 제기) |
| 질문(이유 확인) | https://smith.langchain.com/public/6cbc0d2c-9465-4552-bb84-5765bc3e4df7/r | approval 87행. AI 추천(YAML)과 다르게 JSON을 골랐는데 이유가 없어 하루 하나 질문으로 |
| 보류(작업 중) | https://smith.langchain.com/public/16343637-75ec-43d6-beb9-32ce109327e7/r | approval 949행 거르기. 에피소드 메모 2개가 아직 열려 있어(작업 진행 중) 카드 판정을 부르지 않음 |
| 침묵(판단 없음) | https://smith.langchain.com/public/2e36ae0c-45c9-4ce0-b2e4-9b118b938874/r | FinPilot 2554행 거르기. 판단이 담긴 사용자 발언이 없어 메모 0개, 아무것도 하지 않음 |

거절은 사람이 화면에서 하는 행동이라 모델 실행 기록이 따로 없다. 거절하면 `proposals.status='rejected'`와 이유가 저장되고, 같은 근거 집합의 제안은 다시 검토함에 오르지 않는다(`log`에 'ignore · 거절한 제안과 같은 근거'). 검사: `tests/check_store.py`.
