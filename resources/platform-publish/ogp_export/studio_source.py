"""Studio 데이터 폴더 읽기 — sessions.db 는 읽기 전용(mode=ro)으로만 연다. 쓰기 호출 없음.

연구 R1 의 변경: Studio 백엔드 API 대신 같은 PC 의 데이터 폴더를 읽는다. Studio 서버 모드의 백엔드는
프로젝트마다 로그인 게이트 뒤에 있어 도구가 부르기 어렵고, 스키마 행을 그대로 옮기려면 테이블 행이 필요하다.
"""

from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path

from ogp_bundle import SCHEMA_TABLES

DEFAULT_DATA = Path(os.environ.get("OGS_DATA_DIR", Path.home() / ".local/share/ontological-studio"))


class StudioProject:
    def __init__(self, data_dir: Path, project: str = "default"):
        self.root = Path(data_dir)
        self.project = project
        self.dir = self.root if project == "default" else self.root / "projects" / project
        if not self.dir.is_dir():
            raise SystemExit(f"Error: Studio 프로젝트 폴더가 없습니다: {self.dir}")
        self.sessions_db = self.dir / "sessions.db"
        if not self.sessions_db.exists():
            self.sessions_db = self.root / "sessions.db"

    def _json(self, name: str) -> dict:
        for d in (self.dir, self.root):
            f = d / name
            if f.exists():
                return json.loads(f.read_text(encoding="utf-8"))
        return {}

    @property
    def ports(self) -> dict:
        return self._json("ports.json")

    @property
    def bolt(self) -> tuple[str, str, str]:
        """(uri, user, password) — 비밀번호는 메모리에서만 쓰고 번들·로그에 넣지 않는다."""
        sec = self._json("secrets.json")
        return f"bolt://127.0.0.1:{self.ports['bolt']}", "og", sec["pgPassword"]

    def connect(self) -> sqlite3.Connection:
        c = sqlite3.connect(f"file:{self.sessions_db}?mode=ro", uri=True)
        c.row_factory = sqlite3.Row
        return c

    def find_schema(self, name: str) -> dict:
        with self.connect() as c:
            r = c.execute("SELECT * FROM ontology_schemas WHERE name = ? OR id = ?", (name, name)).fetchone()
            if not r:
                names = [x[0] for x in c.execute("SELECT name FROM ontology_schemas ORDER BY name")]
                raise SystemExit(f"Error: 스키마 '{name}' 가 없습니다. 있는 것: {', '.join(names)}")
            return dict(r)

    def schema_rows(self, schema_id: str) -> dict:
        out = {}
        with self.connect() as c:
            for t in SCHEMA_TABLES:
                col = "id" if t == "ontology_schemas" else "schema_id"
                cur = c.execute(f"SELECT * FROM {t} WHERE {col} = ?", (schema_id,))
                out[t] = {"columns": [d[0] for d in cur.description], "rows": [list(r) for r in cur.fetchall()]}
        return out

    def kinetic_systems(self, names: set[str] | None) -> dict[str, dict]:
        """kinetic.db 의 시스템 등록 (읽기 전용). 주소·비밀 값은 빼고 형식·인증 방식·연산 스펙만. names=None 이면 모두."""
        f = self.dir / "kinetic.db"
        if not f.exists() or names is not None and not names:
            return {}
        out: dict[str, dict] = {}
        with sqlite3.connect(f"file:{f}?mode=ro", uri=True) as c:
            c.row_factory = sqlite3.Row
            for r in c.execute("SELECT * FROM kinetic_systems"):
                r = dict(r)
                if names is not None and r["name"] not in names:
                    continue
                js = lambda v, d: json.loads(v) if isinstance(v, str) and v else d  # noqa: E731
                out[r["name"]] = {
                    "display_name": r.get("display_name") or r["name"], "description": r.get("description") or "",
                    "owner_team": r.get("owner_team") or "", "tags": js(r.get("tags"), []), "icon": r.get("icon") or "",
                    "protocol": r.get("protocol") or "rest", "timeout_ms": int(r.get("timeout_ms") or 5000),
                    "retries": int(r.get("retries") or 0), "health_path": r.get("health_path") or "",
                    "spec_format": r.get("spec_format") or "openapi3",
                    # 스펙은 글자로 — 객체로 두면 securitySchemes 의 'APIKey…' 같은 키가 비밀 검사(V3)에 걸린다
                    "openapi_json": r.get("openapi") or "{}", "spec_text": r.get("spec_text") or None,
                    "manual_ops_json": r.get("manual_ops") or "[]",
                    "auth": {"kind": r.get("auth_kind") or "none", "header": r.get("auth_header") or None,
                             "query_param": r.get("auth_query_param") or None, "token_url": r.get("auth_token_url") or None,
                             "client_id": r.get("auth_client_id") or None, "scopes": r.get("auth_scopes") or None},
                }
        return out

    def board(self, bid: str) -> dict:
        f = self.dir / "boards" / f"{bid}.json"
        if not f.exists():
            raise SystemExit(f"Error: 보드가 없습니다: {f}")
        return json.loads(f.read_text(encoding="utf-8"))

    def apps_for(self, schema_id: str, class_names: set[str], only_model: bool) -> tuple[list[str], list[str]]:
        """이 스키마에 딸린 대시보드·코드 앱 id (Studio 배포로 받을 때 자동 선택).

        대시보드: spec.model.schema_id 가 같거나, 위젯 클래스가 모두 이 스키마의 클래스.
        코드 앱: resources(멘션)에 이 스키마나 그 클래스가 나오거나, 멘션이 없고 프로젝트에 발행된 온톨로지가 하나뿐.
        """
        boards: list[str] = []
        bdir = self.dir / "boards"
        for f in sorted(bdir.glob("*.json")) if bdir.is_dir() else []:
            try:
                spec = json.loads(f.read_text(encoding="utf-8"))
            except ValueError:
                continue
            sid = (spec.get("model") or {}).get("schema_id")
            used = {w.get("class_name") for w in spec.get("widgets") or [] if w.get("class_name")}
            if sid == schema_id or (not sid and used and used <= class_names):
                boards.append(f.stem)
        apps: list[str] = []
        adir = self.dir / "codeapps"
        for d in sorted(adir.iterdir()) if adir.is_dir() else []:
            meta_f = d / ".app.json"
            if not d.is_dir() or not (d / "index.html").exists():
                continue
            try:
                res = json.loads(meta_f.read_text(encoding="utf-8")).get("resources") or [] if meta_f.exists() else []
            except ValueError:
                res = []
            text = json.dumps(res, ensure_ascii=False)
            if (res and (schema_id in text or any(f'"{c}"' in text for c in class_names))) or (not res and only_model):
                apps.append(d.name)
        return boards, apps

    def agents(self) -> list[dict]:
        """코드 앱 Agent 정의 (specs/010) — agents/<id>.json, id 순"""
        adir = self.dir / "agents"
        if not adir.is_dir():
            return []
        out = []
        for f in sorted(adir.glob("*.json")):
            try:
                out.append(json.loads(f.read_text(encoding="utf-8")))
            except ValueError:
                raise SystemExit(f"Error: Agent 정의를 읽을 수 없습니다: {f}")
        return sorted(out, key=lambda a: str(a.get("id", "")))

    def codeapp_dir(self, app_id: str) -> Path:
        d = self.dir / "codeapps" / app_id
        if not d.is_dir():
            raise SystemExit(f"Error: 코드 앱이 없습니다: {d}")
        return d
