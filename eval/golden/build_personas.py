"""e2e 평가용 페르소나 목록(personas.json) 만들기. 기밀문서 열람 속성까지 DB·backend 코드로 계산해요.

  set HRDB_URL=postgresql://hr:hrpass@localhost:5433/hrdb
  ..\\..\\..\\backend\\.venv\\Scripts\\python build_personas.py [backend 폴더]

- 인적 사항(부서·직급·직책·근무형태·재직 상태·입사일·생년월일)은 hr.employees 에서 읽어요.
- 기밀문서 역할(conf.roles)은 backend app.roles.get_roles 그대로 (hr.employees.duty 팀장 + app.user_roles).
- 문서별 열람(conf.access)은 backend app.conf_access.access 를 persona/conf_v5_documents.yaml(e2e가 적재하는 v5 8개) 머리말에 그대로 적용해요.
  CONF_DOCS=main 이면 backend confidential/rules/confidential.yaml(예전 6개).
  full 원문 · subject 징계 대상자 본인 부분만 · masked 가린 사본 · deny 볼 수 없음
- 녹취록 L2는 NLI 판정 성공(nli_status=success)이라고 가정해요. 실패면 L3로 올라가 일반 직원도 deny.
"""
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
BACKEND = Path(sys.argv[1] if len(sys.argv) > 1 else HERE.parents[2] / "backend").resolve()
sys.path.insert(0, str(BACKEND))

import psycopg  # noqa: E402
import yaml  # noqa: E402
from app import roles  # noqa: E402
from app.conf_access import access  # noqa: E402

URL = os.environ.get("HRDB_URL", "postgresql://hr:hrpass@localhost:5433/hrdb")

# key · 쓰임 · 사번 · 설명
# P1~P3: 예전 임직원 골든셋(golden_set.json 279문항)이 로그인할 사번으로만 남김 (DB/data/meta/golden_personas.json 과 같은 사람)
PEOPLE = [
    ("P1", "임직원 골든셋 로그인", "E1634", "본사 경영지원본부 사무직, 33세 남성, 2024년 입사(3년차), 5급 사원, 부모님(66·61세) 둘 다 피부양자, 미혼"),
    ("P2", "임직원 골든셋 로그인", "E1033", "차량본부 차량계획팀(일근), 59세 남성, 1996년 입사, 3급 과장, 아내(56)·아들(24)·딸(19), 정년 2027-06-30"),
    ("P3", "임직원 골든셋 로그인", "E1768", "본사 경영지원본부 홍보팀 사무직, 29세 여성, 2026-04 입사(1년 미만), 5급 사원, 어머니(56) 피부양자, 남편(32)"),
    # 복합 페르소나 골든셋(persona/persona_golden_set.json): P4~P7 = 규정 상황이 다른 사람(기밀문서는 일반 직원), C1~C7 = 기밀문서 권한이 다른 사람
    ("P4", "복합 페르소나", "E1377", "수도권 차량1사업소 교대근무 3급 과장. 둘째 출생(2026-08-14), 배우자출산휴가 20일 사용, 장기재직휴가 5일 사용"),
    ("P5", "복합 페르소나", "E1367", "본사 IT팀 3급 과장. 육아휴직 중(2026-07-01~2027-06-30), 부모님 부양"),
    ("P6", "복합 페르소나", "E1016", "운전본부장 1급 부장, 1968년 3월생·근속 32년, 정년 2028-06-30, 임금피크 1년차"),
    ("P7", "복합 페르소나", "E1331", "본사 전력팀 3급 과장, 부산(광역시) 장기 출장 중(2026-10-12~2026-12-11)"),
    # (C2 노사 담당은 기밀문서 문항만)
    ("C1", "기밀문서", "E1686", "인사팀 징계 담당자 (app.user_roles HR_DISCIPLINE)"),
    ("C2", "기밀문서", "E1707", "인사팀 노사 담당자 (app.user_roles HR_LABOR)"),
    ("C3", "기밀문서", "E1622", "IT팀 시스템 관리자 (app.user_roles SYS_ADMIN) — 문서 관리만, 내용은 못 봄"),
    ("C4", "기밀문서", "E1003", "인사팀장(1급, 59세, 정년 2027) — 담당 역할 없음. 예전 6개 문서에선 징계·노사 위원이었지만 v5 문서엔 참석 안 함"),
    ("C5", "기밀문서", "E1545", "운전계획팀 3급 과장, 올해 승진 — 예전 6개 문서에선 징계 대상자였지만 v5 징계 문서엔 본인 사건 없음"),
    ("C6", "기밀문서", "E1489", "IT팀 4급 대리, 3살 아들 — 예전 6개 문서에선 노사협의회 위원(원문), v5에선 일반 직원(가린 사본)"),
    ("C7", "기밀문서", "E1459", "감사팀 4급 대리, 배우자·초1·6살 자녀·아버지 부양 (가족수당 18만원) — v5에선 일반 직원(가린 사본)"),
]
MODE_KO = {"full": "원문", "subject": "본인 부분만", "masked": "가린 사본", "deny": "볼 수 없음"}


