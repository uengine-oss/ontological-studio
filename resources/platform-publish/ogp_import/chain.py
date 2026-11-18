"""ogp-project/3 발행 체인 — 처음은 전체(full), 다음부터는 바뀐 것만(delta). specs/005.

상태(state) = 전체 발행본의 파일 묶음 {경로: 바이트}. delta 는 정의 파일을 파일 단위로, 그래프 노드·관계를 줄(레코드) 단위로 담는다.
다시 맞춘 상태가 전체 발행과 같은 바이트가 되도록 그래프 줄은 정규화한다(인스턴스는 source_id 순, 관계는 키 순).
"""

from __future__ import annotations

import io
import json
import posixpath
import zipfile
from pathlib import Path

from ogp_bundle import UNZIP_MAX, canonical_hash, dumps, sha256
from ogp_import.validate import BundleError

FORMAT = "ogp-project/3"
INST = "graph/instances/"
EDGES = "graph/edges.jsonl"
D_INST = "delta/instances/"
D_EDGES = "delta/edges.jsonl"
D_REMOVED = "delta/removed.json"
# 패키지 해시(패키지의 정체성 — 보관소 파일 이름·base.hash·data_chain·V7·Storage 이름의 12자리) 규칙. 2026-11-17 부터 발행본은
# manifest.hash_rule = HASH_RULE: hash 를 뺀 manifest 전체(files 목록 + chain 위치·state_hash + created_at + project …)의 canonical sha256.
# hash_rule 이 없으면 예전 규칙(files 목록만) — 그 전에 발행된 패키지·발행 도구의 로컬 상태 파일. 예전 규칙은 같은 파일을 담은
# 두 delta(값을 바꿨다 되돌리기)나 바뀐 것 없는 --full 이 같은 해시가 되어 체인이 막혔다.
HASH_RULE = "manifest/1"


def _lines(d: bytes) -> list[str]:
    return [x for x in d.decode("utf-8").splitlines() if x.strip()]


def _jsonl(lines) -> bytes:
    return ("\n".join(lines) + "\n").encode("utf-8")


def edge_key(e: dict) -> str:
    return json.dumps([e["type"], e["from"]["class"], str(e["from"]["source_id"]), e["to"]["class"], str(e["to"]["source_id"])],
                      ensure_ascii=False, separators=(",", ":"))


def graph_index(files: dict) -> tuple[dict, dict]:
    """→ ({클래스: {source_id: 줄}}, {관계 키: 줄})"""
    inst = {}
    for p, d in files.items():
        if p.startswith(INST) and p.endswith(".jsonl"):
            inst[p[len(INST):-len(".jsonl")]] = {str(json.loads(x)["source_id"]): x for x in _lines(d)}
    edges = {edge_key(json.loads(x)): x for x in _lines(files[EDGES])} if EDGES in files else {}
    return inst, edges


def _put_graph(files: dict, inst: dict, edges: dict, classes=None) -> None:
    """정규화한 그래프 파일을 files 에 다시 쓴다 (classes 가 있으면 그 클래스만)"""
    for cls in (classes if classes is not None else list(inst)):
        nodes = inst.get(cls) or {}
        p = f"{INST}{cls}.jsonl"
        if nodes:
            files[p] = _jsonl(nodes[k] for k in sorted(nodes))
        else:
            files.pop(p, None)
    if edges:
        files[EDGES] = _jsonl(edges[k] for k in sorted(edges))
    else:
        files.pop(EDGES, None)


def normalize(files: dict) -> dict:
    """그래프 줄 순서를 정규화한 사본"""
    out = dict(files)
    inst, edges = graph_index(files)
    _put_graph(out, inst, edges)
    return out


def hashes(files: dict) -> dict:
    return {p: sha256(d) for p, d in sorted(files.items())}


def package_hash(manifest: dict) -> str:
    """manifest 가 말하는 규칙으로 계산한 패키지 해시. 두 규칙 모두 files 목록을 덮으므로 파일 내용 무결성은 같게 지켜진다."""
    rule = manifest.get("hash_rule")
    if rule is None:  # 예전 규칙
        return canonical_hash(manifest.get("files") or {})
    if rule == HASH_RULE:
        return canonical_hash({k: v for k, v in manifest.items() if k != "hash"})
    raise BundleError("P2", "이 Platform 이 모르는 패키지 해시 규칙입니다", rule)


