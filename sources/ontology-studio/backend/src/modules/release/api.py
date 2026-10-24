"""배포 — 개발 DB(Studio 가 쓰는 곳)에서 테스트한 스키마·인스턴스를 운영 DB 로 옮긴다.

Studio 는 조율만 한다. 패키지를 만드는 일(스키마 스냅샷·변경 이력·인스턴스의 유효 구간)과
그것을 운영에 반영하는 일(스키마 차이 → 단계별 스키마 변경, 인스턴스 쓰기, 릴리스 기록)은
각 DB 의 관리 API 가 한다. 여기서는 패키지를 파일로 남기고(무엇이 언제 나갔는지의 사본),
계획을 보여 주고, 적용을 요청한다.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from ..ontological_admin.client import AdminError, base_url, call
from ...shared.kernel.settings import get_settings

router = APIRouter(tags=["release"])

# 타입별 키 속성 — 운영 DB 에서 같은 원소를 다시 찾는 데 쓴다. 클래스에 키가 선언돼 있지 않으면
# 이 이름들 중 처음 있는 것을 쓴다.
KEY_CANDIDATES = ("clause_key", "version_id", "doc_id", "code", "grade", "key", "name")
NAME_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


def _graph() -> str:
    return get_settings().neo4j_database or "default"


def _dir() -> Path:
    d = Path(os.environ.get("ONTOLOGY_RELEASE_DIR", Path(__file__).resolve().parents[3] / "data" / "releases"))
    d.mkdir(parents=True, exist_ok=True)
    return d


def _path(name: str) -> Path:
    if not NAME_RE.match(name):
        raise HTTPException(400, "release name must be letters, digits, '.', '_' or '-'")
    return _dir() / f"{name}.json"


def _load(name: str) -> dict:
    p = _path(name)
    if not p.exists():
        raise HTTPException(404, f"package {name} not found")
    return json.loads(p.read_text(encoding="utf-8"))


def _keys(snapshot: dict) -> dict:
    out = {}
    for t in snapshot.get("types", []):
        props = t.get("properties") or {}
        declared = next((k for k, v in props.items() if v.get("key")), None)
        k = declared or next((c for c in KEY_CANDIDATES if c in props), None)
        if k:
            out[t["name"]] = k
    return out


def _admin(fn):
    try:
        return fn()
    except AdminError as e:
        raise HTTPException(e.status if e.status < 500 else 502, e.body)
    except Exception as e:  # 관리 API 가 꺼져 있을 때
        raise HTTPException(502, {"error": f"Ontological admin API unreachable: {e}"})


def _packages() -> list[dict]:
    out = []
    for p in sorted(_dir().glob("*.json"), key=lambda p: p.stat().st_mtime):
        try:
            pkg = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(pkg, dict) or pkg.get("format") != "og-release/1":
            continue
        out.append({
            "name": p.stem, "hash": pkg.get("hash"), "created_at": pkg.get("created_at"),
            "schema_version": pkg.get("schema_version"), "instances": len(pkg.get("instances", [])),
            "slices": sum(len(i.get("slices", [])) for i in pkg.get("instances", [])),
            "edges": len(pkg.get("edges", [])), "types": len(pkg.get("snapshot", {}).get("types", [])),
        })
    return out


@router.get("/api/release/overview")
def overview():
    """개발·운영 각각의 스키마 버전과 변경 이력, 운영 릴리스 이력, 만들어 둔 패키지."""

    g = _graph()
    side = {}
    for target in ("dev", "prod"):
        entry: dict = {"url": base_url(target), "graph": g}
        try:
            snap = call(target, "GET", "/api/schema-snapshot", params={"graph": g}) or {}
            entry["schema_version"] = snap.get("version")
            entry["types"] = [t["name"] for t in snap.get("types", [])]
            entry["changes"] = call(target, "GET", "/api/schema-changes", params={"graph": g})[:30]
            entry["releases"] = call(target, "GET", "/api/releases", params={"graph": g})
            entry["ok"] = True
        except Exception as e:
            entry["ok"] = False
            entry["error"] = str(e)
        side[target] = entry
    return {"graph": g, "dev": side["dev"], "prod": side["prod"], "packages": _packages()}


class ExportRequest(BaseModel):
    name: str | None = None
    keys: dict[str, str] | None = None


@router.post("/api/release/export")
def export(req: ExportRequest):
    """개발 DB 를 패키지로 — 이름이 없으면 R<n>."""

    g = _graph()
    name = req.name or f"R{len(_packages()) + 1}"
    path = _path(name)
    if path.exists():
        raise HTTPException(409, f"package {name} already exists")

    def run():
        snap = call("dev", "GET", "/api/schema-snapshot", params={"graph": g}) or {}
        keys = {**_keys(snap), **(req.keys or {})}
        return call("dev", "POST", "/api/release/export",
                    body={"graph": g, "keys": keys, "name": name, "origin": f"{base_url('dev')}/{g}"})

    out = _admin(run)
    path.write_text(json.dumps(out["package"], ensure_ascii=False, indent=1), encoding="utf-8")
    return {"name": name, "counts": out["counts"], "skipped": out["skipped"], "hash": out["package"]["hash"],
            "schema_version": out["package"].get("schema_version")}


class NameRequest(BaseModel):
    name: str
    actor: str | None = None


@router.post("/api/release/plan")
def plan(req: NameRequest):
    """운영 DB 에 이 패키지를 적용하면 무엇이 바뀌는가 — 쓰지 않는다."""

    pkg = _load(req.name)
    return _admin(lambda: call("prod", "POST", "/api/release/plan", body={"graph": _graph(), "package": pkg}))


@router.post("/api/release/apply")
def apply(req: NameRequest):
    """운영 DB 에 적용 — 스키마 변경은 단계별로, 인스턴스는 유효 구간 그대로, 릴리스로 기록."""

    pkg = _load(req.name)
    return _admin(lambda: call("prod", "POST", "/api/release/apply",
                               body={"graph": _graph(), "package": pkg, "actor": req.actor or "ontology-studio"},
                               timeout=1800))


@router.get("/api/release/package/{name}")
def download(name: str):
    p = _path(name)
    if not p.exists():
        raise HTTPException(404, f"package {name} not found")
    return FileResponse(p, media_type="application/json", filename=p.name)


@router.get("/api/release/timeline")
def timeline(type: str, key_prop: str, key: str, target: str = "prod", frm: str | None = None,
             to: str | None = None, system_at: str | None = None):
    """한 원소의 유효 구간 조각 — 관리 API 의 /api/timeline 을 그대로 전달."""

    if target not in ("dev", "prod"):
        raise HTTPException(400, "target must be dev or prod")
    params = {"graph": _graph(), "type": type, "key_prop": key_prop, "key": key}
    for k, v in (("from", frm), ("to", to), ("system_at", system_at)):
        if v:
            params[k] = v
    return _admin(lambda: call(target, "GET", "/api/timeline", params=params))
