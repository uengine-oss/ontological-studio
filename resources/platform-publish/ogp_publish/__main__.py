"""ogp-publish — Studio 프로젝트의 발행본을 Ontologic Platform 이 받을 수 있게 Supabase Storage 에 올린다.

  OGP_PUBLISH_TOKEN=… tools/run ogp_publish --project default [--exclude "Process-GPT 실행 이력" …] [--key KEY]
                                            --supabase-url URL [--published-by NAME] [--full]
  tools/run ogp_publish --project default -o out.ogpp          (올리지 않고 파일만)

처음은 전체(full, 순번 1), 다음부터는 지난 발행과 비교해 바뀐 것만(delta) 올린다 — specs/005. 바뀐 것이 없으면 올리지 않는다.
지난 발행 상태는 --state-dir(기본 ~/.local/share/ontologic-publish/<key>/)에 두고, 올릴 때 Storage 의 최신 체인과 다르면
Storage 의 체인을 내려받아 다시 맞춘다. --full 은 언제든 전체(체인은 이어진다).

로그인하지 않는다. Supabase 키(토큰)를 환경 변수 OGP_PUBLISH_TOKEN 으로만 받아 Storage 를 부를 때마다 apikey 와
Authorization: Bearer 로 보낸다 — 명령줄·파일·출력에 두지 않는다.
올리는 곳: 버킷 ontologic-projects 의 <프로젝트 키>/<시각>-<해시>.ogpp — 프로젝트 키가 그 버킷에서 하나뿐이어야 한다.
"""

from __future__ import annotations

import argparse
import datetime as dt
import getpass
import json
import os
import re
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from ogp_export.studio_source import DEFAULT_DATA
from ogp_import import chain as ch
from ogp_publish.package import build_package

BUCKET = "ontologic-projects"
KEY_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
CHAIN_NAME = re.compile(r"^(\d{8}T\d{6}Z)-s(\d{6})-([fd])-([0-9a-f]{12})\.ogpp$")


