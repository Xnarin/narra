"""꺼내기 에이전트: 면접·자소서 질문에 서랍의 승인 카드로만 답한다 (Deep Agents).

작업 공간(가상 파일, 읽기 전용):
- /cards/<id>.md : 승인 카드. 주장마다 ID(C<카드>.<번호>)와 주체·유형이 붙는다
- /index.md      : 연결 색인(프로젝트 → 카드 → 주장 유형·역량 후보). grep으로 관계를 따라간다
- /AGENTS.md     : 사용자 프로필(지원 직무)

강점으로 내세울 근거는 사용자의 제기·질문·결정 주장뿐이다. 코드가 검사해서 어기면 그 항목을 뺀다.
"""
import json
import re
from typing import Optional

from deepagents import FilesystemPermission, create_deep_agent
from deepagents.backends.utils import create_file_data
from langgraph.errors import GraphRecursionError
from pydantic import BaseModel, Field

from narra.agent import FAST_MODEL, _model

STRONG = ("제기", "질문", "결정")
MAX_STEPS = 16


class Point(BaseModel):
    strength: str = Field(description="내세울 강점 한 줄. 실제로 한 일을 1인칭 과거형으로('~짚었다/정했다'). '~할 수 있다' 같은 능력 주장으로 쓰지 않는다")
    fit: str = Field(description="이 강점이 질문·지원 직무에 맞는 이유 한 줄")
    claims: list[str] = Field(description="근거 주장 ID 목록(C<카드>.<번호>). 사용자의 제기·질문·결정 주장을 반드시 하나 이상")
    context: list[str] = Field([], description="보조 맥락 주장 ID(AI가 한 일, 결과 수치 등). 강점의 근거로 세지 않는다")


class Answer(BaseModel):
    summary: str = Field(description="질문에 대한 두세 문장 답. 카드에 없는 사실을 쓰지 않는다")
    points: list[Point] = Field(description="강점·소재 0~4개. 직무와 직접 닿는 근거가 없으면 비운다")
    gaps: list[str] = Field([], description="질문이 요구하는데 서랍에 근거가 없는 것")


SYSTEM = """너는 Narra의 꺼내기 에이전트다. 사용자가 면접·자소서 질문을 하면, 서랍의 승인 카드에서만 답 소재를 찾는다.

절차:
1. /AGENTS.md에서 지원 직무를 확인한다.
2. /index.md를 읽어 프로젝트·카드·주장 유형의 연결을 본다. 질문의 핵심어로 /cards를 grep한다.
3. 후보 카드를 read_file로 읽고, 강점마다 근거 주장 ID를 고른다.
4. 답을 낸다.

규칙:
- 강점의 근거(claims)는 [사용자·제기], [사용자·질문], [사용자·결정] 주장만 쓴다. [사용자·수용]은 AI 제안을 따른 것이라 강점 근거가 아니다(context로만).
- AI가 한 일, 도구 출력, 자기보고는 context에만 넣는다. AI가 한 일을 사용자의 강점으로 쓰지 않는다.
- summary는 사용자가 한 판단만 1인칭으로 쓴다. AI·도구가 한 일(구현, 테스트 실행·통과 수 등)을 넣으려면 "AI가 ~했다"처럼 주어를 밝힌다. 주어 없는 "테스트를 실행해 통과했다"는 사용자가 한 것으로 읽히므로 쓰지 않는다.
- 카드에 없는 수치·사실·이유를 지어내지 않는다. 통과·실패 수는 카드에 적힌 그대로다.
- '주도했다', '확보했다', '개선했다', '향상시켰다'처럼 카드에 없는 성과·평가 표현을 쓰지 않는다. 카드 문장의 동사를 그대로 쓴다.
- 질문이나 지원 직무가 보통 요구하는데 서랍에 근거가 없는 것을 gaps에 1~3개 적는다(정말 다 있으면 비워도 된다). 억지로 채우지 않는다.
- strength는 근거 주장 문장을 바탕으로 쓴다. 카드에 없는 상황·행동·결정을 섞지 않는다('제기'를 '정했다'로 바꾸지 않는다).
- fit에는 그 판단이 이 직무의 어떤 일과 직접 닿는지 쓴다. '꼼꼼함', '비판적 시각', '시스템 안정성'처럼 어느 직무에나 붙는 일반론밖에 없으면 그 강점은 넣지 말고 gaps에 적는다. 직무에 맞는 카드가 하나도 없으면 points를 비우고 summary에 "서랍에 이 직무와 직접 닿는 판단이 아직 없다"고 쓴다."""


