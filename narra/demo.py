"""시연·재현용 예시 서랍.

  python -m narra demo           예시 DB(sample_data/demo.db)를 새로 복사해 화면을 연다. 모델 호출 없이 바로 뜬다
  python -m narra demo --build   예시 세션으로 실제 에이전트를 돌려 demo.db를 다시 만든다(API 키 필요, 10분 안팎)

예시 DB의 상태(이어서 해 볼 것):
  - approval_workflow는 1000행까지만 처리돼 있다. 검토함에서 915 카드를 승인한 뒤
    `python -m narra run --session fc18b704 --project approval_workflow --db narra_demo.db`를 돌리면
    1159행(만든 검증이 실제로 오타를 막음)이 같은 카드에 이어 붙는다.
  - 질문 둘(3.12 JSON을 고른 이유, 3.16 역할·일정을 뺀 이유)과 Operis·FinPilot 카드가 검토함에 있다.
"""
import shutil
import time
from concurrent.futures import ThreadPoolExecutor

from narra import store as S
from narra import workspace as W
from narra.parse import mask, parse_session
from narra.run import ROOT, session_path, validate

SAMPLE = ROOT / "sample_data"
DEMO_DB = SAMPLE / "demo.db"
# (세션, 프로젝트, 재생 구간들, 처리했다고 적을 행)
PLAN = [
    ("fc18b704", "approval_workflow", [(1, 90), (660, 1000)], 1000),
    ("9233337a", "Operis", [(800, 1810)], 1810),
    ("0f019ae0", "FINPILOT", [(2500, 2620)], 2620),
]
DOCS = {"approval_workflow": ROOT.parent / "approval_workflow", "Operis": ROOT.parent / "Operis"}


def copy_docs():
    """프로젝트 문서(.md)를 마스킹해서 sample_data/docs/<프로젝트>/로 옮긴다(프로젝트 정리 시연용)."""
    from narra.sources import SKIP
    for project, src in DOCS.items():
        if not src.is_dir():
            continue
        for p in src.rglob("*.md"):
            if SKIP & set(p.parts) or any(x.startswith(".") or x.startswith("_") for x in p.relative_to(src).parts[:-1]):
                continue
            dst = SAMPLE / "docs" / project / p.relative_to(src)
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_text(mask(p.read_text(encoding="utf-8", errors="replace")), encoding="utf-8")


def build():
    from narra import pipeline as P
    from narra.__main__ import PROGRESS, profile

    copy_docs()
    if DEMO_DB.exists():
        DEMO_DB.unlink()
    db = S.connect(str(DEMO_DB))
    db.executescript(PROGRESS)
    db.execute("pragma journal_mode=delete")
    prof = profile(db)

    def work(item):
        sid, project, windows, _ = item
        conn = S.connect(str(DEMO_DB))
        conn.execute("pragma busy_timeout=60000")
        ev = parse_session(next((SAMPLE / "sessions").glob(f"{sid}*.jsonl"), None) or session_path(sid))  # 심사 환경과 같게 예시를 먼저
        full = ev[0]["session"]
        for a, b in windows:
            P.replay(ev, a, b, conn, full, project, prof,
                     lambda line: (lambda p, lines=W.lines_of(ev, line): validate(p, lines, line)),
                     auto_approve=False, notes_key=f"{full}#{a}")
        return full

    t0 = time.time()
    with ThreadPoolExecutor(max_workers=3) as ex:
        fulls = list(ex.map(work, PLAN))
    for (sid, project, _, upto), full in zip(PLAN, fulls):
        with db:
            db.execute("insert or replace into progress(session,project,last_line,ts) values(?,?,?,?)", (full, project, upto, time.time()))
            if (SAMPLE / "docs" / project).is_dir():
                db.execute("insert or replace into sources(project,paths) values(?,?)", (project, f'["sample_data/docs/{project}"]'))
    build_sheets()
    n = db.execute("select count(*) from proposals").fetchone()[0]
    print(f"예시 DB 완성: 제안 {n}건, {round(time.time() - t0)}초 → {DEMO_DB}")


def build_sheets():
    """자료(문서)가 있는 프로젝트의 면접 질문 정리를 미리 만들어 둔다. 예시 화면의 프로젝트가 비어 보이지 않게."""
    from narra.web import start_sheet
    db = S.connect(str(DEMO_DB))
    for (project,) in db.execute("select project from sources").fetchall():
        sid = start_sheet(db, str(DEMO_DB), project)["id"]
        while db.execute("select status from sheets where id=?", (sid,)).fetchone()[0] == "running":
            time.sleep(2)
        print(project, db.execute("select status from sheets where id=?", (sid,)).fetchone()[0])
    db.execute("pragma wal_checkpoint(truncate)")
    db.execute("pragma journal_mode=delete")


def open_demo(port):
    dst = ROOT / "narra_demo.db"
    shutil.copy2(DEMO_DB, dst)
    print(f"예시 서랍을 새로 복사했다: {dst.name}")
    import sys
    sys.argv = ["narra.web", "--db", str(dst), "--port", str(port)]
    from narra.web import main
    main()
