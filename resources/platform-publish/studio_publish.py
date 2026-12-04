"""Ontological Studio 앱이 부르는 발행 진입점 (src/main/platform-publish.js).

발행본을 만들고 올리는 일은 Platform 의 발행 도구(ogp_publish — 이 폴더의 ogp_* 는 Platform tools/ 의 사본, SOURCE.md)가
그대로 한다. 이 파일은 앱이 읽을 수 있게 감쌀 뿐이다: 단계와 결과를 한 줄 JSON 으로 내고, 실패를 화면에 보일 문장으로 바꾼다.

  python studio_publish.py status  --studio-data D --project P --state-dir S [--key K]
  python studio_publish.py publish --studio-data D --project P --state-dir S [--key K] [--exclude X …] [--full] [--published-by NAME]
                                   --supabase-url U                          (토큰은 환경 변수 OGP_PUBLISH_TOKEN 으로만)
                                   | -o FILE                                 (올리지 않고 파일로만)
  python studio_publish.py remote  --studio-data D --project P --state-dir S --key K --supabase-url U
                                   Storage 의 체인 머리와 이 PC 가 아직 받지 않은 단계 (Platform 이 낸 데이터 갱신 등)
  python studio_publish.py pull    --studio-data D --project P --state-dir S --key K --supabase-url U [--exclude X …] [--prefer remote|local]
                                   그 단계들을 이 프로젝트의 그래프에 합친다 (studio_pull.py — 3방향 병합, 충돌이면 --prefer 를 묻는다)

체인은 한 줄이다. Platform 도 그 체인에 단계를 잇기 때문에(Platform specs/012), 이 PC 가 받지 않은 Platform 단계가 있으면 publish 는
올리지 않고 code "behind" 로 끝난다 — 받지 않고 올리면 이 PC 의 옛 값이 Platform 이 갱신한 값을 덮는다.

로그인은 없다. 토큰(Supabase 키)은 앱이 환경 변수로만 건네고, 도구가 읽으면서 환경에서 지운다. 여기서 내는 줄에는 싣지 않는다.

stdout — 줄마다 JSON:
  {"stage": "chain" | "package" | "upload" | "download" | "read" | "merge" | "write"}   진행
  {"ok": true, "result": {…}} | {"ok": false, "code": "…", "message": "…", …}    마지막 줄. 실패면 exit 1
                                                                                  (pull 의 conflicts · write_failed 는 목록을 함께 싣는다)
환경: OGP_STUDIO_RUNTIME(psql 이 있는 runtime 폴더) · OGP_STUDIO_PORTS(지금 떠 있는 엔진의 포트 JSON — ports.json 대신) ·
      OGP_STUDIO_PROJECT_NAME(앱이 아는 프로젝트 이름 — projects.json 대신) · OGP_STUDIO_VERSION · OGP_STUDIO_SRC(ogp_publish/package.py studio_info)
"""

from __future__ import annotations

import argparse
import contextlib
import http.client
import io
import json
import os
import re
import sqlite3
import sys
import urllib.error
import urllib.parse
from pathlib import Path

import ogp_publish.__main__ as cli
import ogp_publish.package as package
import studio_pull
from ogp_export.studio_source import StudioProject
from ogp_import.validate import BundleError

_out = sys.stdout  # 도구(main)의 출력은 가로채고, 앱이 읽는 줄은 여기로
_token = (os.environ.get("OGP_PUBLISH_TOKEN") or "").strip()  # 있는지 보고, 내는 줄에서 가리는 데만 쓴다

if os.environ.get("OGP_STUDIO_PORTS"):
    # 데스크톱 앱의 ports.json 은 앱 폴더에 하나다(한 번에 한 프로젝트). 프로젝트 폴더에 서버 모드로 쓰던 때의 ports.json 이
    # 남아 있어도 지금 떠 있는 엔진을 읽도록, 앱이 그 포트를 넘긴다.
    StudioProject.ports = property(lambda self: json.loads(os.environ["OGP_STUDIO_PORTS"]))