def build_files(cards, goal):
    """cards: web.state()의 카드 목록(dict, payload 포함). 반환: (가상 파일, 주장 ID → (카드, 주체, 유형, 문장))"""
    files, claims, idx = {}, {}, ["# 연결 색인", "프로젝트 → 카드 → 주장(주체·유형). 강점 근거는 사용자·제기/질문/결정만.", ""]
    for c in cards:
        p, cid, k = c["payload"], c["id"], 0
        lines = [f"# 카드 {cid} · {c['title']}", f"- 프로젝트: {c['project']}", ""]
        rows = [("사용자", m["judgment"], m["text"], m.get("evidence")) for m in p.get("mine", [])]
        rows += [(o["actor"], "", o["text"], o.get("evidence")) for o in p.get("others", [])]
        rows += [("자기보고", "", n["text"], None) for n in p.get("notes", [])]
        kinds = []
        for actor, j, text, ev in rows:
            k += 1
            key = f"C{cid}.{k}"
            claims[key] = (cid, actor, j, text)
            lines.append(f"- {key} [{actor}{'·' + j if j else ''}] {text}" + (f" (원문 L{ev})" if ev else ""))
            kinds.append(f"{actor}{'·' + j if j else ''}")
        files[f"/cards/{cid}.md"] = "\n".join(lines)
        idx.append(f"- {c['project']} → 카드 {cid} \"{c['title']}\" → " + ", ".join(sorted(set(kinds))))
    files["/index.md"] = "\n".join(idx)
    files["/AGENTS.md"] = f"# 사용자\n- 지원 직무: {goal}\n- 목표: 프로젝트 경험을 근거와 함께 정리해 면접·자소서에 쓴다"
    return files, claims


def check(a, claims):
    """근거 규칙을 코드로 지킨다. 반환: (고친 답, 뺀 것 목록)"""
    dropped, points = [], []
    for pt in a.points:
        ok = [x for x in pt.claims if x in claims and claims[x][1] == "사용자" and claims[x][2] in STRONG]
        if not ok:
            dropped.append(f"근거 없는 강점 뺌: {pt.strength}")
            continue
        bad = [x for x in pt.claims if x not in ok]
        if bad:
            dropped.append(f"{pt.strength}: 강점 근거가 아닌 주장 {bad}을 보조로 옮김")
        strength = pt.strength
        if INFLATE.search(strength) and not any(INFLATE.search(claims[x][3]) for x in ok):
            dropped.append(f"부풀린 표현을 카드 문장으로 바꿈: {strength}")
            strength = claims[ok[0]][3]
        elif grounded(strength, [claims[x][3] for x in ok]) < GROUND:
            dropped.append(f"카드에 없는 내용이 섞여 카드 문장으로 바꿈: {strength}")
            strength = " ".join(claims[x][3] for x in ok)
        points.append(pt.model_copy(update={"strength": strength, "claims": ok, "context": [x for x in pt.context + bad if x in claims]}))
    summary = a.summary
    redo = None
    if INFLATE.search(summary) and not any(INFLATE.search(c[3]) for c in claims.values()):
        redo = "요약의 부풀린 표현을 지우고 강점 문장으로 다시 씀"
    elif borrowed(summary, claims):
        redo = f"요약이 AI·도구의 결과({', '.join(borrowed(summary, claims))})를 주어 없이 써서 사용자 판단 문장으로 다시 씀"
    if redo:
        dropped.append(redo)
        summary = (" ".join(p.strength for p in points[:2]) if points else "서랍에서 이 질문에 맞는 근거를 찾지 못했어요.")
    return a.model_copy(update={"points": points, "summary": summary}), dropped


GROUND = 0.7  # ponytail: 강점 문장의 글자 두 개 묶음 중 근거 주장에도 있는 비율. 실측(12/16 개인화 실험)에서 카드 문장을 옮긴 것은 0.94~1.00, 섞어 쓴 것은 0.24~0.62


def grounded(text, sources):
    """강점 문장이 근거 주장 문장에서 얼마나 왔는지(0~1). 한국어 조사 변화에 버티도록 글자 두 개 묶음으로 잰다."""
    def grams(x):
        x = re.sub(r"[^\w가-힣]", "", x)
        return {x[i:i + 2] for i in range(len(x) - 1)}
    g = grams(text)
    return len(g & grams(" ".join(sources))) / len(g) if g else 1.0


NUM = re.compile(r"\d+(?:\.\d+)?")
AI_SUBJ = re.compile(r"AI|에이전트가|도구가|모델이")


def borrowed(summary, claims):
    """요약 문장 중 AI·도구 주장에만 있는 수치를 주어('AI가' 등) 없이 쓴 것. 반환: 그 수치 목록"""
    mine = " ".join(c[3] for c in claims.values() if c[1] == "사용자")
    other = " ".join(c[3] for c in claims.values() if c[1] != "사용자")
    out = []
    for sent in re.split(r"(?<=[.다요])\s+", summary):
        if AI_SUBJ.search(sent):
            continue
        out += [n for n in NUM.findall(sent) if n in NUM.findall(other) and n not in NUM.findall(mine)]
    return out


# 카드에 없는 성과·능력 평가 표현. 카드 문장에 이미 있으면 허용한다
INFLATE = re.compile(r"차단했|확보했|주도|개선했|향상|능력|역량을|탁월|성공적|최적화했|해결했다|이끌었|입증")


def step_text(tc):
    """도구 호출 하나를 사람이 읽는 한 줄로."""
    a = tc.get("args") or {}
    if tc["name"] == "grep":
        return f"검색: '{a.get('pattern', '')}'" + (f" ({a.get('path')})" if a.get("path") else "")
    if tc["name"] == "read_file":
        return f"읽기: {a.get('file_path') or a.get('path', '')}"
    if tc["name"] in ("ls", "glob"):
        return f"목록: {a.get('path') or a.get('pattern', '/')}"
    return tc["name"]


