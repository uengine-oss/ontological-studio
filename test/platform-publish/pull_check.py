"""Platform 에서 받아오기(resources/platform-publish/studio_pull.py) — 엔진·Storage 없이 도는 검사.
체인(Studio s1 → Platform s2·s3)을 메모리에 만들고, 아직 받지 않은 단계 가리기 · 3방향 병합 · 발행 막기를 본다.
쓰기(Bolt)는 받은 문장과 묶음만 본다(가짜 드라이버) — 실제 엔진에 쓰는 것은 앱에서 확인한다.
끝에 "N/N passed" 한 줄."""

import json
import sys
import tempfile
from pathlib import Path

import ogp_publish.__main__ as cli
import studio_pull as sp
from ogp_bundle import dumps
from ogp_import import chain as ch
from ogp_publish.package import make_package

ROWS = {
    "ontology_schemas": {"columns": ["id", "name"], "rows": [["s1", "법령"]]},
    "schema_classes": {"columns": ["schema_id", "class_name", "binding_kind"], "rows": [["s1", "Law", "materialized"], ["s1", "Article", "materialized"], ["s1", "Ticket", "materialized"]]},
    "schema_relationships": {"columns": ["schema_id", "name", "from_class", "to_class"], "rows": [["s1", "CONTAINS", "Law", "Article"], ["s1", "AT", "Ticket", "Law"]]},
    "class_datasource_bindings": {"columns": ["schema_id", "class_name"], "rows": [["s1", "Ticket"]]},
}
META = {"format": ch.FORMAT, "project": {"key": "law", "name": "법령"}, "ontologies": [{"schema_id": "s1", "name": "법령"}], "excluded": [], "counts": {}}


def node(sid, parent=None, **p):
    return json.dumps({"source_id": sid, "props": p, **({"parent_source_id": parent} if parent else {})}, ensure_ascii=False)


def edge(f, t, **p):
    return json.dumps({"type": "CONTAINS", "from": {"class": "Law", "source_id": f}, "to": {"class": "Article", "source_id": t}, "props": p}, ensure_ascii=False)


def state(articles, edges, laws=(node("L1", name="위험물안전관리법"),)):
    s = {"schema/rows.json": dumps(ROWS), "agents/agents.json": dumps([])}
    if laws:
        s["graph/instances/Law.jsonl"] = ("\n".join(laws) + "\n").encode()
    if articles:
        s["graph/instances/Article.jsonl"] = ("\n".join(articles) + "\n").encode()
    if edges:
        s["graph/edges.jsonl"] = ("\n".join(edges) + "\n").encode()
    return ch.normalize(s)


S1 = state([node("a1", "L1", name="제1조", content="옛"), node("a2", "L1", name="제2조", content="정의"), node("a3", "L1", name="제3조", content="삭제될 조")],
           [edge("L1", "a1"), edge("L1", "a2"), edge("L1", "a3")])
# Platform 이 낸 것: a1 개정, a3 삭제(관계도), a4 신설
S2 = state([node("a1", "L1", content="새", name="제1조"), node("a2", "L1", name="제2조", content="정의"), node("a4", "L1", name="제4조", content="신설")],
           [edge("L1", "a1"), edge("L1", "a2"), edge("L1", "a4")])
S3 = state([node("a1", "L1", content="새", name="제1조"), node("a2", "L1", name="제2조", content="정의(개정)"), node("a4", "L1", name="제4조", content="신설")],
           [edge("L1", "a1"), edge("L1", "a2"), edge("L1", "a4", unit="제1항")])

results = []


def check(name, cond, detail=""):
    results.append(bool(cond))
    print(("ok   " if cond else "FAIL ") + name + (f" — {detail}" if detail and not cond else ""))