if os.environ.get("OGP_STUDIO_PROJECT_NAME"):
    # projects.json 은 프로젝트를 만들거나 바꾼 적이 있어야 생긴다 — 없으면 도구는 이름 대신 id("default")를 쓴다
    package.project_name = lambda proj: os.environ["OGP_STUDIO_PROJECT_NAME"]


class Fail(Exception):
    def __init__(self, code: str, message: str, **extra):
        super().__init__(message)
        self.code, self.message, self.extra = code, message, extra


BEHIND = "Platform 에서 갱신한 데이터가 있습니다(s{seq}) — 먼저 「받아오기」로 이 프로젝트에 합친 뒤 발행하세요."


def emit(obj: dict) -> None:
    line = json.dumps(obj, ensure_ascii=False, default=str)
    if len(_token) >= 8:  # Supabase 가 돌려준 말에 섞여 있더라도 앱으로 나가지 않게
        line = line.replace(_token, "•••")
    print(line, file=_out, flush=True)


# ── 실패를 화면에 보일 문장으로 ──────────────────────────────────────────

# 도구가 SystemExit("Error: …") 로 끝내는 것 — (문장에 들어 있는 말, code, 바꿔 보일 문장 또는 None=그대로)
TOOL_ERRORS = [
    ("토큰이 없습니다", "no_token", "토큰이 없습니다 — Supabase 키를 넣으세요."),
    ("Supabase 주소가 없습니다", "no_settings", "Supabase 주소를 먼저 넣으세요."),
    ("--key 는", "bad_key", "프로젝트 키는 영문·숫자·_- 64자 이하입니다."),
    ("발행된 온톨로지가 없습니다", "nothing_published", None),
    ("Studio 엔진을 읽지 못했습니다", "engine_down", "Studio 엔진을 읽지 못했습니다 — 이 프로젝트가 열려 있어야 합니다."),
    ("Studio 프로젝트 폴더가 없습니다", "no_project", "Studio 프로젝트 폴더가 없습니다."),
    ("비밀처럼 보이는 값", "secrets_found", None),
]

NOT_SUPABASE = "이 주소에서 Supabase Storage 를 찾지 못했습니다 — Supabase 주소를 확인하세요."


def storage_fail(status: int, msg: str) -> Fail:
    """Supabase(앞단 게이트웨이 · Storage)가 거절한 것. Storage 는 HTTP 400 에 본문으로 403·404 를 말하기도 해서 문장도 본다."""
    detail = f"{status} {msg}".strip()[:200]
    if re.search(r"row-level security|not authorized|access denied|permission denied", msg, re.I):
        return Fail("no_permission", "이 토큰으로는 보관함에 올릴 수 없습니다 — 공개(anon · publishable) 키가 아니라 service_role(secret) 키를 넣으세요.")
    if re.search(r"bucket not found", msg, re.I):
        return Fail("no_bucket", "이 Supabase 에 Platform 의 보관함(ontologic-projects)이 없습니다 — Platform 이 쓰는 Supabase 인지 확인하세요.")
    if status in (401, 403) or re.search(r"jwt|jws|api ?key|unauthorized|invalid authentication|signature", msg, re.I):
        return Fail("bad_token", "Supabase 가 이 토큰을 받아들이지 않았습니다 — 이 Supabase 의 키가 맞는지 확인하세요.")
    if re.search(r"invalid key|invalid object name", msg, re.I):
        return Fail("bad_path", "Supabase 가 올릴 경로를 받아들이지 않았습니다 — 프로젝트 키를 확인하세요.")
    if re.search(r"maximum allowed size|too large", msg, re.I) or status == 413:
        return Fail("too_large", "발행본이 보관함의 크기 한도를 넘습니다.")
    if re.search(r"already exists|duplicate", msg, re.I) or status == 409:
        return Fail("duplicate", "같은 이름의 발행본이 이미 있습니다. 잠시 뒤 다시 발행하세요.")
    if status == 404:
        return Fail("bad_url", NOT_SUPABASE)
    return Fail("storage_error", f"Supabase Storage 가 거절했습니다 ({detail})")


