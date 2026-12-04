"""Platform 에서 받아오기 — 발행 체인에 Platform(이나 다른 곳)이 이은 단계를 이 프로젝트의 그래프에 합친다.

Studio 만 발행하던 체인(Supabase Storage ontologic-projects/<키>/…)에 이제 Ontologic Platform 도 「데이터만 바뀐」 단계를 잇는다 —
늘 떠 있는 서버가 날마다 법령 같은 자료를 갱신해 발행한다(Platform specs/012, manifest.origin.kind = "platform"). Studio 는 개인 PC 라
그동안 꺼져 있었을 수 있으므로, 다시 일하기 전에 그 단계들을 받아 와야 한다. 받지 않고 발행하면 이 PC 의 옛 값이 Platform 의 새 값을
덮는다(발행은 「지금 그래프」와 체인 머리의 차이를 올리기 때문이다) — 그래서 studio_publish.py 가 그런 발행을 막고 이쪽으로 보낸다.

받아오기 = 3방향 병합. 기준(B) = 이 PC 가 마지막으로 발행했거나 받아 온 상태(head.ogps), 원격(R) = Storage 체인의 머리 상태,
지금(L) = 이 프로젝트 그래프(발행 도구가 읽는 것과 같은 범위 — 발행된 온톨로지의 저장 클래스 노드와 그 사이의 관계).
노드·관계 하나마다:
    R = B          원격은 그대로 — 이 PC 의 것을 둔다(이 PC 에서 고친 것은 다음 발행 때 올라간다)
    L = R          이미 같다
    L = B          이 PC 는 그대로 — 원격 것으로 바꾼다(만들기·고치기·지우기)
    셋 다 다르다   충돌 — 묻는다: prefer=remote(Platform 것으로) | local(내 것을 두고 다음 발행 때 올린다)
기준이 없으면(이 PC 에서 처음, 또는 상태 파일을 잃음) B 를 비어 있는 것으로 본다: 원격에만 있는 것은 받고, 이 PC 에만 있는 것은 두고,
둘 다 있는데 다른 것은 충돌이다.

쓰기는 Bolt 로만(Studio 백엔드의 batch_ingest 와 같은 모양 — _source_id · created_at · updated_at, 트랜잭션 메타데이터 actor/source/reason).
정의(스키마·앱·Agent)는 받지 않는다: Platform 은 정의를 바꾸지 않는다. 다 쓴 뒤에만 기준을 원격 머리로 옮긴다 — 하나라도 쓰지 못하면
기준은 그대로라서, 고친 뒤 다시 받으면 남은 것만 쓴다.
"""

from __future__ import annotations

import json
from pathlib import Path

import ogp_publish.__main__ as cli
from ogp_bundle import INTERNAL_PROPS
from ogp_import import chain as ch

GRAPH = "ontology"
BATCH = 500
SHOW = 50  # 화면에 보낼 충돌·실패 수


class PullError(Exception):
    def __init__(self, code: str, message: str, **extra):
        super().__init__(message)
        self.code, self.message, self.extra = code, message, extra


# ── Storage 의 체인 ────────────────────────────────────────────────────

