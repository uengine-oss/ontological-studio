"""Tiny MCP (streamable HTTP) client: python3 -I mcp.py <url> list | call <tool> '<json args>'"""
import json, sys, urllib.request
class MCP:
    def __init__(self, url):
        self.url, self.sid, self.n = url, None, 0
        self._post({'jsonrpc': '2.0', 'id': self._id(), 'method': 'initialize',
                    'params': {'protocolVersion': '2025-03-26', 'capabilities': {}, 'clientInfo': {'name': 'wwi', 'version': '1'}}})
        self._post({'jsonrpc': '2.0', 'method': 'notifications/initialized'})
    def _id(self):
        self.n += 1; return self.n
    def _post(self, body):
        h = {'content-type': 'application/json', 'accept': 'application/json, text/event-stream'}
        if self.sid: h['mcp-session-id'] = self.sid
        req = urllib.request.Request(self.url, data=json.dumps(body).encode(), headers=h)
        with urllib.request.urlopen(req, timeout=1800) as r:
            self.sid = r.headers.get('mcp-session-id') or self.sid
            text = r.read().decode()
            ctype = r.headers.get('content-type') or ''
        if 'id' not in body: return None
        if 'event-stream' in ctype:
            msgs = [json.loads(l[5:]) for l in text.split('\n') if l.startswith('data:')]
            data = next(m for m in msgs if m.get('id') == body['id'])
        else:
            data = json.loads(text)
        if data.get('error'): raise RuntimeError(json.dumps(data['error']))
        return data['result']
    def tools(self):
        return self._post({'jsonrpc': '2.0', 'id': self._id(), 'method': 'tools/list', 'params': {}})['tools']
    def call(self, name, args):
        res = self._post({'jsonrpc': '2.0', 'id': self._id(), 'method': 'tools/call', 'params': {'name': name, 'arguments': args}})
        if res.get('structuredContent') is not None:
            sc = res['structuredContent']
            return sc.get('result', sc) if isinstance(sc, dict) and set(sc) == {'result'} else sc
        t = next((c['text'] for c in res.get('content', []) if c.get('type') == 'text'), None)
        try: return json.loads(t)
        except Exception: return t
if __name__ == '__main__':
    m = MCP(sys.argv[1])
    if sys.argv[2] == 'list':
        for t in m.tools():
            props = list((t.get('inputSchema') or {}).get('properties', {}).keys())
            print(t['name'], props)
    else:
        print(json.dumps(m.call(sys.argv[3], json.loads(sys.argv[4] if len(sys.argv) > 4 else '{}')), ensure_ascii=False, indent=1, default=str)[:6000])
