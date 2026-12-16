"""1~2일차 통과 확인: 파서가 블록을 올바르게 구분하는지, 정답 파일의 근거가 실제 원문에 있고 판정 시점 안에 있는지.

실행: python tests/check_day1.py   (로컬 ~/.claude/projects 세션 파일이 필요하다)
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from narra.parse import mask, parse_session, parse_sessions  # noqa: E402

PROJECTS = Path.home() / ".claude" / "projects"


def session_file(sid):
    hits = list(PROJECTS.glob(f"*/{sid}*.jsonl"))
    assert len(hits) == 1, f"세션 파일을 하나로 찾지 못함: {sid} → {hits}"
    return hits[0]


def at(events, line):
    return [e for e in events if e["line"] == line]


# 1. 파서: FinPilot 세션의 블록 구분
fin = parse_session(session_file("0f019ae0"))
assert at(fin, 2599) and all(e["kind"] == "tool_result" and e["outer_role"] == "user" for e in at(fin, 2599)), "2599행은 바깥 역할 user인 도구 출력"
assert [e["kind"] for e in at(fin, 2558)] == ["user_text"], "2558행은 사람 발언"
assert [e["kind"] for e in at(fin, 1586)] == ["user_text"]
assert "assistant_text" in [e["kind"] for e in at(fin, 1582)]
ask = [e for e in at(fin, 1999) if e["kind"] == "assistant_options"]
assert ask and any(o["recommended"] for q in ask[0]["options"] for o in q["options"]), "1999행 선택지와 추천 표시"
assert [e["kind"] for e in at(fin, 2000)] == ["user_choice"], "2000행은 사용자의 선택(AskUserQuestion 답)"
assert not any(e["kind"] == "user_text" and e["text"].startswith("<") for e in fin), "명령·알림은 사람 발언이 아님"

# 2. 다음 단계 버튼도 AI 발언으로 남는다 (my-ai-agent 798행)
rag = parse_session(session_file("a4bb9748"))
box = [e for e in at(rag, 798) if e["kind"] == "assistant_options"]
assert box and any("계층" in o["label"] for o in box[0]["options"][0]["options"]), "798행 버튼 선택지"

# 3. 이어서 시작한 세션의 중복 제거
both = parse_sessions([session_file("a4bb9748"), session_file("ef94a425")])
dup = [e for e in both if e["uuid"].startswith("25140f4e")]
assert len(dup) == 1, f"같은 메시지는 한 번만: {len(dup)}"

# 4. 마스킹
m = mask("api_key=abcd1234efgh sk-abcdefghijklmnopqrstuv me@example.com")
assert "abcd1234efgh" not in m and "sk-abc" not in m and "example.com" not in m, m

# 5. 정답 파일: 근거가 원문에 있고, 판정 시점보다 앞서 있다
n_cases = 0
golds = {f.name: json.loads(f.read_text(encoding="utf-8")) for f in sorted((ROOT / "eval").glob("gold_v*.json"))}
superseded = {(s["file"], s["case"], s["at_line"]) for g in golds.values() for s in g.get("supersedes", [])}  # narra.run.golds와 같은 규칙
for gold_file, gold in ((ROOT / "eval" / n, g) for n, g in golds.items()):
    holdout = {h["session"] for h in gold["holdout_sessions"]}
    for case in gold["cases"]:
        live = [j for j in case["judgments"] if (gold_file.name, case["id"], j["at_line"]) not in superseded]
        if not live:
            continue
        assert not any(case["session"].startswith(h) for h in holdout), "보류 세션은 정답 사례에 쓰지 않는다"
        evs = fin if case["session"].startswith("0f019ae0") else parse_session(session_file(case["session"][:8]))
        line_of = {}
        for e in evs:
            line_of.setdefault(e["uuid"], e["line"])
        for j in live:
            where = f"{gold_file.name} {case['id']} {j['at_line']}행"
            assert line_of.get(j["at_uuid"]) == j["at_line"], f"{where}: 판정 시점 불일치"
            assert j["expected_action"] in gold["types"]["action"], where
            claims = j.get("claims", [])
            for c in claims:
                refs = c["evidence"] + [c[k] for k in ("options_ref", "precedent", "nearest_fact") if k in c]
                for r in refs:
                    assert r in line_of, f"{where}: 근거 {r} 없음"
                    assert line_of[r] <= j["at_line"], f"{where}: 근거 {r}({line_of[r]}행)가 판정 시점 뒤"
                if c["actor"] == "사용자":
                    assert c.get("judgment") in gold["types"]["user_judgment"], c
            for a in j.get("also_accept", []):
                assert line_of.get(a["at_uuid"]) == a["at_line"] < j["at_line"], f"{where}: 함께 인정 시점 {a['at_line']}행 불일치"
            for x in j.get("excluded", []):
                assert line_of.get(x["uuid"]) == x["line"], f"{where}: 제외 근거 {x['line']}행 불일치"
            # 역량 태그는 사용자의 제기·질문·결정 주장에서만 나온다
            for tag in j.get("tags", {}).get("competency", []):
                assert tag["value"] in gold["types"]["competency"], (where, tag)
                src = claims[tag["from_claim"]]
                assert src["actor"] == "사용자" and src["judgment"] in ("제기", "질문", "결정"), (where, tag)
            for slot in j.get("tags", {}).get("interview_slot", []):
                assert slot in gold["types"]["interview_slot"], (where, slot)
        n_cases += 1

print(f"ok: 이벤트 {len(fin)}개(FinPilot), 정답 사례 {n_cases}건 확인")

# 6. 로컬 경로의 사용자 이름 마스킹
assert mask(r"C:\Users\홍길동\Desktop\x") == r"C:\Users\[user]\Desktop\x", mask(r"C:\Users\홍길동\Desktop\x")
assert mask("/home/kim/app") == "/home/[user]/app"
print("ok: 경로 사용자 이름 마스킹")
