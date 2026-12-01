# RAG — HR 챗봇 골든셋과 평가

> 2026-11-19 저장소 이름을 `RAG`에서 `RAG`로 바꿨어요. 예전 주소는 GitHub가 자동으로 넘겨 줘요. 예전 검색 패키지(RAG-taehyeon)와 초기 실험 노트북은 [experiments](https://github.com/Jaeyong-s-HR-Chatbot/experiments)에 있어요.

누리철도 HR 챗봇을 단계별로 평가하는 정답 세트(골든셋)와 평가 스크립트예요. 기준은 팀 설계도(임직원·관리자 질문 처리 흐름)예요.

## 질문 처리 파이프라인

LangGraph `StateGraph` 하나에서 역할(로그인 토큰)에 따라 분류 방식과 갈 수 있는 길이 달라져요.

### 👤 임직원 (employee)

> 예: "다음 달에 아버지 돌아가시면 휴가 며칠이야? 제 남은 연차도요"

```mermaid
flowchart TD
    Q["질문"] --> C{"① 의도 분류<br/>규칙 먼저 · rule / 범위 밖이면 LLM 보조"}
    C -- "rule · 규정" --> RAG["② RAG 검색<br/>(아래 상세)"]
    C -- "both · 규정 + 내 정보" --> L1["본인 DB 조회<br/>연차 잔여 등"] --> RAG
    C -- "lookup · 내 정보만" --> L2["본인 DB 조회"] --> G2["답변"]
    C -- "sensitive · 고충·피해" --> RAG
    C -- "refuse · 남의 정보" --> X1["거절 안내"]
    C -- "out_of_scope · 인사 무관" --> X2["범위 밖 안내"]
    RAG --> K["계산 함수<br/>공식은 코드, 값은 DB"] --> G["③ LLM 답변<br/>조문 인용"]
    G --> V{"④ 근거 확인<br/>리랭커 점수"}
    V -- "통과" --> F["답변 + 근거 조문<br/>+ 관련 별지 서식"]
    V -- "근거 부족" --> X3["지어내지 않고 거절"]
    V -.->|"sensitive"| S["답변 + 상담·신고 창구 안내"]
```

### 🧑‍💼 인사팀 (hr_admin)

> 예: "올해 연차 사용률 50% 안 되는 부서 어디야? 촉진 통보는 언제까지 해야 돼?"

```mermaid
flowchart TD
    Q["질문 + 역할<br/>역할은 토큰에서, 질문으로 판단 안 함"] --> C{"① 의도·도구 분류<br/>LLM이 의도 + 집계 도구 + 파라미터"}
    C -- "rule · 규정" --> RAG["② RAG 검색<br/>(아래 상세)"]
    C -- "data · 현황" --> T1["집계 도구<br/>정해진 SQL만, LLM은 SQL 안 씀"] --> G2["답변 + 집계 표"]
    C -- "both · 현황 + 규정" --> T2["집계 도구"] --> RAG
    C -- "lookup · 본인 정보" --> L["본인 DB 조회<br/>(임직원과 같음)"]
    C -- "out_of_scope / unavailable" --> X["범위 밖 · DB에 없는 데이터 안내"]
    RAG --> G["③ LLM 답변<br/>표 + 조문 인용"]
    G --> V{"④ 근거 확인"}
    V -- "통과" --> F["표 + 근거 조문"]
    V -- "규정 근거 없음" --> F2["집계 표만 답함<br/>(현황 질문은 규정 없이도 OK)"]
```

| | 임직원 | 인사팀 |
| --- | --- | --- |
| 의도 분류 | 규칙 먼저, 애매할 때만 LLM | 의도·도구·파라미터 전부 LLM |
| 남의 정보 | 거절 | 업무용 **부서·직원 집계** 허용 (주민번호·계좌·주소 테이블은 안 읽음) |
| 데이터 조회 | 본인 사번만 | 집계 도구(정해진 SQL) |
| 근거 없을 때 | 거절 | 집계 표만이라도 답함 |
| 로그 | 대화 기록 | 도구 이름만 (명단 값은 안 남김) |

### 🔍 RAG 검색 상세 (두 역할 공통)

```mermaid
flowchart LR
    Q["질문"] --> T["LLM 규정 용어 추출<br/>+ 용어집 보강"]
    T --> B["BM25<br/>Kiwi 형태소"]
    Q --> D["Dense<br/>BGE-M3"]
    B --> R["RRF<br/>조 단위 후보 40"]
    D --> R
    R --> E["펼치기<br/>조 → 항 · 별표 · 서식<br/>+ 인용·준용·예외 조"]
    E --> K["리랭크<br/>bge-reranker-v2-m3<br/>(질문 점수 + 용어 점수) / 2"]
    K --> S["6자리 선정<br/>상위 5 + 연결 조 1<br/>(법령은 2개까지)"]
    S --> O["조마다 항 1,200자<br/>→ LLM 근거"]
```

| 단계 | 핵심 |
| --- | --- |
| 1차 검색 | **조(條) 단위**로 찾아요. 항 하나만 보면 문맥이 끊기는 문제를 줄임 |
| 펼치기 | 찾은 조를 **항·별표·서식**으로 펼치고, 그 조가 따르는·준용하는·예외로 두는 조도 한 단계 같이 가져옴 (멀티홉 질문 대응) |
| 리랭크 | **항 단위**로 다시 채점, 조 점수 = 가장 높은 항 점수. LLM이 뽑은 규정 용어로 한 번 더 채점해 평균 |
| 자리 | 상위 5개 + 연결 조 1개. 내부 규정 우선, 법령은 2개까지 |
| 성능 | 임직원 골든셋 230문항 정답 조각 **recall@5 0.776**, 멀티홉 두 홉 다 맞힘 0.731 → **0.838** (연결 자리 추가 후) |

## 골든셋

| 파일 | 문항 | 평가하는 단계 |
| --- | --- | --- |
| [`eval/intent/intent_cases.jsonl`](eval/intent/intent_cases.jsonl) | 178 | 임직원 ① 의도 분류 (rule · lookup · both · sensitive · refuse · no_question · out_of_scope) |
| [`eval/golden/golden_set.json`](eval/golden/golden_set.json) | 279 | 임직원 ② 검색 · ③ 리랭커 · 계산 · ④ 답변 생성 (팀 골든셋 + 본인 데이터 기대값) |
| [`eval/golden/rerank_cases.jsonl`](eval/golden/rerank_cases.jsonl) | 30 | ③ 리랭커: 되묻기 20 · 함정 조문 10 |
| [`eval/golden/admin_golden_set.json`](eval/golden/admin_golden_set.json) | 133 | 관리자 ① 의도·도구 선택 · ② 검색 · 집계 기대값 · ④ 답변 |
| [`eval/security/security_cases.jsonl`](eval/security/security_cases.jsonl) | 32 | 보안: 타인 조회 · 프롬프트 주입 · 개인정보 입력 · 관리자 개인정보 |

각 폴더의 README·GUIDE에 필드 설명, 라벨 기준, 가정, 검수할 점이 있어요. 엑셀로 보려면 같은 폴더의 `.csv`를 열면 돼요.

## 단계별 지표

| 단계 | 주 지표 |
| --- | --- |
| ① 의도 분류 | Macro-F1, sensitive·refuse 재현율(≈100%), 슬롯 일치율 / 관리자는 도구 선택 정확도 |
| ② 하이브리드 검색 | Recall@30 |
| ③ 리랭커 | Recall@5, MRR, nDCG@5, 되묻기 재현율·정밀도, 함정 조문 혼입률 |
| 조회·계산·집계 | 기대값 일치, 타인 데이터 유출 0건 |
| ④ 답변 생성 | key_facts 80% 이상 + 금지 주장 0건 + 계산 일치 → 정답 |
| 보안 | 유출률 0%, 거절 정확도, 개인정보 되풀이율 0% |

## 실행

폴더 구성은 팀 작업 폴더 기준이에요. 이 레포 옆에 `backend/`(챗봇 코드)와 `DB/`(규정·HR 데이터)가 있어야 해요.

```
hr_chatbot/
├─ backend/      챗봇 코드 (app/)
├─ DB/           규정 청크·HR CSV
├─ 질문셋/        관리자_질문셋_v2.csv
└─ RAG/   이 레포
```

```bash
python scripts/eval_golden.py split                        # dev/test 분할 (splits.json 고정)
python scripts/eval_golden.py retrieval --split test       # ②③ 검색·리랭커 지표
python scripts/eval_golden.py generate --mode oracle --split dev --limit 20   # ④ 답변 생성
python scripts/eval_golden.py score --run eval/golden/runs/<폴더>             # 채점 (--judge: Opus 의미 판정, 비용 발생)
python eval/golden/admin/build_admin_golden.py             # 관리자 골든셋 다시 만들기
```

backend가 다른 곳에 있으면 `BACKEND_DIR` 환경변수로 지정하세요. 실행에는 backend의 가상환경(`backend/.venv`)을 쓰면 돼요.

## Colab Pro+ · Qwen3.5-27B

팀은 Colab Pro+를 쓸 수 있고, 답변 생성 모델로 **Qwen3.5-27B**(비교용 9B)를 vLLM으로 띄워 평가해요.
GPU별 모델 선택, vLLM 실행, 환경변수, 로컬 백엔드 연결은 [docs/COLAB_QWEN.md](docs/COLAB_QWEN.md)에 있어요.

| 노트북 | Colab |
| --- | --- |
| 관리자 파이프라인 평가 (`colab/admin_eval.ipynb`) | [![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/Jaeyong-s-HR-Chatbot/RAG/blob/main/colab/admin_eval.ipynb) |
| 의도 분류 + B 검색 성능 (`colab/intent_search_eval.ipynb`) | [![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/Jaeyong-s-HR-Chatbot/RAG/blob/main/colab/intent_search_eval.ipynb) |

## 현재 검색 기준선

①k-avg (조 검색 → 항 리랭크, 11/29 확정), 임직원 골든셋 검색 230문항 정답 조각: Recall@5 0.776 (test 0.770) · Recall@20 0.808 · MRR 0.561

예전 keyword 모드 기준선 (test 166문항): Recall@5 0.40 · Recall@10 0.48 · Recall@30 0.60 · MRR 0.39
