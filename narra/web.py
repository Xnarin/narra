"""로컬 웹 화면: 저녁 검토함, 서랍, 근거 보기, 'AI 활용 경험' 답변 틀.

실행: python -m narra.web [--db narra.db] [--seed eval/runs/<사례>.json ...] [--port 8765]
--seed는 저장된 재생 결과(모델 호출 없음)를 검토함에 넣는다. 승인은 화면에서 사람이 한다.
표준 라이브러리 http.server만 쓴다. 로컬(127.0.0.1)에서만 연다.
"""
import argparse
import json
import re
import threading
import time
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from narra import ask as ask_mod
from narra import sheet as sheet_mod
from narra import sources as src_mod
from narra import store as S
from narra.agent import Proposal
from narra.parse import mask, parse_session
from narra.run import PROJECTS, ROOT, golds, session_path

PAGE = Path(__file__).with_name("web.html")
GOALS = ["AI Agent 개발자", "백엔드 개발자", "프론트엔드 개발자"]
# ponytail: 직무별 키워드 가중치. 카드에 역량 태그가 저장되면 태그 가중치로 바꾼다
ROLE_WORDS = {
    "AI Agent 개발자": r"에이전트|Agent|LLM|프롬프트|RAG|MCP|모델|임베딩|추출|평가|LangGraph|도구 호출",
    "백엔드 개발자": r"DB|권한|트랜잭션|API|서버|스키마|테이블|인증|원자|정합|FastAPI|PostgreSQL|배포|부트스트랩",
    "프론트엔드 개발자": r"UI|UX|레이아웃|디자인|CSS|React|컴포넌트|애니메이션|버튼|렌더|반응형|모바일|화면 (?:구성|배치|넘침|정렬|이상)|색상|폰트|연출",
}


def session_file(session):
    return session_path(session)


DOC_NAME = re.compile(r"([\w가-힣.\-]+\.md)")


def ai_docs(db, project):
    """이 프로젝트 세션에서 AI가 쓰거나 고친 마크다운 파일 이름들. 그 문서의 '이유'는 AI가 지은 것일 수 있다."""
    names = set()
    for (sess,) in db.execute("select distinct session from proposals where project=?", (project,)):
        for e in parse_session(session_file(sess)):
            if e["kind"] == "tool_use" and (e.get("tool") in ("Write", "Edit", "MultiEdit")
                                            or (e.get("tool") == "Bash" and re.search(r"\.write\(|write_text|sed -i|>\s*\S+\.md", e["text"]))):
                names.update(n.rsplit("/", 1)[-1].rsplit("\\", 1)[-1] for n in DOC_NAME.findall(e["text"][:2000]))
    return names


@lru_cache(maxsize=8)
def events_of(session):
    out = {}
    for e in parse_session(session_file(session)):
        if e["kind"] in ("user_text", "user_choice", "assistant_text", "assistant_options", "tool_result", "tool_use"):
            out.setdefault(e["line"], []).append({"kind": e["kind"], "text": mask(e["text"])[:1500]})
    return out


def score(card, goal):
    # 사용자 자신의 판단(수용 제외)과 제목만 본다. AI가 한 일의 낱말('AI', '화면' 등)로 순서가 바뀌지 않게
    text = card["title"] + " " + " ".join(c["text"] for c in card["payload"].get("mine", []) if c.get("judgment") != "수용")
    return len(re.findall(ROLE_WORDS.get(goal, "$^"), text))


