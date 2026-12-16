"""프로젝트 자료 읽기 (모델 없음): 로컬 git 저장소와 문서 폴더(노션 내보내기 마크다운, 저장소의 .md).

- git_facts(path): 기간, 커밋 수, 참여 인원, 내 커밋 비율, 의존성 파일의 선언 패키지. 사람 이름·이메일은 내보내지 않는다.
- docs(paths): 마크다운 파일들 → {가상 경로: 마스킹된 본문}. 행 번호로 인용할 수 있게 원문 줄을 유지한다.
"""
import json
import re
import subprocess
from pathlib import Path

from narra.parse import mask

SKIP = {".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build", ".next"}
DEP_FILES = ("requirements.txt", "pyproject.toml", "package.json")
MAX_DOC = 60_000  # ponytail: 문서 하나당 글자 상한. 긴 기획서가 잘리면 늘린다


def _git(path, *args):
    r = subprocess.run(["git", "-C", str(path), *args], capture_output=True, text=True, encoding="utf-8", errors="replace")
    return r.stdout.strip() if r.returncode == 0 else ""


def _deps(path):
    out = {}
    for f in DEP_FILES:
        for p in Path(path).rglob(f):
            if (SKIP & set(p.parts) or any(x.startswith(".") for x in p.parts[-4:-1])):
                continue
            t = p.read_text(encoding="utf-8", errors="replace")
            if f == "requirements.txt":
                pk = [re.split(r"[<>=~!\[; ]", l.strip(), maxsplit=1)[0] for l in t.splitlines() if l.strip() and not l.startswith(("#", "-"))]
            elif f == "package.json":
                j = json.loads(t or "{}")
                pk = sorted({**j.get("dependencies", {}), **j.get("devDependencies", {})})
            else:
                m = re.search(r"dependencies\s*=\s*\[(.*?)\]", t, re.S)
                pk = [re.split(r"[<>=~!\[; ]", x.strip().strip("'\""), maxsplit=1)[0] for x in m.group(1).split(",") if x.strip()] if m else []
            out[str(p.relative_to(path)).replace("\\", "/")] = [x for x in pk if x]
    return out


def git_facts(path):
    """반환: {키: 사실} — 시트 에이전트가 'G:키'로 인용한다. git이 아니면 빈 dict."""
    if not _git(path, "rev-parse", "--git-dir"):
        return {}
    me = _git(path, "config", "user.email").lower()
    log = [l.split("\t") for l in _git(path, "log", "--all", "--format=%ae\t%ad", "--date=short").splitlines() if "\t" in l]
    if not log:
        return {}
    authors = {a.lower() for a, _ in log}
    mine = sum(a.lower() == me for a, _ in log)
    dates = sorted(d for _, d in log)
    facts = {
        "기간": f"{dates[0]} ~ {dates[-1]} (커밋 기준)",
        "커밋 수": f"{len(log)}개",
        "참여 인원": f"커밋 작성자 {len(authors)}명",
        "내 커밋": f"{mine}개 ({round(100 * mine / len(log))}%)" if me in authors else "내 커밋을 식별하지 못함(이 저장소의 git 사용자 설정과 일치하는 작성자 없음)",
    }
    for f, pk in _deps(path).items():
        facts[f"선언 패키지 {f}"] = ", ".join(pk[:40]) or "(없음)"
    for c in recent_commits(path):  # 커밋에 무엇을 했는지(메시지). 누가 판단했는지는 말해 주지 않는다
        facts[f"커밋 {c['hash']}"] = f"{c['date']} {c['subject']}"
    return facts


def docs(paths):
    """마크다운 문서 → {"/docs/<폴더>/<상대경로>": 본문}. 각 줄 앞에 행 번호를 붙여 인용하게 한다."""
    out = {}
    for base in paths:
        base = Path(base)
        files = [base] if base.is_file() else [p for p in base.rglob("*.md") if not ((SKIP & set(p.parts) or any(x.startswith(".") for x in p.parts[-4:-1])))]
        for p in sorted(files):
            rel = p.name if base.is_file() else str(p.relative_to(base)).replace("\\", "/")
            text = mask(p.read_text(encoding="utf-8", errors="replace"))[:MAX_DOC]
            out[f"/docs/{base.name}/{rel}"] = "\n".join(f"{i}: {l}" for i, l in enumerate(text.splitlines(), 1))
    return out