def http_fail(text: str) -> Fail:
    """도구의 _http 가 낸 "Error: POST /path — 400 message" → Fail"""
    m = re.search(r"— (\d{3}) ?(.*)$", text, re.S)
    return storage_fail(int(m.group(1)), m.group(2).strip()) if m else storage_fail(0, text)


def classify(e: BaseException) -> Fail:
    if isinstance(e, Fail):
        return e
    if isinstance(e, studio_pull.PullError):
        return Fail(e.code, e.message, **e.extra)
    if isinstance(e, SystemExit):
        if not isinstance(e.code, str):
            return Fail("failed", f"발행 도구가 끝나지 못했습니다 (exit {e.code})")
        msg = re.sub(r"^Error:\s*", "", e.code)
        for needle, code, text in TOOL_ERRORS:
            if needle in msg:
                return Fail(code, text or msg)
        return Fail("failed", msg)
    if isinstance(e, urllib.error.HTTPError):  # 지난 발행본 내려받기 (_download)
        try:
            msg = json.loads(e.read() or b"{}").get("message") or ""
        except (ValueError, AttributeError, OSError):
            msg = ""
        return storage_fail(e.code, str(msg or e.reason))
    if isinstance(e, urllib.error.URLError):
        return Fail("unreachable", f"Supabase 에 닿지 못했습니다 — 주소를 확인하세요 ({str(e.reason)[:120]})")
    if isinstance(e, TimeoutError):
        return Fail("unreachable", "Supabase 가 응답하지 않습니다. 잠시 뒤 다시 하세요.")
    if isinstance(e, (ConnectionError, http.client.HTTPException)):  # 닿았지만 응답이 끊겼다
        return Fail("unreachable", f"Supabase 에 닿지 못했습니다 — 주소를 확인하세요 ({type(e).__name__})")
    if isinstance(e, BundleError):
        return Fail("chain_broken", f"Storage 에 있는 지난 발행본을 다시 맞추지 못했습니다 ({e.code}: {e.message})")
    if type(e).__module__.startswith("neo4j"):
        if type(e).__name__ == "AuthError":
            return Fail("engine_down", "Studio 엔진에 로그인하지 못했습니다 — 이 프로젝트의 secrets.json 을 확인하세요.")
        return Fail("engine_down", "Studio 엔진에 닿지 못했습니다 — 이 프로젝트가 열려 있어야 합니다.")
    if isinstance(e, KeyError) and e.args and e.args[0] in ("bolt", "pg", "pgPassword"):
        return Fail("not_started", "이 프로젝트는 아직 한 번도 시작되지 않았습니다 — Studio 에서 먼저 여세요.")
    if isinstance(e, sqlite3.Error):
        return Fail("studio_data", f"Studio 데이터(sessions.db)를 읽지 못했습니다 ({str(e)[:120]})")
    if isinstance(e, OSError):
        return Fail("io", f"파일을 읽거나 쓰지 못했습니다 ({str(e)[:160]})")
    return Fail("unexpected", f"예상하지 못한 오류입니다 ({type(e).__name__}: {str(e)[:160]})")


# ── 도구에 단계 알림을 건다 — 일은 도구의 함수가 그대로 한다 ─────────────────