def state(db, more=False):
    """more: 하루 3장 한도를 넘겨 남은 카드를 오늘 모두 보인다(사용자가 "오늘 더 보기"를 누른 경우)."""
    goal = (db.execute("select reason from log where action='profile' order by id desc limit 1").fetchone() or [GOALS[0]])[0]
    rows = S.inbox(db, cards=10_000, questions=10_000) if more else S.inbox(db)
    inbox_set = {r["id"] for r in rows}
    waiting = db.execute("select count(*) from proposals where status in ('in_inbox','snoozed')").fetchone()[0] - len(rows)
    quiet = db.execute("select action, count(*) n from log where action in ('hold','ignore') group by action").fetchall()
    cards = [dict(r) | {"payload": json.loads(r["payload"])} for r in db.execute("select * from cards order by id")]
    for c in cards:
        c["score"] = score(c, goal)
        c["session"], at = db.execute("select session, at_line from proposals where id=?", (c["proposal_id"],)).fetchone()
        c["commits"] = card_commits(db, c["project"], c["session"], c["payload"], at)
    return {
        "goal": goal, "goals": GOALS,
        "inbox": [dict(r) | {"payload": json.loads(r["payload"])} for r in rows],
        "waiting": max(waiting, 0),
        "quiet": {r["action"]: r["n"] for r in quiet},
        "cards": sorted(cards, key=lambda c: -c["score"]),
        # 날짜별 검토: 제안이 만들어진 날(로컬 날짜)로 묶는다
        "reviews": [dict(r) | {"payload": json.loads(r["payload"]), "day": time.strftime("%Y-%m-%d", time.localtime(r["created"])),
                               "commits": card_commits(db, r["project"], r["session"], json.loads(r["payload"]), r["at_line"])
                               if r["id"] in inbox_set and r["session"] else []}
                    for r in db.execute("select id, session, project, at_line, action, payload, status, reject_reason, answer, created from proposals order by id")],
        "inbox_ids": [r["id"] for r in rows],
        # 세션 종료 훅이 자동으로 띄운 판정(최근 3건). 사람이 명령을 치지 않아도 돌았다는 표시
        "auto": [dict(r) for r in db.execute("select ts, reason from log where action='auto_run' order by id desc limit 3")],
        "memos": {r["name"]: r["memo"] for r in db.execute("select * from projects")},
    }


def approve(db, pid, drop=()):
    """drop: 승인 전에 사람이 뺀 '내가 한 것' 문장의 인덱스. 빼고 남은 것만 서랍에 넣고, 뺀 문장은 제안 기록(dropped)과 로그에 남긴다."""
    row = db.execute("select * from proposals where id=?", (pid,)).fetchone()
    if drop and row["status"] != "approved":
        p = json.loads(row["payload"])
        mine = p.get("mine", [])
        drop = {int(i) for i in drop if 0 <= int(i) < len(mine)}
        if len(drop) >= len(mine):
            raise ValueError("'내가 한 것'을 모두 빼면 넣을 게 없다. 거절해야 한다")
        p["dropped"] = p.get("dropped", []) + [mine[i] for i in sorted(drop)]
        p["mine"] = [m for i, m in enumerate(mine) if i not in drop]
        with db:
            db.execute("update proposals set payload=? where id=?", (json.dumps(p, ensure_ascii=False), pid))
        S.log(db, row["session"], row["at_line"], "drop_claim", "; ".join(m["text"][:80] for m in p["dropped"]))
        row = db.execute("select * from proposals where id=?", (pid,)).fetchone()
    if row["action"] == "propose_update" and not row["target_card"]:
        # ponytail: 재생 결과를 넣은 경우 업데이트 대상이 비어 있다. 같은 세션의 가장 최근 카드에 붙인다
        c = db.execute("select c.id, c.version from cards c join proposals p on p.id=c.proposal_id where p.session=? order by c.id desc limit 1",
                       (row["session"],)).fetchone()
        if not c:
            raise ValueError("이어 붙일 카드가 아직 서랍에 없다. 먼저 원래 카드를 승인해야 한다")
        db.execute("update proposals set target_card=?, base_version=? where id=?", (c["id"], c["version"], pid))
    return S.approve(db, pid, row["project"])


def seed(db, files):
    cases = {c["id"]: c for c in golds()}
    for f in files:
        cid = re.sub(r"(_r\d+)?\.json$", "", Path(f).name)
        case = cases[cid]
        for r in json.loads(Path(f).read_text(encoding="utf-8")):
            S.add_proposal(db, case["session"], r["line"], Proposal(**r["proposal"]), project=case.get("project"))


RUNNING = {}  # 묻기 id → 진행 중 단계(실시간 표시용)


def ask_row(db, aid):
    r = dict(db.execute("select * from asks where id=?", (aid,)).fetchone())
    r["answer"] = json.loads(r["answer"]) if r["answer"] else None
    r["steps"] = RUNNING.get(aid, json.loads(r["steps"] or "[]"))
    return r


