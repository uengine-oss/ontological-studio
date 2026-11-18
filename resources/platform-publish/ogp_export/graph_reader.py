"""Studio 그래프를 Bolt 읽기 전용 세션으로 읽는다 — 발행 레지스트리, 실체 인스턴스, 엣지, 패브릭 정의."""

from __future__ import annotations

from neo4j import GraphDatabase, READ_ACCESS

from ogp_bundle import INTERNAL_PROPS, plain

BATCH = 5000


def SID(v: str) -> str:
    """원천 키가 없는 노드(Studio 에서 손으로 만든 것 등)는 Studio 내부 id 로 — 노드와 엣지가 같은 식을 쓴다."""
    return f"coalesce({v}._source_id, 'studio:' + toString({v}._id))"


class GraphReader:
    def __init__(self, uri: str, user: str, password: str, database: str = "ontology"):
        self.driver = GraphDatabase.driver(uri, auth=(user, password))
        self.database = database

    def close(self) -> None:
        self.driver.close()

    def run(self, q: str, database: str | None = None, **params) -> list[dict]:
        with self.driver.session(database=database or self.database, default_access_mode=READ_ACCESS) as s:
            return [r.data() for r in s.run(q, params)]

    def models(self) -> list[str]:
        """이 프로젝트 그래프에 발행된 스키마 id 들"""
        return [r["sid"] for r in self.run("MATCH (m:_OntologyModel) RETURN m.schema_id AS sid")]

    def registry(self, schema_id: str) -> dict:
        def props(p):
            return {k: plain(v) for k, v in p.items() if k not in ("_id", "_type")}
        model = self.run("MATCH (m:_OntologyModel {schema_id: $sid}) RETURN properties(m) AS p", sid=schema_id)
        if not model:
            raise SystemExit("Error: 이 스키마는 Studio 에서 아직 발행되지 않았습니다 (먼저 발행하세요)")
        out = {"model": props(model[0]["p"]), "nodes": []}
        for r in self.run("MATCH (m:_OntologyModel {schema_id: $sid})-[r]->(x) "
                          "RETURN type(r) AS rel, labels(x)[0] AS label, properties(x) AS p ORDER BY rel, label", sid=schema_id):
            out["nodes"].append({"rel": r["rel"], "label": r["label"], "props": props(r["p"])})
        for r in self.run("MATCH (b:_OntologyBehavior {schema_id: $sid}) RETURN properties(b) AS p", sid=schema_id):
            out["nodes"].append({"rel": None, "label": "_OntologyBehavior", "props": props(r["p"])})
        return out

    def instances(self, cls: str):
        """(source_id, props, parent_source_id) 를 배치로 — 엔진·Studio 내부 속성은 뺀다."""
        skip = 0
        while True:
            rows = self.run(f"MATCH (n:_Entity:`{cls}`) RETURN {SID('n')} AS sid, n._parent_source_id AS parent, "
                            f"properties(n) AS p ORDER BY sid SKIP $skip LIMIT $lim", skip=skip, lim=BATCH)
            for r in rows:
                yield {"source_id": r["sid"], "props": {k: plain(v) for k, v in r["p"].items() if k not in INTERNAL_PROPS},
                       **({"parent_source_id": r["parent"]} if r["parent"] else {})}
            if len(rows) < BATCH:
                return
            skip += BATCH

    def edges(self, rel: str, a: str, b: str):
        skip = 0
        while True:
            rows = self.run(f"MATCH (x:_Entity:`{a}`)-[r:`{rel}`]->(y:_Entity:`{b}`) "
                            f"RETURN {SID('x')} AS f, {SID('y')} AS t, properties(r) AS p ORDER BY f, t SKIP $skip LIMIT $lim",
                            skip=skip, lim=BATCH)
            for r in rows:
                yield {"type": rel, "from": {"class": a, "source_id": r["f"]}, "to": {"class": b, "source_id": r["t"]},
                       "props": {k: plain(v) for k, v in r["p"].items() if k not in INTERNAL_PROPS}}
            if len(rows) < BATCH:
                return
            skip += BATCH

    def datasources(self, names: set[str]) -> list[dict]:
        """SHOW DATASOURCES 에서 쓰는 것만. 접속 비밀은 이름만(secret_params)."""
        if not names:
            return []
        out = []
        for r in self.run("SHOW DATASOURCES"):
            if r.get("name") in names:
                params = {k: plain(v) for k, v in r.items() if k not in ("name", "engine", "tables")}
                secret = [k for k in list(params) if any(s in k.lower() for s in ("password", "secret", "token"))]
                for k in secret:
                    params.pop(k)
                out.append({"name": r["name"], "engine": r.get("engine"), "parameters": params, "secret_params": secret or ["password"]})
        return out

    def virtual(self, graph: str) -> dict:
        nodes = [{k: plain(v) for k, v in r.items()} for r in self.run(f"SHOW VIRTUAL NODES IN {graph}")]
        try:
            rels = [{k: plain(v) for k, v in r.items()} for r in self.run(f"SHOW VIRTUAL RELATIONSHIPS IN {graph}")]
        except Exception:
            rels = []
        return {"graph": graph, "nodes": nodes, "relationships": rels}
