"""정답 파일의 판정 시점을 차례로 돌려 요약한다. 기존 카드가 필요한 업데이트 판정은 건너뛴다.
실행: python -m narra.evalall
"""
from narra.run import golds, main

rows = []
for c in golds():
    for j in c["judgments"]:
        if j.get("precondition"):
            continue
        print(f"\n======== {c['id']} L{j['at_line']}")
        try:
            p, errs, s = main(c["id"], j["at_line"])
            n = sum(ok for *_, ok in s["found"])
            rows.append((c["id"], j["at_line"], s["action"][0], s["action"][1], f"{n}/{len(s['found'])}", len(s["extra"]), len(errs), len(p.changes)))
        except Exception as e:  # 한 판정이 실패해도 나머지는 돈다
            rows.append((c["id"], j["at_line"], "오류", j["expected_action"], "-", "-", str(e)[:60], "-"))
print("\n사례 | 시점 | 제안 | 정답 | 사용자 주장 맞힘 | 부풀린 귀속 | 남은 코드 오류 | 판단 바뀜")
for r in rows:
    print(" | ".join(map(str, r)))