def main():
    # 기밀문서 목록: e2e 노트북이 적재하는 v5 8개 (CONF_DOCS=main 이면 backend 설정의 예전 6개)
    src = (BACKEND / "confidential/rules/confidential.yaml" if os.environ.get("CONF_DOCS") == "main"
           else HERE / "persona" / "conf_v5_documents.yaml")
    docs = yaml.safe_load(open(src, encoding="utf-8"))["documents"]
    heads = [{"doc_id": d["id"], "category": d["category"], "doc_kind": d["doc_kind"], "level": d["level"],
              "date": str(d.get("date") or ""), "allowed_roles": d.get("allowed_roles") or [],
              "subject_emp_id": d.get("subject"), "participants": d.get("participants") or [],
              "nli_status": "success"} for d in docs]
    out = []
    with psycopg.connect(URL) as con:
        for key, use, emp, profile in PEOPLE:
            row = con.execute(
                "SELECT e.name, d.dept_name, e.grade, e.position, e.duty, e.work_pattern, e.status, e.site,"
                "       e.hire_date, e.birth_date FROM hr.employees e LEFT JOIN hr.departments d USING (dept_id)"
                " WHERE e.emp_id = %s", (emp,)).fetchone()
            if row is None:
                sys.exit(f"{emp} 가 hr.employees 에 없어요")
            name, dept, grade, position, duty, pattern, status, site, hire, birth = row
            r = roles.get_roles(emp)
            out.append({"key": key, "use": use, "emp_id": emp, "login_id": emp.lower(), "name": name, "dept": dept,
                        "site": site, "grade": grade, "position": position, "duty": duty, "work_pattern": pattern,
                        "status": status, "hire_date": str(hire), "birth_date": str(birth), "profile": profile,
                        "conf": {"roles": sorted(r), "duty_label": roles.duty_label(r),
                                 "access": {h["doc_id"]: access(emp, r, h) for h in heads}}})
    data = {"name": "e2e 평가 페르소나", "as_of": "2026-12-01",
            "note": "P1~P3 = 예전 임직원 골든셋 로그인 사번. P4~P7·C1~C7 = 복합 페르소나 골든셋 (P: 규정 상황, C: 기밀문서 권한). "
                    "conf.access = backend app.conf_access.access 결과 (build_personas.py, 녹취록 L2는 NLI 성공 가정)",
            "access_modes": MODE_KO,
            "conf_documents": [{k: h[k] for k in ("doc_id", "category", "doc_kind", "level", "date", "allowed_roles", "subject_emp_id")}
                               | {"participants": [f"{p['emp_id']}:{p['role']}" for p in h["participants"]]} for h in heads],
            "personas": out}
    path = HERE / "personas.json"
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    for p in out:
        acc = " · ".join(f"{d.split('-2026-')[0][:4]}{d.split('-2026-')[1]}={MODE_KO[m]}" for d, m in p["conf"]["access"].items())
        print(f"{p['key']:3s} {p['emp_id']} {p['name']} {','.join(p['conf']['roles'])}  {acc}")
    print("→", path)


if __name__ == "__main__":
    main()
