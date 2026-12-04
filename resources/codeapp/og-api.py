"""og-api — 코드 앱을 만드는 에이전트가 Studio 에 닿는 유일한 길(code_app_turn.py 가 PATH 에 `og-api` 로 둔다).

curl 을 열어 두면 에이전트가 아무 주소·헤더로나 요청할 수 있다(승인 경로, 다른 서비스). 이 도구는 정해진
/codeapps/api 경로만, Origin 없이(서버가 'tool' 로 본다 — codeapps.js callerOf) 부른다. 승인·실행·취소·삭제는 없다.

  og-api schema                          클래스·속성·관계
  og-api query  <질의.json>              {"cypher": "...", "params": {...}}
  og-api fetch  <조회.json>              {"class": "...", "limit": 3, "order_by": "...", "descending": true, ...}
  og-api actions [클래스]                발행된 액션
  og-api agents                          Agent 정의 목록(지시문 포함)
  og-api agent-save <id> <정의.json>     Agent 만들기 · 이번에 만든 것 고치기
  og-api agent-run  <id> <입력.json>     Agent 를 실제로 불러 본다 {"input": "...", "context": {...}}

JSON 파일은 앱 폴더 안의 것만 읽는다. 주소의 바탕은 환경 변수 OG_API_BASE(127.0.0.1 만).
"""

from __future__ import annotations

import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
CLASS = re.compile(r"^[\w가-힣]{1,64}$")


def die(msg: str, code: int = 2) -> None:
    sys.stderr.write(msg + "\n")
    sys.exit(code)


def base() -> str:
    b = os.environ.get("OG_API_BASE", "")
    u = urllib.parse.urlparse(b)
    if u.scheme != "http" or u.hostname != "127.0.0.1" or not u.path.endswith("/codeapps/api"):
        die("OG_API_BASE 가 없습니다 — Studio 가 띄운 에이전트에서만 씁니다.")
    return b.rstrip("/")


def read_json(rel: str) -> object:
    cwd = os.path.realpath(os.getcwd())
    path = os.path.realpath(os.path.join(cwd, rel))
    if not path.startswith(cwd + os.sep):
        die("JSON 파일은 앱 폴더 안의 것만 씁니다(예: ./.tmp/q.json).")
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError) as e:
        die(f"JSON 을 읽지 못했습니다: {e}")


def call(method: str, path: str, body: object = None, timeout: float = 60) -> None:
    data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(base() + path, data=data, method=method,
                                 headers={"content-type": "application/json"} if data is not None else {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:
            out, status = res.read().decode("utf-8", "replace"), res.status
    except urllib.error.HTTPError as e:
        out, status = e.read().decode("utf-8", "replace"), e.code
    except OSError as e:
        die(f"Studio 에 닿지 못했습니다: {e}", 1)
    sys.stdout.write(out + "\n")
    if status >= 400:
        sys.stderr.write(f"HTTP {status}\n")
        sys.exit(1)


def main(argv: list[str]) -> None:
    if not argv:
        die(__doc__ or "")
    cmd, args = argv[0], argv[1:]
    if cmd == "schema" and not args:
        return call("GET", "/schema")
    if cmd in ("query", "fetch") and len(args) == 1:
        return call("POST", f"/{cmd}", read_json(args[0]))
    if cmd == "actions" and len(args) <= 1:
        if args and not CLASS.match(args[0]):
            die("클래스 이름이 올바르지 않습니다.")
        return call("GET", "/act/actions" + (f"?class={urllib.parse.quote(args[0])}" if args else ""))
    if cmd == "agents" and not args:
        return call("GET", "/agent-defs")
    if cmd == "agent-save" and len(args) == 2 and ID.match(args[0]):
        return call("PUT", f"/agent-defs/{args[0]}", read_json(args[1]))
    if cmd == "agent-run" and len(args) == 2 and ID.match(args[0]):
        body = read_json(args[1])
        if not isinstance(body, dict):
            die('입력 JSON 은 {"input": "...", "context": {...}} 입니다.')
        return call("POST", "/agent", {**body, "agent": args[0]}, timeout=200)
    die(__doc__ or "")


if __name__ == "__main__":
    main(sys.argv[1:])