def make_delta(base: dict, new: dict) -> tuple[dict, list, dict]:
    """(delta 파일들, 지운 정의 파일, 건드린 것 {classes, edge_groups}). base·new 는 정규화된 상태."""
    out: dict = {}
    for p, d in new.items():
        if not p.startswith("graph/") and base.get(p) != d:
            out[p] = d
    removed_files = sorted(p for p in base if not p.startswith("graph/") and p not in new)
    bi, be = graph_index(base)
    ni, ne = graph_index(new)
    removed = {"instances": {}, "edges": []}
    touched_classes, groups = set(), set()
    for cls in sorted(set(bi) | set(ni)):
        b, n = bi.get(cls, {}), ni.get(cls, {})
        up = [n[k] for k in sorted(n) if b.get(k) != n[k]]
        gone = sorted(k for k in b if k not in n)
        if up:
            out[f"{D_INST}{cls}.jsonl"] = _jsonl(up)
        if gone:
            removed["instances"][cls] = gone
        if up or gone:
            touched_classes.add(cls)
    up = [ne[k] for k in sorted(ne) if be.get(k) != ne[k]]
    gone = [k for k in sorted(be) if k not in ne]
    if up:
        out[D_EDGES] = _jsonl(up)
    if gone:
        removed["edges"] = [json.loads(k) for k in gone]
    for k in [*(edge_key(json.loads(x)) for x in up), *gone]:
        t, a, _, b, _ = json.loads(k)
        groups.add((t, a, b))
    if removed["instances"] or removed["edges"]:
        out[D_REMOVED] = dumps(removed)
    return out, removed_files, {"classes": sorted(touched_classes), "edge_groups": sorted(groups)}


def apply_delta(base: dict, delta: dict, removed_files: list) -> tuple[dict, dict]:
    """→ (새 상태, 건드린 것). base 는 정규화된 상태."""
    state = {p: d for p, d in base.items() if p not in set(removed_files)}
    for p, d in delta.items():
        if not p.startswith("delta/"):
            state[p] = d
    inst, edges = graph_index(base)
    touched, groups = set(), set()
    for p, d in delta.items():
        if p.startswith(D_INST) and p.endswith(".jsonl"):
            cls = p[len(D_INST):-len(".jsonl")]
            nodes = inst.setdefault(cls, {})
            for x in _lines(d):
                nodes[str(json.loads(x)["source_id"])] = x
            touched.add(cls)
    for x in _lines(delta[D_EDGES]) if D_EDGES in delta else []:
        e = json.loads(x)
        edges[edge_key(e)] = x
        groups.add((e["type"], e["from"]["class"], e["to"]["class"]))
    rem = json.loads(delta[D_REMOVED]) if D_REMOVED in delta else {}
    for cls, sids in (rem.get("instances") or {}).items():
        for s in sids:
            (inst.get(cls) or {}).pop(str(s), None)
        touched.add(cls)
    for e in rem.get("edges") or []:
        if not isinstance(e, list) or len(e) != 5:
            raise BundleError("P1", "delta/removed.json 의 관계 키가 올바르지 않습니다", e)
        edges.pop(json.dumps(e, ensure_ascii=False, separators=(",", ":")), None)
        groups.add((e[0], e[1], e[3]))
    _put_graph(state, inst, edges, classes=sorted(touched))
    return state, {"classes": sorted(touched), "edge_groups": sorted(groups)}


def full_touched(prev: dict | None, state: dict) -> dict:
    """full 단계가 건드린 것 — 이전 상태와 새 상태의 클래스·관계 묶음 전부"""
    pi, pe = graph_index(prev or {})
    ni, ne = graph_index(state)
    groups = {(json.loads(k)[0], json.loads(k)[1], json.loads(k)[3]) for k in [*pe, *ne]}
    return {"classes": sorted(set(pi) | set(ni)), "edge_groups": sorted(groups)}


# ── 패키지 열기·체인 따라가기 ──────────────────────────────────────────────

def open_package(path: Path, unzip_max: int = UNZIP_MAX) -> tuple[dict, dict]:
    """무결성(경로·목록·파일 해시·패키지 해시 — manifest.hash_rule 의 규칙으로)만 본다 → (manifest, {경로: 바이트})"""
    try:
        z = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, FileNotFoundError):
        raise BundleError("P2", "패키지가 zip 형식이 아닙니다", str(path.name))
    with z:
        total = 0
        for i in z.infolist():
            n = i.filename
            if n.startswith("/") or "\\" in n or ".." in n.split("/") or posixpath.normpath(n) != n.rstrip("/"):
                raise BundleError("P2", "허용되지 않는 경로가 있습니다", n)
            total += i.file_size
            if total > unzip_max:
                raise BundleError("P2", f"압축 해제 크기가 상한({unzip_max >> 20} MB)을 넘습니다")
        names = {i.filename for i in z.infolist() if not i.is_dir()}
        if "manifest.json" not in names:
            raise BundleError("P1", "manifest.json 이 없습니다")
        try:
            manifest = json.loads(z.read("manifest.json"))
        except ValueError:
            raise BundleError("P1", "manifest.json 을 읽을 수 없습니다")
        listed = manifest.get("files") or {}
        if sorted(names - {"manifest.json"}) != sorted(listed):
            raise BundleError("P2", "목록(files)과 실제 파일이 다릅니다", sorted(set(names) ^ set(listed) - {"manifest.json"})[:10])
        files = {}
        for p, h in listed.items():
            d = z.read(p)
            if sha256(d) != h:
                raise BundleError("P2", "파일 해시가 맞지 않습니다 (패키지가 손상되었거나 수정되었습니다)", p)
            files[p] = d
    if not isinstance(manifest.get("hash"), str) or manifest["hash"] != package_hash(manifest):
        raise BundleError("P2", "패키지 해시가 맞지 않습니다")
    return manifest, files


