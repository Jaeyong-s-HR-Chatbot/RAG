# 아카이브: 예전 임직원 골든셋 (2026-12-07)

더 이상 평가에 쓰지 않아요. 임직원 답변 평가는 복합 페르소나 골든셋(`../../persona/persona_golden_set.json`)으로 해요.
예전 결과(검색 recall@5 0.776 등)를 다시 확인할 때만 쓰려고 남겨 뒀어요.

| 파일 | 내용 |
| --- | --- |
| `golden_set.json` | 279문항 (P1~P3, 본인 데이터 33문항, uncertain 29) |
| `splits.json` | dev 78 / test 172 / uncertain 29 고정 분할 |
| `employee_golden_set.csv` | 같은 내용, 엑셀용 |
| `hang_review.csv` · `add_hang_gold.py` | 항 단위 정답(`gold_hang`) 매칭·확인 (2026-11-27 다 확인함) |

다시 돌리려면 `EVAL_GOLDEN=employee python scripts/eval_golden.py ...` (RAG 저장소 맨 위에서).
