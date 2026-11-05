"""관계 제안 — 데이터소스의 테이블을 재고(SHOW COLUMN STATS · SHOW VALUE OVERLAP), relinfer 로 판단한다.

입력: stdin JSON {"datasources": ["erp", "wms"], "sample": 1000, "overlap_sample": 200, "llm": true}
출력: stdout JSON — relinfer.infer() 의 결과에 더해, 테이블마다 그 테이블을 읽는 가상 노드와 키 후보.

엔진은 재기만 하고(패치 0006), 어느 쌍이 관계인지는 여기서 정한다. 원천에 SQL 을 보내지 않는다 —
모든 측정은 Bolt 위의 패브릭 문장이다. LLM(이름이 달라 규칙으로 못 고르는 열의 부모 고르기)은
이 앱의 CLI 에이전트 한 턴(agent_turn.py)이며, 없거나 실패해도 결정적 판단만으로 끝난다.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import relinfer  # noqa: E402
from neo4j import GraphDatabase  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))


def main() -> int:
    req = json.load(sys.stdin)
    names = [d for d in req.get("datasources") or [] if isinstance(d, str)]
    sample = int(req.get("sample") or 1000)
    osample = int(req.get("overlap_sample") or 200)
    t0 = time.time()
    driver = GraphDatabase.driver(os.environ["NEO4J_URI"], auth=(os.environ["NEO4J_USER"], os.environ["NEO4J_PASSWORD"]))
    graph = os.environ.get("OG_SUGGEST_GRAPH") or "ontology"

    def run(q: str, **params):
        with driver.session(database=graph) as s:
            return [r.data() for r in s.run(q, **params)]

    ident = lambda x: x if x.replace("_", "a").isalnum() else f"`{x}`"  # noqa: E731
    if not names:
        names = [d["name"] for d in run("SHOW DATASOURCES")]

    tables, stats = [], {}
    for ds in names:
        for t in run(f"SHOW TABLES FROM {ident(ds)}"):
            full = f'{ds}.{t["table"].split(".", 1)[1]}'  # SHOW TABLES gives schema.table; statements take ds.table
            rows = run(f"SHOW COLUMN STATS FROM {full} SAMPLE {sample}")
            tables.append({
                "table": full,
                "columns": [{"name": r["column"], "type": r["type"], "nullable": bool(r["nullable"]), "key": bool(r["key"])} for r in rows],
            })
            stats[full] = {r["column"]: {
                "sampled": int(r["sampled"]), "nulls": int(r["nulls"]), "distinct": int(r["distinct"]),
                "unique": bool(r["unique"]), "top_values": r["top_values"] or [], "samples": r["samples"] or [],
            } for r in rows}

    # which virtual node reads each table, and the relationships already declared between them
    graphs = [g["graph"] for g in run("SHOW GRAPHS")]
    nodes, existing = {}, []
    for g in graphs:
        gnodes = {n["node"]: n for n in run(f"SHOW VIRTUAL NODES IN {ident(g)}")}
        for n in gnodes.values():
            nodes.setdefault(n["source"], []).append({"node": n["node"], "graph": g, "key": n["key"]})
        if req.get("graph") and g != req["graph"]:
            continue  # declared in another graph: still to be made in this one
        for r in run(f"SHOW VIRTUAL RELATIONSHIPS IN {ident(g)}"):
            (fn, fp), (tn, tp) = r["from"].split(".", 1), r["to"].split(".", 1)
            if fn in gnodes and tn in gnodes:
                existing.append((gnodes[fn]["source"], fp, gnodes[tn]["source"], tp))

    checks = {"n": 0}

    def overlap(ct, cc, pt, pc):
        checks["n"] += 1
        r = run(f"SHOW VALUE OVERLAP FROM {ct}({ident(cc)}) IN {pt}({ident(pc)}) SAMPLE {osample}")[0]
        return {"sampled": int(r["sampled"]), "matched": int(r["matched"]), "ratio": float(r["ratio"]), "parent_unique": bool(r["parent_unique"])}

    llm = None
    if req.get("llm"):
        def llm(prompt: str) -> str:  # one turn of this app's CLI agent, no tools
            done = subprocess.run([sys.executable, os.path.join(os.path.dirname(HERE), "agent_turn.py")],
                                  input=json.dumps({"system": "Answer with JSON only.", "user": prompt}),
                                  capture_output=True, text=True, timeout=200)
            if done.returncode != 0:
                raise RuntimeError((done.stderr or "agent failed").strip()[:200])
            return done.stdout

    out = relinfer.infer(tables, stats, overlap, llm=llm, existing=existing)
    # declared already (relinfer skipped them): shown as such, not suggested again
    out["already"] = [list(e) for e in existing if e[0].split(".")[0] in names or e[2].split(".")[0] in names]
    out["tables"] = {
        t["table"]: {
            "virtual_nodes": nodes.get(t["table"], []),
            # a column a new virtual node could use as its key: declared, or unique in the sample
            "key_candidates": [c["name"] for c in t["columns"] if c["key"] or stats[t["table"]][c["name"]]["unique"]],
        }
        for t in tables
    }
    out["datasources"] = names
    out["elapsed_ms"] = int((time.time() - t0) * 1000)
    out["llm_used"] = llm is not None
    driver.close()
    json.dump(out, sys.stdout, ensure_ascii=False, default=str)
    return 0


if __name__ == "__main__":
    sys.exit(main())
