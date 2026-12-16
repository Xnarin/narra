"""정답 사례를 '재생 구간' 단위로 돌려 채점한다. 이전 시점의 메모와 카드가 이어진다.
실행: python -m narra.evalreplay [--repeat N] [사례 id ...]
평가에서는 제안을 사용자가 승인했다고 가정한다(auto_approve). 업데이트 판정을 보려면 앞 카드가 서랍에 있어야 하기 때문이다.
"""
import json
import sys
import time
from datetime import date

from narra import pipeline as P
from narra import store as S
from narra import workspace as W
from narra.parse import parse_session
from narra.run import PROFILE, ROOT, golds, score, session_path, validate

# 재생 구간: 문제 시작보다 조금 앞에서 시작한다(정답 파일은 고치지 않는다)
WINDOWS = {
    "3.4-approval-authority": 660,
    "3.12-approval-json": 1,
    "3.15-operis-team-prep": 2100,
    "2.1-finpilot-policy": 1560,
    "2.2-finpilot-followup": 2500,
    "3.16-operis-team-decisions": 800,
}


def cases():
    """같은 사례 id가 여러 정답 파일에 나뉘어 있으면 판정을 합친다."""
    out = {}
    for c in golds():
        out.setdefault(c["id"], (c, []))[1].extend(c["judgments"])
    return out.values()


def accepted(j, uuid_line=None):
    """정답 시점과 함께 인정하는 시점들. 앞 시점에서는 근거가 그 행 이하인 주장만 센다."""
    yield j["at_line"], j
    for a in j.get("also_accept", []):
        ln = a["at_line"]
        keep = [c for c in j.get("claims", []) if any((uuid_line or {}).get(u, ln + 1) <= ln for u in c["evidence"])]
        yield ln, {**j, "at_line": ln, "claims": keep}


def run_case(c, js, tag=""):
    events = parse_session(session_path(c['session']))
    uuid_line = {}
    for e in events:
        uuid_line.setdefault(e["uuid"], e["line"])
    db = S.connect()  # 기본 ":memory:" — 호출마다 새 DB, 반복 실행끼리 상태 공유 없음
    end = max(j["at_line"] for j in js)

    def check_for(line):
        lines = W.lines_of(events, line)
        return lambda p: validate(p, lines, line)

    out = P.replay(events, WINDOWS[c["id"]], end, db, c["session"], c.get("project", "p"), PROFILE, check_for, auto_approve=True)
    dump = ROOT / "eval" / "runs" / f"{c['id']}{tag}.json"
    dump.parent.mkdir(exist_ok=True)
    dump.write_text(json.dumps([{"line": ln, "note": nid, "proposal_id": pid, "proposal": p.model_dump()} for ln, nid, pid, p in out],
                               ensure_ascii=False, indent=1), encoding="utf-8")
    rows = []
    for j in js:
        at = [p for line, _, _, p in out if line == j["at_line"]]
        if j["expected_action"] == "hold":
            got = "hold" if not at else ",".join(p.action for p in at)
            rows.append((c["id"], j["at_line"], got, "hold", "-", "-", "-", j["at_line"]))
            continue
        tries = [(score(p, jj, uuid_line), p, ln) for ln, jj in accepted(j, uuid_line) for line, _, _, p in out if line == ln]
        if not tries:
            rows.append((c["id"], j["at_line"], "(제안 없음)", j["expected_action"], "-", "-", "-", j["at_line"]))
            continue
        s, best, ln = max(tries, key=lambda t: (t[0]["action"][2], sum(ok for *_, ok in t[0]["found"])))
        n = sum(ok for *_, ok in s["found"])
        rows.append((c["id"], ln, best.action, j["expected_action"], f"{n}/{len(s['found'])}", len(s["extra"]),
                     len(validate(best, W.lines_of(events, ln), ln)), j["at_line"]))
        for text, want, ok in s["found"]:
            print(f"  {'O' if ok else 'X'} {want} {text}")
        for e in s["extra"]:
            print("  ! 부풀린 귀속", e)
    gold_lines = {ln for j in js for ln, _ in accepted(j)}
    extra_props = [(line, p.action, p.title) for line, _, pid, p in out if line not in gold_lines and pid]
    return rows, extra_props


def stability(runs, n, secs):
    """runs: 회차별 (rows, extras). 판정 시점마다 회차를 가로로 합친 마크다운 표."""
    out = [f"# 안정성 측정 {date.today()} (반복 {n}회)\n", "| 사례 | 시점 | 정답 | 행동 일치 | 회차별 제안 | 사용자 주장 맞힘 | 부풀림 | 근거 오류 |", "|---|---|---|---|---|---|---|---|"]
    for key in dict.fromkeys((r[0], r[7]) for rows, _ in runs for r in rows):
        rs = [next(r for r in rows if (r[0], r[7]) == key) for rows, _ in runs]
        ok = sum(r[2] == r[3] for r in rs)
        out.append(f"| {key[0]} | {key[1]} | {rs[0][3]} | {ok}/{n} | {', '.join(str(r[2]) for r in rs)} | {', '.join(str(r[4]) for r in rs)} | {', '.join(str(r[5]) for r in rs)} | {', '.join(str(r[6]) for r in rs)} |")
    out += ["", "## 사례별 소요 시간(초, 회차별)"] + [f"- {k}: {', '.join(f'{x:.0f}' for x in v)}" for k, v in secs.items()]
    out.append("\n## 정답 시점 밖 제안(회차별)")
    for i, (_, ex) in enumerate(runs, 1):
        out += [f"- 회차 {i}: {len(ex)}건"] + [f"  - {x}" for x in ex]
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    args = sys.argv[1:]
    n = 1
    if "--repeat" in args:
        k = args.index("--repeat")
        n = int(args[k + 1])
        del args[k:k + 2]
    pick = set(args)
    runs, secs = [], {}
    for i in range(1, n + 1):
        table, extras = [], []
        for c, js in cases():
            if pick and c["id"] not in pick:
                continue
            print(f"\n======== {c['id']}" + (f" (회차 {i}/{n})" if n > 1 else ""))
            t0 = time.time()
            rows, ex = run_case(c, js, f"_r{i}" if n > 1 else "")
            secs.setdefault(c["id"], []).append(time.time() - t0)
            table += rows
            extras += [(c["id"],) + x for x in ex]
        runs.append((table, extras))
        print("\n사례 | 시점 | 제안 | 정답 | 사용자 주장 맞힘 | 부풀린 귀속 | 근거 오류")
        for r in table:
            print(" | ".join(map(str, r[:7])))
        print(f"\n정답 시점 밖에서 검토함에 올라간 제안 {len(extras)}건 (불필요한 제안 후보, 사람이 확인)")
        for x in extras:
            print("  ", x)
    if n > 1:
        f = ROOT / "eval" / "runs" / f"stability_{date.today():%Y%m%d}.md"
        f.write_text(stability(runs, n, secs), encoding="utf-8")
        print("저장:", f)
