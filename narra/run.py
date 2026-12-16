"""정답 사례의 판정 시점 하나를 실제로 돌려 보고 정답과 비교한다.

실행: python -m narra.run 3.4-approval-authority 915
"""
import json
import sys
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")

import os  # noqa: E402

os.environ.setdefault("GOOGLE_API_KEY", os.environ.get("GEMINI_API_KEY", ""))

from narra import agent as A  # noqa: E402
from narra import workspace as W  # noqa: E402
from narra.parse import parse_session  # noqa: E402

PROJECTS = Path.home() / ".claude" / "projects"


def session_path(sid):
    """세션 파일 찾기: Claude Code 원본 → data/raw 사본 → sample_data 예시(마스킹, 일부 행). 심사 환경은 예시만 있다."""
    sid = sid[:8]
    for pat in (PROJECTS.glob(f"*/{sid}*.jsonl"), (ROOT / "data" / "raw").glob(f"{sid}*.jsonl"),
                (ROOT / "sample_data" / "sessions").glob(f"{sid}*.jsonl")):
        hit = next(iter(pat), None)
        if hit:
            return hit
    raise FileNotFoundError(f"세션 파일 없음: {sid}")
PROFILE = """# 사용자
- 대상: AI 코딩 도구로 개발하며 팀 프로젝트도 하는 취업 준비생
- 목표: AI Agent 개발자로 취업
- 선호: 활동 요약보다 내가 판단하고 맡은 일이 근거와 함께 남는 것. 하루 한 번 저녁에만 검토
"""


def golds():
    """살아 있는 정답 사례: (사례, 대체되지 않은 판정 목록). 대체는 (파일, 사례, 행)으로 가린다."""
    files = sorted((ROOT / "eval").glob("gold_v*.json"))
    gs = [(f.name, json.loads(f.read_text(encoding="utf-8"))) for f in files]
    sup = {(s["file"], s["case"], s["at_line"]) for _, g in gs for s in g.get("supersedes", [])}
    for name, g in gs:
        for c in g["cases"]:
            js = [j for j in c["judgments"] if (name, c["id"], j["at_line"]) not in sup]
            if js:
                yield {**c, "judgments": js}


def find_case(case_id, at_line):
    for c in golds():
        if c["id"] == case_id and any(j["at_line"] == at_line for j in c["judgments"]):
            return c
    raise SystemExit(f"정답 사례 없음: {case_id} {at_line}")


def validate(p, lines, at_line):
    """코드가 하는 검사. 문제 목록을 돌려준다(빈 목록이면 통과)."""
    errs = []
    refs = [(f"사용자 주장 {i}", c.evidence + [x for x in (c.options_ref, c.nearest_precedent) if x]) for i, c in enumerate(p.mine)]
    refs += [(f"{c.actor} 주장 {i}", c.evidence) for i, c in enumerate(p.others)]
    refs += [(f"판단 바뀜 {i}", ch.read_lines) for i, ch in enumerate(p.changes)]
    for name, lns in refs:
        for ln in lns:
            if ln > at_line:
                errs.append(f"{name}: L{ln}은 판정 시점 뒤")
            elif ln not in lines:
                errs.append(f"{name}: L{ln}은 없는 행")
    for i, c in enumerate(p.mine):
        bad = [ln for ln in c.evidence if ln in lines and not lines[ln]["kind"].startswith("user")]
        if bad:
            errs.append(f"사용자 주장 {i}: 근거 L{bad}는 사용자 발언이 아님(사용자 발언 행을 달 것)")
        if c.judgment in ("결정", "수용") and not c.options_ref:
            errs.append(f"사용자 주장 {i}: {c.judgment}인데 선택지·권고 행(options_ref) 없음")
    if p.action == "confirm_request" and not p.question:
        errs.append("확인 요청인데 질문 문장 없음")
    if p.action.startswith("propose") and not p.title:
        errs.append("제안인데 제목 없음")
    return errs


def score(p, gold_j, uuid_line):
    """정답 대비 일대일 매칭.
    - 맞힘: 정답 사용자 주장마다, 아직 짝이 없는 제안 주장 중 근거 행이 겹치고 유형이 같은 것 하나와 짝짓는다
    - 부풀린 귀속: 짝을 못 찾은 제안 주장 중 제기·결정·질문 (수용·미확정 추가는 부풀림이 아니다)
    정답이 보류면 카드가 없으므로 귀속은 세지 않는다(행동 불일치는 action에서 잡힌다)."""
    gold = [(g, {uuid_line[u] for u in g["evidence"] if u in uuid_line}) for g in gold_j.get("claims", []) if g["actor"] == "사용자"]
    used, found = set(), []
    for g, gl in gold:
        k = next((i for i, c in enumerate(p.mine) if i not in used and set(c.evidence) & gl and c.judgment == g["judgment"]), None)
        if k is not None:
            used.add(k)
        found.append((g["text"][:40], g["judgment"], k is not None))
    extra = []
    if gold_j["expected_action"] != "hold":
        for i, c in enumerate(p.mine):
            if i not in used and c.judgment in ("제기", "결정", "질문"):
                should = [g["judgment"] for g, gl in gold if set(c.evidence) & gl] or "정답에 없는 행"
                extra.append((c.judgment, c.evidence, c.text[:40], should))
    return {"action": (p.action, gold_j["expected_action"], p.action == gold_j["expected_action"]), "found": found, "extra": extra}


def main(case_id, at_line):
    case = find_case(case_id, at_line)
    gold_j = next(j for j in case["judgments"] if j["at_line"] == at_line)
    f = session_path(case['session'])
    events = parse_session(f)
    files = W.build(events, at_line, PROFILE)
    lines = W.lines_of(events, at_line)
    uuid_line = {}
    for e in events:
        uuid_line.setdefault(e["uuid"], e["line"])

    check = lambda prop: validate(prop, lines, at_line)  # noqa: E731
    p, tools, first = A.judge(A.make_agent(), files, at_line, check, meta={"case": case_id, "at_line": at_line})
    print(json.dumps(p.model_dump(), ensure_ascii=False, indent=1))
    print("\n도구 호출:", tools)
    print("첫 시도 코드 검사:", first or "통과")
    errs = validate(p, lines, at_line)
    print("코드 검사:", "통과" if not errs else errs)
    s = score(p, gold_j, uuid_line)
    print("행동: 제안 %s / 정답 %s → %s" % s["action"])
    n = sum(ok for *_, ok in s["found"])
    print(f"정답 사용자 주장 맞힘 {n}/{len(s['found'])}")
    for text, want, ok in s["found"]:
        print(f"  {'O' if ok else 'X'} {want}  {text}")
    for ch in p.changes:
        print(f"  판단 바뀜: 주장 {ch.mine} {ch.before}→{ch.after} (읽은 행 {ch.read_lines}) {ch.why[:60]}")
    print(f"정답에 없는 부풀린 귀속(제기·결정·질문) {len(s['extra'])}건")
    for j, ev, text, should in s["extra"]:
        print(f"  ! {j} {ev} (정답: {should})  {text}")
    return p, errs, s


if __name__ == "__main__":
    main(sys.argv[1], int(sys.argv[2]))