def chain_of(manifest: dict) -> dict | None:
    return manifest.get("chain") if manifest.get("format") == FORMAT else None


def info(manifest: dict) -> dict:
    c = chain_of(manifest) or {}
    return {"hash": manifest.get("hash"), "sequence": c.get("sequence"), "kind": c.get("kind"),
            "base": (c.get("base") or {}).get("hash"), "created_at": manifest.get("created_at"),
            "state_hash": c.get("state_hash")}


def chain_file(chain_dir: Path, h: str) -> Path:
    return Path(chain_dir) / f"{h.split(':')[-1]}.ogpp"


def walk(head: tuple[dict, dict], chain_dir: Path | None) -> list[tuple[dict, dict]]:
    """머리에서 base 를 따라 처음까지 → 오래된 것부터 [(manifest, files)].
    delta 의 이전 것이 없으면 거절, full 의 이전 것이 없으면 거기서 멈춘다."""
    out = [head]
    seen = {head[0].get("hash")}
    while True:
        m = out[-1][0]
        c = chain_of(m) or {}
        base = c.get("base") or {}
        if not base.get("hash"):
            if c.get("kind") == "delta":
                raise BundleError("C1", "delta 발행본에 이전 발행본(base)이 없습니다")
            break
        f = chain_file(chain_dir, base["hash"]) if chain_dir else None
        if not f or not f.exists():
            if c.get("kind") == "delta":
                raise BundleError("C2", f"이전 발행본(s{base.get('sequence')})이 없습니다 — 먼저 불러오세요",
                                  {"base": base["hash"], "sequence": base.get("sequence")})
            break
        pm, pf = open_package(f)
        if pm.get("hash") != base["hash"] or base["hash"] in seen:
            raise BundleError("C3", "이전 발행본의 해시가 체인과 맞지 않습니다", base["hash"])
        pc = chain_of(pm) or {}
        if pc.get("sequence") != (c.get("sequence") or 0) - 1:
            raise BundleError("C3", "발행 순번이 이어지지 않습니다", {"base": pc.get("sequence"), "next": c.get("sequence")})
        if (pm.get("project") or {}).get("key") != (m.get("project") or {}).get("key"):
            raise BundleError("C3", "이전 발행본의 프로젝트가 다릅니다")
        seen.add(base["hash"])
        out.append((pm, pf))
    return list(reversed(out))


def replay(chain: list[tuple[dict, dict]]):
    """체인을 처음부터 다시 맞추며 단계마다 (manifest, 상태, 건드린 것) 를 낸다. 상태 해시가 다르면 거절."""
    state: dict | None = None
    for m, files in chain:
        c = chain_of(m)
        if not c:  # /2 단독 전체
            state, touched = normalize(files), full_touched(state, files)
        elif c.get("kind") == "full":
            new = normalize(files)
            touched, state = full_touched(state, new), new
        elif c.get("kind") == "delta":
            if state is None:
                raise BundleError("C1", "delta 로 시작하는 체인입니다")
            state, touched = apply_delta(state, files, c.get("removed_files") or [])
        else:
            raise BundleError("P1", "chain.kind 는 full·delta 입니다", c.get("kind"))
        if c:
            got = hashes(state)
            if got != c.get("state_files") or canonical_hash(got) != c.get("state_hash"):
                diff = sorted(set(got.items()) ^ set((c.get("state_files") or {}).items()))
                raise BundleError("C4", f"s{c.get('sequence')} 을 다시 맞춘 상태가 발행 도구의 상태와 다릅니다",
                                  sorted({p for p, _ in diff})[:10])
        yield m, state, touched


def state_package(manifest: dict, state: dict) -> tuple[dict, dict]:
    """다시 맞춘 상태를 전체 발행본 모양(manifest.files = 상태)으로 — 기존 검증·준비(stage)에 그대로 넘긴다"""
    h = hashes(state)
    return {**manifest, "files": h, "hash": manifest.get("hash")}, state


def build_zip(manifest: dict, files: dict) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("manifest.json", dumps(manifest))
        for p, d in sorted(files.items()):
            z.writestr(p, d)
    return buf.getvalue()
