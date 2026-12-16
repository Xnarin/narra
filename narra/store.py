"""서랍: 제안·카드·판단 이력 (SQLite). 승인·거절 규칙은 여기서 코드로 지킨다.

- 같은 제안을 두 번 승인해도 카드는 한 장 (proposal_id UNIQUE)
- 거절한 제안과 같은 근거 집합은 다시 검토함에 올리지 않는다 (evidence_hash)
- 업데이트 승인은 대상 카드의 버전을 올린다
- 모든 판정(침묵·보류 포함)은 log에 남는다
"""
import hashlib
import json
import sqlite3
import time

SCHEMA = """
create table if not exists proposals(
  id integer primary key, session text, project text, at_line int, action text, payload text,
  evidence_hash text, target_card int, base_version int, status text default 'in_inbox', reject_reason text,
  snooze int default 0, answer text, created real);
create table if not exists cards(
  id integer primary key, proposal_id int unique, project text, title text, payload text,
  version int default 1, updated real);
create table if not exists projects(name text primary key, memo text);
create table if not exists sheets(id integer primary key, project text, sheet text, steps text, status text, ts real);
create table if not exists sources(project text primary key, paths text);
create table if not exists git(project text primary key, repo text, last_sync real, note text, commits int);  -- repo: 프로필에서 고른 저장소(비면 자동으로 찾음)
create table if not exists self_reports(id integer primary key, project text, q int, text text, ts real);
create table if not exists asks(id integer primary key, conv int, q text, answer text, steps text, status text, ts real);
create table if not exists log(
  id integer primary key, ts real, session text, at_line int, action text, reason text, note text);
"""


def connect(path=":memory:"):
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.executescript(SCHEMA)
    return db


def evidence_hash(session, p):
    lines = sorted({ln for c in p.mine for ln in c.evidence} | {ln for c in p.others for ln in c.evidence})
    return hashlib.sha256(f"{session}|{p.action}|{lines}".encode()).hexdigest()[:16]


def log(db, session, at_line, action, reason, note=""):
    db.execute("insert into log(ts,session,at_line,action,reason,note) values(?,?,?,?,?,?)",
               (time.time(), session, at_line, action, reason, note))
    db.commit()


def add_proposal(db, session, at_line, p, target_card=None, project=None):  # ponytail: 근거 행 집합 해시라 행 하나만 달라도 새 제안이 된다. 문제가 되면 주장 문장 유사도로 넓힌다
    """판정 결과를 기록한다. 검토함에 올릴 제안이면 id, 아니면 None."""
    if p.action in ("hold", "ignore"):
        log(db, session, at_line, p.action, p.reason)
        return None
    h = evidence_hash(session, p)
    if db.execute("select 1 from proposals where evidence_hash=? and status='rejected'", (h,)).fetchone():
        log(db, session, at_line, "ignore", "거절한 제안과 같은 근거", h)
        return None
    base = db.execute("select version from cards where id=?", (target_card,)).fetchone()[0] if target_card else None
    cur = db.execute(
        "insert into proposals(session,project,at_line,action,payload,evidence_hash,target_card,base_version,created) values(?,?,?,?,?,?,?,?,?)",
        (session, project, at_line, p.action, p.model_dump_json(), h, target_card, base, time.time()))
    log(db, session, at_line, p.action, p.reason, f"proposal {cur.lastrowid}")
    return cur.lastrowid


def approve(db, pid, project):
    """한 트랜잭션. 이미 승인된 제안이면 같은 카드를 돌려준다."""
    with db:
        row = db.execute("select * from proposals where id=?", (pid,)).fetchone()
        if row["status"] == "approved":
            return db.execute("select id from cards where proposal_id=? or id=?", (pid, row["target_card"])).fetchone()["id"]
        if row["status"] == "rejected":
            raise ValueError("거절한 제안은 승인할 수 없다")
        payload = json.loads(row["payload"])
        if row["action"] == "propose_update":
            card = row["target_card"]
            cur_card = db.execute("select payload, version from cards where id=?", (card,)).fetchone()
            if cur_card["version"] != row["base_version"]:
                raise ValueError("카드가 그사이 바뀌었다. 업데이트를 다시 검토해야 한다")
            old = json.loads(cur_card["payload"])
            old["others"] = old.get("others", []) + payload.get("others", [])
            old["mine"] = old.get("mine", []) + payload.get("mine", [])
            db.execute("update cards set payload=?, version=version+1, updated=? where id=?",
                       (json.dumps(old, ensure_ascii=False), time.time(), card))
        else:
            card = db.execute("insert into cards(proposal_id,project,title,payload,updated) values(?,?,?,?,?)",
                              (pid, project, payload.get("title"), row["payload"], time.time())).lastrowid
        db.execute("update proposals set status='approved' where id=?", (pid,))
    return card


def reject(db, pid, reason):
    assert reason in ("wrong", "trivial", "duplicate"), reason
    with db:
        db.execute("update proposals set status='rejected', reject_reason=? where id=?", (reason, pid))