def build_chain(dir_: Path):
    """→ [(manifest, 상태)] s1(Studio) · s2 · s3(Platform)"""
    out, base = [], None
    for i, (s, origin) in enumerate([(S1, None), (S2, {"kind": "platform", "job_name": "법령 개정 반영"}), (S3, {"kind": "platform", "job_name": "법령 개정 반영"})], 1):
        meta = {**META, "created_at": f"2026-11-2{i}T00:00:00+00:00", "published_by": "platform:법령 개정 반영" if origin else "me", **({"origin": origin} if origin else {})}
        data, m = make_package(s, meta, base)
        ch.chain_file(dir_, m["hash"]).write_bytes(data)
        out.append((m, s))
        base = (m, s)
    return out


class FakeDriver:
    """받은 문장을 모은다. fail 에 든 sid 가 있는 묶음은 실패한다(유일 제약 같은 것)."""

    def __init__(self, fail=()):
        self.calls, self.fail = [], set(fail)

    def session(self, database=None):
        d = self

        class Tx:
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def run(self, q, rows):
                if any(r.get("sid") in d.fail for r in rows):
                    raise RuntimeError("duplicate key value violates unique constraint")
                d.calls.append((q, rows, self.meta))
                return self
            def consume(self): pass
            def commit(self): pass

        class S:
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def begin_transaction(self, metadata=None):
                t = Tx(); t.meta = metadata; return t

        return S()


