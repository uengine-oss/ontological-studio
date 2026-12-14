#!/usr/bin/env python3
"""NVIDIA Auto Ontology 를 NVIDIA 키 없이 OpenAI 로 돌리기 위한 작은 중계기.

Auto Ontology 가 모델에 보내는 요청 중 OpenAI 가 그대로 받지 않는 세 가지만 고친다.

- 채팅: 모델 이름의 ``openai/`` 접두사를 뗀다(그 접두사가 있어야 Auto Ontology 가
  ChatOpenAI 경로를 탄다). 스트리밍은 그대로 흘려보낸다.
- 임베딩: NVIDIA 전용 ``input_type``·``truncate`` 를 빼고, 저장소가 ``vector(2048)`` 이므로
  ``text-embedding-3-large`` 에 ``dimensions=2048`` 을 붙인다.
- 재순위(/v1/rerank): OpenAI 에 없으므로 임베딩 코사인으로 흉내 낸다. 쓰이는 곳은
  의미 컴파일의 다리 테이블 SQL 속성 후보 정렬뿐이다.

표준 라이브러리만 쓴다. 키는 환경 변수 OPENAI_API_KEY 에서 읽고 출력하지 않는다.

AX School 「NVIDIA Auto Ontology 실습」(2026-11-15) 판 — 11-14 비교의 frontier 중계기에 두 가지를 더했다.
- SHIM_REASONING_EFFORT(low·medium·high·xhigh): 채팅 요청에 reasoning_effort 를 붙인다(비우면 모델 기본값).
- SHIM_CALL_LOG: 채팅 요청마다 {시각, 보낸 모델, 받은 모델, effort, 걸린 초, 토큰} 한 줄(JSONL). 화면의 답이
  어느 모델에서 왔는지 남기려는 것이다. 키·본문은 적지 않는다.
"""

import json
import math
import os
import sys
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

UPSTREAM = os.environ.get("SHIM_UPSTREAM", "https://api.openai.com/v1").rstrip("/")
KEY = os.environ.get("OPENAI_API_KEY", "")
EMBED_MODEL = os.environ.get("SHIM_EMBED_MODEL", "text-embedding-3-large")
EMBED_DIM = int(os.environ.get("SHIM_EMBED_DIM", "2048"))
PORT = int(os.environ.get("SHIM_PORT", "3109"))
EFFORT = os.environ.get("SHIM_REASONING_EFFORT", "").strip()
CALL_LOG = os.environ.get("SHIM_CALL_LOG", "")


def upstream(path, body, stream=False):
    req = urllib.request.Request(
        UPSTREAM + path,
        data=json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {KEY}", "Content-Type": "application/json"},
        method="POST",
    )
    return urllib.request.urlopen(req, timeout=900)


def embed(texts):
    with upstream("/embeddings", {"model": EMBED_MODEL, "input": texts, "dimensions": EMBED_DIM}) as r:
        data = json.load(r)
    return [d["embedding"] for d in sorted(data["data"], key=lambda d: d["index"])], data.get("usage")