def object_name(key: str, manifest: dict) -> str:
    c = manifest["chain"]
    stamp = dt.datetime.fromisoformat(manifest["created_at"]).astimezone(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return f"{key}/{stamp}-s{c['sequence']:06d}-{c['kind'][0]}-{manifest['hash'].split(':')[1][:12]}.ogpp"


# ── 지난 발행 상태 (로컬) ──────────────────────────────────────────────

def state_dir(a, key: str) -> Path:
    return Path(a.state_dir or os.environ.get("OGP_PUBLISH_STATE") or Path.home() / ".local/share/ontologic-publish") / key


def load_local(d: Path) -> tuple[dict, dict] | None:
    try:
        m, files = ch.open_package(d / "head.ogps")
        return m, files
    except Exception:
        return None


def save_local(d: Path, manifest: dict, state: dict) -> None:
    """머리 manifest + 그 상태 전체를 한 파일로 (다음 발행의 기준). 성공한 뒤에만 부른다.
    이 파일은 발행본이 아니라서 hash_rule 없이 예전 규칙(files 목록 해시)으로 둔다 — open_package 가 파일 내용까지 검사한다."""
    d.mkdir(parents=True, exist_ok=True, mode=0o700)
    files = ch.hashes(state)
    tmp = d / ".head.ogps.tmp"
    tmp.write_bytes(ch.build_zip({"files": files, "hash": ch.canonical_hash(files), "head": manifest}, state))
    os.chmod(tmp, 0o600)
    tmp.replace(d / "head.ogps")


def local_base(d: Path) -> tuple[dict, dict] | None:
    """→ (지난 발행 manifest, 지난 상태)"""
    x = load_local(d)
    if not x:
        return None
    m, state = x
    head = m.get("head")
    if not head or (head.get("chain") or {}).get("state_hash") != ch.canonical_hash(ch.hashes(state)):
        return None
    return head, state


# ── Storage 의 체인 ────────────────────────────────────────────────────

def storage_chain(base_url: str, apikey: str, token: str, key: str) -> list[dict]:
    """프로젝트 키 폴더의 /3 발행본 [{name, sequence, kind, hash12}] 순번 순"""
    h = {"apikey": apikey, "authorization": f"Bearer {token}", "content-type": "application/json"}
    items = _http("POST", f"{base_url}/storage/v1/object/list/{BUCKET}", h,
                  json.dumps({"prefix": f"{key}/", "limit": 1000, "offset": 0}).encode())
    out = []
    for it in items if isinstance(items, list) else []:
        m = CHAIN_NAME.match(it.get("name") or "")
        if m:
            out.append({"name": f"{key}/{it['name']}", "sequence": int(m.group(2)), "kind": m.group(3), "hash12": m.group(4)})
    return sorted(out, key=lambda x: (x["sequence"], x["name"]))


def _download(base_url: str, apikey: str, token: str, name: str) -> bytes:
    req = urllib.request.Request(f"{base_url}/storage/v1/object/authenticated/{BUCKET}/{urllib.parse.quote(name)}",
                                 headers={"apikey": apikey, "authorization": f"Bearer {token}"})
    with urllib.request.urlopen(req, timeout=300) as r:
        return r.read()


def storage_base(base_url: str, apikey: str, token: str, objects: list[dict], local: tuple | None) -> tuple[dict, dict] | None:
    """Storage 의 최신 체인 머리 기준 (manifest, 상태). 로컬 상태가 그 머리면 그대로, 아니면 내려받아 다시 맞춘다."""
    if not objects:
        return None
    top = max(x["sequence"] for x in objects)
    heads = [x for x in objects if x["sequence"] == top]
    if local and any(local[0]["hash"].split(":")[1][:12] == x["hash12"] for x in heads):
        return local
    with tempfile.TemporaryDirectory() as td:
        by12 = {x["hash12"]: x for x in objects}
        f = Path(td) / "head.ogpp"
        f.write_bytes(_download(base_url, apikey, token, heads[-1]["name"]))
        head = ch.open_package(f)
        need = ((head[0].get("chain") or {}).get("base") or {}).get("hash")
        while need and not ch.chain_file(Path(td), need).exists():
            o = by12.get(need.split(":")[1][:12])
            if not o:
                break
            ch.chain_file(Path(td), need).write_bytes(_download(base_url, apikey, token, o["name"]))
            pm, _ = ch.open_package(ch.chain_file(Path(td), need))
            need = ((pm.get("chain") or {}).get("base") or {}).get("hash")
        state = None
        for _, state, _ in ch.replay(ch.walk(head, Path(td))):
            pass
        print(f"Storage 의 체인(s{top})으로 지난 발행 상태를 다시 맞췄습니다", file=sys.stderr)
        return head[0], state


def _http(method: str, url: str, headers: dict, body: bytes | None = None) -> dict:
    req = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            d = json.loads(e.read() or b"{}")
        except ValueError:
            d = {}
        msg = d.get("message") or d.get("error_description") or d.get("msg") or d.get("error") or str(e)
        raise SystemExit(f"Error: {method} {urllib.parse.urlsplit(url).path} — {e.code} {msg}")


def publish_token() -> str:
    """Supabase 키(토큰). 환경 변수로만 받고, 읽으면서 지운다 — 이 뒤에 도는 psql·git 에게 넘기지 않는다."""
    return (os.environ.pop("OGP_PUBLISH_TOKEN", "") or "").strip()


def os_user() -> str:
    try:
        return getpass.getuser()
    except Exception:
        return ""


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="ogp-publish", description=__doc__.split("\n")[0])
    ap.add_argument("--studio-data", default=str(DEFAULT_DATA))
    ap.add_argument("--project", default="default", help="Studio 프로젝트 id")
    ap.add_argument("--exclude", action="append", default=[], help="빼고 올릴 온톨로지 이름 또는 id")
    ap.add_argument("--key", help="Platform 에서 이 프로젝트를 알아보는 키 (기본: Studio 프로젝트 id)")
    ap.add_argument("--supabase-url")
    ap.add_argument("--published-by", help="발행자 — Platform 에 보인다 (기본: 이 PC 의 사용자 이름)")
    ap.add_argument("-o", "--output", help="올리지 않고 이 파일로만 쓴다")
    ap.add_argument("--full", action="store_true", help="지난 발행과 상관없이 전체를 올린다 (체인은 이어진다)")
    ap.add_argument("--state-dir", help="지난 발행 상태를 두는 곳 (기본 ~/.local/share/ontologic-publish)")
    a = ap.parse_args(argv)
    key = a.key or a.project
    if not KEY_RE.match(key):
        raise SystemExit("Error: --key 는 영문·숫자·_- 64자 이하입니다")
    sdir = state_dir(a, key)
    token = publish_token()
    by = a.published_by if a.published_by is not None else os_user()

    def summary(data, manifest, state):
        c = manifest["chain"]
        return {"project": manifest["project"], "ontologies": [o["name"] for o in manifest["ontologies"]],
                "excluded": manifest["excluded"], "counts": manifest["counts"], "hash": manifest["hash"], "size": len(data),
                "sequence": c["sequence"], "kind": c["kind"], "files": len(manifest["files"]),
                "state_size": sum(len(x) for x in state.values())}

    if a.output:
        data, manifest, state = build_package(Path(a.studio_data), a.project, exclude=a.exclude, key=key,
                                              published_by=by, base=local_base(sdir), full=a.full)
        if not data:
            print(json.dumps({"unchanged": True, "message": "바뀐 것이 없습니다"}, ensure_ascii=False))
            return 0
        Path(a.output).write_bytes(data)
        save_local(sdir, manifest, state)
        print(json.dumps({**summary(data, manifest, state), "output": a.output}, ensure_ascii=False))
        return 0

    base = (a.supabase_url or "").rstrip("/")
    if not base:
        raise SystemExit("Error: Supabase 주소가 없습니다 (--supabase-url)")
    if not token:
        raise SystemExit("Error: 토큰이 없습니다 (환경 변수 OGP_PUBLISH_TOKEN)")
    # 토큰이 apikey 이자 Bearer 다 — 목록·내려받기·올리기 모두
    prev = storage_base(base, token, token, storage_chain(base, token, token, key), local_base(sdir))
    data, manifest, state = build_package(Path(a.studio_data), a.project, exclude=a.exclude, key=key,
                                          published_by=by, base=prev, full=a.full)
    if not data:
        print(json.dumps({"unchanged": True, "message": "바뀐 것이 없습니다 — 올리지 않았습니다"}, ensure_ascii=False))
        return 0
    name = object_name(key, manifest)
    _http("POST", f"{base}/storage/v1/object/{BUCKET}/{urllib.parse.quote(name)}",
          {"apikey": token, "authorization": f"Bearer {token}", "content-type": "application/zip", "x-upsert": "false"}, data)
    save_local(sdir, manifest, state)
    print(json.dumps({**summary(data, manifest, state), "uploaded": f"{BUCKET}/{name}"}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
