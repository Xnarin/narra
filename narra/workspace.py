"""판정 시점의 작업 공간: 에이전트에게 줄 가상 파일을 만든다.

판정 시점 이후의 이벤트는 아예 넣지 않는다. 그래서 '미래 근거 금지'가 프롬프트가 아니라 구조로 지켜진다.
- /session.md : 판정 시점까지의 세션 전체 (선례 검색용, grep으로 찾는다)
- /now.md     : 기본 근거 묶음 (최근 사용자 발언 n번째부터 판정 시점까지)
- /AGENTS.md  : 사용자 프로필 (memory로 읽힌다)
"""

WHO = {
    "user_text": "사용자",
    "user_choice": "사용자(선택지 답)",
    "assistant_text": "AI",
    "assistant_options": "AI(사용자에게 보인 선택지)",
    "tool_use": "AI 도구 호출",
    "tool_result": "도구 출력",
}
# ponytail: 도구 입출력은 앞뒤만 남긴다. 긴 테스트 출력에서 중간이 필요해지면 늘린다.
CLIP = {"tool_use": 160, "tool_result": 320}


def _clip(text, n):
    return text if len(text) <= n else text[: n // 2] + "\n…(생략)…\n" + text[-n // 2 :]


def render(e):
    text = _clip(e["text"], CLIP[e["kind"]]) if e["kind"] in CLIP else e["text"]
    return f"### L{e['line']} · {WHO[e['kind']]}\n{text.strip()}"


def build(events, at_line, profile, n_users=3, start_line=None):
    """start_line을 주면 /now.md를 그 행부터 만든다(열린 에피소드의 시작). 없으면 최근 사용자 발언 n_users개부터."""
    upto = [e for e in events if e["line"] <= at_line and e["kind"] in WHO]
    if start_line is not None:
        start = next((i for i, e in enumerate(upto) if e["line"] >= start_line), 0)
    else:
        users = [i for i, e in enumerate(upto) if e["kind"] in ("user_text", "user_choice")]
        start = users[-n_users] if len(users) >= n_users else 0
    head = f"# 판정 시점 L{at_line}까지의 기록\n\n"
    return {
        "/session.md": head + "\n\n".join(render(e) for e in upto),
        "/now.md": head.replace("기록", "기본 근거") + "\n\n".join(render(e) for e in upto[start:]),
        "/AGENTS.md": profile,
    }


def lines_of(events, at_line):
    """판정 시점까지 존재하는 행 번호 → 그 행의 첫 이벤트 (근거 검사용)"""
    out = {}
    for e in events:
        if e["line"] <= at_line and e["kind"] in WHO:
            out.setdefault(e["line"], e)
    return out