with tempfile.TemporaryDirectory() as td:
    store = Path(td) / "storage"; store.mkdir()
    chain = build_chain(store)
    objects = [{"name": f"law/x-s{m['chain']['sequence']:06d}-{m['chain']['kind'][0]}-{m['hash'].split(':')[1][:12]}.ogpp",
                "sequence": m["chain"]["sequence"], "kind": m["chain"]["kind"][0], "hash12": m["hash"].split(":")[1][:12]} for m, _ in chain]
    downloads = []
    listed = list(objects)  # Storage 에 지금 있는 것
    cli.storage_chain = lambda *a: listed
    def _download(base_url, apikey, token, name):
        downloads.append(name)
        h12 = name.rsplit("-", 1)[1][:12]
        return next(store.glob(f"{h12}*.ogpp")).read_bytes()
    cli._download = _download

    cache = Path(td) / "cache"
    replayed = sp.remote_chain("http://x", "t", "law", cache)
    check("체인을 받아 처음부터 다시 맞춘다", [m["chain"]["sequence"] for m, _, _ in replayed] == [1, 2, 3] and replayed[-1][1] == S3 and len(downloads) == 3)
    sp.remote_chain("http://x", "t", "law", cache)
    check("받은 발행본은 보관해 다시 받지 않는다", len(downloads) == 3)

    local = (chain[0][0], S1)  # 이 PC 는 s1 까지 발행했다
    info = sp.remote_info(replayed, local)
    check("아직 받지 않은 단계 — Platform 이 낸 것이면 받아야 한다", info["behind"] == 2 and info["pull"] and info["local"] == 1 and info["head"]["sequence"] == 3
          and [s["origin"] for s in info["steps"]] == ["platform", "platform"] and info["steps"][0]["job"] == "법령 개정 반영", json.dumps(info, ensure_ascii=False))
    info = sp.remote_info(replayed, (chain[2][0], S3))
    check("머리까지 받았으면 받을 것이 없다", info["behind"] == 0 and not info["pull"])
    check("이 PC 의 머리가 체인에 없으면 기준 없이 전부", sp.split(replayed, ({"hash": "sha256:zz"}, S1))[0] is None and sp.remote_info(replayed, None)["behind"] == 3)
    check("Studio 만 낸 단계는 받지 않아도 발행할 수 있다(예전 동작)", not sp.remote_info(replayed[:1], None)["pull"])

    # ── 병합 ──
    m = sp.merge(S1, S3, S1, None)
    ops = m["ops"]
    check("이 PC 가 그대로면 원격 것으로 — 만들기·고치기·지우기", not m["conflicts"]
          and [o["id"] for o in ops["create"]] == ["a4"] and sorted(o["id"] for o in ops["update"]) == ["a1", "a2"] and [o["id"] for o in ops["delete"]] == ["a3"]
          and [(o["from"], o["to"]) for o in ops["link"]] == [("L1", "a4")] and [(o["from"], o["to"]) for o in ops["unlink"]] == [("L1", "a3")], json.dumps(m, ensure_ascii=False))
    check("만드는 노드는 부모·속성을 그대로", ops["create"][0] == {"class": "Article", "id": "a4", "props": {"content": "신설", "name": "제4조"}, "parent": "L1"})

    # 이 PC 에서만 고친 것(a2 메모 추가, 새 노드 a9)은 그대로 두고 다음 발행 때 올라간다
    mine = state([node("a1", "L1", name="제1조", content="옛"), node("a2", "L1", name="제2조", content="정의"), node("a3", "L1", name="제3조", content="삭제될 조"),
                  node("a9", "L1", name="제9조", content="내가 만든 것")], [edge("L1", "a1"), edge("L1", "a2"), edge("L1", "a3"), edge("L1", "a9")])
    m = sp.merge(S1, S2, mine, None)
    check("이 PC 에서만 만든 것은 건드리지 않는다", not m["conflicts"] and "a9" not in json.dumps(m["ops"]) and [o["id"] for o in m["ops"]["delete"]] == ["a3"])

    # 충돌: 양쪽이 a1 을 다르게 고쳤고, Platform 이 지운 a3 을 이 PC 가 고쳤다
    mine = state([node("a1", "L1", name="제1조", content="내가 고침", memo="x"), node("a2", "L1", name="제2조", content="정의"), node("a3", "L1", name="제3조", content="내가 고친 조")],
                 [edge("L1", "a1"), edge("L1", "a2"), edge("L1", "a3")])
    m = sp.merge(S1, S2, mine, None)
    check("충돌을 가린다", [(c["id"], c["remote"], c["local"]) for c in m["conflicts"] if c["kind"] == "node"] == [("a1", "changed", "changed"), ("a3", "deleted", "changed")]
          and m["kept"] == 2 and [o["id"] for o in m["ops"]["update"]] == [] and [o["id"] for o in m["ops"]["delete"]] == [], json.dumps(m, ensure_ascii=False))
    check("그래도 충돌이 아닌 것은 받는다 — 관계 삭제는 그 끝 노드를 둔다고 해서 남기지 않는다", [o["id"] for o in m["ops"]["create"]] == ["a4"] and [(o["from"], o["to"]) for o in m["ops"]["unlink"]] == [("L1", "a3")])
    m = sp.merge(S1, S2, mine, "remote")
    up = m["ops"]["update"][0]
    check("Platform 것으로 — 이 PC 에만 있던 속성은 지운다", up["id"] == "a1" and up["props"] == {"content": "새", "name": "제1조", "memo": None} and [o["id"] for o in m["ops"]["delete"]] == ["a3"] and m["kept"] == 0)
    m = sp.merge(S1, S2, mine, "local")
    check("내 것을 둔다 — 충돌한 것은 쓰지 않는다", m["kept"] == 2 and not m["ops"]["update"] and not m["ops"]["delete"] and len(m["conflicts"]) == 2)

    # 양쪽이 같게 고쳤으면 충돌이 아니다
    check("양쪽이 같게 고친 것은 그냥 둔다", not any(sp.merge(S1, S2, S2, None)["ops"].values()) and not sp.merge(S1, S2, S2, None)["conflicts"])

    # 기준이 없을 때(이 PC 에서 처음): 원격에만 있는 것은 받고, 이 PC 에만 있는 것은 두고, 다른 것은 충돌
    mine = state([node("a1", "L1", name="제1조", content="옛"), node("a9", "L1", name="제9조")], [edge("L1", "a1")])
    m = sp.merge(None, S2, mine, None)
    check("기준 없이", sorted(o["id"] for o in m["ops"]["create"]) == ["a2", "a4"] and [c["id"] for c in m["conflicts"]] == ["a1"] and m["conflicts"][0]["local"] == "exists"
          and not m["ops"]["delete"], json.dumps(m, ensure_ascii=False))

    # 이 프로젝트가 발행하지 않는 클래스(원천 연결)의 것은 받지 않는다
    theirs = dict(S2); theirs["graph/instances/Ticket.jsonl"] = (node("t1", title="x") + "\n").encode()
    m = sp.merge(S1, ch.normalize(theirs), S1, None)
    check("발행 범위 밖의 클래스는 건너뛴다", m["skipped"] == ["Ticket"] and "t1" not in json.dumps(m["ops"]))

    # ── 쓰기 ──
    m = sp.merge(S1, S3, S1, None)
    d = FakeDriver()
    done, failed = sp.write(d, m["ops"], {"actor": "platform-pull", "source": "platform-publish:s2-s3", "reason": "x"})
    qs = [q for q, _, _ in d.calls]
    check("쓴 수", done == {"create": 1, "update": 2, "delete": 1, "link": 1, "relink": 0, "unlink": 1} and not failed, json.dumps(done))
    check("노드는 _source_id · created_at · updated_at 과 함께(Studio 가 쓰는 모양)", any("CREATE (n:_Entity:`Article`) SET n += r.p, n.created_at = datetime(), n.updated_at = datetime()" in q for q in qs)
          and d.calls[0][1][0]["p"] == {"content": "신설", "name": "제4조", "_source_id": "a4", "_parent_source_id": "L1"})
    check("순서 — 노드를 쓰고, 관계를 쓰고, 마지막에 노드를 지운다", "DETACH DELETE" in qs[-1] and qs.index(next(q for q in qs if "CREATE (x)-[e:`CONTAINS`]->(y)" in q)) > 0)
    check("트랜잭션 메타데이터", all(meta["actor"] == "platform-pull" and meta["source"] == "platform-publish:s2-s3" for _, _, meta in d.calls))
    d = FakeDriver(fail={"a4"})
    done, failed = sp.write(d, m["ops"], {})
    check("쓰지 못한 것만 가린다", done["create"] == 0 and done["update"] == 2 and [(f["op"], f["id"]) for f in failed] == [("create", "a4")] and "unique" in failed[0]["error"])
    # _source_id 가 없는 노드(발행 키 studio:<내부 id>)는 발행 도구와 같은 식으로 찾는다
    d = FakeDriver()
    sp.write(d, {"create": [], "update": [{"class": "Law", "id": "studio:42", "props": {"name": "x"}, "parent": None}], "delete": [], "link": [], "relink": [], "unlink": []}, {})
    check("studio:<id> 노드", "coalesce(n._source_id, 'studio:' + toString(n._id)) = r.sid" in d.calls[0][0])

    # ── 발행 막기 (studio_publish.hook 의 storage_base) ──
    import argparse
    import studio_publish
    a = argparse.Namespace(key="law", state_dir=str(Path(td) / "state"), studio_data=td, project="default")
    orig_called = []
    cli.storage_base = lambda *x: orig_called.append(1) or "base"
    studio_publish.hook(a)
    try:
        cli.storage_base("http://x", "t", "t", objects, local)
        check("받지 않은 Platform 단계가 있으면 발행하지 않는다", False)
    except studio_publish.Fail as e:
        check("받지 않은 Platform 단계가 있으면 발행하지 않는다", e.code == "behind" and "s2, s3" in e.message and e.extra["remote"]["behind"] == 2 and not orig_called, e.message)
    check("머리까지 받았으면 그대로 발행한다", cli.storage_base("http://x", "t", "t", objects, (chain[2][0], S3)) == "base")
    listed[:] = objects[:1]
    check("Studio 만 낸 단계면 예전처럼(상태만 다시 맞춘다)", cli.storage_base("http://x", "t", "t", objects[:1], None) == "base")

print(f"{sum(results)}/{len(results)} passed")
sys.exit(0 if all(results) else 1)
