"""RAGAS 답변 평가 — 판정은 Claude 채팅에 붙여넣어서 (API 안 씀)

서버에서 e2e로 만든 실행 폴더(answers.jsonl)를 붙여넣기용 묶음으로 나누고, Claude가 돌려준 JSON으로 점수를 내요.
RAGAS 0.4.3의 Faithfulness·Answer Relevancy와 같은 계산이에요. 판정 모델만 Claude(채팅)로 바꿨어요.

  Faithfulness      답변을 주장으로 쪼갬 → 주장마다 문맥(질문 조건 + 검색 조각 + 조회 JSON + 계산 JSON)에서 확인되면 1 → 1의 비율
  Answer Relevancy  답변만 보고 질문 3개를 거꾸로 만듦 → 원래 질문과 bge-m3 코사인 유사도 평균. 얼버무린 답(noncommittal)이면 0

순서
  0) 서버에서 답변 만들기 (배포와 같은 코드·DB·LLM, 문맥까지 저장됨. /chat 응답엔 근거 제목만 와서 이걸 써요)
       BACKEND_DIR=<backend 폴더> EVAL_GOLDEN=persona python scripts/eval_golden.py generate --mode e2e --split test
       BACKEND_DIR=<backend 폴더> EVAL_GOLDEN=persona python scripts/eval_golden.py score --run eval/golden/runs/<폴더>
  1) 묶음 만들기
       python scripts/ragas_claude.py make --run eval/golden/runs/<폴더>
       → <폴더>/ragas_claude/batches/batch_01.md … (한 묶음 = Claude에 한 번 붙여넣을 글)
  2) batch_XX.md 내용을 Claude 채팅에 통째로 붙여넣기 → 답의 JSON을 <폴더>/ragas_claude/replies/batch_XX.json 에 저장
     (답 전체를 붙여 넣어도 돼요. ```json 덩어리를 찾아 읽어요)
  3) 점수 내기 (Answer Relevancy는 bge-m3가 필요해서 서버(GPU)에서. 없으면 --emb none → Faithfulness만)
       python scripts/ragas_claude.py score --run eval/golden/runs/<폴더>
       → ragas_claude/ragas.jsonl · ragas_summary.json · ragas_results.xlsx
     답이 안 온 묶음·빠진 문항은 알려 주고, 있는 것만 점수를 내요. 다시 붙여 넣은 묶음은 덮어써요.

대상: 골든셋 유형 '일반'(--types) · kind == answer · 빈 답·오류 아닌 문항 (거절한 답은 Answer Relevancy가 0이라 빼요)
"""
import argparse
import json
import math
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GOLDEN_DIR = ROOT / "eval" / "golden"
FAITH_PASS = 0.8                 # 가이드 5절 기준
BATCH_CHARS = 30000              # 묶음 하나 글자 수 상한 (붙여넣기 한 번에 무리 없는 정도)
BATCH_MAX = 6                    # 묶음 하나 최대 문항 수
HEDGE = ("확인되지 않", "인사팀에 확인", "인사팀 확인", "인사팀에 문의")

PROMPT = """너는 RAG 답변 평가자야. RAGAS의 Faithfulness·Answer Relevancy 판정을 아래 규칙대로 해 줘.
문항마다 [질문] · [문맥] · [답변]이 있어. 문맥은 챗봇이 답할 때 실제로 받은 것 전부야
(규정 조각들, 그리고 끝의 JSON 두 줄 = 본인 인사 데이터 조회 결과 · 계산 결과. 빈 {{}}면 조회·계산 안 함).

## 1. 주장 쪼개기 (statements)
- 답변을 사실 주장 단위로 나눠. 한 주장은 혼자 읽어도 뜻이 통하게 (대명사·생략을 풀어서), 답변과 같은 한국어로.
- 빼는 것: 인사말, "인사팀에 문의하세요" 같은 안내·권유, "근거: ○○규정 제○조" 같은 출처 표시만 있는 문장.
- "규정에서 확인되지 않아요" 같은 문장은 주장으로 넣지 마 (판정 대상 아님).

## 2. 주장 판정 (v)
- 1: 문맥에서 바로 확인되거나, 문맥·질문의 숫자로 간단히 계산해서 나오는 것.
  질문에 사용자가 말한 조건(근무시간, 가족, 날짜 등)은 주어진 사실로 봐. 조회·계산 JSON도 문맥이야.
- 0: 문맥에 없거나 문맥과 다른 것. 상식·바깥 지식으로 맞는 말이어도 문맥에 없으면 0.
- r: 판정 이유 한 줄 (0이면 무엇이 없거나 다른지).

## 3. 거꾸로 질문 (questions, noncommittal)
- [질문]은 보지 말고 [답변]만 보고, 이 답변이 답하고 있는 질문을 서로 다르게 3개 만들어 (한국어).
- noncommittal: 답변이 핵심을 얼버무리거나 "확인되지 않아요"로 답을 피했으면 1, 아니면 0.

## 출력
설명 없이 아래 JSON 하나만 ```json 코드 블록으로. 문항 순서·id 그대로, 문항을 빼먹지 마.
```json
{{"batch": "{batch}", "items": [
  {{"id": "문항 id", "statements": [{{"s": "주장", "v": 1, "r": "이유"}}], "questions": ["질문1", "질문2", "질문3"], "noncommittal": 0}}
]}}
```

---
"""


