"""Narra 명령.

  python -m narra run   [--project 이름 --dir 프로젝트폴더] [--session ID 또는 경로] [--db narra.db] [--dry]
  python -m narra web   [--db narra.db] [--port 8765]
  python -m narra demo  [--build]   예시 서랍(마스킹한 예시 세션)으로 화면을 연다
  python -m narra install [--remove] Claude Code 세션이 끝날 때마다 자동 판정하는 훅(narra/hook.py)
  python -m narra gitsync [--force]  연결된 git 저장소에서 새 커밋 불러오기(하루 한 번. 화면 서버·세션 종료 훅도 부른다)

run: 프로젝트 폴더의 Claude Code 세션 기록을 찾아, 지난번 이후의 새 기록만 재생한다.
     후보 선별(코드) → 거르기(호출 1회) → 카드 판정(Deep Agents) → 저녁 검토함에 제안.
     서랍에 넣는 건 사람이 검토함에서 한다(여기서는 승인하지 않는다).
     처음 연결하는 프로젝트는 코드 점수가 높은 에피소드 3곳만 판정해 대표 카드로 올린다(--all이면 전체).
     세션 원본은 data/raw/에 사본을 남긴다(원본이 지워져도 근거가 남도록).
"""
import argparse
import re
import shutil
import sys
import time
from pathlib import Path

from narra.run import PROJECTS, ROOT, session_path, validate  # .env를 먼저 읽는다
from narra import store as S
from narra import workspace as W
from narra.candidates import RESULT, SIGNAL, candidates
from narra.parse import parse_session

RAW = ROOT / "data" / "raw"

PROGRESS = "create table if not exists progress(session text primary key, project text, last_line int, ts real);"


def claude_dir(project_dir):
    """Claude Code가 프로젝트 기록을 두는 폴더 이름: 경로의 영숫자 외 문자를 '-'로."""
    return PROJECTS / re.sub(r"[^A-Za-z0-9]", "-", str(Path(project_dir).resolve()))


def find_sessions(project_dir=None, session=None):
    if session:
        p = Path(session)
        if p.exists():
            return [p]
        try:
            return [session_path(session)]
        except FileNotFoundError:
            sys.exit(f"세션을 찾지 못했다: {session}")
    d = claude_dir(project_dir)
    if not d.is_dir():
        sys.exit(f"이 폴더의 Claude Code 기록이 없다: {d.name}")
    return sorted(d.glob("*.jsonl"), key=lambda p: p.stat().st_mtime)


def profile(db):
    """판정에 넘길 사용자 프로필. 지원 직무는 화면에서 고른 값을 쓴다."""
    r = db.execute("select reason from log where action='profile' order by id desc limit 1").fetchone()
    goal = r[0] if r else "AI Agent 개발자"
    return ("# 사용자\n- 대상: AI 코딩 도구로 개발하며 팀 프로젝트도 하는 취업 준비생\n"
            f"- 목표: {goal}로 취업\n- 선호: 활동 요약보다 내가 판단하고 맡은 일이 근거와 함께 남는 것. 하루 한 번 저녁에만 검토\n")


def score(events, cands, i):
    """대표 카드 고르기용 코드 점수(모델 없음): 직전 후보 이후 사용자 판단 신호, 추천과 다른 선택, 결과(커밋·테스트·문서)."""
    lo = cands[i - 1][0] if i else 0
    line, kind = cands[i]
    region = [e for e in events if lo < e["line"] <= line]
    sig = sum(len(SIGNAL.findall(e["text"])) for e in region if e["kind"] == "user_text")
    res = any(e["kind"] in ("tool_use", "tool_result") and RESULT.search(e["text"]) for e in region)
    return sig + (3 if kind == "choice_differs" else 0) + (2 if res else 0)


def pick(loaded, k=3, gap=300):
    """프로젝트 전체에서 점수 높은 후보 k개. 같은 세션이면 gap행 이상 떨어진 것만(같은 일 중복 방지)."""
    scored = [(score(ev, cs, i), sid, i) for sid, ev, cs, _ in loaded for i in range(len(cs))]
    out = []
    for s, sid, i in sorted(scored, reverse=True):
        line = dict((x[0], x[2]) for x in loaded)[sid][i][0]
        if s > 0 and all(not (o[0] == sid and abs(o[2] - line) < gap) for o in out):
            out.append((sid, i, line))
        if len(out) == k:
            break
    return out


