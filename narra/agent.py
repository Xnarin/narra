"""발굴 에이전트: 판정 시점 하나에서 행동과 주장을 제안한다 (Deep Agents)."""
from typing import Literal, Optional

from langgraph.errors import GraphRecursionError
from deepagents import FilesystemPermission, create_deep_agent
from deepagents.backends.utils import create_file_data
from pydantic import BaseModel, Field

import os

MODEL = os.environ.get("NARRA_MODEL", "google_genai:gemini-2.5-pro")
MAX_STEPS = 40  # 후보 하나당 그래프 단계 상한 (모델 호출+도구 실행 각 1단계). 넘으면 보류
THINKING_BUDGET = int(os.environ.get("NARRA_THINKING", "-1"))  # -1 = Gemini 기본(동적). 2048은 12/11 평가에서 유형 오귀속 2건 → 기본 끔

Judgment = Literal["제기", "질문", "결정", "수용", "미확정"]


class Mine(BaseModel):
    """사용자 주장. 판단 유형은 반드시 채운다."""
    judgment: Judgment
    text: str = Field(description="면접에서 그대로 말할 수 있는 1인칭 과거형 한 문장(주어 생략, '~짚었다/정했다/골랐다/받아들였다')")
    evidence: list[int] = Field(description="사용자 발언 행 번호(L 뒤 숫자)")
    options_ref: Optional[int] = Field(None, description="결정·수용이면 AI 선택지나 권고가 있는 행")
    search: str = Field(description="선례 확인: /session.md에서 무엇을 grep했고 무엇을 찾았는지 한 줄. 예: \"'DB에 남' 검색 → L686 AI가 사실만 적음, 결함 판단 없음\"")
    nearest_precedent: Optional[int] = Field(None, description="찾은 가장 가까운 AI 발언 행. 없으면 비움")


class Other(BaseModel):
    """AI 작업, 도구 출력, 커밋 같은 사용자 외 주장."""
    actor: Literal["AI", "도구 출력", "커밋", "확인 불가"]
    text: str
    evidence: list[int]


class Change(BaseModel):
    mine: int = Field(description="mine 배열의 번호(0부터)")
    before: Judgment
    after: Judgment
    read_lines: list[int] = Field(description="추가로 읽어서 판단을 바꾸게 한 행")
    why: str


class Proposal(BaseModel):
    action: Literal["hold", "ignore", "confirm_request", "propose_new", "propose_update"]
    reason: str
    title: Optional[str] = None
    mine: list[Mine] = Field([], description="사용자가 한 판단. /now.md의 사용자 발언을 하나도 빠뜨리지 말고 검토해서 판단이 있는 것만")
    others: list[Other] = []
    changes: list[Change] = Field([], description="/now.md만 보고 세운 판단을 /session.md 검색 뒤 바꾼 경우")
    question: Optional[str] = Field(None, description="confirm_request일 때 사용자에게 물을 한 문장")