def inbox(db, cards=3, questions=1):
    """저녁 검토함: 카드 제안(업데이트 포함) 최대 3장, 확인 질문 최대 1개. 나머지는 다음 날로 남는다."""
    rows = db.execute("select * from proposals where status='in_inbox' order by id").fetchall()
    # 질문은 하루 하나. 세션에서 나온 질문(그날 판단의 이유)을 프로젝트 정리 질문보다 먼저 묻는다
    today = time.mktime(time.localtime()[:3] + (0, 0, 0, 0, 0, -1))
    if questions == 1 and db.execute("select 1 from log where action='answered' and ts>=?", (today,)).fetchone():
        questions = 0  # 오늘 이미 하나 답했으면 내일 묻는다
    q = sorted([r for r in rows if r["action"] == "confirm_request"], key=lambda r: (not r["session"], r["id"]))[:questions]
    # 사용자가 묻기에서 직접 찾아오게 한 카드(origin)를 먼저 보인다
    c = sorted([r for r in rows if r["action"] != "confirm_request"], key=lambda r: '"origin"' not in r["payload"])[:cards]
    return c + q


def snooze(db, pid):
    with db:
        db.execute("update proposals set status='snoozed', snooze=snooze+1 where id=?", (pid,))


def answer(db, pid, text):
    """확인 질문의 답. 자기보고로 남고, 비우면 '이유 미확인'."""
    with db:
        db.execute("update proposals set status='answered', answer=? where id=?", (text.strip() or None, pid))
    log(db, "", 0, "answered", "답함" if text.strip() else "건너뜀", f"proposal {pid}")


def add_note(db, card, text):
    """사용자가 덧붙인 문장. 자기보고(사후 메모)로만 저장하고 역량 태그는 달지 않는다."""
    with db:
        row = db.execute("select payload from cards where id=?", (card,)).fetchone()
        p = json.loads(row["payload"])
        p.setdefault("notes", []).append({"text": text, "source": "self_report", "ts": time.time()})
        db.execute("update cards set payload=?, version=version+1, updated=? where id=?",
                   (json.dumps(p, ensure_ascii=False), time.time(), card))


def cards_md(db, project):
    """발굴 에이전트에게 줄 기존 카드 파일(/cards/<id>.md)."""
    out = {}
    for r in db.execute("select * from cards where project=?", (project,)):
        p = json.loads(r["payload"])
        lines = [f"# 카드 {r['id']} · {r['title']} (v{r['version']})"]
        lines += [f"- [{c['judgment']}] {c['text']} (L{c['evidence']})" for c in p.get("mine", [])]
        lines += [f"- [{c['actor']}] {c['text']} (L{c['evidence']})" for c in p.get("others", [])]
        out[f"/cards/{r['id']}.md"] = "\n".join(lines)
    return out


SHEET_ASK = {  # 프로젝트 정리에서 미확인으로 남으면 저녁에 물을 칸. 4·6·11번은 카드로만 채운다(자기보고로 채우지 않음)
    2: "{p}는 어떤 문제를 풀려고 시작한 프로젝트였나요?",
    3: "{p}에서 맡은 역할은 무엇이었나요? (예: 기획, 백엔드, 발표)",
    5: "{p}에서 주요 기술을 고른 이유가 있었나요? 기억나는 것 하나만 적어 주세요.",
    7: "{p}에서 의견이 갈리거나 팀과 조율한 일이 있었나요?",
    8: "{p}를 하면서 배운 점 하나를 적어 주세요.",
    9: "{p}에서 아쉬웠던 점과, 다시 한다면 바꿀 것은?",
}


def sheet_questions(db, project, sheet):
    """시트에서 미확인이거나 '사용자 확인 필요'인 칸을 저녁 질문으로 올린다. 같은 칸은 한 번만 묻는다."""
    slots = {s["q"]: s for s in (sheet or {}).get("slots", [])}
    added = 0
    for q, tmpl in SHEET_ASK.items():
        s = slots.get(q)
        need = q == 8 or not s or not s.get("items") or "사용자 확인" in (s.get("missing") or "")
        if q == 8 and db.execute("select 1 from self_reports where project=? and q=8", (project,)).fetchone():
            need = False
        h = f"sheet:{project}:{q}"
        if not need or db.execute("select 1 from proposals where evidence_hash=?", (h,)).fetchone():
            continue
        payload = {"action": "confirm_request", "reason": f"프로젝트 정리 {q}번 미확인", "title": None, "mine": [], "others": [],
                   "changes": [], "question": tmpl.format(p=project), "slot": q, "missing": (s or {}).get("missing", "")}
        with db:
            db.execute("insert into proposals(session,project,at_line,action,payload,evidence_hash,created) values(?,?,?,?,?,?,?)",
                       ("", project, 0, "confirm_request", json.dumps(payload, ensure_ascii=False), h, time.time()))
        added += 1
    return added


def answer_slot(db, pid, text):
    """프로젝트 정리 질문의 답은 그 칸의 자기보고로 남긴다. 비우면 '이유 미확인'만 남는다."""
    row = db.execute("select project, payload from proposals where id=?", (pid,)).fetchone()
    slot = json.loads(row["payload"]).get("slot")
    if slot and text.strip():
        with db:
            db.execute("insert into self_reports(project,q,text,ts) values(?,?,?,?)", (row["project"], slot, text.strip(), time.time()))


def add_self_report(db, project, q, text):
    """프로젝트 화면에서 바로 쓴 답. 그 칸의 저녁 질문은 답한 것으로 닫는다(다시 묻지 않음)."""
    with db:
        db.execute("insert into self_reports(project,q,text,ts) values(?,?,?,?)", (project, q, text.strip(), time.time()))
        db.execute("update proposals set status='answered', answer=? where evidence_hash=? and status in ('in_inbox','snoozed')",
                   (text.strip(), f"sheet:{project}:{q}"))
