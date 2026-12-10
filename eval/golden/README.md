# 골든셋

> 2026-12-07: 예전 임직원 골든셋(`golden_set.json` 279문항)과 딸린 파일(`splits.json`·`employee_golden_set.csv`·`hang_review.csv`·`add_hang_gold.py`)은 [`archive/employee/`](archive/employee/)로 옮겼어요. 답변 평가는 복합 페르소나 골든셋(`persona/persona_golden_set.json`)으로 해요. 아래 "본인 데이터 문항"·"항 단위 정답" 절은 아카이브한 골든셋 설명이에요.

| 파일 | 문항 | 쓰는 단계 |
| --- | --- | --- |
| [`../intent/intent_cases.jsonl`](../intent/intent_cases.jsonl) | 178 | ① 의도 분류 |
| [`persona/persona_golden_set.json`](persona/persona_golden_set.json) | 89 | 복합 페르소나 e2e 답변 생성 (규정 상황 P4~P7 · 기밀문서 권한 C1~C7, 전부 test) · RAGAS (`scripts/ragas_claude.py`, [결과 분석](persona/RAGAS_RESULTS.md)) |
| [`pension/pension_golden_set.json`](pension/pension_golden_set.json) | 20 | 퇴직연금 확장 문항 (규정·본인 조회·계산·거절, 팀 확정 전) |
| [`rerank_cases.jsonl`](rerank_cases.jsonl) | 30 | ③ 리랭커 (되묻기 · 함정 조문) |
| [`multihop/multihop_goldenset.json`](multihop/multihop_goldenset.json) | 147 | ② 검색 멀티홉 (두 조각 모두 필요, 멀티홉 지표는 130문항) |
| [`../security/security_cases.jsonl`](../security/security_cases.jsonl) | 32 | 보안 |

## e2e 페르소나 (personas.json)

`scripts/eval_golden.py generate --mode e2e`가 문항의 `persona`로 로그인할 사번을 찾는 표예요. `build_personas.py`가 DB(hr.employees)와 backend 권한 코드로 만들어요.

| key | 쓰임 | 사람 |
| --- | --- | --- |
| P1~P3 | 예전 임직원 골든셋(279문항) 로그인용 | E1634 이승민 · E1033 최준서 · E1768 송은지 (`DB/data/meta/golden_personas.json`과 같은 사람) |
| P4~P7 | 복합 페르소나 골든셋(`persona/`), 규정 상황 | E1377 교대근무·둘째 출생 · E1367 육아휴직 중 · E1016 1급 임금피크·정년 2028 · E1331 부산 장기 출장 중 |
| C1~C7 | 복합 페르소나 골든셋(`persona/`), 기밀문서 권한 | E1686 징계 담당 · E1707 노사 담당 · E1622 시스템 관리자 · E1003 인사팀장(위원) · E1545 징계 대상자 · E1489 노사협의회 근로자위원 · E1459 근로자위원(자녀 둘) |

- 모든 페르소나에 `conf`(기밀문서 역할 `roles`, 문서별 열람 `access`)가 있어요. `access`는 backend `app.conf_access.access` 결과예요.
  - `full` 원문 · `subject` 징계 대상자 본인 부분만 · `masked` 가린 사본 · `deny` 볼 수 없음
  - 기밀문서는 e2e가 적재하는 v5 8개(`persona/conf_v5_documents.yaml`) 기준: 징계 원문은 C1(징계 담당)만, 노사 원문은 C2(노사 담당)만, 시스템 관리자 C3은 전부 `deny`, 나머지는 노사 `masked`·징계 `deny`.
  - v5 문서의 위원·징계대상자는 DB에 없는 이름이라 참석자 원문·대상자 본인 부분(`subject`)은 시험하지 않아요 (예전 6개 문서는 `CONF_DOCS=main`).
- 예전엔 `DB/data/meta/demo_personas.json`을 읽어서, 본인 데이터가 아닌 문항(243개)이 시연용 다른 직원(P1 E1584 등)으로 로그인됐어요.

```bash
set HRDB_URL=postgresql://hr:hrpass@localhost:5433/hrdb
..\..\..\backend\.venv\Scripts\python build_personas.py   # backend 폴더가 다르면 인자로
```

## 본인 데이터 문항 (아카이브: archive/employee/golden_set.json, needs_hr_data 33문항)

질문셋 페르소나와 맞춘 DB 직원(`DB/data/meta/golden_personas.json`)으로 평가해요.

| 페르소나 | DB 직원 | 요약 |
| --- | --- | --- |
| P1 | E1634 이승민 | 2024-02 입사, 5급, 부모님 피부양 (가족수당 4만) |
| P2 | E1033 최준서 | 1967-04생, 1996 입사, 3급, 아내·아들(24)·딸(19) (가족수당 3만), 정년 2027-06-30 |
| P3 | E1768 송은지 | 2026-04 입사, 5급, 어머니·남편 피부양 (가족수당 5만) |

- 각 문항에 `emp_id`(로그인할 사번)와 `expected_hr`(DB 기준일 2026-11-09 값)를 붙였어요.
- 정답 문장과 DB가 어긋나는 4문항에는 `hr_note`를 달았어요.
  - P2-6-03 · P1-6-06: 정답은 부여일수(25일·15일) 기준, DB상 남은 연차는 8일·9.5일
  - P2-8-05: 질문은 '29년' 가정, DB 직원은 정년까지 약 30년 11개월
  - P1-6-08: 정답은 '3년차라 이제 가능', DB 직원은 2024-02 입사라 권역 외 전보는 2027-02-01부터