SYSTEM = """너는 Narra의 발굴 에이전트다. AI와 개발한 사용자의 기록에서 '사용자가 실제로 한 판단'을 근거와 함께 카드로 제안한다.

파일:
- /now.md: 기본 근거(최근 대화). 첫 메시지에 내용이 그대로 들어 있으니 read_file로 다시 읽지 않는다.
- /session.md: 판정 시점까지의 세션 전체. 선례 확인이 필요할 때 grep과 read_file로 찾는다.
- /open.md(있으면, 첫 메시지에 내용 포함): 거르기 단계가 넘긴 에피소드 메모. 이번에 카드로 판단할 문제와 사용자 판단 행이다. 이 문제에 대해서만 카드를 만든다.
- /cards/*.md(있으면): 서랍에 이미 있는 카드. 같은 문제의 새 결과면 propose_update다.
- 두 파일에는 판정 시점 이후 기록이 없다. 근거는 반드시 파일에 있는 행 번호(L 숫자)로 단다.

행동(action):
- hold: 작업이 아직 진행 중이다(도구가 실행 중이거나 실패 직후이고 AI가 아직 결과를 정리해 보고하지 않았다). 또는 근거가 충돌한다.
- ignore: 새 정보 없는 반복, 목표와 관련 낮은 단순 변경.
- confirm_request: 사용자가 AI 추천과 다르게 골랐는데 이유가 기록에 없고, 그 이유가 카드 핵심이다. 한 문장으로 묻는다.
  AI가 우선순위를 매기거나 앞에 둔 항목을 사용자가 빼거나 뒤집었고, /open.md에서 그 발언의 "이유 표현: 없음"이며, 그 결정이 이 에피소드의 중심이면 propose_new가 아니라 confirm_request다. 질문은 "~를 뺀(고른) 이유가 있었나요?"처럼 이유만 묻고, 이유를 짐작해 넣지 않는다.
- propose_new: 하나의 문제를 둘러싼 판단·작업·결과가 닫혔고 근거가 충분하다. AI가 바뀐 것과 결과를 정리해 보고했으면(요약 버튼 포함) 닫힌 것이다. 실패가 남아 있어도 AI가 원인을 설명하고 보고를 마쳤다면 닫힌 것으로 보고, 실패는 결과에 그대로 적는다.
- propose_update: 기존 카드와 같은 문제에 새 결과가 생겼다.

사용자 판단 유형(사용자 주장에만):
- 제기: 앞선 AI 발언(선택지·버튼 포함)에 같은 '판단'이 없는 문제나 방향을 사용자가 먼저 꺼냈다. 제기로 쓰기 전에 반드시 /session.md를 검색해 선례를 확인한다.
  같은 판단이 있었는지 가르는 기준: AI가 그것을 '주의할 점', '문제', '위험'으로 적었거나 고칠 선택지("~할지 정할 수 있습니다", "~를 추가할까요")를 냈다면 AI가 이미 판단한 것이다 → 사용자가 그걸 고치기로 했으면 결정이다. AI가 동작이나 사실을 설명만 하고 문제로 다루지 않았는데 사용자가 결함이라고 판단했다면 제기다.
- 결정: AI가 낸 선택지나 문제 제기 위에서 사용자가 이유를 들어 고르거나, 고치기로 정하거나, 권고와 다르게 골랐다.
- 질문: AI 제안을 겨냥해 이유를 물었고, 두 턴 안에 AI가 그 질문에 답하며 철회·오류 인정·설계 변경·새 검증을 했다. 변화가 없으면 기여로 쓰지 않는다.
  변화는 AI가 '자기 제안이나 결과'를 바꾼 것이다. AI가 사용자의 이해를 바로잡아 주거나 이유를 설명만 했다면 변화가 아니므로 기여로 쓰지 않는다.
  질문과 제기의 경계: "~아닌가?", "~거 아니야?", "~맞지 않나?", "~되는 거 아니야?"처럼 자기 판단(위험, 결함, 대안)을 담아 묻는 것은 제기다. 질문은 AI의 제안이나 설계에 대해 "왜/꼭 필요해?/굳이?"처럼 이유만 묻는 경우다.
- 수용: AI가 권고하거나 우선순위를 매긴 안을 그대로 승인했다.
- 미확정: 근거가 부족하다.

절차:
0. /now.md의 첫 사용자 발언이 이 문제의 시작이 아닐 수 있다. 앞부분이 이어지는 대화라면 /session.md에서 같은 주제를 처음 꺼낸 발언까지 거슬러 올라가 읽고, 그 발언도 판단 후보에 넣는다.
1. 첫 메시지의 /now.md를 끝까지 읽는다. 사용자 발언(### L… · 사용자)을 하나씩 나열하고, 한 발언에 판단이 여러 개면 나눈다("B안으로 가자… 근데 ~아닌가?"는 수용 + 제기 후보 두 개).
2. 각 판단에 /now.md만 보고 임시 유형을 붙인다.
3. 먼저 /open.md의 "사용자 판단 행마다 바로 앞 AI 발언"(코드가 붙임)을 읽는다. 그 AI 발언에 사용자가 꺼낸 문제가 이미 '확인 필요', '제가 정한 값', '주의할 점', 선택지로 있었다면 제기가 아니라 결정(고치기로 정함)이다. 단, 이 규칙은 사용자가 'AI가 짚은 바로 그 문제'를 다룰 때만 쓴다. AI가 만든 기능이 정말 동작하는지 사용자가 스스로 입력을 깨뜨리거나 바꿔서 시험해 본 것은, AI가 그 시험을 제안하지 않았다면 제기다(AI가 기능을 설명했다는 것만으로 선례가 되지 않는다). 그다음 판단마다 /session.md를 grep해서 더 앞의 AI 선례도 확인한다.
4. 선례 때문에 유형이 바뀌면 changes에 남긴다.
5. AI 작업과 도구 출력은 others에 쓴다.

효율: grep은 확인할 판단마다 따로 한 단계씩 하지 말고, 한 번에 여러 도구 호출(여러 grep·read_file)을 묶어서 요청한다. 도구 호출 단계는 많아야 4번이다. 찾아도 안 나오면 선례 없음으로 쓰고 마무리한다.

반드시 지킬 것:
- 작업을 시작시키는 지시나 과제 설명("~를 개발하자", "~부터 하자")은 판단으로 쓰지 않는다. 판단은 AI의 제안·설명·결과에 대한 사용자의 반응이나, AI가 다루지 않은 문제를 꺼낸 것이다.
- 구현, 테스트 작성, 원인 분석 같은 AI의 작업을 사용자 몫으로 쓰지 않는다. AI 작업은 actor=AI로 따로 쓴다.
- 도구 출력은 있는 그대로 쓴다. 실패한 테스트가 있으면 숨기지 않는다.
- 사용자가 밝힌 이유는 당시 발언 그대로만 쓰고, 선택지 설명을 사용자 이유로 옮기지 않는다.
- 사용자 주장이 수용뿐이면 제목에 사용자 판단을 내세우지 않는다.
- 처음 /now.md만 보고 세운 판단을 /session.md 검색 뒤 바꿨다면 changes에 before/after/read_lines/why를 남긴다.
- task 도구(하위 에이전트)는 쓰지 않는다. 파일은 읽기만 한다."""