def remote_chain(base_url: str, token: str, key: str, cache: Path, on_download=None) -> list[tuple[dict, dict, dict]]:
    """Storage 의 체인을 받아(받은 것은 cache 에 둔다) 처음부터 다시 맞춘다 → [(manifest, 상태, 건드린 것)] 오래된 것부터. 없으면 []"""
    objects = cli.storage_chain(base_url, token, token, key)
    if not objects:
        return []
    cache.mkdir(parents=True, exist_ok=True, mode=0o700)
    by12 = {x["hash12"]: x for x in objects}

    def get(h12: str) -> Path | None:
        """해시 앞 12자리의 발행본 — 보관한 것이 있으면 그것, 없으면 받는다"""
        have = sorted(cache.glob(f"{h12}*.ogpp"))
        if have:
            return have[0]
        o = by12.get(h12)
        if not o:
            return None
        if on_download:
            on_download(o)
        tmp = cache / f".{h12}.tmp"
        tmp.write_bytes(cli._download(base_url, token, token, o["name"]))
        tmp.chmod(0o600)
        m, _ = ch.open_package(tmp)  # 무결성 — 깨진 것은 보관하지 않는다
        f = ch.chain_file(cache, m["hash"])
        tmp.replace(f)
        return f

    top = max(x["sequence"] for x in objects)
    head_obj = [x for x in objects if x["sequence"] == top][-1]
    head = ch.open_package(get(head_obj["hash12"]))
    need = ((head[0].get("chain") or {}).get("base") or {}).get("hash")
    while need:
        f = get(need.split(":")[1][:12])
        if not f:
            break  # full 뒤의 것만 있으면 거기서 멈춘다(ch.walk 가 delta 면 C2 로 알린다)
        need = ((ch.open_package(f)[0].get("chain") or {}).get("base") or {}).get("hash")
    return list(ch.replay(ch.walk(head, cache)))


def split(replayed: list, local: tuple[dict, dict] | None) -> tuple[dict | None, list]:
    """(기준 상태, 아직 받지 않은 단계들). 이 PC 의 머리가 체인에 없으면 기준 없이 전부."""
    if local:
        for i, (m, _, _) in enumerate(replayed):
            if m.get("hash") == local[0].get("hash"):
                return local[1], replayed[i + 1:]
    return None, list(replayed)


def from_platform(m: dict) -> bool:
    return (m.get("origin") or {}).get("kind") == "platform"


def step_info(m: dict, touched: dict) -> dict:
    c = m.get("chain") or {}
    o = m.get("origin") or {}
    return {"sequence": c.get("sequence"), "kind": c.get("kind"), "at": m.get("created_at"), "by": m.get("published_by") or "",
            "origin": o.get("kind") or "studio", **({"job": o.get("job_name")} if o.get("job_name") else {}),
            "classes": touched.get("classes") or [], "edge_groups": len(touched.get("edge_groups") or [])}


def remote_info(replayed: list, local: tuple[dict, dict] | None) -> dict:
    """화면용 — Storage 의 머리와 아직 받지 않은 단계. pull: 받아야 발행할 수 있는가(Platform 이 낸 단계가 있다)"""
    if not replayed:
        return {"head": None, "local": None, "behind": 0, "pull": False, "steps": []}
    base, unseen = split(replayed, local)
    hm = replayed[-1][0]
    return {"head": {"sequence": hm["chain"]["sequence"], "at": hm.get("created_at"), "by": hm.get("published_by") or "", "hash": hm.get("hash")},
            "local": (local[0].get("chain") or {}).get("sequence") if local else None,
            "known": base is not None,  # 이 PC 의 머리가 그 체인 위에 있는가
            "behind": len(unseen), "pull": any(from_platform(m) for m, _, _ in unseen),
            "steps": [step_info(m, t) for m, _, t in unseen][-SHOW:]}


# ── 병합 ───────────────────────────────────────────────────────────────

def _dicts(t: dict | None) -> list[dict]:
    t = t or {"columns": [], "rows": []}
    return [dict(zip(t["columns"], r)) for r in t["rows"]]


def local_scope(state: dict) -> tuple[set, set]:
    """이 프로젝트가 발행하는 범위 — (저장 클래스, (관계, 시작, 끝)). ogp_publish.package.build_state 가 그래프에서 읽는 것과 같다."""
    rows = json.loads(state["schema/rows.json"])
    bound = {b["class_name"] for b in _dicts(rows.get("class_datasource_bindings"))}
    classes = {c["class_name"] for c in _dicts(rows.get("schema_classes"))
               if (c.get("binding_kind") or "materialized") == "materialized" and c["class_name"] not in bound}
    rels = {(r["name"], r["from_class"], r["to_class"]) for r in _dicts(rows.get("schema_relationships"))
            if r["from_class"] in classes and r["to_class"] in classes}
    return classes, rels