def hook(a) -> None:
    chain, build, http, base = cli.storage_chain, cli.build_package, cli._http, cli.storage_base

    def _base(base_url, apikey, token, objects, local):
        """도구는 Storage 의 머리가 이 PC 의 것과 다르면 체인을 받아 「지난 발행 상태」만 다시 맞춘다 — 그래프는 그대로다. 그 사이에
        Platform 이 낸 단계가 있으면 그대로 올리는 순간 그 갱신이 지워지므로, 여기서 멈추고 받아오게 한다."""
        if objects and not (local and any(local[0]["hash"].split(":")[1][:12] == x["hash12"]
                                         for x in objects if x["sequence"] == max(o["sequence"] for o in objects))):
            replayed = studio_pull.remote_chain(base_url, token, a.key, cli.state_dir(a, a.key) / "chain")
            info = studio_pull.remote_info(replayed, local)
            if info["pull"]:
                seqs = [s["sequence"] for s in info["steps"] if s["origin"] == "platform"]
                raise Fail("behind", BEHIND.format(seq=", s".join(map(str, seqs))), remote=info)
        return base(base_url, apikey, token, objects, local)

    def _chain(*a, **k):
        emit({"stage": "chain"})
        return chain(*a, **k)

    def _build(*a, **k):
        emit({"stage": "package"})
        return build(*a, **k)

    def _http(method, url, headers, body=None):
        path = urllib.parse.urlsplit(url).path
        if method == "POST" and path.startswith(f"/storage/v1/object/{cli.BUCKET}/"):
            emit({"stage": "upload", "size": len(body or b"")})
        try:
            return http(method, url, headers, body)
        except SystemExit as e:
            raise http_fail(str(e.code)) from None
        except ValueError:  # http(s) 가 아닌 주소, JSON 이 아닌 응답 — Supabase 가 아니다
            raise Fail("bad_url", NOT_SUPABASE) from None

    cli.storage_chain, cli.build_package, cli._http, cli.storage_base = _chain, _build, _http, _base


def publish(a) -> dict:
    argv = ["--studio-data", a.studio_data, "--project", a.project, "--state-dir", a.state_dir]
    if a.key:
        argv += ["--key", a.key]
    for x in a.exclude:
        argv += ["--exclude", x]
    if a.full:
        argv.append("--full")
    if a.published_by is not None:
        argv += ["--published-by", a.published_by]
    if a.output:
        argv += ["-o", a.output]
    else:
        if not a.supabase_url:
            raise Fail("no_settings", "Supabase 주소를 먼저 넣으세요.")
        if not _token:
            raise Fail("no_token", "토큰이 없습니다 — Supabase 키를 넣으세요.")
        if not a.key:  # 도구는 없으면 Studio 프로젝트 id 를 쓴다 — 키 폴더는 그 버킷에서 하나뿐이어야 하니 정해서 넘긴다
            raise Fail("no_key", "프로젝트 키를 넣으세요.")
        argv += ["--supabase-url", a.supabase_url]
    hook(a)
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        cli.main(argv)
    result = json.loads(out.getvalue().strip().splitlines()[-1])
    # 도구가 사람에게 남긴 말: 엔진에 없는 데이터 소스, Storage 의 체인으로 다시 맞춤
    notes = [re.sub(r"^warning:\s*", "", x) for x in err.getvalue().splitlines() if x.startswith("warning:") or x.startswith("Storage 의")]
    return {**result, **({"notes": notes} if notes else {})}


def ontologies(a) -> dict:
    """올라갈 온톨로지(Studio 에서 발행된 것 — ogp_publish/package.py build_state 와 같은 기준)와 아직 발행되지 않은 것"""
    from ogp_export.graph_reader import GraphReader
    proj = StudioProject(Path(a.studio_data), a.project)
    uri, user, pw = proj.bolt
    g = GraphReader(uri, user, pw)
    try:
        published = g.models()
    finally:
        g.close()
    with proj.connect() as c:
        schemas = {r["id"]: dict(r) for r in c.execute("SELECT * FROM ontology_schemas")}
        classes = {r[0]: r[1] for r in c.execute("SELECT schema_id, count(*) FROM schema_classes GROUP BY schema_id")}
    row = lambda s: {"schema_id": s, "name": schemas[s]["name"], "description": schemas[s].get("description") or "",  # noqa: E731
                     "classes": classes.get(s, 0)}
    return {"published": sorted((row(s) for s in dict.fromkeys(published) if s in schemas), key=lambda x: x["name"]),
            "unpublished": sorted((row(s) for s in schemas if s not in published), key=lambda x: x["name"])}


