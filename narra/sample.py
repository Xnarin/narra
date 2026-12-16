"""예시 데이터 만들기: 세션 원본에서 필요한 행까지만 잘라, 모든 문자열을 마스킹하고, 긴 도구 출력은 줄인다.

행 번호(파일의 줄 번호)는 그대로 둔다. 정답 파일과 카드의 근거 행이 예시 데이터에서도 같은 곳을 가리키게 하려는 것이다.
실행: python -m narra.sample  (아래 RANGES를 sample_data/sessions/로 만든다)
"""
import json
import re
from pathlib import Path

from narra.parse import mask
from narra.run import PROJECTS, ROOT

OUT = ROOT / "sample_data"
RANGES = {  # 세션 앞부분 → 이 줄까지
    "fc18b704": 1330,   # approval_workflow: 3.12(87), 3.4(686~1159), 찾아오기 시연(1232·1250, 판정 시점 1312)
    "0f019ae0": 2620,   # FinPilot: 2.1(1795·1976), 2.2(2599·2609)
    "9233337a": 1810,   # Operis: 3.16(906·1616·1805)
}
MAX_STR = 4000  # 긴 문자열(도구 출력, 파일 내용)은 앞뒤만 남긴다. 파서가 어차피 앞뒤만 쓴다


def _clean(x):
    if isinstance(x, str):
        s = mask(x)
        return s if len(s) <= MAX_STR else s[: MAX_STR // 2] + "\n…(예시 데이터에서 줄임)…\n" + s[-MAX_STR // 2:]
    if isinstance(x, list):
        return [_clean(v) for v in x if not (isinstance(v, dict) and v.get("type") == "thinking")]
    if isinstance(x, dict):
        return {mask(k): _clean(v) for k, v in x.items() if k not in ("signature",)}  # 경로가 키로 들어오기도 한다
    return x


def make(sid, upto):
    # Claude Code 원본을 먼저 쓴다(data/raw에는 잘린 사본이 있을 수 있다)
    src = next(iter(PROJECTS.glob(f"*/{sid}*.jsonl")), None) or next((ROOT / "data" / "raw").glob(f"{sid}*.jsonl"))
    dst = OUT / "sessions" / src.name
    dst.parent.mkdir(parents=True, exist_ok=True)
    with src.open(encoding="utf-8", errors="replace") as f, dst.open("w", encoding="utf-8") as g:
        for i, raw in enumerate(f, 1):
            if i > upto:
                break
            try:
                g.write(json.dumps(_clean(json.loads(raw)), ensure_ascii=False) + "\n")
            except json.JSONDecodeError:
                g.write("{}\n")  # 깨진 줄도 줄 번호를 지키려고 빈 객체로 남긴다
    return dst


def leaks(path):
    """마스킹 확인: 이메일, 키 모양, 사용자 경로 이름, 가릴 이름이 남았는지."""
    import os
    t = Path(path).read_text(encoding="utf-8")
    pats = [r"[\w.+-]+@(?!pytest\.)[\w-]+\.[a-z]{2,}\b",  # @pytest.fixture 같은 코드는 이메일이 아니다
            r"sk-[A-Za-z0-9]{16,}", r"AIza[0-9A-Za-z_\-]{20,}", r"lsv2_[A-Za-z0-9_]{10,}",
            r"[A-Za-z]:\\\\+Users\\\\+(?!\[user\])[^\\\\\"]+"]
    pats += [re.escape(n) for n in os.environ.get("NARRA_MASK_NAMES", "").split(",") if n.strip()]
    return {p: len(re.findall(p, t)) for p in pats if re.findall(p, t)}


if __name__ == "__main__":
    mask("")  # .env의 가릴 이름을 읽어 둔다
    for sid, upto in RANGES.items():
        p = make(sid, upto)
        bad = leaks(p)
        print(f"{p.name}: {p.stat().st_size // 1024}KB, 남은 민감 정보 {bad or '없음'}")
