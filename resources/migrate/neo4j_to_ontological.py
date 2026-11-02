"""Copy Ontology Studio's ontologies out of a Neo4j into Ontological Studio's graph.

    runtime/studio/python/bin/python3 resources/migrate/neo4j_to_ontological.py \
        --source bolt://127.0.0.1:7687 --source-user neo4j --source-password … [--dry-run]

What moves: the ontology layer (_OntologyModel / _OntologyClass / _OntologyRelationship and the
edges between them) and every _Entity node with the edges among them — properties as they are,
temporal values as ISO text (the form Ontological Studio's own writes take).

What stays: the data catalog (DataSource / Schema / Table / Column). Here the catalog is the
built-in data fabric; a source is registered there (datasource tab) rather than copied.

Run once. A model whose schema_id is already in the target is refused, so a second run stops
before writing anything. The target is the running app's graph (ports.json, secrets.json in the
data folder).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import defaultdict
from pathlib import Path

import neo4j

CATALOG = {"DataSource", "Schema", "Table", "Column"}
NODE_BATCH = 200
REL_BATCH = 500


def plain(value):
    if isinstance(value, list):
        return [plain(v) for v in value]
    if hasattr(value, "iso_format"):  # neo4j.time.DateTime / Date / Time / Duration
        return value.iso_format()
    return value


def label_ok(label: str) -> bool:
    return label.replace("_", "a").isalnum() and not label[0].isdigit()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", default="bolt://127.0.0.1:7687")
    ap.add_argument("--source-user", default="neo4j")
    ap.add_argument("--source-password", default=os.environ.get("SOURCE_NEO4J_PASSWORD", ""))
    ap.add_argument("--source-database", default="neo4j")
    ap.add_argument("--data", default=os.environ.get("ONTOLOGICAL_STUDIO_USER_DATA",
                                                     str(Path.home() / ".local/share/ontological-studio")))
    ap.add_argument("--graph", default="ontology")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    data = Path(args.data)
    ports = json.loads((data / "ports.json").read_text())
    secret = json.loads((data / "secrets.json").read_text())["pgPassword"]

    src = neo4j.GraphDatabase.driver(args.source, auth=(args.source_user, args.source_password))
    dst = neo4j.GraphDatabase.driver(f"bolt://127.0.0.1:{ports['bolt']}", auth=("og", secret))

    # ── read the source ──
    with src.session(database=args.source_database, default_access_mode=neo4j.READ_ACCESS) as s:
        nodes = [
            (r["k"], sorted(r["l"], key=lambda l: (not l.startswith("_"), l)), {k: plain(v) for k, v in r["p"].items()})
            for r in s.run("MATCH (n) RETURN elementId(n) AS k, labels(n) AS l, properties(n) AS p")
            if not CATALOG & set(r["l"])
        ]
        keep = {k for k, _, _ in nodes}
        rels = [
            (r["t"], r["a"], r["b"], {k: plain(v) for k, v in r["p"].items()})
            for r in s.run("MATCH (a)-[x]->(b) RETURN type(x) AS t, elementId(a) AS a, elementId(b) AS b, properties(x) AS p")
            if r["a"] in keep and r["b"] in keep
        ]
    models = [p for _, l, p in nodes if "_OntologyModel" in l]
    print(f"source: {len(nodes)} nodes, {len(rels)} relationships, models: {', '.join(m.get('name', '?') for m in models)}")

    # `_Entity` first, as Studio writes it: Ontological places a type under the labels that
    # follow it, and `_Entity` is abstract (no table of its own).
    by_labels: dict[tuple, list] = defaultdict(list)
    for k, labels, props in nodes:
        bad = [l for l in labels if not label_ok(l)]
        if bad:
            print(f"label not usable as an identifier: {bad}", file=sys.stderr)
            return 2
        by_labels[tuple(labels)].append({"k": k, "p": props})
    by_type: dict[str, list] = defaultdict(list)
    for t, a, b, props in rels:
        if not label_ok(t):
            print(f"relationship type not usable as an identifier: {t}", file=sys.stderr)
            return 2
        by_type[t].append((a, b, props))
    for labels, rows in sorted(by_labels.items(), key=lambda x: -len(x[1])):
        print(f"  :{':'.join(labels):40s} {len(rows)}")
    for t, rows in sorted(by_type.items(), key=lambda x: -len(x[1])):
        print(f"  -[:{t}]-> {len(rows)}")

    with dst.session(database=args.graph) as s:
        have = {r["id"] for r in s.run("MATCH (m:_OntologyModel) RETURN m.schema_id AS id")}
        clash = [m.get("name") for m in models if m.get("schema_id") in have]
        if clash:
            print(f"already in '{args.graph}': {clash} — nothing written", file=sys.stderr)
            return 1
        if args.dry_run:
            print("dry run — nothing written")
            return 0

        # ── write: nodes, keeping old key → new id ──
        new_id: dict[str, int] = {}
        for labels, rows in by_labels.items():
            q = f"UNWIND $rows AS r CREATE (n:{':'.join(labels)}) SET n = r.p RETURN r.k AS k, id(n) AS id"
            for i in range(0, len(rows), NODE_BATCH):
                for r in s.run(q, rows=rows[i:i + NODE_BATCH]):
                    new_id[r["k"]] = r["id"]
        print(f"nodes written: {len(new_id)}")

        # ── write: relationships between the new ids ──
        written = 0
        for t, items in by_type.items():
            q = (f"UNWIND $rows AS r MATCH (a) WHERE id(a) = toInteger(r.a) MATCH (b) WHERE id(b) = toInteger(r.b) "
                 f"CREATE (a)-[x:{t}]->(b) SET x = r.p RETURN count(*) AS c")
            rows = [{"a": new_id[a], "b": new_id[b], "p": p} for a, b, p in items]
            for i in range(0, len(rows), REL_BATCH):
                written += s.run(q, rows=rows[i:i + REL_BATCH]).single()["c"]
        print(f"relationships written: {written}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
