"""후보 선별(코드, 모델 호출 없음): 세션을 시간순으로 읽으며 에이전트를 부를 판정 시점을 고른다.

- 추천과 다른 선택지 답(AskUserQuestion) → 그 답 시점 (이유 확인 후보)
- AI 턴의 끝 가운데, 직전 후보 이후 사용자 판단 신호가 있었거나 그 턴에 결과(커밋, 테스트 결과, 오류 출력, 마크다운 문서 작성·수정)가 있었던 곳 → 턴 끝 시점
- 그 밖의 시점(턴 중간의 도구 출력 등)은 모델을 부르지 않는다
"""
import re

# ponytail: 단어 목록 휴리스틱. 놓치는 판단이 보류 세션 평가에서 나오면 목록을 늘린다
SIGNAL = re.compile(r"근데|다만|그런데|아닌가|아니야|아냐|않나|왜|꼭|굳이|필요(해|하니|한가|있)|문제|위험|로 가자|로 하자|로 해|하기로|대신|말고|보다는|맞지|이유|여기까지|충분")
RESULT = re.compile(r"git commit|\d+ passed|\d+ failed|FAILED|Traceback|Error:|exited with code [1-9]")
USER = ("user_text", "user_choice")
DOC_TOOLS = ("Write", "Edit", "MultiEdit")
DOC = re.compile(r"\.md(?![a-z])")
DOC_WRITE = re.compile(r"\.write\(|write_text|sed -i|>\s*\S+\.md")  # ponytail: 셸·파이썬으로 문서를 고친 흔적. 놓치면 패턴 추가


def _differs(choice, options):
    """AskUserQuestion 답이 추천과 다른가. options: 같은 tool_use_id의 assistant_options"""
    for q in options["options"]:
        rec = [o["label"] for o in q["options"] if o["recommended"]]
        if rec and q["question"] and f'"{q["question"]}"="' in choice["text"]:
            ans = choice["text"].split(f'"{q["question"]}"="', 1)[1].split('"', 1)[0]
            if ans not in rec:
                return True
    return False


def candidates(events):
    """반환: [(line, kind)] kind는 'choice_differs' 또는 'turn_end'"""
    out, signal, result = [], False, False
    opts = {e["tool_use_id"]: e for e in events if e["kind"] == "assistant_options"}
    # 도구 출력은 바깥 역할이 user지만 사람 발언이 아니다. 대화 흐름에는 넣되 턴을 끊지 않는다
    conv = [e for e in events if e["kind"] in USER or e["outer_role"] == "assistant" or e["kind"] == "tool_result"]
    for i, e in enumerate(conv):
        if e["kind"] in ("tool_use", "tool_result") and RESULT.search(e["text"]):
            result = True
        if e["kind"] == "tool_use" and DOC.search(e["text"]) and (e.get("tool") in DOC_TOOLS or DOC_WRITE.search(e["text"])):
            result = True  # 기획·정리 문서를 쓰거나 고친 것도 결과다 (3.16: 신호어 없는 결정)
        if e["kind"] in USER:
            result = False  # 결과는 같은 턴 안에서만 센다
        if e["kind"] == "user_text" and SIGNAL.search(e["text"]):
            signal = True
        if e["kind"] == "user_choice":
            signal = True
            o = opts.get(e.get("tool_use_id"))
            if o and _differs(e, o):
                out.append((e["line"], "choice_differs"))
        nxt = conv[i + 1] if i + 1 < len(conv) else None
        turn_end = e["kind"] == "assistant_text" and (nxt is None or nxt["kind"] in USER)
        if turn_end and (signal or result):
            out.append((e["line"], "turn_end"))
            signal = result = False
    return out


if __name__ == "__main__":
    import json
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from narra.parse import parse_session

    root = Path(__file__).resolve().parents[1]
    projects = Path.home() / ".claude" / "projects"
    want = {}
    for f in sorted((root / "eval").glob("gold_v*.json")):
        g = json.loads(f.read_text(encoding="utf-8"))
        sup = {(s["case"], s["at_line"]) for s in g.get("supersedes", [])}
        for c in g["cases"]:
            for j in c["judgments"]:
                want.setdefault(c["session"][:8], []).append((j["at_line"], j["expected_action"], c["id"]))
    for sid, ws in want.items():
        ev = parse_session(next(projects.glob(f"*/{sid}*.jsonl")))
        cand = candidates(ev)
        lines = {ln for ln, _ in cand}
        n_user = sum(e["kind"] in USER for e in ev)
        print(f"== {sid}: 후보 {len(cand)}개 / 사용자 발언 {n_user}개")
        for ln, act, cid in sorted(ws):
            hit = "후보" if ln in lines else "후보 아님"
            print(f"   L{ln} 정답 {act:16} → {hit}  ({cid})")
