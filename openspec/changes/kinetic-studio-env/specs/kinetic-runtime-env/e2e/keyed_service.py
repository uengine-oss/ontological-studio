"""시험용 「내 시스템」 — X-API-Key 가 맞아야 목록을 돌려준다(표준 라이브러리만).

    python3 keyed_service.py <port> <기대하는 키> <이름>

GET /health · /openapi.json 은 인증 없이, GET /plans 는 X-API-Key 가 맞을 때만 200(아니면 401).
받은 키는 로그에 남기지 않는다(맞았는지만).
"""
import hmac
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT, KEY, NAME = int(sys.argv[1]), sys.argv[2], sys.argv[3]
SPEC = {
    "openapi": "3.0.3",
    "info": {"title": f"{NAME} (시험용)", "version": "1.0"},
    "components": {"securitySchemes": {"apiKey": {"type": "apiKey", "in": "header", "name": "X-API-Key"}}},
    "security": [{"apiKey": []}],
    "paths": {"/plans": {"get": {"operationId": "listPlans", "summary": "계획 목록",
                                  "responses": {"200": {"description": "목록"}, "401": {"description": "키 없음 · 틀림"}}}}},
}


class Handler(BaseHTTPRequestHandler):
    def _send(self, status, body):
        data = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/health":
            return self._send(200, {"ok": True})
        if self.path == "/openapi.json":
            return self._send(200, SPEC)
        if self.path.split("?")[0] == "/plans":
            got = self.headers.get("X-API-Key") or ""
            if got and hmac.compare_digest(got.encode(), KEY.encode()):
                return self._send(200, {"system": NAME, "plans": [{"planNo": "P-2027-001", "status": "10"}]})
            return self._send(401, {"error": {"code": "unauthorized", "message": "X-API-Key 가 없거나 맞지 않습니다"}})
        return self._send(404, {"error": {"code": "not_found"}})

    def log_message(self, fmt, *args):
        sys.stderr.write(f"{NAME} {self.command} {self.path.split('?')[0]}\n")


ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