def _index(state: dict | None) -> tuple[dict, dict]:
    """→ ({(클래스, source_id): {props, parent}}, {관계 키: props})"""
    if not state:
        return {}, {}
    inst, edges = ch.graph_index(state)
    nodes = {}
    for cls, by in inst.items():
        for sid, line in by.items():
            n = json.loads(line)
            nodes[(cls, sid)] = {"props": n.get("props") or {}, "parent": n.get("parent_source_id")}
    return nodes, {k: json.loads(x).get("props") or {} for k, x in edges.items()}


def merge(base: dict | None, remote: dict, local: dict, prefer: str | None) -> dict:
    """→ {ops: {…}, conflicts: […], kept: 이 PC 것을 둔 충돌 수, skipped_classes: […]}"""
    classes, rels = local_scope(local)
    bn, be = _index(base)
    rn, re_ = _index(remote)
    ln, le = _index(local)
    ops = {"create": [], "update": [], "delete": [], "link": [], "relink": [], "unlink": []}
    conflicts, kept, skipped = [], 0, set()

    for k in sorted(set(bn) | set(rn)):
        b, r, l = bn.get(k), rn.get(k), ln.get(k)
        if r == b or l == r:
            continue
        if k[0] not in classes:
            skipped.add(k[0])
            continue
        if l != b:
            conflicts.append({"kind": "node", "class": k[0], "id": k[1], "remote": "deleted" if r is None else "changed",
                              "local": "deleted" if l is None else "changed" if b is not None else "exists",
                              "name": ((l or r or {}).get("props") or {}).get("name") or ""})
            if prefer != "remote":
                kept += 1
                continue
        if r is None:
            ops["delete"].append({"class": k[0], "id": k[1]})
        elif l is None:
            ops["create"].append({"class": k[0], "id": k[1], "props": r["props"], "parent": r["parent"]})
        else:
            gone = {p: None for p in l["props"] if p not in r["props"] and p not in INTERNAL_PROPS}
            ops["update"].append({"class": k[0], "id": k[1], "props": {**r["props"], **gone}, "parent": r["parent"]})

    for k in sorted(set(be) | set(re_)):
        b, r, l = be.get(k), re_.get(k), le.get(k)
        if r == b or l == r:
            continue
        t, a, f, bcls, to = json.loads(k)
        if (t, a, bcls) not in rels:
            skipped.add(f"{a}-{t}->{bcls}")
            continue
        if l != b:
            conflicts.append({"kind": "edge", "type": t, "from": {"class": a, "id": f}, "to": {"class": bcls, "id": to},
                              "remote": "deleted" if r is None else "changed", "local": "deleted" if l is None else "changed" if b is not None else "exists"})
            if prefer != "remote":
                kept += 1
                continue
        e = {"type": t, "from_class": a, "from": f, "to_class": bcls, "to": to}
        if r is None:
            ops["unlink"].append(e)
        elif l is None:
            ops["link"].append({**e, "props": r})
        else:
            ops["relink"].append({**e, "props": {**r, **{p: None for p in l if p not in r and p not in INTERNAL_PROPS}}})
    return {"ops": ops, "conflicts": conflicts, "kept": kept, "skipped": sorted(skipped)}


# ── 그래프에 쓰기 (Bolt) ────────────────────────────────────────────────

def _is_internal(sid: str) -> bool:
    """_source_id 가 없는 노드의 발행 키(studio:<내부 id> — ogp_export.graph_reader.SID)"""
    return sid.startswith("studio:")


def _node_match(var: str, cls: str, ref: str, internal: bool) -> str:
    """노드 하나를 발행 키로 찾는 MATCH — 보통은 _source_id 로(색인), studio:<id> 는 발행 도구와 같은 식으로"""
    if not internal:
        return f"MATCH ({var}:_Entity:`{cls}` {{_source_id: {ref}}})"
    return f"MATCH ({var}:_Entity:`{cls}`) WHERE coalesce({var}._source_id, 'studio:' + toString({var}._id)) = {ref}"


