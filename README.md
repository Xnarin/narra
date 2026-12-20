# Narra — 내가 한 일을 근거와 함께 쌓는 경험 서랍

AI와 함께 개발한 기록(Claude Code 세션), 팀 문서(노션 내보내기), git에서 **내가 실제로 내린 판단**(직접 찾음·내가 정함·물어서 바꿈·AI 제안 따름)을 골라 근거 행과 함께 프로젝트별 카드로 쌓고, 면접·자소서 질문에 꺼내 쓴다. AI가 한 일을 내 기여로 부풀리지 않고, 기록에 없는 이유는 지어내지 않고 묻는다.

LangChain KR × AIFactory Deep Agents 해커톤 출품작.

## 빠른 재현 (예시 데이터, 설치 포함 약 4분)

```bash
git clone https://github.com/Xnarin/narra.git && cd narra
python -m venv .venv
.venv\Scripts\activate                              # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env                                # GEMINI_API_KEY 채우기 (Windows: copy)
python -m narra demo                                # http://127.0.0.1:8765
```

**모델**: 2026-12-21 기준 새로 만든 API 키에서는 Gemini 2.5 Pro·Flash를 쓸 수 없다(404 "no longer available to new users"). 그때는 `.env`에 `NARRA_MODEL=google_genai:gemini-3-flash-preview`와 `NARRA_FAST_MODEL=google_genai:gemini-3-flash-preview`를 넣는다. 평가 숫자는 모두 2.5 Pro로 낸 것이고, 다른 모델의 결과는 다를 수 있다. 시연 영상의 찾아오기·묻기 장면은 이 설정으로 찍었다.

`demo`는 미리 만들어 둔 예시 서랍(`sample_data/demo.db`)을 새로 복사해 연다. 모델 호출 없이 바로 뜬다.
예시 세션 3개(`sample_data/sessions/`)는 실제 기록에서 필요한 행까지만 잘라 마스킹한 것이다(이메일, 키, 로컬 경로의 사용자 이름, 사람 이름). 원래 행 번호를 그대로 유지해서 카드의 근거 행이 원문과 같은 곳을 가리킨다.

### 화면에서 해 볼 것
1. **저녁 검토함**: 하루 카드 3장·질문 1개(처음 여러 프로젝트를 연결해 많이 쌓였으면 "오늘 더 보기"로 남은 것을 이어서 본다). 카드 한 장씩 서랍에 넣기 / 나중에 / 거절(이유). 원문과 다른 '내가 한 것' 문장은 "이 문장 빼기"로 빼고 나머지만 넣을 수 있다(뺀 문장은 기록에 남는다). 질문 하나에 답하면 자기보고로 남는다.
2. **찾아오기(약 1분)**: 묻기 답의 '서랍에 근거가 없는 것'에서 [원본 기록에서 찾아보기]를 누르면, 에이전트가 원본 세션에서 내 발언을 찾아 카드 후보로 검토함에 올린다. 예: "가장 어려웠던 문제와 해결 과정은?" → 기안자 본인 결재 예외(L1232 제기, L1250 결정). **3번보다 먼저 해 볼 것**: 3번을 돌리면 이 장면이 이미 카드가 되어 "이미 있음"으로 나온다.
3. **이어 붙이기(실시간, 약 3분)**: approval_workflow의 "사용자·역할 분리" 카드를 승인한 뒤
   ```bash
   python -m narra run --session sample_data/sessions/fc18b704-30ea-4ad9-93cf-f46aeba9ae00.jsonl --project approval_workflow --db narra_demo.db
   ```
   예시 DB는 이 세션을 1000행까지만 처리했다. 1001~1327행을 판정해 1159행(만든 검증이 실제로 오타를 막음)을 같은 카드에 이어 붙이고, 기안자 예외 장면을 새 카드로 올린다.
4. **묻기**: "백엔드 개발자 직무에서 내세울 수 있는 강점은?" — 승인한 카드에서만 찾아 답한다(7~10초). 강점의 근거는 내 판단 주장뿐이고, 서랍에 없는 요건은 따로 표시한다.
5. **프로젝트 정리**: 예시에는 문서만으로 미리 정리해 둔 결과가 있다. 카드를 승인한 뒤 프로젝트 → 자료·다시 정리 → 자료로 다시 정리하기를 누르면 카드 근거까지 넣어 다시 채운다. 면접 질문 9개 기준으로 git·문서·카드를 출처와 함께 채운다(20~30초). AI가 쓴 문서에 적힌 이유는 "사용자 확인 필요"로만 쓴다.

