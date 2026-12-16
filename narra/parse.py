"""Claude Code 세션 JSONL → Narra 이벤트 목록.

이벤트 하나 = 메시지 블록 하나. 원문 위치(파일, 행, 메시지 ID, 블록 번호)를 보존한다.
thinking은 사용자에게 보이지 않았으므로 버린다.
"""
import json
import re
from pathlib import Path

# 사용자에게 보인 선택지를 담는 도구. 이 도구의 입력은 AI 발언으로 취급한다.
OPTION_TOOLS = ("AskUserQuestion", "wrap_up")

# ponytail: 흔한 키 형식만 가린다. 새 형식이 보이면 여기에 추가.
SECRET = re.compile(
    r"(sk-[A-Za-z0-9_\-]{16,}|AIza[0-9A-Za-z_\-]{30,}|gh[pous]_[A-Za-z0-9]{20,}"
    r"|lsv2_[A-Za-z0-9_]{20,}|(?i:(?:api[_-]?key|token|secret)\s*[=:]\s*)[^\s'\"]{8,})"
)
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")


# 로컬 경로의 사용자 이름(C:\Users\<이름>, /Users/<이름>, /home/<이름>)
USER_PATH = re.compile(r"((?:[A-Za-z]:)?[\\/]{1,2}(?:Users|home)[\\/]{1,2})[^\\/\s\"']+")


def _names():
    """가릴 사람 이름: 환경변수 NARRA_MASK_NAMES(쉼표 구분, .env에 둔다). 본인·팀원 이름."""
    import os
    if "NARRA_MASK_NAMES" not in os.environ:
        env = Path(__file__).resolve().parents[1] / ".env"
        if env.exists():
            for line in env.read_text(encoding="utf-8", errors="replace").splitlines():
                if line.startswith("NARRA_MASK_NAMES="):
                    os.environ["NARRA_MASK_NAMES"] = line.split("=", 1)[1].strip()
    return [n.strip() for n in os.environ.get("NARRA_MASK_NAMES", "").split(",") if n.strip()]


def mask(text):
    text = USER_PATH.sub(r"\1[user]", EMAIL.sub("[email]", SECRET.sub("[secret]", text)))
    for n in _names():
        text = text.replace(n, "[이름]")
    return text


def _result_text(content):
    if isinstance(content, str):
        return content
    return "\n".join(x.get("text", "") for x in content or [] if isinstance(x, dict))


def _options(name, inp):
    """선택지 도구 입력 → [{question, options:[{label, recommended}]}]"""
    if name == "AskUserQuestion":
        return [
            {
                "question": q.get("question", ""),
                "options": [
                    {"label": o.get("label", ""),
                     "recommended": bool(re.search(r"Recommended|추천|권장", o.get("label", "")))}
                    for o in q.get("options", [])
                ],
            }
            for q in inp.get("questions", [])
        ]
    # wrap_up 류: 다음 단계 버튼
    return [{
        "question": inp.get("ask", ""),
        "options": [{"label": a.get("label", ""), "message": a.get("message", ""), "recommended": False}
                    for a in inp.get("actions", []) if isinstance(a, dict)],
    }]


def parse_session(path, seen=None):
    """seen: 이미 처리한 (uuid, block) 집합. 이어서 시작한 세션 파일끼리 공유하면 중복이 빠진다."""
    path = Path(path)
    seen = set() if seen is None else seen
    session = path.stem
    option_calls = {}  # tool_use_id → 도구 이름 (선택지 도구의 결과 = 사용자 선택)
    events = []
    for line_no, raw in enumerate(path.open(encoding="utf-8", errors="replace"), 1):
        try:
            d = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if d.get("type") not in ("user", "assistant") or d.get("isMeta"):
            continue
        uuid = d.get("uuid")
        content = (d.get("message") or {}).get("content")
        blocks = [{"type": "text", "text": content}] if isinstance(content, str) else content or []
        for i, b in enumerate(blocks):
            if not isinstance(b, dict) or (uuid, i) in seen:
                continue
            t = b.get("type")
            ev = None
            if t == "text":
                text = b.get("text", "")
                if d["type"] == "assistant":
                    kind = "assistant_text"
                elif text.lstrip().startswith(("<", "[Request interrupted")) or "continued from a previous conversation" in text:
                    kind = "system_text"  # 명령·알림·요약처럼 사람이 쓴 게 아닌 것
                else:
                    kind = "user_text"
                ev = {"kind": kind, "text": text}
            elif t == "tool_use":
                name = b.get("name", "")
                inp = b.get("input") or {}
                if any(k in name for k in OPTION_TOOLS):
                    option_calls[b.get("id")] = name
                    ev = {"kind": "assistant_options", "tool": name, "options": _options(name, inp),
                          "text": json.dumps(inp, ensure_ascii=False)}
                else:
                    ev = {"kind": "tool_use", "tool": name, "text": json.dumps(inp, ensure_ascii=False)}
                ev["tool_use_id"] = b.get("id")
            elif t == "tool_result":
                tid = b.get("tool_use_id")
                text = _result_text(b.get("content"))
                # 선택지 도구의 결과는 사람이 고른 답이다. 바깥 역할이 user여도 그 밖의 결과는 실행 출력이다.
                kind = "user_choice" if option_calls.get(tid) == "AskUserQuestion" else "tool_result"
                ev = {"kind": kind, "text": text, "tool_use_id": tid}
            if ev is None:  # thinking, image 등
                continue
            seen.add((uuid, i))
            ev.update(session=session, line=line_no, uuid=uuid, block=i,
                      ts=d.get("timestamp"), outer_role=d["type"])
            ev["text"] = mask(ev["text"])
            ev["id"] = f"{session[:8]}:{uuid}:{i}"
            events.append(ev)
    return events


def parse_sessions(paths):
    seen = set()
    return [e for p in paths for e in parse_session(p, seen)]
