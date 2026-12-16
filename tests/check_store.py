"""서랍 규칙 확인 (모델 호출 없음). 실행: python tests/check_store.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from narra import store as S  # noqa: E402
from narra.agent import Mine, Other, Proposal  # noqa: E402

db = S.connect()
p = Proposal(action="propose_new", reason="닫힘", title="권한 회수",
             mine=[Mine(judgment="제기", text="위험을 짚었다.", evidence=[704], search="없음")],
             others=[Other(actor="도구 출력", text="47 통과", evidence=[878])])

# 보류·무시는 검토함에 올리지 않고 이력에만 남긴다
assert S.add_proposal(db, "s", 863, Proposal(action="hold", reason="진행 중")) is None
assert db.execute("select count(*) from log where action='hold'").fetchone()[0] == 1

# 두 번 승인해도 카드 한 장
pid = S.add_proposal(db, "s", 915, p)
c1, c2 = S.approve(db, pid, "approval"), S.approve(db, pid, "approval")
assert c1 == c2 and db.execute("select count(*) from cards").fetchone()[0] == 1

# 업데이트 승인은 같은 카드의 버전을 올린다
u = Proposal(action="propose_update", reason="결과", others=[Other(actor="도구 출력", text="오타 거절", evidence=[1153])])
uid = S.add_proposal(db, "s", 1159, u, target_card=c1)
assert S.approve(db, uid, "approval") == c1
assert db.execute("select version from cards where id=?", (c1,)).fetchone()[0] == 2
assert db.execute("select count(*) from cards").fetchone()[0] == 1
assert "오타 거절" in S.cards_md(db, "approval")[f"/cards/{c1}.md"]

# 거절한 근거는 다시 올라오지 않는다
q = Proposal(action="propose_new", reason="r", title="t", mine=[Mine(judgment="결정", text="골랐다.", evidence=[87], options_ref=80, search="-")])
qid = S.add_proposal(db, "s", 87, q)
S.reject(db, qid, "trivial")
assert S.add_proposal(db, "s", 87, q) is None
try:
    S.approve(db, qid, "approval")
    raise AssertionError("거절한 제안이 승인됨")
except ValueError:
    pass
assert [r["id"] for r in S.inbox(db)] == []
print("ok: 보류 기록, 중복 승인 1장, 업데이트 버전, 거절 재제안 차단")

# 오래된 업데이트는 새 버전을 덮어쓰지 못한다
db2 = S.connect()
cid = S.approve(db2, S.add_proposal(db2, "s", 915, p), "approval")
a1 = S.add_proposal(db2, "s", 1159, u, target_card=cid)
a2 = S.add_proposal(db2, "s", 1160, Proposal(action="propose_update", reason="r", others=[Other(actor="도구 출력", text="다른 결과", evidence=[1160])]), target_card=cid)
S.approve(db2, a1, "approval")
try:
    S.approve(db2, a2, "approval")
    raise AssertionError("오래된 업데이트가 적용됨")
except ValueError:
    pass
print("ok: 오래된 업데이트 차단")
