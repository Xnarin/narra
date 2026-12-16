"""세션 재생: 후보 선별(코드) → 1단 거르기(메모) → 2단 카드 판정(Deep Agents) → 서랍.

replay(events, start, end, db, ...)는 start~end 행의 후보 시점을 시간순으로 처리한다.
승인은 사람이 한다. auto_approve는 평가에서 '사용자가 승인했다'고 가정할 때만 쓴다.
"""
import json
import re

from narra import agent as A
from narra import store as S
from narra import triage as T
from narra import workspace as W
from narra.candidates import candidates

NOTES = """
create table if not exists notes(
  id integer primary key, session text, topic text, first_line int, user_lines text,
  status text, card_id int, why text, updated_line int);
"""


def notes(db, session):
    db.executescript(NOTES)
    return db.execute("select * from notes where session=? and status in ('open','ready')", (session,)).fetchall()


def notes_md(rows):
    return "\n".join(f"- id {r['id']} · {r['topic']} · 시작 L{r['first_line']} · 사용자 판단 L{json.loads(r['user_lines'])} · {r['status']}"
                     + (f" · 카드 {r['card_id']}" if r["card_id"] else "") for r in rows)


def apply_notes(db, session, tri, at_line):
    """거르기 결과를 메모 표에 반영한다. 반환: 이번에 ready가 된 메모 행들"""
    known = {r["id"] for r in notes(db, session)}
    ready = []
    for n in tri.notes:
        vals = (n.topic, n.first_line, json.dumps(sorted(set(n.user_lines))), n.status, n.card_id, n.why, at_line)
        if n.id in known:
            db.execute("update notes set topic=?,first_line=?,user_lines=?,status=?,card_id=?,why=?,updated_line=? where id=?", vals + (n.id,))
            nid = n.id
        elif n.status != "drop":
            nid = db.execute("insert into notes(topic,first_line,user_lines,status,card_id,why,updated_line,session) values(?,?,?,?,?,?,?,?)",
                             vals + (session,)).lastrowid
        else:
            continue
        if n.status == "ready":
            ready.append(db.execute("select * from notes where id=?", (nid,)).fetchone())
    db.commit()
    return ready


def episode_files(events, at_line, note, profile, cards):
    """2단 작업 공간: /now.md는 메모의 시작 행부터(그 직전 AI 발언 포함)."""
    first = note["first_line"]
    before = [e["line"] for e in events if e["line"] < first and e["kind"] in ("assistant_text", "assistant_options")]
    files = W.build(events, at_line, profile, start_line=before[-1] if before else first)
    files["/open.md"] = (f"# 이번에 판단할 에피소드\n- 문제: {note['topic']}\n- 시작: L{first}\n"
                         f"- 사용자 판단이 있는 행: {json.loads(note['user_lines'])}\n- 거르기 단계 메모: {note['why']}\n"
                         + (f"- 서랍의 카드 {note['card_id']}와 같은 문제다. 새 결과면 propose_update. 카드 내용(다시 읽지 말 것):\n\n"
                            + cards.get(f"/cards/{note['card_id']}.md", "") + "\n" if note["card_id"] else ""))
    files["/open.md"] += "\n" + prior_ai(events, json.loads(note["user_lines"]))
    files.update(cards)
    return files


REASON = re.compile(r"라서|때문|니까|해서|위해|므로|왜냐|이유|그래야|그러면|안 되|못 하|어려워|부족")


def prior_ai(events, user_lines, clip=1500):
    """사용자 판단 행마다 바로 앞 AI 발언과 이유 표현 유무를 코드로 붙인다(선례 확인과 이유 누락 확인용)."""
    out = ["## 사용자 판단 행마다 바로 앞 AI 발언 (코드가 붙임)"]
    for ln in user_lines:
        u = next((e for e in events if e["line"] == ln and e["kind"] in ("user_text", "user_choice")), None)
        if not u:
            continue
        ai = [e for e in events if e["line"] < ln and e["kind"] in ("assistant_text", "assistant_options")]
        prev = ai[-1] if ai else None
        out.append(f"- L{ln} 사용자: \"{u['text'][:200]}\" · 이유 표현: {'있음' if REASON.search(u['text']) else '없음'}")
        if prev:
            out.append(f"  - 직전 AI L{prev['line']}: {prev['text'][:clip]}")
    return "\n".join(out)


def replay(events, start, end, db, session, project, profile, check_for, auto_approve=False, log=print, notes_key=None):
    """반환: [(at_line, note_id, proposal_id or None, Proposal)]"""
    out, last = [], start
    agent = A.make_agent()
    llm = T._llm()
    for line, kind in [c for c in candidates(events) if start <= c[0] <= end]:
        new = [e for e in events if last < e["line"] <= line and e["kind"] in W.WHO]
        last = line
        open_rows = notes(db, notes_key or session)
        cards = S.cards_md(db, project)
        titles = "\n\n".join("\n".join(v.splitlines()[:4]) for v in cards.values())  # 제목 + 주요 주장 3줄
        tri = T.run(notes_md(open_rows), titles, "\n\n".join(W.render(e) for e in new), line, llm=llm,
                    meta={"session": session[:8], "at_line": line, "stage": "triage"})
        ready = apply_notes(db, notes_key or session, tri, line)
        log(f"L{line} {kind}: 메모 {len(tri.notes)}개, 닫을 준비 {len(ready)}개")
        if not ready:
            S.log(db, session, line, "hold", "닫을 준비가 된 에피소드 없음", kind)
            continue
        for note in ready:
            files = episode_files(events, line, note, profile, cards)
            p, tools, first = A.judge(agent, files, line, check_for(line),
                                      meta={"session": session[:8], "at_line": line, "note": note["id"], "stage": "card"})
            pid = S.add_proposal(db, session, line, p, target_card=note["card_id"] if p.action == "propose_update" else None, project=project)
            db.execute("update notes set status=? where id=?", ("closed" if pid or p.action == "ignore" else "open", note["id"]))
            db.commit()
            if pid and auto_approve and p.action.startswith("propose"):
                S.approve(db, pid, project)
            log(f"   메모 {note['id']} → {p.action} {p.title or ''} (도구 {len(tools)}회)")
            out.append((line, note["id"], pid, p))
    return out