def start_ask(db, dbpath, q, conv):
    """묻기는 오래 걸리므로(20~60초) 스레드에서 돌리고, 화면은 /api/ask?id=로 단계와 결과를 받아 간다."""
    if not q:
        raise ValueError("질문이 비어 있다")
    with db:
        aid = db.execute("insert into asks(conv,q,status,ts) values(?,?,?,?)", (conv, q, "running", time.time())).lastrowid
        conv = conv or aid
        db.execute("update asks set conv=? where id=?", (conv, aid))
    prev = [(r["q"], json.loads(r["answer"])["text"]) for r in db.execute(
        "select q, answer from asks where conv=? and id<? and status='done' order by id", (conv, aid))]
    st = state(db)
    RUNNING[aid] = []

    def run():
        db2 = S.connect(dbpath)
        try:
            a, dropped, claims = ask_mod.ask(q, st["cards"], st["goal"], meta={"stage": "ask"},
                                             history=prev, on_step=RUNNING[aid].append)
            out = {"answer": a.model_dump(), "dropped": dropped, "text": ask_mod.as_text(a, claims),
                   "claims": {k: {"card": v[0], "actor": v[1], "judgment": v[2], "text": v[3]} for k, v in claims.items()}}
            status = "done"
        except Exception as e:  # 실패도 대화에 남긴다
            out, status = {"error": str(e)[:300], "text": ""}, "error"
        with db2:
            db2.execute("update asks set answer=?, steps=?, status=? where id=?",
                        (json.dumps(out, ensure_ascii=False), json.dumps(RUNNING.pop(aid), ensure_ascii=False), status, aid))
        S.log(db2, "", 0, "ask", q[:200], status)

    threading.Thread(target=run, daemon=True).start()
    return {"id": aid, "conv": conv}


FETCH = {}  # 찾아오기 id → {"steps", "status", "result"} (화면이 /api/fetch?id=로 받아 간다)


def start_fetch(dbpath, gap, q):
    """찾아오기도 오래 걸린다(1~3분). 스레드에서 돌린다."""
    from narra import fetch as F
    if not gap:
        raise ValueError("찾을 주제가 비어 있다")
    fid = len(FETCH) + 1
    FETCH[fid] = {"steps": [], "status": "running", "result": None}

    def run():
        db2 = S.connect(dbpath)
        db2.execute("pragma busy_timeout=30000")
        try:
            FETCH[fid]["result"] = F.fetch(db2, gap, q, on_step=FETCH[fid]["steps"].append)
            FETCH[fid]["status"] = "done"
        except Exception as e:
            FETCH[fid].update(status="error", result={"status": "error", "msg": f"찾다가 문제가 생겼어요: {str(e)[:200]}"})

    threading.Thread(target=run, daemon=True).start()
    return {"id": fid}


@lru_cache(maxsize=64)
def session_cwd(sess):
    """세션 기록에 남은 작업 폴더(cwd)."""
    try:
        return next((json.loads(l).get("cwd") for l in open(session_file(sess), encoding="utf-8") if '"cwd"' in l), None)
    except (FileNotFoundError, ValueError):
        return None


def project_paths(db, project):
    """프로젝트 자료 위치: 등록한 경로들, 없으면 바탕화면의 같은 이름 폴더."""
    r = db.execute("select paths from sources where project=?", (project,)).fetchone()
    if r:  # 상대 경로는 Narra 폴더 기준(예시 데이터가 어느 컴퓨터에서든 열리게)
        return [str(ROOT / p) if not Path(p).is_absolute() else p for p in json.loads(r["paths"])]
    d = ROOT.parent / project
    if d.is_dir():
        return [str(d)]
    # 폴더 이름이 프로젝트 이름과 다르면(bank_clone ↔ bank-clone) 이 프로젝트 세션의 작업 폴더(cwd)를 쓴다
    for (sess,) in db.execute("select distinct session from proposals where project=? and session!='' limit 3", (project,)):
        cwd = session_cwd(sess)
        if cwd and Path(cwd).is_dir():
            return [cwd]
    return []


@lru_cache(maxsize=32)
def _session_commits(session, repo):
    return src_mod.session_commits(repo, parse_session(session_file(session)))


@lru_cache(maxsize=64)  # 화면을 새로 그릴 때마다 git을 부르지 않게
def is_repo(p):
    return bool(p) and Path(p).is_dir() and bool(src_mod._git(p, "rev-parse", "--git-dir"))


def git_repo(db, project):
    """프로필에서 고른 저장소가 있으면 그것, 없으면 자료 경로·작업 폴더에서 git 저장소를 찾는다."""
    r = db.execute("select repo from git where project=?", (project,)).fetchone()
    if r and r["repo"]:
        return r["repo"] if is_repo(r["repo"]) else None
    return next((p for p in project_paths(db, project) if is_repo(p)), None)


