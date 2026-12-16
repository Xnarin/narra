"""프로젝트 정리 에이전트 (Deep Agents): 면접 질문 기준으로 프로젝트 시트를 출처와 함께 채운다.

기준(면접 특강 정리 4장, 프로젝트 기반 질문)에서 저장해 둘 칸:
 2 주제·목적·기획 의도 / 3 참여 인원·내 역할 / 4 내가 기여한 부분 / 5 기술과 선택 이유 / 6 어려웠던 점·해결
 7 갈등·조율 / 9 아쉬운 점·개선 / 11 AI 활용과 검증
 8 배운 점은 자기보고로만 받는다(에이전트가 채우지 않는다). 1·10은 묻기에서 그때그때 답한다.

작업 공간(읽기 전용): /git.md(G:키), /docs/...(D:경로#L행), /cards/<id>.md(C<카드>.<번호>), /AGENTS.md
출처 검사는 코드가 한다. 없는 출처를 단 항목은 뺀다.
"""
import re
from deepagents import FilesystemPermission, create_deep_agent
from deepagents.backends.utils import create_file_data
from langgraph.errors import GraphRecursionError
from pydantic import BaseModel, Field

from narra.agent import FAST_MODEL, _model
from narra.ask import STRONG, build_files, step_text

QUESTIONS = {
    2: "프로젝트의 주제, 목적, 기획 의도는?",
    3: "참여 인원과 본인의 역할은?",
    4: "본인이 기여한 부분과 그 근거는?",
    5: "사용한 기술과 선택 이유는?",
    6: "기술적으로 어려웠던 점과 해결 방법은?",
    7: "갈등·조율 상황과 극복 과정은?",
    8: "프로젝트를 통해 배운 점은?",
    9: "아쉬웠던 점과 개선 방향은?",
    11: "AI 도구를 어디에 사용했고 결과는 어떻게 검증했는가?",
}
REASONISH = re.compile(r"이유|때문|위해|위하여|덕분|목적으로|하려고")
NEED_MINE = {4, 6, 11}  # 이 칸은 사용자의 제기·질문·결정 카드 주장이 하나 이상 있어야 한다
MAX_STEPS = 40


class Item(BaseModel):
    text: str = Field(description="면접에서 말할 수 있는 한 문장. 출처에 있는 내용만")
    sources: list[str] = Field(description="출처 ID: G:<git 사실 키>, D:<문서 경로>#L<행>, C<카드>.<번호>")


class Slot(BaseModel):
    q: int = Field(description="질문 번호: 2, 3, 4, 5, 6, 7, 9, 11 중 하나")
    items: list[Item] = Field(description="근거가 있는 항목만. 없으면 빈 목록")
    missing: str = Field("", description="이 질문에 답하려면 더 필요한 것 한 줄(없으면 빈 문자열)")


class Sheet(BaseModel):
    one_line: str = Field(description="프로젝트 한 줄 소개. 문서·카드에 있는 내용으로만")
    slots: list[Slot]


