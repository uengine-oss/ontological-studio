"""가져오기 검증 V1~V8 — contracts/bundle-format.md §4. 실패 사유는 {code, message, detail}."""

from __future__ import annotations

import json
import posixpath
import re
import zipfile
from pathlib import Path

from ogp_bundle import (CODEAPP_FILE_MAX, CODEAPP_FILES_MAX, DS_IDENT, FORMAT, IDENT, REGISTRY_FORMAT_MAX, UNZIP_MAX,
                        codeapp_file_ok, find_secrets, sha256)

IDENT_APP = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


class BundleError(Exception):
    def __init__(self, code: str, message: str, detail=None):
        super().__init__(message)
        self.code, self.message, self.detail = code, message, detail

    def as_dict(self) -> dict:
        return {"code": self.code, "message": self.message, **({"detail": self.detail} if self.detail else {})}


def _rows(rows: dict, table: str) -> list[dict]:
    t = rows.get(table) or {"columns": [], "rows": []}
    return [dict(zip(t["columns"], r)) for r in t["rows"]]


def validate(bundle: Path, previous_hashes: set[str] = frozenset(), unzip_max: int = UNZIP_MAX,
             board_validator=None) -> dict:
    """번들을 검사하고 {manifest, bundle_hash, files(dict path->bytes)} 를 돌려준다. 어기면 BundleError."""
    bundle_hash = sha256(Path(bundle).read_bytes())
    # V7 — 같은 번들 다시 올림
    if bundle_hash in previous_hashes:
        raise BundleError("V7", "이미 가져온 것과 같은 번들입니다 (내용이 바뀌지 않았습니다)")
    try:
        z = zipfile.ZipFile(bundle)
    except zipfile.BadZipFile:
        raise BundleError("V2", "번들 파일이 zip 형식이 아닙니다")
    with z:
        infos = z.infolist()
        # V2 — 경로·크기
        total = 0
        for i in infos:
            n = i.filename
            if n.startswith("/") or "\\" in n or ".." in n.split("/") or posixpath.normpath(n) != n.rstrip("/"):
                raise BundleError("V2", "번들에 허용되지 않는 경로가 있습니다", n)
            total += i.file_size
            if total > unzip_max:
                raise BundleError("V2", f"번들 압축 해제 크기가 상한({unzip_max >> 20} MB)을 넘습니다")
        names = {i.filename for i in infos if not i.is_dir()}
        if "manifest.json" not in names:
            raise BundleError("V1", "manifest.json 이 없습니다")
        try:
            manifest = json.loads(z.read("manifest.json"))
        except ValueError:
            raise BundleError("V1", "manifest.json 이 JSON 이 아닙니다")
        # V1 — 형식
        if manifest.get("format") != FORMAT:
            raise BundleError("V1", f"번들 형식이 {FORMAT} 이 아닙니다", manifest.get("format"))
        rfv = (manifest.get("ontology") or {}).get("registry_format_version", 1)
        if not isinstance(rfv, int) or rfv > REGISTRY_FORMAT_MAX:
            raise BundleError("V1", f"이 Platform 이 모르는 발행 형식 버전입니다 ({rfv})")
        if not (manifest.get("ontology") or {}).get("source_key"):
            raise BundleError("V1", "manifest.ontology.source_key 가 없습니다")
        listed = manifest.get("files") or {}
        extra = sorted(names - set(listed) - {"manifest.json"})
        if extra:
            raise BundleError("V2", "목록(files)에 없는 파일이 있습니다", extra[:10])
        missing = sorted(set(listed) - names)
        if missing:
            raise BundleError("V2", "목록(files)에 있는 파일이 없습니다", missing[:10])
        files: dict[str, bytes] = {}
        for p, h in listed.items():
            data = z.read(p)
            if sha256(data) != h:
                raise BundleError("V2", "파일 해시가 맞지 않습니다 (번들이 손상되었거나 수정되었습니다)", p)
            files[p] = data

    for p in ("schema/rows.json", "graph/registry.json"):
        if p not in files:
            raise BundleError("V1", f"필수 파일이 없습니다: {p}")

    # V3 — 비밀값
    parsed: dict[str, object] = {"manifest.json": manifest}
    for p, d in files.items():
        if p.endswith(".json"):
            try:
                parsed[p] = json.loads(d)
            except ValueError:
                raise BundleError("V1", "JSON 파일을 읽을 수 없습니다", p)
        elif p.endswith(".jsonl"):
            try:
                parsed[p] = [json.loads(line) for line in d.decode("utf-8").splitlines() if line.strip()]
            except ValueError:
                raise BundleError("V1", "JSONL 파일을 읽을 수 없습니다", p)
    for p, v in parsed.items():
        hits = find_secrets(v)
        if hits:
            raise BundleError("V3", "번들에 비밀값처럼 보이는 값이 있습니다", [f"{p}: {h}" for h in hits[:10]])

    rows = parsed["schema/rows.json"]
    classes = _rows(rows, "schema_classes")
    rels = _rows(rows, "schema_relationships")
    actions = _rows(rows, "class_actions")
    schema_row = (_rows(rows, "ontology_schemas") or [{}])[0]
    instances = {p[len("graph/instances/"):-len(".jsonl")]: v for p, v in parsed.items()
                 if p.startswith("graph/instances/") and p.endswith(".jsonl")}
    edges = parsed.get("graph/edges.jsonl", [])
    boards = [p for p in files if p.startswith("apps/boards/")]
    codeapps = sorted({p.split("/")[2] for p in files if p.startswith("apps/codeapps/")})

    # V4 — 수
    actual = {
        "classes": len(classes), "relationships": len(rels), "actions": len(actions),
        "instances": sum(len(v) for v in instances.values()), "edges": len(edges),
        "boards": len(boards), "codeapps": len(codeapps),
        "golden_questions": len(json.loads(schema_row.get("golden_questions") or "[]")),
        "golden_commands": len(json.loads(schema_row.get("golden_commands") or "[]")),
    }
    counts = manifest.get("counts") or {}
    diff = {k: {"manifest": counts.get(k), "actual": v} for k, v in actual.items() if counts.get(k) != v}
    if diff:
        raise BundleError("V4", "매니페스트의 수가 실제 내용과 다릅니다", diff)

    # V5 — 코드 앱 파일
    for app in codeapps:
        if sum(p.startswith(f"apps/codeapps/{app}/") for p in files) > CODEAPP_FILES_MAX:
            raise BundleError("V5", f"코드 앱 파일이 {CODEAPP_FILES_MAX}개를 넘습니다", app)
    for p, d in files.items():
        if p.startswith("apps/codeapps/"):
            parts = p.split("/", 3)
            if len(parts) != 4 or not IDENT_APP.match(parts[2]) or not codeapp_file_ok(parts[3]):
                raise BundleError("V5", "코드 앱에 허용되지 않는 파일이 있습니다 (html·js·css·json·svg·png, 점으로 시작하는 이름은 .app.json 만)", p)
            if len(d) > CODEAPP_FILE_MAX:
                raise BundleError("V5", "코드 앱 파일이 1 MB 를 넘습니다", p)

    # V6 — 보드 spec
    for p in boards:
        spec = parsed[p]
        if board_validator is not None:
            problems = board_validator(spec)
            if problems:
                raise BundleError("V6", "대시보드 정의가 Studio 검증을 통과하지 못했습니다", {"file": p, "problems": problems[:5]})

    # V8 — 식별자
    for cls, nodes in instances.items():
        if any(not n.get("source_id") for n in nodes):
            raise BundleError("V8", "원천 키(source_id)가 없는 인스턴스가 있습니다", cls)
    for c in classes:
        if not IDENT.match(c["class_name"]):
            raise BundleError("V8", "클래스 이름이 엔진 규칙(영문·숫자·밑줄)에 맞지 않습니다", c["class_name"])
    for r in rels:
        for k in ("name", "from_class", "to_class"):
            if not IDENT.match(r[k]):
                raise BundleError("V8", "관계 이름이 엔진 규칙에 맞지 않습니다", r[k])
    for cls in instances:
        if not IDENT.match(cls):
            raise BundleError("V8", "인스턴스 파일의 클래스 이름이 엔진 규칙에 맞지 않습니다", cls)
    for e in edges:
        if not IDENT.match(e.get("type", "")):
            raise BundleError("V8", "엣지 관계 이름이 엔진 규칙에 맞지 않습니다", e.get("type"))
    for ds in parsed.get("fabric/datasources.json") or []:
        if not DS_IDENT.match(ds.get("name", "")):
            raise BundleError("V8", "데이터소스 이름이 엔진 규칙(소문자·숫자·밑줄)에 맞지 않습니다", ds.get("name"))

    return {"manifest": manifest, "bundle_hash": bundle_hash, "files": files, "parsed": parsed,
            "rows": rows, "instances": instances, "edges": edges, "counts": actual}


def studio_board_validator():
    """Studio spec_store.validate 를 쓴다(PYTHONPATH 에 Studio 앱이 있을 때)."""
    try:
        from backend.src.modules.board import spec_store
        from backend.src.modules.board.models import DashboardSpec
    except Exception:
        return None

    def check(spec: dict) -> list:
        try:
            return spec_store.validate(DashboardSpec.model_validate(spec))
        except Exception as exc:  # 모델 자체가 맞지 않음
            return [{"error": str(exc)[:300]}]
    return check
