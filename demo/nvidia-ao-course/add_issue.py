#!/usr/bin/env python3
"""issues.json 에 막힌 곳 하나를 더하거나 고친다(잠금 파일로 여럿이 써도 안전). 비밀값은 넣지 않는다.

    python3 add_issue.py '{"id": "...", "chapter": "setup", "stage": "설치·실행", "step": "...", "symptom": "...",
                           "cause": "...", "fix": "...", "verified": true, "scope": "learners", "product_defect": false}'

필드: id · chapter(장 slug) · stage(설치·실행/연결/구축/질의/연동/영상·화면/예외) · step · symptom(화면 문구·오류 원문)
· cause · fix(복사해 쓸 명령·설정) · verified(재현해 고쳐짐을 봤으면 true, 못 봤으면 false) · verify_note
· scope("learners" = 학습자도 겪음 / "ours" = 이 교재를 찍은 환경에서만) · product_defect(true/false) · exception(예외 상황 묶음 이름, 선택)
"""
import fcntl
import json
import os
import re
import sys

PATH = os.environ.get("ISSUES_JSON", "/Users/uengine/worktrees/site-nvidia-ao/tools/industry-docs/nvidia-auto-ontology/issues.json")
SECRET = re.compile(r"(sk-[A-Za-z0-9_-]{10,}|nvapi-[A-Za-z0-9_-]{10,}|auto_o[A-Za-z0-9_-]{10,}|xi-[A-Za-z0-9]{10,})")
REQUIRED = ("id", "chapter", "stage", "step", "symptom", "cause", "fix", "verified", "scope", "product_defect")


def main():
    item = json.loads(sys.argv[1])
    missing = [k for k in REQUIRED if k not in item]
    if missing:
        sys.exit(f"빠진 필드: {missing}")
    if item["scope"] not in ("learners", "ours"):
        sys.exit("scope 는 learners 또는 ours")
    text = json.dumps(item, ensure_ascii=False)
    if SECRET.search(text):
        sys.exit("비밀값처럼 보이는 글자가 있다 — 지우고 다시")
    os.makedirs(os.path.dirname(PATH), exist_ok=True)
    with open(PATH + ".lock", "w") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        data = json.load(open(PATH, encoding="utf-8")) if os.path.exists(PATH) else []
        data = [x for x in data if x["id"] != item["id"]] + [item]
        with open(PATH, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
            f.write("\n")
    print(f"{item['id']}: {len(data)}건")


if __name__ == "__main__":
    main()