## 내 기록으로 쓰기

```bash
python -m narra run --dir ../내프로젝트        # 처음: 대표 에피소드 3곳만 판정. 이후: 새 기록만
python -m narra run --dir ../내프로젝트 --dry  # 모델 없이 후보 수만
python -m narra web                            # narra.db
python -m narra install                        # 이후 Claude Code 세션을 닫을 때마다 자동 판정(연결한 프로젝트만)
```
**git 연동**: 프로젝트 폴더(또는 세션의 작업 폴더)가 git 저장소면 자동으로 연결된다. 화면 왼쪽 위 톱니바퀴(설정)에서 관심 직무와 프로젝트별 저장소 경로를 바꾸고 '지금 불러오기'를 누를 수 있다. 연결된 저장소는 하루 한 번 `git fetch`로 새 커밋을 받아 온다(작업 파일은 건드리지 않음). 화면 서버가 켜져 있으면 한 시간마다 확인하고, 세션 종료 훅도 부른다. 직접 돌리려면 `python -m narra gitsync [--force]`.
- 카드: 그 장면 뒤 같은 세션에서 만든 커밋이 'AI·도구가 한 것' 아래에 붙는다. 커밋 해시가 세션 도구 출력에 처음 나온 행의 시각이 커밋 시각과 15분 안으로 맞는 것만 잇는다. 커밋은 결과이고 내 판단으로 세지 않는다.
- 프로젝트 정리: git 사실(기간·커밋 수·내 커밋 비율·패키지)에 최근 커밋 메시지 15개가 들어간다.

`install`은 `~/.claude/settings.json`의 SessionEnd에 훅 하나를 더한다(원래 파일은 `settings.json.narra.bak`로 남김). 빼려면 `python -m narra install --remove`.
세션 원본은 실행할 때마다 `data/raw/`에 사본을 남긴다(원본이 지워져도 근거가 남도록).

## 구조

| 단계 | 하는 일 | 모델 |
|---|---|---|
| 후보 선별 `candidates.py` | 판단 신호·결과(커밋, 테스트, 문서 작성)가 있는 턴 끝만 고른다 | 없음 |
| 거르기 `triage.py` | 열린 에피소드 메모를 갱신, 닫힌 것만 넘긴다 | gemini-2.5-pro, 호출 1회 |
| 카드 판정 `agent.py` | **Deep Agents**. 판정 시점까지의 세션을 가상 파일로 두고 grep·read_file로 선례를 찾아 판단 유형을 정한다. 판정 시점 이후 기록은 파일에 넣지 않는다(미래 근거 금지를 구조로) | gemini-2.5-pro |
| 승인 `store.py` | 사람이 저녁 검토함에서 승인해야 서랍에 들어간다. 거절한 근거는 다시 올리지 않는다 | 없음 |
| 묻기 `ask.py` | **Deep Agents**. 서랍 카드와 연결 색인을 읽고 답한다. 강점 근거는 사용자 판단만(코드 검사) | gemini-2.5-flash |
| 프로젝트 정리 `sheet.py` | **Deep Agents**. git·문서·카드를 읽어 면접 질문 9개를 출처와 함께 채운다(출처 검사) | gemini-2.5-flash |

모든 판정(침묵·보류 포함)은 `log`에 남고, LangSmith에 실행 기록이 남는다(`LANGSMITH_*` 설정 시).

## 평가

`eval/gold_v*.json`: 실제 세션에서 고정한 정답(판정 시점별 행동과 사용자 주장 유형). 해시는 `*.sha256`.

```bash
python -m narra.evalreplay [사례 id ...]              # 재생 채점
python -m narra.evalreplay --repeat 3 [사례 id ...]   # 안정성
python tests/check_store.py                          # 저장소 규칙
```
※ 정답 사례 중 일부는 예시 데이터 범위 밖의 행을 쓴다. 전체 평가는 원본 세션이 있어야 한다.

## 알려진 한계
- 카드 판정은 한 건에 2~3분 걸린다(정확도 때문에 느린 모델 유지). 저녁 일괄 처리용이다.
- 입력은 Claude Code 세션, 노션 내보내기 마크다운, 로컬 git. 노션 실시간 연동·다른 AI 도구 기록은 없다.
- 판단 유형 판정은 경계 사례에서 사람마다 갈릴 수 있다(정답 파일의 boundary 표시).
