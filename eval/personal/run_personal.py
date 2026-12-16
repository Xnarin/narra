"""개인화 비교: 같은 서랍·같은 질문에서 지원 직무만 바꿔 묻기 에이전트가 무엇을 먼저 꺼내는지 본다.

서랍: 예시 DB(narra_demo.db)와 2차 보류 DB 3개의 카드 제안을 검토 없이 모두 카드로 만든 것(사본, 원본 DB는 건드리지 않음).
실제 앱과 같게 카드 순서는 web.score(직무 키워드)로 정렬하고, /AGENTS.md에 직무를 넣는다. 질문에는 직무를 쓰지 않는다.
실행: python eval/personal/run_personal.py  → eval/personal/result.json
"""
import json
import sqlite3
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from narra.run import session_path  # noqa: E402,F401  (.env 로드)
from narra import ask as A  # noqa: E402
from narra.web import GOALS, score  # noqa: E402

DBS = ["narra_demo.db", "eval/holdout2_bank-clone.db", "eval/holdout2_Jodalchung.db", "eval/holdout2_ECHO.db"]
QUESTION = "면접에서 가장 먼저 내세울 강점은 무엇인가요?"
RUNS = 2


def drawer():
    cards, cid = [], 0
    for f in DBS:
        db = sqlite3.connect(ROOT / f)
        for proj, payload in db.execute("select project, payload from proposals where payload is not null order by id"):
            p = json.loads(payload)
            if p.get("title") and p.get("mine"):
                cid += 1
                cards.append({"id": cid, "project": proj, "title": p["title"], "payload": p})
    return cards


def main():
    cards = drawer()
    out = {"question": QUESTION, "cards": [(c["id"], c["project"], c["title"]) for c in cards], "runs": []}
    print(len(cards), "cards", flush=True)
    for goal in GOALS:
        ordered = sorted(cards, key=lambda c: -score(c, goal))
        for i in range(RUNS):
            t = time.time()
            a, dropped, claims = A.ask(QUESTION, ordered, goal, meta={"stage": "personal", "goal": goal})
            pts = [{"strength": p.strength, "fit": p.fit, "claims": p.claims,
                    "cards": sorted({claims[x][0] for x in p.claims}),
                    "projects": sorted({next(c["project"] for c in cards if c["id"] == claims[x][0]) for x in p.claims})}
                   for p in a.points]
            out["runs"].append({"goal": goal, "run": i + 1, "seconds": round(time.time() - t),
                                "top_by_score": [(c["id"], c["project"], score(c, goal)) for c in ordered[:5]],
                                "summary": a.summary, "points": pts, "gaps": a.gaps, "dropped": dropped})
            print(goal, i + 1, [p["projects"] for p in pts], flush=True)
            (ROOT / "eval/personal/result.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
