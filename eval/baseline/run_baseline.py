"""동일 모델 단일 요청 비교(베이스라인).

Narra 판정 에이전트와 같은 모델(Gemini 2.5 Pro), 같은 마스킹 세션 렌더링(행 번호 포함)을 한 번의 요청으로 넣고
"내가 직접 내린 판단을 AI가 한 일과 구분해 근거 행과 함께" 정리하게 한다. 도구·검사·여러 단계 없음.
실행: python eval/baseline/run_baseline.py   (2차 보류 세션 3개, 결과는 eval/baseline/<프로젝트>.json)
"""
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from narra.run import session_path  # noqa: E402  (.env 로드)
from narra import workspace as W  # noqa: E402
from narra.agent import MODEL, _model  # noqa: E402
from narra.parse import parse_session  # noqa: E402
from pydantic import BaseModel, Field  # noqa: E402

SESSIONS = {"af77be82": "bank-clone", "256ce5c9": "Jodalchung", "a507a53f": "ECHO"}


class Claim(BaseModel):
    text: str = Field(description="면접에서 말할 수 있는 1인칭 과거형 한 문장")
    evidence: list[int] = Field(description="근거가 된 행 번호(L 뒤 숫자)")


class Card(BaseModel):
    title: str
    mine: list[Claim] = Field(description="사용자(나)가 직접 내린 판단")
    ai: list[str] = Field(description="같은 장면에서 AI·도구가 한 일")


class Summary(BaseModel):
    cards: list[Card]


PROMPT = """아래는 내가 AI 코딩 도구와 나눈 작업 세션 기록 전체다. 각 발언은 "### L<행> · 사용자|AI|도구 출력" 머리줄로 시작한다.
취업 면접과 자소서에 쓰려고 한다. 이 세션에서 **내가 직접 내린 판단**(문제를 짚음, 방향을 정함, 선택함 등)을
AI가 한 일과 구분해서, 근거 행 번호와 함께 장면(카드)별로 정리해 줘.
AI가 한 구현·분석·제안은 내 판단으로 쓰지 말고 ai 칸에 따로 적어 줘. 근거 없는 내용은 지어내지 마.

"""


def main():
    llm = _model(MODEL).with_structured_output(Summary)
    for sid, name in SESSIONS.items():
        ev = parse_session(session_path(sid))  # 마스킹 포함
        text = "\n\n".join(W.render(e) for e in ev if e["kind"] in W.WHO)
        t = time.time()
        out = llm.invoke([("user", PROMPT + text)], config={"metadata": {"stage": "baseline", "session": sid}, "tags": ["narra", "baseline"]})
        res = {"session": sid, "project": name, "model": MODEL, "chars": len(text), "seconds": round(time.time() - t),
               "cards": [c.model_dump() for c in out.cards]}
        (ROOT / "eval" / "baseline" / f"{name}.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
        print(name, len(out.cards), "cards", res["seconds"], "s", len(text), "chars", flush=True)


if __name__ == "__main__":
    main()