SYSTEM = f"""너는 Narra의 프로젝트 정리 에이전트다. 한 프로젝트의 자료를 읽고, 면접 질문마다 답할 소재를 출처와 함께 정리한다.

질문:
{chr(10).join(f"- {k}. {v}" for k, v in QUESTIONS.items() if k != 8)}

자료:
- /git.md : 커밋 기준 사실(G:키). 기간, 참여 인원, 내 커밋 비율, 선언 패키지, 최근 커밋 메시지(G:커밋 <해시>). 커밋 메시지는 무엇이 반영됐는지의 근거이지, 사용자가 판단했다는 근거가 아니다
- /docs/... : 기획서·회의록·README(각 줄 앞에 행 번호). 인용은 D:<경로>#L<행>
- /cards/<id>.md, /index.md : 사용자가 승인한 경험 카드. 주장 ID는 C<카드>.<번호>
- /AGENTS.md : 사용자 프로필

절차: /index.md와 /git.md를 읽고, /docs를 ls·grep으로 훑어 기획서·README를 찾는다. 질문별로 grep해서 근거를 모은다. 여러 도구 호출은 한 단계에 묶는다.

규칙:
- 모든 항목에 출처를 단다. 출처에 없는 내용, 수치, 이유를 지어내지 않는다.
- 4·6·11번은 카드의 [사용자·제기/질문/결정] 주장을 출처로 하나 이상 단다. AI가 한 일을 사용자가 한 일로 쓰지 않는다.
- 5번: 패키지가 선언됐다는 사실(G:)과 선택 이유(카드 결정, 문서)를 구분한다. 이유 출처가 없으면 "선택 이유는 기록에 없음"을 missing에 적는다.
- 3번 역할: 문서나 카드에 없으면 missing에 "역할은 사용자 확인 필요"라고 적는다. 커밋 비율만으로 역할을 단정하지 않는다.
- 7번 갈등·조율, 9번 아쉬운 점은 근거가 없으면 비우고 missing에 적는다.
- 0번 줄에 [AI가 세션에서 작성·수정한 문서]라고 표시된 문서에 적힌 '선택 이유'나 '평가'는 AI가 지은 것일 수 있다. 그 문서만 근거라면 이유를 사실로 쓰지 말고 "AI가 쓴 문서에는 ~라고 적혀 있다(사용자 확인 필요)"로 쓰고 missing에 "선택 이유는 사용자 확인 필요"를 적는다.
- 문서는 팀이 함께 쓴 것일 수 있다. 문서에 적힌 내용을 사용자 개인의 기여로 쓰지 않는다(2·5번의 사실 근거로만).
- 최근 커밋 메시지(G:커밋 <해시>)는 무엇을 만들고 고쳤는지의 결과 근거다. 2번(무엇을 만들었나), 6번(어려웠던 점과 해결의 '결과'), 11번(AI 활용과 검증)에 관련 커밋이 있으면 출처로 함께 단다. 커밋은 누가 판단했는지 말해 주지 않으므로 판단의 출처는 여전히 카드다."""


def git_md(facts):
    return "# git 사실\n" + ("\n".join(f"- G:{k}: {v}" for k, v in facts.items()) or "(git 저장소 없음)")


def check(sheet, facts, docs, claims):
    """출처 검사. 반환: (고친 시트, 뺀 것 목록)"""
    dropped, slots = [], []
    for s in sheet.slots:
        if s.q not in QUESTIONS or s.q == 8:
            dropped.append(f"{s.q}번은 정리 대상이 아님")
            continue
        keep = []
        for it in s.items:
            ok = []
            for src in it.sources:
                if src.startswith("G:") and src[2:] in facts:
                    ok.append(src)
                elif src.startswith("D:") and (m := re.match(r"D:(.+)#L(\d+)", src)) and m[1] in docs \
                        and int(m[2]) <= docs[m[1]].count("\n") + 1:
                    ok.append(src)
                elif src in claims:
                    ok.append(src)
            if not ok:
                dropped.append(f"{s.q}번 출처 없음: {it.text[:40]}")
                continue
            text = it.text
            only_ai = all(x.startswith("D:") and docs.get(re.match(r"D:(.+)#L", x)[1], "").startswith("0: [AI가") for x in ok)
            if only_ai and REASONISH.search(text) and "사용자 확인" not in text:
                # AI가 세션에서 쓴 문서만 근거인 '이유'는 AI가 지었을 수 있다(3.12). 사실로 쓰지 않는다
                text = "AI가 쓴 문서에 적힌 내용(사용자 확인 필요): " + text
                s = s.model_copy(update={"missing": (s.missing + " / " if s.missing else "") + "이유는 사용자 확인 필요"})
                dropped.append(f"{s.q}번: AI 작성 문서만 근거인 이유에 확인 필요 표시")
            keep.append(it.model_copy(update={"sources": ok, "text": text}))
        if s.q in NEED_MINE and keep and not any(x in claims and claims[x][1] == "사용자" and claims[x][2] in STRONG
                                                 for it in keep for x in it.sources):
            dropped.append(f"{s.q}번: 사용자 판단 카드 근거가 없어 비움")
            keep = []
        slots.append(s.model_copy(update={"items": keep}))
    return sheet.model_copy(update={"slots": slots}), dropped


