"""Claude Code SessionEnd 훅: 작업 세션이 끝나면 Narra가 그 세션의 새 기록을 판정해 저녁 검토함에 쌓는다.

  python -m narra install           ~/.claude/settings.json의 SessionEnd에 이 훅을 더한다(원래 파일은 .narra.bak로 남김)
  python -m narra install --remove  훅을 뺀다

언제 도는가: Claude Code 세션을 닫을 때마다. 훅은 판정을 뒤에서 띄워 놓고 바로 끝난다(세션 종료를 붙잡지 않는다).
어디서 도는가: 이미 `narra run`으로 한 번 연결한 프로젝트만. 처음 보는 프로젝트의 기록은 외부 모델로 보내지 않고 건너뛴 기록만 남긴다.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
DB = ROOT / "narra.db"
SETTINGS = Path.home() / ".claude" / "settings.json"
LOG = ROOT / "data" / "auto_run.log"


def project_for(db, transcript):
    """같은 Claude Code 기록 폴더의 세션이 이미 연결돼 있으면 그 프로젝트 이름, 아니면 None."""
    folder = Path(transcript).parent
    for sid, proj in db.execute("select session, project from progress"):
        if (folder / f"{sid}.jsonl").exists():
            return proj
    return None


def main():
    from narra import store as S
    data = json.loads(sys.stdin.read() or "{}")
    transcript, sid = data.get("transcript_path"), data.get("session_id", "")
    if not transcript or not Path(transcript).exists():
        return
    db = S.connect(DB)
    db.execute("create table if not exists progress(session text primary key, project text, last_line int, ts real)")
    proj = project_for(db, transcript)
    if not proj:
        S.log(db, sid, 0, "auto_skip", "연결하지 않은 프로젝트라 판정하지 않음(외부 모델로 보내지 않음)", data.get("cwd", "")[-60:])
        return
    LOG.parent.mkdir(parents=True, exist_ok=True)
    out = open(LOG, "a", encoding="utf-8")
    flags = 0x00000008 | 0x00000200 if sys.platform == "win32" else 0  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP: 세션이 닫혀도 계속 돈다
    subprocess.Popen([sys.executable, "-m", "narra", "run", "--session", transcript, "--project", proj, "--db", str(DB)],
                     cwd=ROOT, env={**os.environ, "PYTHONIOENCODING": "utf-8"}, stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, creationflags=flags,
                     start_new_session=sys.platform != "win32")
    S.log(db, sid, 0, "auto_run", f"{proj}: 세션이 끝나 새 기록 판정을 시작함", data.get("reason", ""))
    # 하루 한 번 git에서 새 커밋 불러오기(이미 불러왔으면 바로 끝난다)
    subprocess.Popen([sys.executable, "-m", "narra", "gitsync", "--db", str(DB)], cwd=ROOT, env={**os.environ, "PYTHONIOENCODING": "utf-8"},
                     stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, creationflags=flags, start_new_session=sys.platform != "win32")


def entry():
    return {"type": "command", "command": sys.executable, "args": [str(Path(__file__).resolve())], "timeout": 10}


def install(remove=False):
    s = json.loads(SETTINGS.read_text(encoding="utf-8")) if SETTINGS.exists() else {}
    me = str(Path(__file__).resolve())
    groups = s.setdefault("hooks", {}).setdefault("SessionEnd", [])
    groups[:] = [g for g in groups if me not in json.dumps(g, ensure_ascii=False)]  # 이전 설치는 지우고 다시 넣는다
    if not remove:
        groups.append({"hooks": [entry()]})
    if not groups:
        del s["hooks"]["SessionEnd"]
    if SETTINGS.exists():
        SETTINGS.with_suffix(".json.narra.bak").write_text(SETTINGS.read_text(encoding="utf-8"), encoding="utf-8")
    SETTINGS.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS.write_text(json.dumps(s, ensure_ascii=False, indent=2), encoding="utf-8")
    return "훅을 뺐다" if remove else f"설치함: Claude Code 세션이 끝나면 연결된 프로젝트의 새 기록을 판정한다 ({SETTINGS})"


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # 훅 실패가 Claude Code 종료를 막지 않게 한다
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(f"hook error: {e}\n")