def cosine(a, b):
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a)) or 1.0
    nb = math.sqrt(sum(y * y for y in b)) or 1.0
    return dot / (na * nb)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        sys.stderr.write("shim %s\n" % (fmt % args))

    def _json(self, code, obj):
        raw = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        if self.path.rstrip("/").endswith("/models"):
            return self._json(200, {"object": "list", "data": []})
        self._json(404, {"error": "not found"})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        path = self.path.split("?")[0].rstrip("/")
        try:
            if path.endswith("/chat/completions"):
                return self._chat(body)
            if path.endswith("/embeddings"):
                return self._embeddings(body)
            if path.endswith(("/rerank", "/ranking", "/reranking")):
                return self._rerank(body)
            self._json(404, {"error": f"unsupported path {path}"})
        except urllib.error.HTTPError as e:
            detail = e.read().decode(errors="replace")[:2000]
            sys.stderr.write(f"shim upstream {e.code} on {path}: {detail}\n")
            self._json(e.code, json.loads(detail) if detail.startswith("{") else {"error": detail})

    def _chat(self, body):
        import time
        t0 = time.time()
        asked = body.get("model", "")
        model = body.get("model", "")
        body["model"] = model.split("/", 1)[1] if model.startswith(("openai/", "azure/", "aws/")) else model
        # WWI comparison: answer with a current OpenAI model in place of the one NVIDIA's .env names, so the model
        # gap to Studio's agent (Claude Code, Opus) narrows. Newer models take max_completion_tokens and only the
        # default temperature.
        mapped = os.environ.get("SHIM_CHAT_MODEL")
        if mapped:
            body["model"] = mapped
            if "max_tokens" in body:
                body["max_completion_tokens"] = body.pop("max_tokens")
            for k in ("temperature", "top_p", "presence_penalty", "frequency_penalty", "logprobs", "top_logprobs"):
                body.pop(k, None)
        if body["model"].startswith(("gpt-5", "gpt-6", "o")):
            if "max_tokens" in body:
                body["max_completion_tokens"] = body.pop("max_tokens")
            for k in ("temperature", "top_p", "presence_penalty", "frequency_penalty", "logprobs", "top_logprobs"):
                body.pop(k, None)
            if EFFORT:
                body["reasoning_effort"] = EFFORT
        stream = bool(body.get("stream"))
        with upstream("/chat/completions", body, stream) as r:
            if not stream:
                data = json.load(r)
                self._log_call(t0, asked, data.get("model"), data.get("usage"))
                return self._json(r.status, data)
            self.send_response(r.status)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            while True:
                chunk = r.read1(65536)
                if not chunk:
                    break
                self.wfile.write(b"%x\r\n%s\r\n" % (len(chunk), chunk))
                self.wfile.flush()
            self.wfile.write(b"0\r\n\r\n")
            self._log_call(t0, asked, body["model"] + " (stream)", None)

    def _log_call(self, t0, asked, answered, usage):
        if not CALL_LOG:
            return
        import time
        rec = {"t": round(t0, 3), "asked": asked, "answered": answered, "effort": EFFORT or "default",
               "sec": round(time.time() - t0, 2)}
        if usage:
            rec["tokens"] = {k: usage.get(k) for k in ("prompt_tokens", "completion_tokens")}
            rec["reasoning_tokens"] = (usage.get("completion_tokens_details") or {}).get("reasoning_tokens")
        with open(CALL_LOG, "a") as f:
            f.write(json.dumps(rec) + "\n")

    def _embeddings(self, body):
        texts = body.get("input")
        texts = [texts] if isinstance(texts, str) else texts
        vectors, usage = embed(texts)
        self._json(200, {
            "object": "list",
            "model": body.get("model", EMBED_MODEL),
            "data": [{"object": "embedding", "index": i, "embedding": v} for i, v in enumerate(vectors)],
            "usage": usage or {"prompt_tokens": 0, "total_tokens": 0},
        })

    def _rerank(self, body):
        query = body.get("query")
        query = query.get("text", "") if isinstance(query, dict) else query
        docs = body.get("documents") or [p.get("text", "") for p in body.get("passages", [])]
        docs = [d.get("text", "") if isinstance(d, dict) else d for d in docs]
        vectors, _ = embed([query] + docs)
        scores = [cosine(vectors[0], v) for v in vectors[1:]]
        order = sorted(range(len(docs)), key=lambda i: -scores[i])
        if "documents" in body:
            return self._json(200, {"results": [{"index": i, "relevance_score": scores[i]} for i in order]})
        self._json(200, {"rankings": [{"index": i, "logit": scores[i]} for i in order]})


if __name__ == "__main__":
    if not KEY:
        sys.exit("OPENAI_API_KEY 가 없습니다")
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
