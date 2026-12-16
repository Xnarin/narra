"""LangSmith에서 최근 실행의 단계별 토큰을 모은다. 실행: python -m narra.cost [최근 분]"""
import sys
import warnings
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from dotenv import dotenv_values
from langsmith import Client

from narra.run import ROOT

warnings.filterwarnings("ignore")
v = dotenv_values(ROOT / ".env")
c = Client(api_key=v["LANGSMITH_API_KEY"].strip())
if sys.argv[1:2] == ["--steps"]:  # 카드 실행 1건의 단계별 토큰. 인자: [run_id] (없으면 가장 최근 카드)
    P = v["LANGSMITH_PROJECT"].strip()
    isc = lambda r: ((r.extra or {}).get("metadata") or {}).get("stage") == "card" or r.name == "narra-discovery"
    root = c.read_run(sys.argv[2]) if len(sys.argv) > 2 else next(r for r in c.list_runs(project_name=P, is_root=True, limit=50) if isc(r))
    print(f"root {root.id} {root.name} 총 {root.total_tokens:,} 토큰")
    for k, f in ((root.inputs or {}).get("files") or {}).items():
        print(f"  파일 {k}: {len(str(f.get('content', f)) if isinstance(f, dict) else str(f)):,}자")
    n = 0
    for r in sorted(c.list_runs(project_name=P, trace_id=str(root.trace_id)), key=lambda r: r.start_time):
        if r.run_type == "llm":
            n += 1
            print(f"[{n}] LLM in {r.prompt_tokens or 0:,} out {r.completion_tokens or 0:,}")
        elif r.run_type == "tool":
            print(f"    tool {r.name} {str(r.inputs)[:90]!r} -> {len(str(r.outputs)):,}자")
    sys.exit()
minutes = int(sys.argv[1]) if len(sys.argv) > 1 else 60
since = datetime.now(timezone.utc) - timedelta(minutes=minutes)
agg = defaultdict(lambda: [0, 0, 0.0])  # 호출 수, 토큰, 초
for r in c.list_runs(project_name=v["LANGSMITH_PROJECT"].strip(), is_root=True, start_time=since):
    stage = ((r.extra or {}).get("metadata") or {}).get("stage") or ("card" if r.name == "narra-discovery" else r.name)
    a = agg[stage]
    a[0] += 1
    a[1] += r.total_tokens or 0
    a[2] += (r.end_time - r.start_time).total_seconds() if r.end_time else 0
print(f"최근 {minutes}분 | 단계 | 호출 | 토큰 합 | 호출당 토큰 | 호출당 초")
for k, (n, tok, sec) in sorted(agg.items()):
    print(f"{k} | {n} | {tok:,} | {tok // max(n, 1):,} | {sec / max(n, 1):.0f}")
