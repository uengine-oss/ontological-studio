"""Studio 프로젝트 → ogp-project/3 패키지(처음은 전체, 다음부터 바뀐 것만). contracts/project-package.md (specs/002, 003, 005).

정의(스키마·패브릭·시스템·앱·Agent)와 Studio 그래프의 노드·관계(materialized 클래스만 — 원천 연결 클래스는 Platform 이 원천을 읽는다).
비밀은 넣지 않는다. Studio 데이터는 읽기만 한다(sessions.db mode=ro, Bolt READ, psql 읽기 전용).
"""

from __future__ import annotations

import datetime as dt
import json
import os
import subprocess
import sys
from pathlib import Path

from ogp_bundle import CODEAPP_FILE_MAX, CODEAPP_FILES_MAX, SCHEMA_TABLES, agent_problems, codeapp_file_ok, canonical_hash, dumps, find_secrets
from ogp_import.chain import HASH_RULE, build_zip, hashes, make_delta, normalize, package_hash

FORMAT = "ogp-project/3"


def git_commit(path: Path) -> str | None:
    try:
        return subprocess.run(["git", "-C", str(path), "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
                              timeout=5).stdout.strip() or None
    except Exception:
        return None


def studio_info(root: Path) -> dict:
    """발행한 Studio — 소스 폴더에서 돌 때는 커밋, 패키지 앱(git 없음)은 commit=None 과 앱이 넘긴 버전(OGP_STUDIO_VERSION)."""
    out: dict = {"commit": git_commit(root) if (root / ".git").exists() else None}
    if os.environ.get("OGP_STUDIO_VERSION"):
        out["version"] = os.environ["OGP_STUDIO_VERSION"]
    return out


def _dicts(t: dict) -> list[dict]:
    return [dict(zip(t["columns"], r)) for r in t["rows"]]


def project_name(proj) -> str:
    for p in proj._json("projects.json").get("projects", []):
        if p.get("id") == proj.project:
            return p.get("name") or proj.project
    return proj.project


def _systems(proj, actions: list[dict]) -> list[dict]:
    """프로젝트에 등록된 업무 시스템 모두 — 형식·인증 방식만 (주소 비밀·자격은 Platform 관리자가 넣는다).
    액션이 부르지 않는 시스템도 담는다: 질의·액션 에이전트가 계획 전에 현재 값을 조회(query_system, GET 전용)한다."""
    reg = proj.kinetic_systems(None)
    names = sorted({s.get("system") for a in actions for s in json.loads(a.get("steps") or "[]") if s.get("system")}
                   | {a["system"] for a in actions if a.get("system")} | set(reg))
    out = []
    for s in names:
        env = f"OGP_SYS_{s.upper().replace('-', '_')}"
        r = reg.get(s, {})
        auth = {**(r.get("auth") or {}), "secret_env": env}
        if auth.get("kind") == "oauth2_client_credentials":
            auth["client_secret_env"] = f"{env}_CLIENT"
        out.append({"system_id": s, **{k: v for k, v in r.items() if k != "auth"}, "auth": auth})
    return out


def _codeapp_files(app: str, d: Path) -> dict[str, bytes]:
    files = {}
    for f in sorted(d.rglob("*")):
        rel = f.relative_to(d).as_posix()
        if not f.is_file() or f.is_symlink() or not codeapp_file_ok(rel):
            continue
        data = f.read_bytes()
        if len(data) > CODEAPP_FILE_MAX:
            raise SystemExit(f"Error: 코드 앱 파일이 1 MB 를 넘습니다: {f}")
        if rel == ".app.json":  # 만든 대화 기록은 옮기지 않는다
            meta = json.loads(data)
            data = dumps({k: meta.get(k) for k in ("id", "name", "description", "resources", "created_at", "updated_at") if k in meta})
        files[f"apps/codeapps/{app}/{rel}"] = data
    if len(files) > CODEAPP_FILES_MAX:
        raise SystemExit(f"Error: 코드 앱 파일이 {CODEAPP_FILES_MAX}개를 넘습니다: {d}")
    return files


def build_state(studio_data: Path, project: str, *, exclude: list[str] = (), key: str | None = None,
                published_by: str = "") -> tuple[dict, dict]:
    """(정규화된 상태 {경로: 바이트}, manifest 머리 — files·hash·chain 없음)"""
    from ogp_export.fabric import read_fabric
    from ogp_export.graph_reader import GraphReader
    from ogp_export.studio_source import StudioProject
    proj = StudioProject(studio_data, project)
    uri, user, pw = proj.bolt
    g = GraphReader(uri, user, pw)
    published = g.models()
    with proj.connect() as c:
        schemas = {r["id"]: dict(r) for r in c.execute("SELECT * FROM ontology_schemas")}
    excluded = [schemas[s]["name"] for s in published if s in schemas and (schemas[s]["name"] in exclude or s in exclude)]
    chosen = [s for s in published if s in schemas and schemas[s]["name"] not in excluded]
    if not chosen:
        g.close()
        raise SystemExit("Error: 발행된 온톨로지가 없습니다 — Studio 에서 먼저 발행하세요" + (f" (제외: {', '.join(excluded)})" if excluded else ""))

    rows: dict = {}
    for sid in chosen:
        r = proj.schema_rows(sid)
        for t in SCHEMA_TABLES:
            if t not in rows:
                rows[t] = {"columns": r[t]["columns"], "rows": []}
            rows[t]["rows"] += r[t]["rows"]

    classes = _dicts(rows["schema_classes"])
    bindings = _dicts(rows["class_datasource_bindings"])
    actions = _dicts(rows["class_actions"])
    fabric = read_fabric(proj.ports["pg"], proj._json("secrets.json")["pgPassword"], bindings, {b["class_name"] for b in bindings})
    if fabric["unsupported"]:
        print(f"warning: 엔진에 없는 데이터 소스 — Platform 에서 조회되지 않습니다: {', '.join(fabric['unsupported'])}", file=sys.stderr)

    files: dict[str, bytes] = {
        "schema/rows.json": dumps(rows),
        "fabric/datasources.json": dumps(fabric["datasources"]),
        "fabric/graphs.json": dumps(fabric["graphs"]),
        "fabric/views.json": dumps(fabric["views"]),
        "systems/systems.json": dumps(_systems(proj, actions)),
    }
    # 그래프 노드·관계 (003) — 원천 연결 클래스·가상 노드 클래스는 빼고
    bound = {b["class_name"] for b in bindings}
    materialized = sorted({c["class_name"] for c in classes if c.get("binding_kind", "materialized") == "materialized"
                           and c["class_name"] not in bound})
    n_inst = n_edge = 0
    try:
        for cls in materialized:
            lines = [json.dumps(n, ensure_ascii=False, default=str) for n in g.instances(cls)]
            if lines:
                files[f"graph/instances/{cls}.jsonl"] = ("\n".join(lines) + "\n").encode("utf-8")
                n_inst += len(lines)
        mat = set(materialized)
        edge_lines, seen = [], set()
        for r in _dicts(rows["schema_relationships"]):
            k = (r["name"], r["from_class"], r["to_class"])
            if r["from_class"] in mat and r["to_class"] in mat and k not in seen:
                seen.add(k)
                edge_lines += [json.dumps(e, ensure_ascii=False, default=str) for e in g.edges(*k)]
        if edge_lines:
            files["graph/edges.jsonl"] = ("\n".join(edge_lines) + "\n").encode("utf-8")
            n_edge = len(edge_lines)
    finally:
        g.close()

    boards, apps = set(), set()
    for sid in chosen:
        b, a = proj.apps_for(sid, {c["class_name"] for c in classes if c["schema_id"] == sid}, len(chosen) <= 1)
        boards |= set(b); apps |= set(a)
    for bid in sorted(boards):
        files[f"apps/boards/{bid}.json"] = dumps(proj.board(bid))
    for app in sorted(apps):
        files.update(_codeapp_files(app, proj.codeapp_dir(app)))
    # 코드 앱 Agent (specs/010) — 프로젝트 단위, 어느 앱에서든 og.agent 로 부른다
    agents = proj.agents()
    problems = agent_problems(agents)
    if problems:
        raise SystemExit("Error: Agent 정의가 올바르지 않습니다:\n  " + "\n  ".join(problems[:20]))
    if agents:
        files["agents/agents.json"] = dumps(agents)

    bad = [f"{p}: {x}" for p, d in files.items() if p.endswith(".json") for x in find_secrets(json.loads(d))]
    bad += [f"{p}: {x}" for p, d in files.items() if p.endswith(".jsonl")
            for line in d.decode("utf-8").splitlines() if line for x in find_secrets(json.loads(line))]
    if bad:
        raise SystemExit("Error: 비밀처럼 보이는 값이 있어 내보내지 않습니다:\n  " + "\n  ".join(bad[:20]))

    studio_root = Path(os.environ.get("OGP_STUDIO_SRC", "/home/kimsanghoon/ontological-studio"))
    meta = {
        "format": FORMAT,
        "project": {"key": key or project, "name": project_name(proj), "studio_project": project},
        "ontologies": [{"schema_id": s, "name": schemas[s]["name"], "description": schemas[s].get("description") or ""} for s in chosen],
        "excluded": excluded,
        "published_by": published_by,
        "created_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "studio": studio_info(studio_root),
        "counts": {"ontologies": len(chosen), "classes": len(classes), "relationships": len(rows["schema_relationships"]["rows"]),
                   "actions": len(actions), "datasources": len(fabric["datasources"]),
                   "virtual_nodes": sum(len(x["nodes"]) for x in fabric["graphs"]), "views": len(fabric["views"]),
                   "boards": len(boards), "codeapps": len(apps), "agents": len(agents), "instances": n_inst, "edges": n_edge},
    }
    return normalize(files), meta


def make_package(state: dict, meta: dict, base: tuple[dict, dict] | None = None, *, full: bool = False) -> tuple[bytes, dict] | None:
    """base = (지난 발행 manifest, 지난 상태). 없거나 full 이면 전체, 아니면 바뀐 것만. 바뀐 것이 없으면 None."""
    state_files = hashes(state)
    state_hash = canonical_hash(state_files)
    bm = base[0] if base else None
    bc = (bm or {}).get("chain") or {}
    if bm and bc.get("state_hash") == state_hash and not full:
        return None
    if bm and not full:
        files, removed_files, touched = make_delta(base[1], state)
        kind = "delta"
    else:
        files, removed_files, touched = dict(state), [], None
        kind = "full"
    file_hashes = hashes(files)
    manifest = {**meta, "files": file_hashes,
                "chain": {"sequence": (bc.get("sequence") or 0) + 1, "kind": kind,
                          "base": {"sequence": bc["sequence"], "hash": bm["hash"]} if bm else None,
                          "state_hash": state_hash, "state_files": state_files, "removed_files": removed_files,
                          **({"touched": touched} if touched else {})},
                "hash_rule": HASH_RULE}
    # 해시는 체인 위치(순번·base)·state_hash·발행 시각·프로젝트 키까지 덮는다 — 같은 파일을 담은 delta 도 발행마다 다르다.
    # zip 에 쓰는 그대로(JSON 왕복)를 계산해 Platform 의 open_package 와 같게
    manifest = json.loads(dumps(manifest))
    manifest["hash"] = package_hash(manifest)
    return build_zip(manifest, files), manifest


def build_package(studio_data: Path, project: str, *, exclude: list[str] = (), key: str | None = None,
                  published_by: str = "", base: tuple[dict, dict] | None = None, full: bool = False):
    """(zip 바이트, manifest, 상태) — 바뀐 것이 없으면 (None, None, 상태)"""
    state, meta = build_state(studio_data, project, exclude=exclude, key=key, published_by=published_by)
    r = make_package(state, meta, base, full=full)
    return (*r, state) if r else (None, None, state)
