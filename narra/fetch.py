"""찾아오기 에이전트: 묻기 답의 '서랍에 근거가 없는 것' 하나를 받아 원본 세션을 직접 뒤진다 (Deep Agents).

1. 찾기(이 파일의 에이전트): /sessions/*.md를 grep·read_file로 뒤져 그 주제의 사용자 발언 행을 찾는다. 못 찾으면 found=false.
2. 판정(기존 발굴 에이전트 + 코드 검사 그대로): 찾은 행을 에피소드로 넘겨 카드 후보를 만든다. AI 작업만 있으면 보류된다.
3. 저녁 검토함에 올린다. 승인 전에는 서랍에 들어가지 않으므로 묻기 답에도 쓰이지 않는다.
"""
import json
from typing import Optional

from deepagents import FilesystemPermission, create_deep_agent
from deepagents.backends.utils import create_file_data
from langgraph.errors import GraphRecursionError
from pydantic import BaseModel, Field

from narra import agent as A
from narra import pipeline as P
from narra import store as S
from narra import workspace as W
from narra.ask import step_text
from narra.candidates import candidates
from narra.parse import parse_session
from narra.run import PROFILE, session_path, validate

MAX_STEPS = 24
KINDS = ("user_text", "user_choice", "assistant_text", "assistant_options")  # 도구 입출력은 빼서 검색 대상을 줄인다


class Hit(BaseModel):
    found: bool = Field(description="이 주제에 대한 사용자 발언을 찾았으면 true. AI 발언만 있거나 못 찾으면 false")
    session: Optional[str] = Field(None, description="찾은 세션 파일 이름(/sessions/ 뒤 8자)")
    user_lines: list[int] = Field([], description="그 주제에 대한 사용자 발언 행 번호(### L… · 사용자). 1~4개")
    topic: str = Field("", description="찾은 에피소드의 문제 한 줄")
    search: str = Field(description="무엇을 검색해 무엇을 찾았는지 한 줄. 예: \"'JSON' 검색 → 9233337a L120 사용자 발언\"")


SYSTEM = """너는 Narra의 찾아오기 에이전트다. 면접 질문에 답하려는데 서랍(승인 카드)에 근거가 없는 주제가 있다.
원본 작업 기록을 직접 뒤져, 그 주제에 대해 '사용자'가 말한 행을 찾는다.

파일(읽기 전용):
- /goal.md : 찾을 주제, 원래 질문, 이미 서랍·검토함에 있는 카드 제목(같은 것은 다시 찾지 않는다)
- /users/<세션 8자>.md : 그 세션의 사용자 발언만 모은 색인(발언마다 앞 400자). 먼저 여기를 찾는다
- /sessions/<세션 8자>.md : 세션 기록 전체. 각 발언은 "### L<행> · 사용자|AI ..." 머리줄로 시작한다

절차:
1. 주제에서 핵심어 2~4개를 뽑아 /users를 한 번에 여러 grep으로 찾는다(한국어·영어 표기 둘 다). 못 찾을 때만 /sessions를 grep한다.
2. 고른 행 앞뒤를 /sessions에서 grep(행 번호 "L<행> ·")이나 read_file로 읽어, 사용자가 판단한 것인지 확인하고 행을 고른다.
3. 답을 낸다. 도구 호출 단계는 많아야 4번이다.

반드시 지킬 것:
- user_lines에는 머리줄이 '사용자'인 행만 넣는다. AI 발언 행은 넣지 않는다.
- AI가 그 주제를 다 했고 사용자는 "진행해" 같은 지시만 했다면 found=false다. 사용자의 판단이 있는 곳만 찾는다.
- 주제와 상관없는 발언을 억지로 고르지 않는다. 못 찾으면 found=false로 끝낸다.
- 이미 서랍·검토함에 있는 카드와 같은 장면이면 found=false다.
- task 도구(하위 에이전트)는 쓰지 않는다."""


def project_sessions(db):
    """세션 → 프로젝트. 판정 기록이 있는 세션만(그 세션이 어느 프로젝트인지 알 수 있는 것)."""
    return {r[0]: r[1] for r in db.execute("select session, project from proposals where session!='' group by session")}


def build_files(db, gap, question, sessions):
    files, events = {}, {}
    for sid in sessions:
        ev = parse_session(session_path(sid))  # parse_session이 이름·경로·비밀값을 가린다
        events[sid] = ev
        files[f"/sessions/{sid[:8]}.md"] = "\n\n".join(W.render(e) for e in ev if e["kind"] in KINDS)
        # 큰 세션은 AI 발언이 검색을 덮는다. 사용자 발언만 앞 400자씩 모은 색인을 먼저 검색하게 한다
        files[f"/users/{sid[:8]}.md"] = "\n\n".join(W.render(e)[:400] for e in ev if e["kind"] in ("user_text", "user_choice"))
    titles = [json.loads(r[0]).get("title") or json.loads(r[0]).get("question") or ""
              for r in db.execute("select payload from proposals where status in ('in_inbox','snoozed','approved','queued_backlog')")]
    files["/goal.md"] = (f"# 찾을 주제\n{gap}\n\n# 원래 질문\n{question}\n\n# 이미 서랍·검토함에 있는 카드\n"
                         + "\n".join(f"- {t}" for t in titles if t))
    return files, events


def taken_lines(db, session):
    """이 세션에서 이미 검토함·서랍·거절에 쓰인 사용자 근거 행."""
    out = set()
    for (p,) in db.execute("select payload from proposals where session=? and status!='queued_backlog'", (session,)):
        out |= {ln for m in json.loads(p).get("mine", []) for ln in m.get("evidence", [])}
    return out