def build(project, cards, goal, facts, docs):
    files, claims = build_files([c for c in cards if c["project"] == project], goal)
    files["/git.md"] = git_md(facts)
    files.update(docs)
    return files, claims


def run(project, cards, goal, facts, docs, meta=None, on_step=None, model=None):
    files, claims = build(project, cards, goal, facts, docs)
    agent = create_deep_agent(
        model=_model(model or FAST_MODEL), system_prompt=SYSTEM, response_format=Sheet, memory=["/AGENTS.md"],
        permissions=[FilesystemPermission(operations=["write"], paths=["/**"], mode="deny")], name="narra-sheet")
    # 작은 것(git 사실, 카드, 문서 목록과 각 문서 첫 제목)은 첫 메시지에 넣어 도구 왕복을 줄인다. 문서 본문은 grep·read_file로
    heads = "\n".join(f"- {k} ({v.count(chr(10)) + 1}줄): {next((l.split(': ', 1)[-1] for l in v.splitlines() if '# ' in l), '')[:60]}"
                      for k, v in docs.items())
    small = "\n\n".join(files[k] for k in files if k == "/git.md" or k == "/index.md" or k.startswith("/cards/"))
    first = f"프로젝트 '{project}'를 정리하라.\n\n[이미 읽은 것: git 사실·카드. 다시 읽지 말 것]\n{small}\n\n[문서 목록: 필요한 것만 grep·read_file]\n{heads}"
    if on_step:
        on_step(f"git 사실·카드 {sum(c['project'] == project for c in cards)}장·문서 목록 {len(docs)}개를 한 번에 읽음")
    state, seen = None, 0
    try:
        for state in agent.stream(
                {"messages": [{"role": "user", "content": first}],
                 "files": {k: create_file_data(v) for k, v in files.items()}},
                config={"recursion_limit": MAX_STEPS, "metadata": meta or {}, "tags": ["narra", "sheet"]},
                stream_mode="values"):
            for m in state["messages"][seen:]:
                for tc in getattr(m, "tool_calls", None) or []:
                    if on_step:
                        on_step(step_text(tc))
            seen = len(state["messages"])
    except GraphRecursionError:
        return None, ["단계 상한 초과"], claims
    sheet, dropped = check(state["structured_response"], facts, docs, claims)
    return sheet, dropped, claims


if __name__ == "__main__":
    claims = {"C1.1": (1, "사용자", "결정", "x"), "C1.2": (1, "AI", "", "y")}
    facts = {"기간": "a"}
    docs = {"/docs/p/a.md": "1: x\n2: y"}
    sh = Sheet(one_line="o", slots=[
        Slot(q=2, items=[Item(text="t", sources=["D:/docs/p/a.md#L2", "D:/docs/p/a.md#L9"])]),
        Slot(q=4, items=[Item(text="ai", sources=["C1.2"])]),
        Slot(q=6, items=[Item(text="me", sources=["C1.1", "G:없음"])]),
        Slot(q=7, items=[Item(text="made up", sources=["C9.9"])])])
    out, d = check(sh, facts, docs, claims)
    got = {s.q: [i.sources for i in s.items] for s in out.slots}
    assert got == {2: [["D:/docs/p/a.md#L2"]], 4: [], 6: [["C1.1"]], 7: []}, got
    ai = {"/docs/p/b.md": "0: [AI가 세션에서 작성·수정한 문서]\n1: JSON을 고른 이유는 의존성 때문"}
    o2, _ = check(Sheet(one_line="o", slots=[Slot(q=5, items=[Item(text="JSON을 고른 이유는 의존성 때문", sources=["D:/docs/p/b.md#L1"])])]), facts, ai, claims)
    assert o2.slots[0].items[0].text.startswith("AI가 쓴 문서에 적힌 내용") and "사용자 확인" in o2.slots[0].missing, o2
    print("ok: 출처 검사 (없는 행·없는 카드 제거, 4·6·11은 사용자 판단 필요)")
