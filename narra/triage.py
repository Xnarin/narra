"""1단 거르기: 후보 시점마다 '열린 에피소드 메모'를 갱신한다. 싼 모델, 호출 1회, 도구 없음.

메모 = 사용자가 판단을 내린 문제 하나. 언제 시작했고(first_line), 어느 사용자 발언에 판단이 있고(user_lines),
지금 닫을 준비가 됐는지(status). ready인 메모만 2단(Deep Agents)으로 넘어간다.
"""
import os
from typing import Literal, Optional

from langchain.chat_models import init_chat_model
from pydantic import BaseModel, Field

MODEL = os.environ.get("NARRA_TRIAGE_MODEL", "google_genai:gemini-2.5-pro")


class Note(BaseModel):
    id: Optional[int] = Field(None, description="기존 메모를 고치면 그 id, 새 메모면 비움")
    topic: str = Field(description="문제 한 줄")
    first_line: int = Field(description="이 문제가 처음 나온 행(AI가 먼저 꺼냈으면 그 AI 발언 행)")
    user_lines: list[int] = Field(description="판단이 담긴 사용자 발언·선택지 답 행")
    status: Literal["open", "ready", "drop"] = Field(description="open: 진행 중 / ready: 닫을 준비 / drop: 판단 없음·사소함")
    card_id: Optional[int] = Field(None, description="이미 서랍에 있는 카드와 같은 문제면 그 카드 id")
    why: str


class Triage(BaseModel):
    notes: list[Note] = Field(description="이번 시점 뒤의 메모 전체(유지·추가·변경). drop은 이번에 버릴 것만")


PROMPT = """너는 Narra의 거르기 단계다. AI와 개발하는 사용자의 대화를 따라가며, 사용자가 판단을 내린 문제를 '에피소드 메모'로 관리한다.

판단이란: AI의 제안·설명·선택지에 대해 사용자가 고르거나(추천과 다르게 고른 것 포함), 고치기로 정하거나, 이유를 묻거나, AI가 다루지 않은 문제·위험을 먼저 꺼낸 것. 그대로 받아들인 것도 판단(수용)이다.
판단이 아닌 것: "커밋 푸시", "재시작", "진행해" 같은 단순 지시만 있는 경우, 작업을 시작시키는 과제 설명.

규칙:
- 새 문제에 대한 판단이 나오면 새 메모를 만든다. first_line은 그 문제가 처음 나온 행(AI가 먼저 꺼냈으면 그 AI 발언 행)이다.
- 같은 문제의 판단이면 기존 메모의 user_lines에 덧붙인다(id 유지).
- 그 문제의 작업 결과를 AI가 정리해 보고했거나(완료 보고, 테스트 결과, 커밋, 문서 반영), 사용자가 추천과 다르게 골랐는데 이유가 없으면 status=ready.
- 서랍에 이미 같은 문제의 카드가 있고 새 결과가 생겼으면 card_id를 달고 ready. 카드 속 기능이 실제로 작동하거나 실패한 도구 출력(예: 카드에서 만든 검증이 실제 오류를 막음)은 사용자 발언이 없어도 새 결과다.
- 아직 작업 중이면 open. 판단이 없거나 사소하면 drop.
- 한 번의 답으로 AI의 여러 질문(선택지 묶음)에 답했으면 메모 하나로 묶는다. 그중 추천과 다른 답이 있고 이유가 없을 때만 ready다.
- 같은 작업 흐름(같은 기능, 같은 파일, 같은 문제의 후속 지적)의 판단은 같은 메모에 넣는다. 잘게 쪼개지 않는다.
- 사용자 판단이 AI 제안을 따른 것뿐이어도, AI가 의미 있는 문제(버그, 실패, 결함)를 찾아 고치고 검증 결과를 보고했으면 결과 카드용 메모를 만든다.
- 정책·설계 결정이 문서나 커밋에 기록되면 그 메모는 ready다.
- 메모에 없는 내용을 지어내지 않는다. 행 번호는 주어진 기록에 있는 것만 쓴다."""


def _llm():
    return init_chat_model(MODEL).with_structured_output(Triage)


def run(notes_md, cards_md, new_md, at_line, llm=None, meta=None):
    msg = (f"판정 시점 L{at_line}.\n\n## 지금 열린 메모\n{notes_md or '(없음)'}\n\n"
           f"## 서랍의 카드(제목과 주요 주장)\n{cards_md or '(없음)'}\n\n## 지난 시점 이후 새 기록\n{new_md}")
    return (llm or _llm()).invoke(
        [("system", PROMPT), ("user", msg)],
        config={"metadata": meta or {}, "tags": ["narra", "triage"]},
    )
