"""규칙 동결: 판정에 쓰는 코드·지시문·정답의 sha256을 eval/freeze.txt에 적는다. 보류 세션은 이 뒤에만 연다.

  python -m narra.freeze [N] [세션들]   기록(eval/freezeN.txt, 이미 있으면 덮지 않는다). N 없으면 freeze.txt
  python -m narra.freeze check [N]     지금 파일이 동결 때와 같은지 확인
"""
import hashlib
import sys
from datetime import datetime

from narra.run import ROOT



def files():
    return sorted([*(ROOT / "narra").glob("*.py"), *(ROOT / "eval").glob("gold_v*.json")])


def digest():
    return {p.relative_to(ROOT).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in files()}


if __name__ == "__main__":
    args = sys.argv[1:]
    check = args[:1] == ["check"]
    args = args[1:] if check else args
    n = args[0] if args and args[0].isdigit() else ""
    held = args[1:] if n else args
    OUT = ROOT / "eval" / f"freeze{n}.txt"
    if check:
        old = dict(l.split("  ", 1)[::-1] for l in OUT.read_text(encoding="utf-8").splitlines() if "  " in l and not l.startswith("#"))
        now = digest()
        diff = sorted(k for k in old.keys() | now.keys() if old.get(k) != now.get(k) and k != "narra/freeze.py")
        print("동결 그대로" if not diff else f"바뀐 파일: {diff}")
    elif OUT.exists():
        sys.exit(f"{OUT} 가 이미 있다. 규칙을 고쳤다면 다음 보류 세션을 쓴다")
    else:
        lines = [f"# 동결 {datetime.now():%Y-%m-%d %H:%M} — 이 시점 전에는 보류 세션 {', '.join(held) or 'b5024e6a'}를 열지 않았다"]
        lines += [f"{h}  {k}" for k, h in digest().items()]
        OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"{len(lines) - 1}개 파일 동결 → {OUT.name}")
