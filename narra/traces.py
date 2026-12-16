"""제출용 실행 기록 고르기: LangSmith의 최근 루트 실행을 단계·세션·행·결과와 함께 나열하고, 공개 전에 민감 정보를 검사한다.

  python -m narra.traces list [분]          최근 실행 목록(키 값은 출력하지 않는다)
  python -m narra.traces check <run_id>     입출력 전체에서 이메일·키·사용자 경로·가릴 이름을 찾는다
  python -m narra.traces share <run_id>     공개 링크를 만든다(검사를 통과한 것만)
"""
import json
import re
import sys
import warnings
from datetime import datetime, timedelta, timezone

from dotenv import dotenv_values
from langsmith import Client

from narra.parse import _names
from narra.run import ROOT

warnings.filterwarnings("ignore")
ENV = dotenv_values(ROOT / ".env")
C = Client(api_key=ENV["LANGSMITH_API_KEY"].strip())
PROJECT = ENV["LANGSMITH_PROJECT"].strip()


def _action(r):
    out = r.outputs or {}
    sr = out.get("structured_response") or {}
    if isinstance(sr, dict) and sr.get("action"):
        return sr["action"]
    t = json.dumps(out, ensure_ascii=False)[:20000]
    m = re.search(r'"action":\s*"(\w+)"', t)
    return m.group(1) if m else ""


def list_runs(minutes=600):
    since = datetime.now(timezone.utc) - timedelta(minutes=minutes)
    for r in C.list_runs(project_name=PROJECT, is_root=True, start_time=since):
        md = (r.extra or {}).get("metadata") or {}
        print(f"{r.id} | {md.get('stage', r.name)} | {md.get('session', '')} L{md.get('at_line', '')} | {_action(r)} | "
              f"{(r.end_time - r.start_time).total_seconds() if r.end_time else 0:.0f}s | {r.start_time:%m-%d %H:%M}")


def check(run_id):
    """루트와 하위 실행의 입출력 전체를 검사한다."""
    r = C.read_run(run_id)
    runs = [r] + list(C.list_runs(project_name=PROJECT, trace_id=r.trace_id))
    blob = "\n".join(json.dumps({"i": x.inputs, "o": x.outputs}, ensure_ascii=False, default=str) for x in runs)
    pats = {"이메일": r"[\w.+-]+@(?!pytest\.|example\.com)[\w-]+\.[a-z]{2,}\b", "키": r"(sk-[A-Za-z0-9]{16,}|AIza[0-9A-Za-z_\-]{20,}|lsv2_[A-Za-z0-9_]{10,})",
            "사용자 경로": r"Users\\\\+(?!\[user\])[^\\\\\"\[]+"}
    pats.update({f"이름 {i + 1}": re.escape(n) for i, n in enumerate(_names())})
    found = {k: len(re.findall(p, blob)) for k, p in pats.items()}
    bad = {k: v for k, v in found.items() if v}
    print(f"{run_id}: 실행 {len(runs)}개, {len(blob) // 1024}KB 검사 → {'문제 없음' if not bad else bad}")
    return not bad


def share(run_id):
    if not check(run_id):
        sys.exit("민감 정보가 있어 공개하지 않는다")
    print(C.share_run(run_id))


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "list"
    if cmd == "list":
        list_runs(int(sys.argv[2]) if len(sys.argv) > 2 else 600)
    elif cmd == "check":
        check(sys.argv[2])
    elif cmd == "share":
        share(sys.argv[2])