def hook_installed():
    """세션 종료 훅이 Claude Code 설정에 들어 있는지(설정 화면 표시용)."""
    from narra import hook
    try:
        return json.dumps(str(Path(hook.__file__).resolve()), ensure_ascii=False)[1:-1] in hook.SETTINGS.read_text(encoding="utf-8")
    except OSError:
        return False


def git_rows(db):
    """프로필 화면용: 프로젝트마다 연결된 저장소, 커밋 수, 마지막으로 불러온 시각."""
    out = []
    for (project,) in db.execute("select distinct project from proposals where project is not null and project!='' order by project"):
        g = db.execute("select * from git where project=?", (project,)).fetchone()
        repo = git_repo(db, project)
        out.append({"project": project, "repo": repo, "chosen": bool(g and g["repo"]), "last_sync": g["last_sync"] if g else None,
                    "note": g["note"] if g else None, "commits": g["commits"] if g and g["commits"] is not None else None})
    return out


def sync_git(db, project=None, force=False, every=20 * 3600):
    """하루 한 번(마지막으로 불러온 지 20시간이 지났으면) 연결된 저장소에서 새 커밋을 받아 온다. 반환: 불러온 프로젝트 목록."""
    done = []
    for row in git_rows(db):
        if (project and row["project"] != project) or not row["repo"]:
            continue
        if not force and row["last_sync"] and time.time() - row["last_sync"] < every:
            continue
        ok, msg, n = src_mod.git_sync(row["repo"])
        with db:
            db.execute("insert into git(project, last_sync, note, commits) values(?,?,?,?) on conflict(project) do update set "
                       "last_sync=excluded.last_sync, note=excluded.note, commits=excluded.commits", (row["project"], time.time(), msg, n))
        S.log(db, "", 0, "git_sync", f"{row['project']}: {msg}, 커밋 {n}개")
        done.append(row["project"])
    if done:
        _session_commits.cache_clear()  # 새 커밋이 카드에 붙도록
    return done


def git_loop(dbpath):
    """화면 서버가 켜져 있는 동안 한 시간마다 확인하고, 하루가 지난 저장소만 불러온다."""
    try:  # 처음 화면이 느리지 않게 세션 기록·커밋 연결을 미리 읽어 둔다
        state(S.connect(dbpath))
    except Exception as e:
        print("미리 읽기 실패:", e)
    while True:
        try:
            db = S.connect(dbpath)
            db.execute("pragma busy_timeout=30000")
            sync_git(db)
        except Exception as e:  # 네트워크 실패가 서버를 멈추지 않게 한다
            print("git 불러오기 실패:", e)
        time.sleep(3600)


def card_commits(db, project, session, payload, at_line):
    """이 장면 뒤 같은 세션에서 만든 커밋(최대 2개). 커밋은 AI·도구가 한 결과이고 사용자 판단으로 세지 않는다."""
    repo = git_repo(db, project) if session else None
    lines = [ln for m in payload.get("mine", []) for ln in m.get("evidence", [])]
    if not repo or not lines:
        return []
    # ponytail: 장면 범위 = 첫 사용자 근거 행 ~ 판정 시점+300행. 같은 세션 다음 장면의 커밋이 섞일 수 있다. 장면 경계가 저장되면 그걸 쓴다
    return [c for c in _session_commits(session, repo) if min(lines) <= c["line"] <= (at_line or max(lines)) + 300][:2]


def sheet_row(db, project):
    r = db.execute("select * from sheets where project=? order by id desc limit 1", (project,)).fetchone()
    if not r:
        return {"project": project, "status": "none", "paths": project_paths(db, project), "self": [], "asking": []}
    out = dict(r) | {"sheet": json.loads(r["sheet"]) if r["sheet"] else None, "paths": project_paths(db, project)}
    out["steps"] = RUNNING.get(f"sheet:{r['id']}", json.loads(r["steps"] or "[]"))
    out["self"] = [dict(x) for x in db.execute("select q, text, ts from self_reports where project=? order by id", (project,))]
    out["asking"] = [json.loads(x["payload"])["slot"] for x in db.execute(
        "select payload from proposals where project=? and session='' and status in ('in_inbox','snoozed')", (project,))]
    return out


