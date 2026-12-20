"""장면 3·4 촬영용 서랍. 찍을 때마다 처음 상태로 새로 만든다.

  .venv\\Scripts\\python.exe eval\\video\\scene34.py      → http://localhost:8766

예시 DB(sample_data/demo.db)를 data/video/scene34.db로 복사하고, 검토함 앞의 두 장
(FINPILOT 2609, Operis 1473)을 '미루기'로 넘긴다. 그러면 검토함에
Operis 906(장면 4, 더 읽고 고친 판단) → approval_workflow 915(장면 3, 사용자·역할 분리)가 보인다.
카드 내용은 예시 데이터 그대로다.
"""
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from narra import store as S  # noqa: E402

dst = ROOT / "data" / "video" / "scene34.db"
dst.parent.mkdir(parents=True, exist_ok=True)
for p in (dst, dst.with_suffix(".db-wal"), dst.with_suffix(".db-shm")):
    p.unlink(missing_ok=True)
shutil.copy2(ROOT / "sample_data" / "demo.db", dst)
db = S.connect(str(dst))
for pid in (2, 4):
    S.snooze(db, pid)
shown = [r["id"] for r in S.inbox(db)]
assert shown[:2] == [3, 6], shown
db.close()
print("촬영용 서랍을 새로 만들었다. 검토함:", shown)
sys.argv = ["narra.web", "--db", str(dst), "--port", "8766"]
from narra.web import main  # noqa: E402
main()