def status(a) -> dict:
    key = a.key or ""  # 아직 키를 정하지 않은 프로젝트 — 지난 발행도 없다
    out: dict = {"key": key, "head": None}
    base = cli.local_base(cli.state_dir(a, key)) if key else None  # 이 PC 에서 마지막으로 발행했거나 받아 온 것 (다음 발행을 이것과 비교한다)
    if base:
        m = base[0]
        c = m.get("chain") or {}
        out["head"] = {"sequence": c.get("sequence"), "kind": c.get("kind"), "created_at": m.get("created_at"), "hash": m.get("hash"),
                       "published_by": m.get("published_by") or "", "counts": m.get("counts") or {},
                       # 이 PC 가 낸 것인가, 받아 온 것인가(Platform 이 낸 단계 — studio_pull)
                       "origin": (m.get("origin") or {}).get("kind") or "studio",
                       "ontologies": [o.get("name") for o in m.get("ontologies") or []], "excluded": m.get("excluded") or []}
    try:
        out.update(ontologies(a))
    except (Exception, SystemExit) as e:  # 엔진이 아직 안 떴어도 지난 발행은 보인다
        f = classify(e)
        out["error"] = {"code": f.code, "message": f.message}
    return out


def _storage_args(a) -> None:
    if not a.supabase_url:
        raise Fail("no_settings", "Supabase 주소를 먼저 넣으세요.")
    if not _token:
        raise Fail("no_token", "토큰이 없습니다 — Supabase 키를 넣으세요.")
    if not a.key:
        raise Fail("no_key", "프로젝트 키를 넣으세요.")


def _storage_http() -> None:
    """Storage 가 거절한 것을 화면의 문장으로 (publish 의 hook 과 같은 번역)"""
    http = cli._http

    def _http(method, url, headers, body=None):
        try:
            return http(method, url, headers, body)
        except SystemExit as e:
            raise http_fail(str(e.code)) from None
        except ValueError:
            raise Fail("bad_url", NOT_SUPABASE) from None

    cli._http = _http


def remote(a) -> dict:
    """Storage 의 체인 머리와 이 PC 가 아직 받지 않은 단계 — 엔진은 읽지 않는다"""
    _storage_args(a)
    _storage_http()
    token = cli.publish_token()
    sdir = cli.state_dir(a, a.key)
    return studio_pull.remote_info(studio_pull.remote_chain(a.supabase_url.rstrip("/"), token, a.key, sdir / "chain"), cli.local_base(sdir))


def pull(a) -> dict:
    _storage_args(a)
    _storage_http()
    err = io.StringIO()
    with contextlib.redirect_stderr(err):  # 엔진에 없는 데이터 소스 같은 도구의 알림은 화면 줄에 섞지 않는다
        return studio_pull.pull(a, cli.publish_token(), emit, package.build_state)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="studio-publish", description=__doc__.split("\n")[0])
    ap.add_argument("mode", choices=["status", "publish", "remote", "pull"])
    ap.add_argument("--studio-data", required=True)
    ap.add_argument("--project", default="default")
    ap.add_argument("--state-dir", required=True)
    ap.add_argument("--key")
    ap.add_argument("--exclude", action="append", default=[])
    ap.add_argument("--full", action="store_true")
    ap.add_argument("--published-by")
    ap.add_argument("--supabase-url")
    ap.add_argument("-o", "--output")
    ap.add_argument("--prefer", choices=["remote", "local"], help="pull: 충돌(양쪽이 같은 것을 다르게 고침)이면 어느 쪽을 둘지")
    a = ap.parse_args(argv)
    try:
        emit({"ok": True, "result": {"status": status, "publish": publish, "remote": remote, "pull": pull}[a.mode](a)})
        return 0
    except (Exception, SystemExit) as e:
        f = classify(e)
        emit({"ok": False, "code": f.code, "message": f.message, **getattr(f, "extra", {})})
        return 1


if __name__ == "__main__":
    sys.exit(main())