def snips(sh, docs):
    """인용된 문서 행의 앞뒤 3줄만 남긴다(근거 창 표시용)."""
    out = {}
    for s in sh.slots:
        for it in s.items:
            for src in it.sources:
                m = re.match(r"D:(.+)#L(\d+)", src)
                if m and m[1] in docs:
                    lines = docs[m[1]].splitlines()
                    n = int(m[2])
                    out[src] = "\n".join(lines[max(0, n - 4):n + 3])
    return out


def link_commits(sh, cards, facts):
    """정리 항목이 근거로 쓴 카드에 이어진 커밋을 출처로 더한다(모델이 아니라 코드가, 이미 확인된 연결만). 커밋은 결과 근거다."""
    by_card = {c["id"]: c.get("commits") or [] for c in cards}
    for s in sh.slots:
        for it in s.items:
            cids = {int(m[1]) for x in it.sources if (m := re.match(r"C(\d+)\.", x))}
            for k in [k for cid in sorted(cids) for k in by_card.get(cid, [])]:
                fk = f"커밋 {k['hash']}"
                facts.setdefault(fk, f"{k['date']} {k['subject']} (카드 장면 뒤 세션 L{k['line']}에서 만듦)")
                if f"G:{fk}" not in it.sources:
                    it.sources.append(f"G:{fk}")


def start_sheet(db, dbpath, project):
    paths = project_paths(db, project)
    repo = git_repo(db, project)  # 프로필에서 고른 저장소가 있으면 그것
    facts = src_mod.git_facts(repo) if repo else {}
    docs = src_mod.docs(paths)
    written = ai_docs(db, project)
    aidocs = [k for k in docs if k.rsplit("/", 1)[-1] in written]
    for k in aidocs:
        docs[k] = "0: [AI가 세션에서 작성·수정한 문서. 적힌 이유·평가는 AI가 쓴 것일 수 있다]\n" + docs[k]
    st = state(db)
    with db:
        sid = db.execute("insert into sheets(project,status,ts) values(?,?,?)", (project, "running", time.time())).lastrowid
    key = f"sheet:{sid}"
    RUNNING[key] = [f"자료 준비: git 사실 {len(facts)}개, 문서 {len(docs)}개, 카드 {sum(c['project'] == project for c in st['cards'])}장"]

    def run():
        db2 = S.connect(dbpath)
        try:
            sh, dropped, claims = sheet_mod.run(project, st["cards"], st["goal"], facts, docs, meta={"stage": "sheet"}, on_step=RUNNING[key].append)
            if sh:
                link_commits(sh, st["cards"], facts)
            out = {"sheet": sh.model_dump() if sh else None, "dropped": dropped, "facts": facts,
                   "claims": {k: {"card": v[0], "actor": v[1], "judgment": v[2], "text": v[3]} for k, v in claims.items()},
                   "snips": snips(sh, docs) if sh else {}, "ai_docs": aidocs}
            status = "done" if sh else "error"
        except Exception as e:
            out, status = {"error": str(e)[:300]}, "error"
        with db2:
            db2.execute("update sheets set sheet=?, steps=?, status=? where id=?",
                        (json.dumps(out, ensure_ascii=False), json.dumps(RUNNING.pop(key), ensure_ascii=False), status, sid))
        n = S.sheet_questions(db2, project, out.get("sheet")) if status == "done" else 0
        S.log(db2, "", 0, "sheet", project, f"{status}, 저녁 질문 {n}개 추가")

    threading.Thread(target=run, daemon=True).start()
    return {"id": sid}