def write(driver, ops: dict, meta: dict, on_progress=None) -> tuple[dict, list[dict]]:
    """→ (쓴 수, 쓰지 못한 것 [{op, class|type, id, error}]). 묶음이 실패하면 그 묶음을 하나씩 다시 써서 안 되는 것만 가린다."""
    done = {k: 0 for k in ops}
    failed: list[dict] = []

    def run(q: str, rows: list[dict]) -> None:
        with driver.session(database=GRAPH) as s:
            with s.begin_transaction(metadata=meta) as tx:
                tx.run(q, rows=rows).consume()
                tx.commit()

    def batch(op: str, q: str, rows: list[dict], label) -> None:
        for i in range(0, len(rows), BATCH):
            part = rows[i:i + BATCH]
            try:
                run(q, part)
                done[op] += len(part)
            except Exception:  # 하나씩 — 유일 제약에 걸리는 노드 하나가 묶음 전체를 막지 않게
                for r in part:
                    try:
                        run(q, [r])
                        done[op] += 1
                    except Exception as e:
                        failed.append({"op": op, **label(r), "error": str(e)[:300]})
            if on_progress:
                on_progress(op, done[op])

    def by(rows: list[dict], key) -> dict:
        out: dict = {}
        for r in rows:
            out.setdefault(key(r), []).append(r)
        return out

    node_label = lambda r: {"class": r["class"], "id": r["sid"]}  # noqa: E731
    edge_label = lambda r: {"type": r["type"], "id": f"{r['f']} → {r['t']}"}  # noqa: E731
    stamp = "n.updated_at = datetime()"

    for cls, rows in by(ops["create"], lambda o: o["class"]).items():
        rows = [{"class": cls, "sid": o["id"], "p": {**o["props"], "_source_id": o["id"], **({"_parent_source_id": o["parent"]} if o["parent"] else {})}}
                for o in rows]
        batch("create", f"UNWIND $rows AS r CREATE (n:_Entity:`{cls}`) SET n += r.p, n.created_at = datetime(), {stamp}", rows, node_label)
    for (cls, internal), rows in by(ops["update"], lambda o: (o["class"], _is_internal(o["id"]))).items():
        rows = [{"class": cls, "sid": o["id"], "p": {**o["props"], "_parent_source_id": o["parent"] or None}} for o in rows]
        batch("update", f"UNWIND $rows AS r {_node_match('n', cls, 'r.sid', internal)} SET n += r.p, {stamp}", rows, node_label)

    def edges(op: str, items: list[dict], tail: str) -> None:
        for (t, a, b, ia, ib), rows in by(items, lambda o: (o["type"], o["from_class"], o["to_class"], _is_internal(o["from"]), _is_internal(o["to"]))).items():
            rows = [{"type": t, "f": o["from"], "t": o["to"], "p": o.get("props") or {}} for o in rows]
            if op == "link":
                q = f"UNWIND $rows AS r {_node_match('x', a, 'r.f', ia)} {_node_match('y', b, 'r.t', ib)} CREATE (x)-[e:`{t}`]->(y) {tail}"
            elif not ia and not ib:
                q = f"UNWIND $rows AS r MATCH (x:_Entity:`{a}` {{_source_id: r.f}})-[e:`{t}`]->(y:_Entity:`{b}` {{_source_id: r.t}}) {tail}"
            else:
                q = (f"UNWIND $rows AS r MATCH (x:_Entity:`{a}`)-[e:`{t}`]->(y:_Entity:`{b}`) "
                     f"WHERE coalesce(x._source_id, 'studio:' + toString(x._id)) = r.f AND coalesce(y._source_id, 'studio:' + toString(y._id)) = r.t {tail}")
            batch(op, q, rows, edge_label)

    edges("link", ops["link"], "SET e += r.p, e.created_at = datetime(), e.updated_at = datetime()")
    edges("relink", ops["relink"], "SET e += r.p, e.updated_at = datetime()")
    edges("unlink", ops["unlink"], "DELETE e")
    for (cls, internal), rows in by(ops["delete"], lambda o: (o["class"], _is_internal(o["id"]))).items():
        rows = [{"class": cls, "sid": o["id"]} for o in rows]
        batch("delete", f"UNWIND $rows AS r {_node_match('n', cls, 'r.sid', internal)} DETACH DELETE n", rows, node_label)
    return done, failed