def find(gap, question, files, on_step=None, meta=None):
    agent = create_deep_agent(
        model=A._model(A.FAST_MODEL), system_prompt=SYSTEM, response_format=Hit,
        permissions=[FilesystemPermission(operations=["write"], paths=["/**"], mode="deny")], name="narra-fetch")
    msg = f"찾을 주제: {gap}\n원래 질문: {question}\n\n[/goal.md]\n{files['/goal.md']}\n\n세션 파일: " + ", ".join(k for k in files if k.startswith("/sessions/"))
    users = "\n\n".join(f"[{k}]\n{v}" for k, v in files.items() if k.startswith("/users/"))
    if len(users) < 30_000:  # ponytail: 사용자 발언 색인이 작으면 첫 메시지에 넣어 검색 왕복을 없앤다. 크면 grep으로 찾게 둔다
        msg += ("\n\n[/users 전체: 이미 다 있다. 도구를 쓰지 말고 여기서 주제에 맞는 사용자 발언 행을 골라 바로 답하라. "
                f"앞뒤 원문 확인과 사용자의 판단인지 최종 판정은 다음 단계 에이전트가 원문으로 한다]\n{users}")
    seen, state = 0, None
    for state in agent.stream({"messages": [{"role": "user", "content": msg}], "files": {k: create_file_data(v) for k, v in files.items()}},
                              config={"recursion_limit": MAX_STEPS, "metadata": meta or {}, "tags": ["narra", "fetch"]},
                              stream_mode="values"):
        for m in state["messages"][seen:]:
            for tc in getattr(m, "tool_calls", None) or []:
                if on_step and tc["name"] != "Hit":  # 구조화 답 제출은 단계로 보이지 않는다
                    on_step(step_text(tc))
        seen = len(state["messages"])
    return state["structured_response"]


def fetch(db, gap, question, on_step=None):
    """반환: {"status": "proposed"|"none"|"dup"|"held", "msg": 사람이 읽는 한 줄, "pid", "project", "lines"}"""
    step = on_step or (lambda s: None)
    sp = project_sessions(db)
    if not sp:
        return {"status": "none", "msg": "연결된 작업 기록이 없어요."}
    files, events = build_files(db, gap, question, sp)
    step(f"원본 기록 {len(sp)}개 세션을 작업 공간에 펼침")
    try:
        h = find(gap, question, files, step, meta={"stage": "fetch"})
    except GraphRecursionError:
        return {"status": "none", "msg": "찾는 단계가 길어져 멈췄어요. 지어내지 않고 비워 둡니다."}
    sid = next((s for s in sp if h.session and s.startswith(h.session[:8])), None)
    lines = {e["line"]: e for e in events.get(sid, []) if e["kind"] in KINDS}
    user = sorted({ln for ln in h.user_lines if ln in lines and lines[ln]["kind"].startswith("user")})
    if not h.found or not sid or not user:
        S.log(db, sid or "", 0, "fetch_none", gap[:200], h.search)
        return {"status": "none", "msg": "기록에서 이 주제에 대한 내 발언을 찾지 못했어요. 지어내지 않고 비워 둡니다.", "search": h.search}
    dup = set(user) & taken_lines(db, sid)
    if dup:
        S.log(db, sid, max(user), "fetch_dup", gap[:200], f"L{sorted(dup)}")
        return {"status": "dup", "msg": f"찾은 발언(L{sorted(dup)[0]})은 이미 검토함이나 서랍에 있어요.", "search": h.search}
    step(f"{sid[:8]} L{', L'.join(map(str, user))}에서 내 발언을 찾음 → 카드 판정 에이전트에 넘김")
    ev = events[sid]
    at = next((c for c, _ in candidates(ev) if c >= max(user)), max(e["line"] for e in ev))  # 그 에피소드가 닫히는 첫 후보 지점
    note = {"first_line": min(user), "topic": h.topic or gap, "user_lines": json.dumps(user), "card_id": None,
            "why": f"찾아오기: 묻기 답의 빈칸 '{gap}'을 채우려고 원본에서 찾음. {h.search}"}
    project = sp[sid]
    cards = S.cards_md(db, project)
    p, tools, _ = A.judge(A.make_agent(), P.episode_files(ev, at, note, PROFILE, cards), at,
                          lambda q: validate(q, W.lines_of(ev, at), at), meta={"stage": "fetch-card", "session": sid[:8], "at_line": at})
    step(f"카드 판정: {p.action} (도구 {len(tools)}회)")
    if p.action == "propose_update":  # 찾아온 장면은 새 카드로만 올린다(대상 카드 지정 없이 이어 붙이지 않음)
        p = p.model_copy(update={"action": "propose_new"})
    pid = S.add_proposal(db, sid, at, p, project=project)
    if not pid:
        return {"status": "held", "msg": f"발언은 찾았지만 카드로 올릴 내 판단이 아니었어요. ({p.reason[:120]})", "search": h.search}
    pay = json.loads(p.model_dump_json()) | {"origin": {"gap": gap, "question": question, "search": h.search}}
    with db:
        db.execute("update proposals set payload=? where id=?", (json.dumps(pay, ensure_ascii=False), pid))
    return {"status": "proposed", "msg": f"찾아서 저녁 검토함에 올렸어요: {p.title or p.question}", "pid": pid, "project": project,
            "search": h.search}
