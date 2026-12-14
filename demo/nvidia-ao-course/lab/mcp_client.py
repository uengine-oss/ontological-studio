"""NVIDIA Auto Ontology MCP 서버에 OAuth 로 붙어 도구를 부르는 가장 작은 MCP 클라이언트(공식 MCP Python SDK).

    pip install "mcp>=1.29"                # 공식 MCP Python SDK (이 교재는 1.29.0)
    python mcp_client.py "확인할 질문" ["물을 질문"]   # 로그인 주소가 나오면 브라우저에서 열어 로그인·승인

순서: 서버가 401 과 함께 알려 주는 인증 서버를 찾고 → 클라이언트를 스스로 등록하고 → 사람이 로그인·승인하면 →
받은 토큰으로 도구 목록 → check_answerable → ask_question.
"""
import asyncio
import json
import os
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

from mcp import ClientSession
from mcp.client.auth import OAuthClientProvider, TokenStorage
from mcp.client.streamable_http import streamablehttp_client
from mcp.shared.auth import OAuthClientMetadata

MCP_URL = os.environ.get("AUTO_ONTOLOGY_MCP_URL", "http://localhost:3103/mcp")
CALLBACK = "http://localhost:18765/callback"
check_q = sys.argv[1]
ask_q = sys.argv[2] if len(sys.argv) > 2 else check_q


class MemoryStorage(TokenStorage):  # 토큰은 이 프로그램의 메모리에만 둔다
    def __init__(self):
        self.tokens = self.client = None

    async def get_tokens(self):
        return self.tokens

    async def set_tokens(self, tokens):
        self.tokens = tokens

    async def get_client_info(self):
        return self.client

    async def set_client_info(self, info):
        self.client = info


async def open_login(url):
    print("\n[1] 브라우저에서 로그인·승인하세요:\n" + url[:110] + "…\n", flush=True)
    if os.environ.get("LOGIN_URL_FILE"):  # 녹화용: 주소를 파일로 넘긴다
        open(os.environ["LOGIN_URL_FILE"], "w").write(url)
    else:
        webbrowser.open(url)


async def wait_callback():
    got = {}

    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            q = parse_qs(urlparse(self.path).query)
            got["code"], got["state"] = q.get("code", [None])[0], q.get("state", [None])[0]
            self.send_response(200); self.send_header("Content-Type", "text/plain; charset=utf-8"); self.end_headers()
            self.wfile.write("로그인 완료 — 터미널로 돌아가세요.".encode())

        def log_message(self, *a):
            pass

    srv = HTTPServer(("localhost", 18765), H)
    threading.Thread(target=srv.handle_request, daemon=True).start()
    while "code" not in got:
        await asyncio.sleep(0.3)
    srv.server_close()
    print("[2] 승인 코드를 받았습니다 → 토큰으로 바꿉니다", flush=True)
    return got["code"], got["state"]


def text_of(result):
    return "\n".join(c.text for c in result.content if getattr(c, "type", "") == "text")


async def main():
    auth = OAuthClientProvider(
        server_url=MCP_URL,
        client_metadata=OAuthClientMetadata(client_name="ax-school-mcp-client", redirect_uris=[CALLBACK],
                                            grant_types=["authorization_code", "refresh_token"], response_types=["code"],
                                            scope="openid profile email offline_access"),
        storage=MemoryStorage(), redirect_handler=open_login, callback_handler=wait_callback)
    async with streamablehttp_client(MCP_URL, auth=auth, timeout=900) as (read, write, _):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = await session.list_tools()
            print("[3] 도구", len(tools.tools), "개:", ", ".join(t.name for t in tools.tools), flush=True)
            t0 = time.time()
            r = await session.call_tool("check_answerable", {"question": check_q})
            print(f"\n[4] check_answerable ({time.time() - t0:.1f}초)\n" + text_of(r)[:700], flush=True)
            t0 = time.time()
            r = await session.call_tool("ask_question", {"question": ask_q})
            out = json.loads(text_of(r))  # 답·SQL·행이 따로 온다
            print(f"\n[5] ask_question ({time.time() - t0:.1f}초)", flush=True)
            print("답:", out.get("answer"))
            print("SQL:\n" + (out.get("sql") or "(없음)"))
            print("행:", json.dumps(out.get("rows"), ensure_ascii=False)[:300], "· row_count", out.get("row_count"))


asyncio.run(main())