INLINE_MAX = 40_000  # ponytail: 서랍이 이보다 작으면 카드를 첫 메시지에 넣어 도구 왕복을 줄인다. 크면 grep으로 찾게 한다


def ask(question, cards, goal, meta=None, history=(), on_step=None, model=None, inline=True):
    """history: [(질문, 앞 답 요약 텍스트)] 같은 대화의 앞선 턴. on_step(str): 에이전트가 도구를 쓸 때마다 호출."""
    if not cards:
        return Answer(summary="서랍에 승인한 카드가 없어 답할 근거가 없습니다.", points=[], gaps=[question]), [], {}
    files, claims = build_files(cards, goal)
    agent = create_deep_agent(
        model=_model(model or FAST_MODEL), system_prompt=SYSTEM, response_format=Answer, memory=["/AGENTS.md"],
        permissions=[FilesystemPermission(operations=["write"], paths=["/**"], mode="deny")], name="narra-ask")
    cards_text = "\n\n".join(v for k, v in files.items() if k.startswith("/cards/") or k == "/index.md")
    if inline and len(cards_text) < INLINE_MAX:
        question = (f"{question}\n\n[서랍 전체: /index.md와 /cards/*.md 내용. 이미 다 있으니 다시 읽지 말고 바로 답하라]\n{cards_text}")
        if on_step:
            on_step(f"서랍 카드 {len(cards)}장과 연결 색인을 한 번에 읽음")
    msgs = []
    for q, a in history:
        msgs += [{"role": "user", "content": q}, {"role": "assistant", "content": a}]
    msgs.append({"role": "user", "content": question})
    seen, state = 0, None
    try:
        for state in agent.stream({"messages": msgs, "files": {k: create_file_data(v) for k, v in files.items()}},
                                  config={"recursion_limit": MAX_STEPS, "metadata": meta or {}, "tags": ["narra", "ask"]},
                                  stream_mode="values"):
            new = state["messages"][seen:]
            seen = len(state["messages"])
            for m in new:
                for tc in getattr(m, "tool_calls", None) or []:
                    if on_step and tc["name"] != "Answer":  # 구조화 답 제출은 단계로 보이지 않는다
                        on_step(step_text(tc))
    except GraphRecursionError:
        return Answer(summary="찾는 단계가 길어져 멈췄습니다. 질문을 좁혀 다시 물어 주세요.", points=[], gaps=[]), ["단계 상한 초과"], claims
    a, dropped = check(state["structured_response"], claims)
    return a, dropped, claims


def as_text(a, claims):
    """다음 턴에 넘길 앞 답 요약(근거 ID 포함)."""
    return a.summary + "\n" + "\n".join(f"- {p.strength} (근거 {', '.join(p.claims)})" for p in a.points)


if __name__ == "__main__":
    # 모델 없이 검사 규칙만 확인
    claims = {"C1.1": (1, "사용자", "제기", "x"), "C1.2": (1, "사용자", "수용", "y"), "C1.3": (1, "AI", "", "z")}
    a = Answer(summary="s", points=[Point(strength="a", fit="f", claims=["C1.1", "C1.3"]),
                                    Point(strength="b", fit="f", claims=["C1.2"])])
    b, d = check(a, claims)
    assert [p.strength for p in b.points] == ["a"] and b.points[0].context == ["C1.3"], b
    assert len(d) == 2, d
    claims["C1.4"] = (1, "도구 출력", "", "테스트 64개 통과")
    a2 = Answer(summary="x를 짚었다. 이후 테스트를 실행해 64개가 통과했다.", points=[Point(strength="x를 짚었다", fit="f", claims=["C1.1"])])
    b2, d2 = check(a2, claims)
    assert "64" not in b2.summary and any("주어 없이" in x for x in d2), (b2.summary, d2)
    a3 = a2.model_copy(update={"summary": "x를 짚었다. AI가 테스트를 실행해 64개가 통과했다."})
    assert "64" in check(a3, claims)[0].summary
    claims["C2.1"] = (2, "사용자", "제기", "휴대폰 SMS 인증 대신 비용이 발생하지 않는 이메일 인증 방식을 대안으로 짚었다.")
    a4 = Answer(summary="s", points=[Point(strength="본인인증 기능 구현 시 SMS 발송 비용 문제를 짚고 이메일 인증으로 대체하기로 정했다.", fit="f", claims=["C2.1"]),
                                     Point(strength="휴대폰 SMS 인증 대신 이메일 인증 방식을 대안으로 짚었다.", fit="f", claims=["C2.1"])])
    b4, d4 = check(a4, claims)
    assert b4.points[0].strength == claims["C2.1"][3] and b4.points[1].strength.startswith("휴대폰 SMS"), b4
    print("ok: 강점 근거는 사용자 제기·질문·결정만, AI 결과를 주어 없이 요약에 쓰지 않음, 카드에 없는 내용을 섞은 강점은 카드 문장으로")