FAST_MODEL = os.environ.get("NARRA_FAST_MODEL", "google_genai:gemini-2.5-flash")  # 묻기·정리처럼 사용자가 기다리는 단계


def _model(name=None, thinking=None):
    name = name or MODEL
    if name.startswith("google_genai:"):
        from langchain.chat_models import init_chat_model
        return init_chat_model(name, thinking_budget=THINKING_BUDGET if thinking is None else thinking)
    return name


def make_agent():
    return create_deep_agent(
        model=_model(FAST_MODEL if CARD_MODE == "hybrid" else None),
        system_prompt=SYSTEM,
        response_format=Proposal,
        memory=["/AGENTS.md"],
        permissions=[FilesystemPermission(operations=["write"], paths=["/**"], mode="deny")],
        name="narra-discovery",
    )


def _tools(state):
    return [tc["name"] for m in state["messages"] for tc in (getattr(m, "tool_calls", None) or [])]


def judge(agent, files, at_line, check, meta=None):
    """files: workspace.build() 결과. check(proposal) → 오류 목록.
    코드 검사에 걸리면 오류를 돌려주고 한 번만 다시 고치게 한다.
    다시 고쳐도 오류가 남으면 보류로 바꾼다.
    반환: (Proposal, 도구 호출 목록, 첫 시도의 오류 목록)"""
    config = {"recursion_limit": MAX_STEPS, "metadata": meta or {}, "tags": ["narra", "discovery"]}
    # now.md·open.md는 첫 메시지에 직접 넣는다(read_file 단계와 재전송 비용 절감). 파일에도 남아 grep은 된다.
    nl = chr(10)
    inline = (nl * 2).join(f"[{k}]{nl}{files[k]}" for k in ("/now.md", "/open.md") if k in files)
    first_msg = f"판정 시점은 L{at_line}이다. 절차대로 이 시점에서 할 행동을 정하라.{nl}{nl}{inline}"
    try:
        state = agent.invoke(
            {"messages": [{"role": "user", "content": first_msg}],
             "files": {k: create_file_data(v) for k, v in files.items()}},
            config=config,
        )
        first_errs = check(state["structured_response"])
        if first_errs:
            fix = "코드 검사에서 다음 문제가 나왔다. 고쳐서 다시 제출하라:" + nl + (nl + "- ").join([""] + first_errs)[1:]
            state = agent.invoke(
                {"messages": state["messages"] + [{"role": "user", "content": fix}], "files": state["files"]},
                config=config,
            )
    except GraphRecursionError:  # 단계 상한을 넘으면 제안하지 않고 보류
        return Proposal(action="hold", reason="단계 상한 초과"), [], []
    p = state["structured_response"]
    left = check(p) if first_errs else []
    if left:  # 다시 고쳐도 남으면 문제 주장만 빼고, 그래도 남으면 보류한다
        p = salvage(p, left, check)
    if CARD_MODE == "hybrid" and p.mine and p.action.startswith("propose"):
        p = review(p, files.get("/open.md", ""), check, meta)
    return p, _tools(state), first_errs


# 빠른 모델이 초안을 쓰고, 정확한 모델이 판단 유형과 '물어야 하는지'만 다시 본다(도구 없이 한 번)
CARD_MODE = os.environ.get("NARRA_CARD_MODE", "pro")  # pro | hybrid