def make_handler(db, dbpath):
    class H(BaseHTTPRequestHandler):
        def _send(self, code, body, ctype="application/json; charset=utf-8"):
            data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            u = urlparse(self.path)
            if u.path == "/":
                return self._send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
            if u.path == "/api/git":
                return self._send(200, {"rows": git_rows(db), "hook": hook_installed()})
            if u.path == "/api/state":
                return self._send(200, state(db, more="more" in parse_qs(u.query)))
            if u.path == "/api/ask":
                return self._send(200, ask_row(db, int(parse_qs(u.query)["id"][0])))
            if u.path == "/api/sheet":
                return self._send(200, sheet_row(db, parse_qs(u.query)["project"][0]))
            if u.path == "/api/convs":
                rows = db.execute("select conv, min(ts) ts, count(*) n, (select q from asks b where b.conv=a.conv order by id limit 1) q "
                                  "from asks a group by conv order by max(ts) desc")
                return self._send(200, [dict(r) for r in rows])
            if u.path == "/api/conv":
                ids = db.execute("select id from asks where conv=? order by id", (int(parse_qs(u.query)["id"][0]),))
                return self._send(200, [ask_row(db, r["id"]) for r in ids])
            if u.path == "/api/log":
                rows = db.execute("select ts, session, at_line, action, reason, note from log where action not in ('profile','ask','sheet') order by id desc limit 60")
                return self._send(200, [dict(r) | {"session": (r["session"] or "")[:8]} for r in rows])
            if u.path == "/api/fetch":
                return self._send(200, FETCH.get(int(parse_qs(u.query)["id"][0]), {"status": "error", "result": {"msg": "없음"}}))
            if u.path == "/api/lines":
                q = parse_qs(u.query)
                ev = events_of(q["session"][0])
                want = [int(x) for x in q.get("lines", [""])[0].split(",") if x]
                return self._send(200, {str(ln): ev.get(ln, []) for ln in want})
            self._send(404, {"error": "없음"})

        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n) or b"{}")
            try:
                act = urlparse(self.path).path.rsplit("/", 1)[-1]
                if act == "git":  # 프로필: 프로젝트 저장소 고르기(빈 값이면 자동으로 찾기)
                    repo = (body.get("repo") or "").strip().strip('"')
                    if repo and not is_repo(repo):
                        raise ValueError("그 폴더는 git 저장소가 아니에요")
                    with db:
                        db.execute("insert into git(project, repo) values(?,?) on conflict(project) do update set repo=excluded.repo",
                                   (body["project"], repo or None))
                    _session_commits.cache_clear()
                    out = {"rows": git_rows(db)}
                elif act == "gitsync":
                    out = {"done": sync_git(db, body.get("project"), force=True), "rows": git_rows(db)}
                elif act == "approve":
                    out = {"card": approve(db, body["id"], body.get("drop") or ())}
                elif act == "reject":
                    S.reject(db, body["id"], body["reason"])
                    out = {}
                elif act == "snooze":
                    S.snooze(db, body["id"])
                    out = {}
                elif act == "answer":
                    S.answer(db, body["id"], body.get("text", ""))
                    S.answer_slot(db, body["id"], body.get("text", ""))
                    out = {}
                elif act == "note":
                    S.add_note(db, body["card"], body["text"])
                    out = {}
                elif act == "fetch":
                    out = start_fetch(dbpath, body["gap"].strip(), body.get("q", ""))
                elif act == "ask":
                    out = start_ask(db, dbpath, body["q"].strip(), body.get("conv"))
                elif act == "sheet":
                    out = start_sheet(db, dbpath, body["project"])
                elif act == "sources":
                    paths = [p for p in body["paths"] if Path(p).exists()]
                    with db:
                        db.execute("insert into sources(project,paths) values(?,?) on conflict(project) do update set paths=excluded.paths",
                                   (body["project"], json.dumps(paths, ensure_ascii=False)))
                    out = {"paths": paths}
                elif act == "selfreport":
                    assert body["text"].strip()
                    S.add_self_report(db, body["project"], int(body["q"]), body["text"])
                    out = {}
                elif act == "memo":
                    with db:
                        db.execute("insert into projects(name, memo) values(?,?) on conflict(name) do update set memo=excluded.memo",
                                   (body["project"], body["memo"].strip()))
                    out = {}
                elif act == "profile":
                    assert body["goal"] in GOALS
                    S.log(db, "", 0, "profile", body["goal"])
                    out = {}
                else:
                    return self._send(404, {"error": "없음"})
                self._send(200, out)
            except (ValueError, AssertionError, KeyError) as e:
                self._send(400, {"error": str(e)})

        def log_message(self, *a):
            pass

    return H


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=str(ROOT / "narra.db"))
    ap.add_argument("--seed", nargs="*", default=[])
    ap.add_argument("--port", type=int, default=8765)
    a = ap.parse_args()
    db = S.connect(a.db)
    db.execute("pragma journal_mode=wal")
    if a.seed:
        seed(db, a.seed)
    # ponytail: 단일 스레드 서버. 로컬 한 사람용이라 충분하다
    srv = HTTPServer(("127.0.0.1", a.port), make_handler(db, a.db))
    threading.Thread(target=git_loop, args=(a.db,), daemon=True).start()
    print(f"Narra: http://127.0.0.1:{a.port}")
    srv.serve_forever()


if __name__ == "__main__":
    main()