def run(args):
    from concurrent.futures import ThreadPoolExecutor

    from narra import pipeline as P  # 모델 연결은 실제로 돌 때만 불러온다

    db = S.connect(args.db)
    db.executescript(PROGRESS)
    db.execute("pragma journal_mode=wal")
    project = args.project or Path(args.dir).name
    RAW.mkdir(parents=True, exist_ok=True)
    loaded = []  # (세션, 이벤트, 후보, 지난번 처리 행)
    for f in find_sessions(args.dir, args.session):
        backup = RAW / f.name
        if f.resolve() != backup.resolve():
            shutil.copy2(f, backup)
        events = parse_session(backup)
        if events:
            sid = events[0]["session"]
            last = (db.execute("select last_line from progress where session=?", (sid,)).fetchone() or [0])[0]
            loaded.append((sid, events, candidates(events), last))
    first = not args.all and not db.execute("select 1 from progress where project=?", (project,)).fetchone()
    prof = profile(db)
    by = {sid: (ev, cs) for sid, ev, cs, _ in loaded}

    def check_for(events):
        return lambda line: (lambda p, lines=W.lines_of(events, line): validate(p, lines, line))

    # 할 일: 세션마다 (시작, 끝, 대표 지점 또는 None). 같은 세션은 메모가 이어지므로 차례로, 다른 세션은 동시에 돈다
    jobs = {}
    if first:
        picks = pick(loaded)
        n_all = sum(len(cs) for _, _, cs, _ in loaded)
        print(f"첫 연결: 세션 {len(loaded)}개, 후보 {n_all}개 중 대표 {len(picks)}곳만 판정 → " +
              ", ".join(f"{s[:8]} L{ln}" for s, _, ln in picks))
        for sid, i, line in picks:
            cs = by[sid][1]
            # 판단 신호가 있던 곳은 대개 작업 중이다. 앞 후보 3개부터(에피소드 시작) 뒤 후보 3개까지(완료 보고) 재생한다.
            # 대표 지점끼리는 구간이 겹치지 않으므로 메모 공간을 따로 써서 동시에 돌린다
            jobs[f"{sid}#{line}"] = [(cs[i - 3][0] + 1 if i >= 3 else 1, cs[min(i + 3, len(cs) - 1)][0], line)]
    else:
        for sid, events, cs, last in loaded:
            end = max(e["line"] for e in events)
            todo = [c for c in cs if last < c[0] <= end]
            print(f"{sid[:8]}: 기록 {end}행, 지난번 {last}행까지 처리, 새 후보 {len(todo)}개")
            if todo:
                jobs[sid] = [(last + 1, end, None)]
    if args.dry:
        return

    def work(key):
        sid = key.split("#")[0]
        conn = S.connect(args.db)  # 스레드마다 연결 하나
        conn.execute("pragma busy_timeout=30000")
        ev, _ = by[sid]
        made_total = 0
        for start, end, line in jobs[key]:
            out = P.replay(ev, start, end, conn, sid, project, prof, check_for(ev), auto_approve=False, notes_key=key)
            made = [(ln, pid) for ln, _, pid, _ in out if pid]
            if line is not None and made:
                # 대표 지점마다 한 장만: 신호 지점 뒤에서 처음 닫힌 제안. 나머지는 대기열(검토함에 안 올림)
                keep = next((m for m in made if m[0] >= line), made[-1])
                with conn:
                    for _, pid in made:
                        if pid != keep[1]:
                            conn.execute("update proposals set status='queued_backlog' where id=?", (pid,))
                made = [keep]
            made_total += len(made)
        return made_total

    t0 = time.time()
    # ponytail: 동시 실행 최대 4. 평소 run은 세션 단위(같은 세션 안의 후보는 메모가 이어진다), 첫 연결은 대표 지점 단위
    with ThreadPoolExecutor(max_workers=min(4, max(1, len(jobs)))) as ex:
        total = sum(ex.map(work, list(jobs)))
    for sid, ev, _, _ in loaded:
        with db:
            db.execute("insert into progress(session,project,last_line,ts) values(?,?,?,?) on conflict(session) "
                       "do update set last_line=excluded.last_line, ts=excluded.ts",
                       (sid, project, max(e["line"] for e in ev), time.time()))
    if first:
        S.log(db, "", 0, "first_connect", f"{project}: 대표 {sum(len(j) for j in jobs.values())}곳 판정, 나머지는 넘김")
    print(f"끝. 새 제안 {total}건 ({round(time.time() - t0)}초). 화면: python -m narra web --db {args.db}")


def main():
    ap = argparse.ArgumentParser(prog="narra")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="세션 기록을 읽어 검토함에 제안을 쌓는다")
    r.add_argument("--dir", help="프로젝트 폴더(이 폴더의 Claude Code 세션을 모두 읽는다)")
    r.add_argument("--project", help="프로젝트 이름(기본: 폴더 이름)")
    r.add_argument("--session", help="세션 하나만(ID 앞부분 또는 jsonl 경로)")
    r.add_argument("--db", default=str(ROOT / "narra.db"))
    r.add_argument("--dry", action="store_true", help="모델을 부르지 않고 새 후보 수만 본다")
    r.add_argument("--all", action="store_true", help="첫 연결이어도 대표 3곳이 아니라 기록 전체를 판정한다")
    d = sub.add_parser("demo", help="예시 서랍으로 화면을 연다(--build: 예시 DB를 다시 만든다)")
    d.add_argument("--build", action="store_true")
    d.add_argument("--port", type=int, default=8765)
    g = sub.add_parser("gitsync", help="연결된 git 저장소에서 새 커밋을 불러온다(하루 한 번, --force면 바로)")
    g.add_argument("--db", default=str(ROOT / "narra.db"))
    g.add_argument("--force", action="store_true")
    i = sub.add_parser("install", help="Claude Code 세션이 끝날 때마다 자동으로 판정하는 훅을 설치한다")
    i.add_argument("--remove", action="store_true", help="훅을 뺀다")
    w = sub.add_parser("web", help="화면을 연다")
    w.add_argument("--db", default=str(ROOT / "narra.db"))
    w.add_argument("--port", type=int, default=8765)
    a = ap.parse_args()
    if a.cmd == "run":
        if not (a.dir or a.session):
            ap.error("--dir 또는 --session이 필요하다")
        if a.session and not a.project and not a.dir:
            ap.error("--session만 줄 때는 --project도 준다")
        run(a)
    elif a.cmd == "gitsync":
        from narra.web import sync_git
        db = S.connect(a.db)
        db.execute("pragma busy_timeout=30000")
        print("불러온 프로젝트:", ", ".join(sync_git(db, force=a.force)) or "없음(하루 안에 이미 불러옴)")
    elif a.cmd == "install":
        from narra import hook
        print(hook.install(a.remove))
    elif a.cmd == "demo":
        from narra import demo
        demo.build() if a.build else demo.open_demo(a.port)
    else:
        sys.argv = ["narra.web", "--db", a.db, "--port", str(a.port)]
        from narra.web import main as web_main
        web_main()


if __name__ == "__main__":
    main()