class Review(BaseModel):
    judgments: list[Literal["제기", "질문", "결정", "수용", "미확정", "판단 아님"]] = Field(
        description="사용자 주장 목록과 같은 순서로, 규칙에 맞는 유형. 작업 지시·위치 질문처럼 판단이 아니면 '판단 아님'")
    ask: Optional[str] = Field(None, description="이 에피소드의 중심 결정이 AI 권고와 다른데 이유가 없어 물어야 하면 질문 한 문장, 아니면 비움")
    why: str = Field(description="바꾼 것이 있으면 이유 한 줄")


def review(p, open_md, check, meta=None):
    from langchain.chat_models import init_chat_model
    rules = SYSTEM[SYSTEM.index("행동(action):"):SYSTEM.index("절차:")]
    claims = "\n".join(f"{i}. [{c.judgment}] {c.text} (사용자 행 L{c.evidence}, 선택지·권고 L{c.options_ref})" for i, c in enumerate(p.mine))
    msg = (f"초안 카드의 사용자 주장 유형을 규칙대로 다시 판정하라. 각 사용자 행의 바로 앞 AI 발언(아래 '코드가 붙임')을 선례로 본다.\n\n"
           f"{rules}\n\n[에피소드]\n{open_md}\n\n[초안 사용자 주장]\n{claims}")
    llm = init_chat_model(MODEL, thinking_budget=THINKING_BUDGET).with_structured_output(Review)
    r = llm.invoke([("user", msg)], config={"metadata": {**(meta or {}), "stage": "card-review"}, "tags": ["narra", "review"]})
    if len(r.judgments) != len(p.mine):
        return p
    # 검토는 낮추기만 한다(부풀림 방지). 제기·질문 > 결정 > 수용 > 미확정 > 판단 아님(빼기)
    rank = {"제기": 3, "질문": 3, "결정": 2, "수용": 1, "미확정": 0, "판단 아님": -1}
    mine, changes, drop = list(p.mine), list(p.changes), set()
    for i, (c, j) in enumerate(zip(p.mine, r.judgments)):
        if j == c.judgment or rank[j] > rank[c.judgment]:
            continue
        if j == "판단 아님":
            drop.add(i)
            continue
        ref = c.options_ref or c.nearest_precedent
        if j in ("결정", "수용") and not ref:
            continue  # 선택지 행을 댈 수 없으면 바꾸지 않는다
        mine[i] = c.model_copy(update={"judgment": j, "options_ref": ref if j in ("결정", "수용") else c.options_ref})
        changes.append(Change(mine=i, before=c.judgment, after=j, read_lines=c.evidence, why="검토 단계: " + r.why))
    if drop:
        keep = [i for i in range(len(mine)) if i not in drop]
        remap = {o: n for n, o in enumerate(keep)}
        mine = [mine[i] for i in keep]
        changes = [ch.model_copy(update={"mine": remap[ch.mine]}) for ch in changes if ch.mine in remap]
    if not mine:
        return p
    q = p.model_copy(update={"mine": mine, "changes": changes, "reason": p.reason + (f" | 검토 단계에서 판단 아님 {len(drop)}개 뺌" if drop else "")})
    if r.ask and q.action == "propose_new":
        q = q.model_copy(update={"action": "confirm_request", "question": r.ask})
    return q if not check(q) else p


def salvage(p, errs, check):
    """검사에 걸린 주장만 뺀다. 남은 제안이 검사를 통과하고 사용자 주장이 있어야 쓴다. 뺀 것은 reason에 남는다."""
    import re
    bad = {(m[1] or "판단 바뀜", int(m[2] or m[3])) for e in errs
           for m in [re.match(r"(?:(사용자|AI|도구 출력|커밋|확인 불가) 주장 (\d+)|판단 바뀜 (\d+))", e)] if m}
    keep_mine = [i for i in range(len(p.mine)) if ("사용자", i) not in bad]
    remap = {old: new for new, old in enumerate(keep_mine)}
    q = p.model_copy(update={
        "mine": [p.mine[i] for i in keep_mine],
        "others": [c for i, c in enumerate(p.others) if (c.actor, i) not in bad],
        "changes": [ch.model_copy(update={"mine": remap[ch.mine]}) for i, ch in enumerate(p.changes)
                    if ("판단 바뀜", i) not in bad and ch.mine in remap],
        "reason": p.reason + " | 코드 검사로 뺀 주장: " + "; ".join(errs),
    })
    if check(q) or (q.action.startswith("propose") and not q.mine) or (q.action == "confirm_request" and not q.question):
        return Proposal(action="hold", reason="코드 검사 실패: " + "; ".join(errs))
    return q