# ── 받아오기 ───────────────────────────────────────────────────────────

def pull(a, token: str, emit, build_state) -> dict:
    """a: studio_publish 의 인자(studio_data · project · state_dir · key · exclude · supabase_url · prefer), build_state: 지금 그래프를 읽는 함수"""
    from neo4j import GraphDatabase
    from ogp_export.studio_source import StudioProject

    sdir = cli.state_dir(a, a.key)
    local = cli.local_base(sdir)
    emit({"stage": "chain"})
    replayed = remote_chain(a.supabase_url.rstrip("/"), token, a.key, sdir / "chain",
                            on_download=lambda o: emit({"stage": "download", "sequence": o["sequence"]}))
    if not replayed:
        raise PullError("nothing", "Storage 에 이 프로젝트 키의 발행본이 없습니다 — 받아올 것이 없습니다.")
    base, unseen = split(replayed, local)
    head_m, head_state, _ = replayed[-1]
    info = remote_info(replayed, local)
    if not unseen:
        return {"unchanged": True, "head": info["head"], "message": "이미 최신입니다 — 받아올 것이 없습니다."}

    emit({"stage": "read"})
    state, _meta = build_state(Path(a.studio_data), a.project, exclude=a.exclude, key=a.key)
    emit({"stage": "merge"})
    m = merge(base, head_state, state, a.prefer)
    if m["conflicts"] and a.prefer not in ("remote", "local"):
        raise PullError("conflicts", f"Platform 과 이 PC 가 같은 것을 다르게 고쳤습니다({len(m['conflicts'])}건) — 어느 쪽을 둘지 고르세요.",
                        conflicts=m["conflicts"][:SHOW], count=len(m["conflicts"]), steps=info["steps"], no_base=base is None)

    n = sum(len(v) for v in m["ops"].values())
    done, failed = {k: 0 for k in m["ops"]}, []
    if n:
        emit({"stage": "write", "total": n})
        uri, user, pw = StudioProject(Path(a.studio_data), a.project).bolt
        driver = GraphDatabase.driver(uri, auth=(user, pw))
        try:
            seqs = [x[0]["chain"]["sequence"] for x in unseen]
            meta = {"actor": "platform-pull", "source": f"platform-publish:s{seqs[0]}" + (f"-s{seqs[-1]}" if len(seqs) > 1 else ""),
                    "reason": "Platform 에서 받아오기"}
            done, failed = write(driver, m["ops"], meta, on_progress=lambda op, c: emit({"stage": "write", "op": op, "count": c, "total": n}))
        finally:
            driver.close()
    out = {"head": info["head"], "steps": info["steps"], "applied": done, "conflicts": len(m["conflicts"]),
           "kept_local": m["kept"], "prefer": a.prefer if m["conflicts"] else None, "skipped": m["skipped"], "no_base": base is None}
    if failed:
        # 기준을 옮기지 않는다 — 옮기면 다음 발행이 쓰지 못한 것을 「이 PC 에서 지운 것」으로 올린다
        raise PullError("write_failed", f"받아온 것 가운데 {len(failed)}건을 그래프에 쓰지 못했습니다 — 원인을 고친 뒤 다시 받아오세요(쓴 것은 다시 쓰지 않습니다).",
                        failed=failed[:SHOW], count=len(failed), **out)
    cli.save_local(sdir, head_m, head_state)
    return out