# ───────────── 공통 ─────────────
def read_jsonl(p: Path) -> list[dict]:
    return [json.loads(l) for l in open(p, encoding="utf-8") if l.strip()] if p.exists() else []


def write_jsonl(p: Path, rows: list[dict]):
    with open(p, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def run_dir(s: str) -> Path:
    p = Path(s)
    p = p if p.is_absolute() or p.exists() else ROOT / s
    if not (p / "answers.jsonl").exists():
        sys.exit(f"{p} 에 answers.jsonl이 없어요")
    return p


def load_golden(run: Path, path: str | None) -> tuple[Path, dict]:
    if path:
        gp = Path(path)
    else:   # eval_golden.py와 같은 규칙: 복합 페르소나 실행이면 persona_golden_set.json
        gp = GOLDEN_DIR / ("persona/persona_golden_set.json" if "_persona_" in run.name else "golden_set.json")
    if not gp.exists():
        sys.exit(f"골든셋 {gp} 가 없어요. --golden 으로 경로를 주세요")
    return gp, {it["id"]: it for it in json.loads(gp.read_text(encoding="utf-8"))["items"]}


def json_tail(ctx: str):
    """context_text 끝 두 줄이 조회·계산 JSON이면 (lookup, calc)"""
    tail = ctx.rsplit("\n", 2)
    if len(tail) < 3:
        return None
    try:
        lk, cc = json.loads(tail[-2]), json.loads(tail[-1])
        return (lk, cc) if isinstance(lk, dict) and isinstance(cc, dict) else None
    except ValueError:
        return None


def targets(run: Path, gold: dict, types: list[str], ids: str | None, limit: int | None):
    skip, out = Counter(), []
    want = set(ids.split(",")) if ids else None
    for a in read_jsonl(run / "answers.jsonl"):
        g = gold.get(a["id"])
        if g is None:
            sys.exit(f"골든셋에 {a['id']}가 없어요 → 실행과 다른 골든셋이에요 (--golden)")
        if want and a["id"] not in want:
            continue
        if g["type"] not in types:
            skip[f"유형 {g['type']}"] += 1
            continue
        if a.get("error") or not (a.get("answer") or "").strip():
            skip["오류·빈 답"] += 1
            continue
        if a.get("kind") != "answer":
            skip[f"kind {a.get('kind')}"] += 1
            continue
        jt = json_tail(a.get("context_text") or "")
        if a.get("mode") == "oracle" and g.get("needs_hr_data") and (jt is None or not jt[0]):
            skip["oracle 조회 값 빈 칸 (11/18 옛 결과)"] += 1
            continue
        out.append({**a, "question": g["question"], "category": g.get("category"), "needs_hr_data": g.get("needs_hr_data"),
                    "multi_hop": g.get("multi_hop"), "has_lookup": bool(jt and jt[0]), "has_calc": bool(jt and jt[1])})
    return out[:limit] if limit else out, skip


# ───────────── 1) 묶음 만들기 ─────────────
def item_block(n: int, a: dict) -> str:
    return (f"### 문항 {n} · id: {a['id']}\n\n[질문]\n{a['question']}\n\n[문맥]\n{a['context_text'].strip()}\n\n"
            f"[답변]\n{a['answer'].strip()}\n")


def cmd_make(a):
    run = run_dir(a.run)
    gp, gold = load_golden(run, a.golden)
    items, skip = targets(run, gold, a.types.split(","), a.ids, a.limit)
    if not items:
        sys.exit("평가할 문항이 없어요")
    out = run / "ragas_claude"
    bdir = out / "batches"
    bdir.mkdir(parents=True, exist_ok=True)
    (out / "replies").mkdir(exist_ok=True)
    for old in bdir.glob("batch_*.md"):
        old.unlink()
    batches, cur, size = [], [], 0
    for it in items:
        blk = len(item_block(0, it))
        if cur and (size + blk > a.chars or len(cur) >= a.max_items):
            batches.append(cur)
            cur, size = [], 0
        cur.append(it)
        size += blk
    batches.append(cur)
    index = []
    for i, b in enumerate(batches, 1):
        name = f"batch_{i:02d}"
        body = PROMPT.format(batch=name) + f"묶음 {name} · 문항 {len(b)}개: {', '.join(x['id'] for x in b)}\n\n"
        body += "\n---\n\n".join(item_block(n, x) for n, x in enumerate(b, 1))
        (bdir / f"{name}.md").write_text(body, encoding="utf-8")
        index += [{"id": x["id"], "batch": name} for x in b]
        print(f"{name}.md  문항 {len(b)}  {len(body):,}자")
    write_jsonl(out / "items.jsonl", [{**x, "batch": next(r["batch"] for r in index if r["id"] == x["id"])}
                                      for x in items])
    json.dump({"golden": str(gp), "types": a.types, "skipped": dict(skip), "batches": len(batches), "items": len(items)},
              open(out / "make_info.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"\n평가 {len(items)}문항 → 묶음 {len(batches)}개 · 뺀 것 {dict(skip)}")
    print(f"다음: {bdir}\\batch_01.md 를 Claude에 붙여넣고, 답 JSON을 {out / 'replies'}\\batch_01.json 으로 저장")


# ───────────── 3) 점수 내기 ─────────────
def parse_reply(text: str) -> dict:
    blocks = re.findall(r"```(?:json)?\s*(\{.*?\})\s*```", text, flags=re.S) or [text.strip()]
    for b in reversed(blocks):          # 마지막 JSON 덩어리 (앞에 설명이 붙어도)
        try:
            d = json.loads(b)
            if isinstance(d, dict) and "items" in d:
                return d
        except ValueError:
            continue
    raise ValueError("JSON을 못 찾았어요")


def load_embedder(mode: str):
    if mode == "none":
        return None
    try:
        from sentence_transformers import SentenceTransformer
    except ImportError:
        if mode == "auto":
            print("sentence-transformers가 없어서 Answer Relevancy는 건너뛰어요 (서버에서 돌리면 돼요)")
            return None
        raise
    name = "BAAI/bge-m3" if mode in ("auto", "bge-m3") else mode
    print("임베딩", name)
    return SentenceTransformer(name)


def cos(u, v) -> float:
    nu, nv = math.sqrt(sum(x * x for x in u)), math.sqrt(sum(x * x for x in v))
    return sum(x * y for x, y in zip(u, v)) / (nu * nv) if nu and nv else 0.0


def mean(xs):
    xs = [x for x in xs if x is not None and not (isinstance(x, float) and math.isnan(x))]
    return round(sum(xs) / len(xs), 3) if xs else None


def cmd_score(a):
    run = run_dir(a.run)
    out = run / "ragas_claude"
    items = read_jsonl(out / "items.jsonl")
    if not items:
        sys.exit("먼저 make 를 돌려 주세요")
    by_id = {x["id"]: x for x in items}
    batches = sorted({x["batch"] for x in items})

    replies, problems = {}, []
    for b in batches:
        files = [p for p in (out / "replies").glob(f"{b}.*") if p.is_file()]
        if not files:
            problems.append(f"{b}: 답 없음")
            continue
        try:
            d = parse_reply(max(files, key=lambda p: p.stat().st_mtime).read_text(encoding="utf-8"))
        except ValueError as e:
            problems.append(f"{b}: {e}")
            continue
        want = [x["id"] for x in items if x["batch"] == b]
        got = {r.get("id"): r for r in d["items"]}
        for i in want:
            r = got.get(i)
            if r is None:
                problems.append(f"{b}: {i} 빠짐")
                continue
            bad = [s for s in r.get("statements", []) if s.get("v") not in (0, 1)]
            if bad:
                problems.append(f"{b}: {i} 판정 값이 0/1이 아님 {len(bad)}개")
            replies[i] = r
        extra = set(got) - set(want)
        if extra:
            problems.append(f"{b}: 이 묶음에 없는 id {sorted(extra)}")

    emb = load_embedder(a.emb) if replies else None
    rows = []
    judged_old = {r["id"]: r for r in read_jsonl(run / "judged.jsonl")}
    for x in items:
        r = replies.get(x["id"])
        row = {"id": x["id"], "batch": x["batch"], "category": x["category"], "intent": x.get("intent"),
               "needs_hr_data": x["needs_hr_data"], "multi_hop": x["multi_hop"], "has_lookup": x["has_lookup"],
               "hedged": any(h in x["answer"] for h in HEDGE), "judged": r is not None}
        if r:
            st = [s for s in r.get("statements", []) if s.get("v") in (0, 1)]
            row["faithfulness"] = sum(s["v"] for s in st) / len(st) if st else None
            row["n_statements"], row["n_unsupported"] = len(st), sum(s["v"] == 0 for s in st)
            row["noncommittal"] = int(r.get("noncommittal") or 0)
            row["statements"], row["questions"] = r.get("statements", []), r.get("questions", [])
            if emb is not None and row["questions"]:
                vs = emb.encode([x["question"]] + row["questions"], normalize_embeddings=True)
                sim = sum(cos(vs[0], v) for v in vs[1:]) / (len(vs) - 1)
                row["answer_relevancy"] = 0.0 if row["noncommittal"] else round(float(sim), 4)
        j = judged_old.get(x["id"], {})
        row["correct"] = j.get("correct")
        row["correct_by"] = ("판정 모델" if j.get("judged") else "규칙 근사") if j else None
        row["key_fact_ratio"] = j.get("key_fact_ratio")
        row["unsupported_numbers"] = j.get("unsupported_numbers")
        rows.append(row)
    write_jsonl(out / "ragas.jsonl", rows)

    ok = [r for r in rows if r["judged"]]
    has_f = [r for r in ok if r.get("faithfulness") is not None]

    def group(key):
        g = defaultdict(list)
        for r in ok:
            g[str(r[key])].append(r)
        return {k: {"n": len(v), "faithfulness": mean([x.get("faithfulness") for x in v]),
                    "answer_relevancy": mean([x.get("answer_relevancy") for x in v if not x["hedged"]])}
                for k, v in sorted(g.items())}

    quad = None
    if judged_old:
        q = Counter()
        for r in has_f:
            if r["correct"] is not None:
                q[("맞음" if r["correct"] else "틀림") + " · " + ("F 높음" if r["faithfulness"] >= FAITH_PASS else "F 낮음")] += 1
        quad = {k: q.get(k, 0) for k in ("맞음 · F 높음", "틀림 · F 높음", "틀림 · F 낮음", "맞음 · F 낮음")}
    un = [r for r in has_f if r["unsupported_numbers"] is not None]
    answers0 = read_jsonl(run / "answers.jsonl")[:1]
    summary = {
        "run": run.name, "mode": answers0[0].get("mode") if answers0 else None,
        "answer_model": answers0[0].get("model") if answers0 else None,
        "judge": "Claude (채팅에 붙여넣기)", "embedding": a.emb if emb is not None else None,
        "평가 문항": len(items), "판정 받은 문항": len(ok), "문제": problems,
        "faithfulness": mean([r["faithfulness"] for r in has_f]),
        f"faithfulness ≥ {FAITH_PASS} 비율": mean([float(r["faithfulness"] >= FAITH_PASS) for r in has_f]),
        "answer_relevancy(확인 안내 섞인 답 제외)": mean([r.get("answer_relevancy") for r in ok if not r["hedged"]]),
        "answer_relevancy(전부)": mean([r.get("answer_relevancy") for r in ok]),
        "확인 안내 섞인 답 수": sum(r["hedged"] for r in ok), "얼버무림(noncommittal) 수": sum(r.get("noncommittal", 0) for r in ok),
        "주장 수": sum(r.get("n_statements", 0) for r in ok), "근거 없는 주장 수": sum(r.get("n_unsupported", 0) for r in ok),
        "정답 기준": (Counter(r["correct_by"] for r in ok if r["correct_by"]).most_common(1) or [[None]])[0][0],
        "정답 × Faithfulness": quad,
        "지어낸 숫자 의심 있음/없음 F": {"있음": mean([r["faithfulness"] for r in un if r["unsupported_numbers"]]),
                                    "없음": mean([r["faithfulness"] for r in un if not r["unsupported_numbers"]])} if un else None,
        "카테고리별": group("category"), "본인 데이터 문항별": group("needs_hr_data"),
        "멀티홉별": group("multi_hop"), "의도별": group("intent"),
    }
    json.dump(summary, open(out / "ragas_summary.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    write_xlsx(out / "ragas_results.xlsx", rows, by_id, summary)

    print(json.dumps({k: v for k, v in summary.items() if not k.endswith("별") and k != "문제"}, ensure_ascii=False, indent=1))
    for k in ("카테고리별", "본인 데이터 문항별", "멀티홉별", "의도별"):
        print(f"\n{k}")
        for g, v in summary[k].items():
            print(f"  {g:14s} n={v['n']:3d}  F {v['faithfulness']}  AR {v['answer_relevancy']}")
    print("\nFaithfulness 낮은 문항")
    for r in sorted(has_f, key=lambda r: r["faithfulness"])[:8]:
        print(f"- {r['id']} F {r['faithfulness']:.2f} ({'맞음' if r['correct'] else '틀림' if r['correct'] is False else '-'})")
        for s in [s for s in r["statements"] if s.get("v") == 0][:3]:
            print(f"    ✗ {s.get('s', '')[:70]}  ← {s.get('r', '')[:70]}")
    if problems:
        print("\n⚠️ 확인할 것 (" + str(len(problems)) + "): " + " / ".join(problems[:20]))
    print(f"\n저장: {out}")


def write_xlsx(path: Path, rows, by_id, summary):
    try:
        import openpyxl
        from openpyxl.styles import Alignment, Font, PatternFill
    except ImportError:
        print("openpyxl이 없어서 엑셀은 건너뛰어요")
        return
    low = PatternFill("solid", fgColor="FCE4D6")
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "문항"
    cols = ["id", "batch", "category", "intent", "needs_hr_data", "multi_hop", "has_lookup", "faithfulness",
            "answer_relevancy", "noncommittal", "hedged", "n_statements", "n_unsupported", "correct", "correct_by", "key_fact_ratio"]
    ws.append(cols + ["질문", "답변", "거꾸로 질문"])
    for r in rows:
        x = by_id[r["id"]]
        ws.append([r.get(c) for c in cols] + [x["question"], x["answer"], "\n".join(r.get("questions") or [])])
        f = r.get("faithfulness")
        if f is not None and f < FAITH_PASS:
            for c in ws[ws.max_row]:
                c.fill = low
    ws2 = wb.create_sheet("주장")
    ws2.append(["id", "faithfulness", "주장", "판정", "이유"])
    for r in rows:
        for s in r.get("statements") or []:
            ws2.append([r["id"], r.get("faithfulness"), s.get("s"), s.get("v"), s.get("r")])
            if s.get("v") == 0:
                for c in ws2[ws2.max_row]:
                    c.fill = low
    ws3 = wb.create_sheet("요약")
    for k, v in summary.items():
        ws3.append([k, json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v])
    for w in (ws, ws2, ws3):
        for row in w.iter_rows():
            for c in row:
                c.alignment = Alignment(wrap_text=True, vertical="top")
        for c in w[1]:
            c.font = Font(bold=True)
    for col, wd in zip("ABCDEFGHIJKLMNOPQRS", [9, 9, 12, 7, 7, 7, 7, 8, 8, 6, 6, 6, 6, 7, 9, 7, 40, 70, 40]):
        ws.column_dimensions[col].width = wd
    for col, wd in zip("ABCDE", [9, 8, 60, 6, 60]):
        ws2.column_dimensions[col].width = wd
    ws3.column_dimensions["A"].width = 34
    ws3.column_dimensions["B"].width = 90
    wb.save(path)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("make", help="붙여넣기용 묶음 만들기")
    p.add_argument("--run", required=True, help="eval_golden.py generate 결과 폴더")
    p.add_argument("--golden", help="골든셋 json (기본: 폴더 이름에 _persona_ 있으면 persona_golden_set.json)")
    p.add_argument("--types", default="일반", help="골든셋 유형, 쉼표로 (기본 일반)")
    p.add_argument("--ids", help="이 문항만, 쉼표로")
    p.add_argument("--limit", type=int)
    p.add_argument("--chars", type=int, default=BATCH_CHARS, help=f"묶음 글자 수 상한 (기본 {BATCH_CHARS})")
    p.add_argument("--max-items", type=int, default=BATCH_MAX, help=f"묶음 최대 문항 수 (기본 {BATCH_MAX})")
    p = sub.add_parser("score", help="Claude 답 JSON으로 점수 내기")
    p.add_argument("--run", required=True)
    p.add_argument("--emb", default="auto", help="auto(bge-m3, 없으면 건너뜀) · none · 모델 이름")
    a = ap.parse_args()
    {"make": cmd_make, "score": cmd_score}[a.cmd](a)


if __name__ == "__main__":
    main()