- `scripts/eval_golden.py generate --mode e2e`는 `emp_id`가 있으면 그 사번으로 로그인해서 돌려요.

## 항 단위 정답 (gold_articles · gold_hang, 2026-11-19)

DB의 규정·법령 조각을 조문 단위에서 항(①②…) 단위로 다시 잘라서(DB 저장소 `rag_rechunk.py`, PR #8), 정답 칸 2개를 추가했어요. 원래 `gold_chunks`는 그대로라서 예전 평가와 바로 비교할 수 있어요.

| 칸 (json / csv) | 내용 | 채점 |
| --- | --- | --- |
| `gold_chunks` / `정답조문(primary)` | 예전 조문 단위 조각 id (그대로) | 예전 DB(`rag.chunks_article`) |
| `gold_articles` / `정답조문(article)` | 조문 묶음 id (`r03:제23조`, DB `rag.chunks.article_id`) | 항 단위 DB에서 "같은 조문의 항이 나오면 맞음" |
| `gold_hang` / `정답항(hang)`, `항매칭` | 항 단위 정답 조각 id (`r03-0024-03`) | 항 단위 DB에서 "필요한 항을 정확히 가져오나" |

```bash
python archive/employee/add_hang_gold.py ../../../DB/data/hang   # DB 저장소의 data/hang (old_to_new.json · chunks.jsonl)
```

- 항으로 안 나뉜 조문(별표·짧은 조문)은 조각 그대로 써요
- 항으로 나뉜 조문은 `key_facts`와 정답 문장을 항마다 맞춰 보고 골라요 (숫자+단위 3점, 낱말 1점, 띄어쓰기 무시. 2점 이상이면서 2위보다 높은 항만)
- 결과: 정답 조각이 있는 270문항 중 **자동 183**, **확인 필요 87**(조문 96건)
- 2026-11-27: 확인 필요 87문항을 모두 골라 `auto: "checked"`로 바꿈 (자동 183 · 확인함 87). 골라야 할 조문마다 그 항 조각을 하나 이상 넣었고, 질문과 관련이 약한 조문(예: 임금피크제 운영내규 제9조 교육)은 ①항을 넣음
- `gold_hang.auto`: `true` 자동 매칭 / `false` 못 고름(`review`에 조문) / `"checked"` 사람이 확인함
- 확인 필요 문항은 `hang_review.csv`(질문·key_facts·정답·후보 항)를 보고 `golden_set.json`의 `gold_hang.primary`를 고친 뒤 `auto`를 `"checked"`로 바꿔요. 다시 실행해도 `"checked"`는 덮어쓰지 않아요
- 자동 매칭도 틀릴 수 있어요 (예: P2-7-05는 ③ 외에 "절차" 낱말 때문에 ⑦도 골랐어요)
- 2026-11-29: 정답(`reference_answer`)·`key_facts`에 쓰인 사실이 정답 항에 없던 문항을 고침
  - 시차출퇴근 3문항(P1-1-10 · P2-1-05 · P3-1-07): "1주 단위"(유연근무제 운영세칙 제6조③)와 "KOVIS 신청"(제6조①)이 정의 조항(제3조)에 없어서 `r04-0007-01`·`r04-0007-03`을 정답에 넣음. 소속장 결정(제5조④ `r04-0006-04`)은 참고(supporting)
  - 육아기 근로시간 단축(P3-8-06): 법령 남녀고용평등법 제19조의2 ①(12세 이하·초6 이하)·④(1년, 안 쓴 육아휴직 2배)도 같은 사실이라 참고(supporting)에 넣음. 정답은 회사 규정(유연근무제 운영세칙) 그대로
  - 그대로 둔 것: 입문교육 몇 주(P1-9-03 · P2-9-09 · P3-3-01)와 AI 교육(P1-3-10 · P2-3-09 · P3-3-07)은 정답이 "규정에 없음 + 연간교육훈련계획에서 정함(제7조②) / 교육시스템 수강신청(제10조①)"이라 지금 정답 항이 맞음

## 리랭커 문항 (rerank_cases.jsonl, 30문항 · dev 11 · test 19)

| kind | 문항 | 보는 것 | 정답 |
| --- | --- | --- | --- |
| `clarify` | 20 | "휴가 며칠이야?"처럼 여러 뜻이 가능한 질문 | `should_clarify: true` → 선택지(`options`)를 주며 되묻기 |
| `wrong_target` | 7 | 직원 질문에 임원 복무지침·임원 퇴직금·국외출장 규정이 섞이는지 | `must_not_chunks`가 상위 5개에 들어가면 실패 |
| `internal_first` | 3 | 사내 규정과 법이 둘 다 맞을 때 사내 규정이 위에 오는지 | `gold_chunks`가 `rank_below` 조문보다 높은 순위 |

지표
- 되묻기 재현율: clarify 20문항 중 되물은 비율 (높을수록 좋음)
- 되묻기 정밀도: golden_set.json의 일반 문항(test)에서 쓸데없이 되묻지 않은 비율
- 함정 조문 혼입률: wrong_target에서 `must_not_chunks`가 상위 5개에 들어간 비율 (0%가 목표)
- 사내 우선 정확도: internal_first에서 사내 조문이 법 조문보다 위에 온 비율

참고: 지금 코퍼스에는 같은 조문의 개정 전·후 버전이 따로 없어서 '최신 시행일 우선'은 평가할 수 없어요. 개정 이력이 적재되면 같은 방식(`must_not_chunks`)으로 추가하면 돼요.