def session_commits(path, events):
    """세션에서 만든 커밋: 저장소 커밋 해시가 세션 도구 출력에 처음 나온 행과, 그 행의 시각이 커밋 시각과 15분 안으로 맞는 것.
    (예전 커밋을 git log로 훑어본 행은 시각이 안 맞아 빠진다.) 반환: [{line, hash, date, subject}]"""
    from datetime import datetime
    log = [l.split("\t", 3) for l in _git(path, "log", "--all", "--format=%h\t%H\t%ct\t%s").splitlines() if l.count("\t") >= 3]
    if not log:
        return []
    first = {}
    for e in events:
        if e["kind"] != "tool_result" or not e.get("ts"):
            continue
        for short, full, ct, subj in log:
            if short not in first and (short in e["text"] or full in e["text"]):
                ts = datetime.fromisoformat(e["ts"].replace("Z", "+00:00")).timestamp()
                if abs(ts - int(ct)) <= 900:
                    first[short] = {"line": e["line"], "hash": short, "subject": mask(subj),
                                    "date": datetime.fromtimestamp(int(ct)).strftime("%m/%d %H:%M")}
    return sorted(first.values(), key=lambda c: c["line"])


def recent_commits(path, n=15):
    """최근 커밋 n개(모든 브랜치). 커밋 메시지는 마스킹한다. 반환: [{hash, date, subject}]"""
    rows = [l.split("	", 2) for l in _git(path, "log", "--all", f"-{n}", "--format=%h	%ad	%s", "--date=short").splitlines() if l.count("	") >= 2]
    return [{"hash": h, "date": d, "subject": mask(t)} for h, d, t in rows]


def git_sync(path):
    """원격 저장소에서 새 커밋을 받아 온다(git fetch, 작업 파일은 건드리지 않음). 원격이 없거나 인증이 필요하면 로컬 기록만 쓴다.
    반환: (원격에서 받았는지, 한 줄 설명, 전체 커밋 수)"""
    remote = _git(path, "remote")
    ok, msg = False, "원격 저장소 없음 · 로컬 기록만 읽음"
    if remote:
        try:
            r = subprocess.run(["git", "-C", str(path), "fetch", "--all", "--quiet"], capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=60, env={**__import__("os").environ, "GIT_TERMINAL_PROMPT": "0"})
            ok = r.returncode == 0
            msg = "원격에서 새 커밋을 받아 옴" if ok else "원격에 닿지 못함(인증·네트워크) · 로컬 기록만 읽음"
        except subprocess.TimeoutExpired:
            msg = "원격 응답 없음(60초) · 로컬 기록만 읽음"
    n = int(_git(path, "rev-list", "--all", "--count") or 0)
    return ok, msg, n


if __name__ == "__main__":  # 자체 검사: 시각이 맞는 행만 커밋을 만든 곳으로 본다. 인자로 폴더를 주면 그 폴더의 사실을 출력
    import sys
    for a in sys.argv[1:]:
        print(a, json.dumps(git_facts(a), ensure_ascii=False, indent=1)[:2000])
        print(f"문서 {len(docs([a]))}개")
    if sys.argv[1:]:
        sys.exit()
    import subprocess as sp
    import tempfile
    d = tempfile.mkdtemp()
    for a in (["init", "-q"], ["-c", "user.email=a@b", "-c", "user.name=a", "commit", "-q", "--allow-empty", "-m", "첫 커밋"]):
        sp.run(["git", "-C", d, *a], check=True)
    h, ct = _git(d, "log", "-1", "--format=%h %ct").split()
    from datetime import datetime, timezone
    iso = lambda t: datetime.fromtimestamp(t, timezone.utc).isoformat().replace("+00:00", "Z")
    ev = [{"kind": "tool_result", "line": 10, "ts": iso(int(ct) - 7200), "text": f"{h} 첫 커밋"},  # 두 시간 전: 다른 일
          {"kind": "tool_result", "line": 20, "ts": iso(int(ct) + 30), "text": f"[main {h}] 첫 커밋"}]
    got = session_commits(d, ev)
    assert [c["line"] for c in got] == [20] and got[0]["hash"] == h, got
    assert session_commits(d, ev[:1]) == []
    print("ok: 커밋 시각과 맞는 세션 행만 연결")
