#!/usr/bin/env python3
"""A stand-in for Snowflake's SQL API (/api/v2/statements) to test og_snowflake_fdw without an account.

It speaks the API's shape — 200 or 202 (still running) then polling, result partitions, cancel,
the auth headers (programmatic access token, or a key-pair JWT checked against the public key) —
and answers the SQL with SQLite after rewriting the few Snowflake forms the connector writes.
Values come back as Snowflake writes them: dates as days, timestamps as epoch seconds text.

    python3 scripts/connectors/snowflake-mock.py <port> <token> [public-key.pem]
"""
import base64, json, re, sqlite3, sys, threading, time, uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT, TOKEN = int(sys.argv[1]), sys.argv[2]
PUBKEY = open(sys.argv[3], 'rb').read() if len(sys.argv) > 3 else None

db = sqlite3.connect(':memory:', check_same_thread=False)
lock = threading.Lock()
db.executescript("""
CREATE TABLE EQUIPMENT (ID INTEGER, NAME TEXT, SITE TEXT, INSTALLED INTEGER, UPDATED_AT REAL, CAPACITY TEXT, ACTIVE INTEGER, SPEC TEXT);
INSERT INTO EQUIPMENT VALUES
 (1, '변압기 A', '서울', 19737, 1717234200.123, '1500.50', 1, '{"kv":154}'),
 (2, '변압기 B', '부산', 19663, 1717322400.0, '900.00', 0, NULL),
 (3, 'Switch-03', '서울', 19132, NULL, '120.25', 1, '[1,2]'),
 (4, 'ups_04', NULL, NULL, NULL, NULL, 0, NULL);
CREATE TABLE READING (EQUIPMENT_ID INTEGER, TS REAL, VALUE REAL);
""")
db.executemany("INSERT INTO READING VALUES (?,?,?)", [(1 + i % 3, 1717200000 + i * 60, i * 0.5) for i in range(12000)])
COLUMNS = {  # table -> [(column, snowflake type, precision, scale)]
    'EQUIPMENT': [('ID', 'NUMBER', 38, 0), ('NAME', 'TEXT', None, None), ('SITE', 'TEXT', None, None),
                  ('INSTALLED', 'DATE', None, None), ('UPDATED_AT', 'TIMESTAMP_LTZ', None, None),
                  ('CAPACITY', 'NUMBER', 10, 2), ('ACTIVE', 'BOOLEAN', None, None), ('SPEC', 'VARIANT', None, None)],
    'READING': [('EQUIPMENT_ID', 'NUMBER', 18, 0), ('TS', 'TIMESTAMP_NTZ', None, None), ('VALUE', 'FLOAT', None, None)],
}
TYPE_OF = {(t, c): ty for t, cols in COLUMNS.items() for c, ty, _, _ in cols}
results, seen = {}, {'cancelled': [], 'statements': [], 'auth': []}


def b64d(s):
    return base64.urlsafe_b64decode(s + '=' * (-len(s) % 4))


def check_auth(h):
    kind, auth = h.get('X-Snowflake-Authorization-Token-Type', ''), h.get('Authorization', '')
    if not auth.startswith('Bearer '):
        return False
    tok = auth[7:]
    seen['auth'].append(kind)
    if kind == 'PROGRAMMATIC_ACCESS_TOKEN':
        return tok == TOKEN
    if kind == 'KEYPAIR_JWT' and PUBKEY:
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import padding
        head, claims, sig = tok.split('.')
        key = serialization.load_pem_public_key(PUBKEY)
        try:
            key.verify(b64d(sig), f'{head}.{claims}'.encode(), padding.PKCS1v15(), hashes.SHA256())
        except Exception:
            return False
        der = key.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
        h_ = hashes.Hash(hashes.SHA256()); h_.update(der)
        fp = 'SHA256:' + base64.b64encode(h_.finalize()).decode()
        c = json.loads(b64d(claims))
        return c['iss'] == f"{c['sub']}.{fp}" and c['exp'] > time.time()
    return False


def to_sqlite(sql):
    s = re.sub(r'"[A-Z_]+"\."[A-Z_]+"\.("[A-Z_]+")', r'\1', sql)       # "DB"."SCHEMA"."T" -> "T"
    s = re.sub(r"TO_TIMESTAMP_TZ\((-?\d+), 6\)", lambda m: str(int(m.group(1)) / 1e6), s)
    s = re.sub(r"DATE '(\d{4}-\d\d-\d\d)'", lambda m: str(int(time.mktime(time.strptime(m.group(1), '%Y-%m-%d')) - time.timezone) // 86400), s)
    s = re.sub(r"'([^']*)'::TIMESTAMP_NTZ", lambda m: str(time.mktime(time.strptime(m.group(1)[:19], '%Y-%m-%d %H:%M:%S')) - time.timezone + float('0' + m.group(1)[19:])), s)
    s = s.replace('::FLOAT', '').replace('TRUE', '1').replace('FALSE', '0')
    return s


def answer(sql):
    m = re.search(r'FROM "([A-Z]+)"\.INFORMATION_SCHEMA\.COLUMNS WHERE table_schema = \'([^\']+)\'', sql)
    if m:
        if m.group(2) != 'PUBLIC':
            return [], ['TEXT'] * 5
        rows = [[t, c, ty, None if p is None else str(p), None if s is None else str(s)] for t, cols in COLUMNS.items() for c, ty, p, s in cols]
        return rows, ['text'] * 5
    q = to_sqlite(sql)
    with lock:
        cur = db.execute(q)
        rows = cur.fetchall()
        names = [d[0] for d in cur.description]
    table = re.search(r'FROM "([A-Z_]+)"', q).group(1)
    types = []
    for n in names:
        if n.startswith('og_agg_'):
            types.append('fixed' if not re.search(r'(AVG|MAX|MIN)\(', sql) else 'real')
        else:
            types.append('fixed' if (table, n) not in TYPE_OF else {'NUMBER': 'fixed', 'TEXT': 'text', 'DATE': 'date', 'TIMESTAMP_LTZ': 'timestamp_ltz', 'TIMESTAMP_NTZ': 'timestamp_ntz',
                          'BOOLEAN': 'boolean', 'VARIANT': 'variant', 'FLOAT': 'real'}[TYPE_OF[(table, n)]])
    # aggregates over timestamps come back typed as the column
    for i, n in enumerate(names):
        mm = re.search(r'(MAX|MIN)\("([A-Z_]+)"\) AS "%s"' % n, sql)
        if mm:
            types[i] = {'TIMESTAMP_NTZ': 'timestamp_ntz', 'TIMESTAMP_LTZ': 'timestamp_ltz', 'DATE': 'date'}.get(TYPE_OF.get((table, mm.group(2))), types[i])

    def fmt(v, t):
        if v is None:
            return None
        if t in ('timestamp_ltz', 'timestamp_ntz'):
            return '%.9f' % v
        if t == 'boolean':
            return 'true' if v else 'false'
        if t == 'real' and isinstance(v, float):
            return repr(v)
        return str(v)
    return [[fmt(v, t) for v, t in zip(r, types)] for r in rows], types


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, body):
        b = json.dumps(body).encode()
        self.send_response(code)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def page(self, handle, part):
        r = results[handle]
        data = r['rows'][part * 1000:(part + 1) * 1000]
        if part == 0:
            return {'statementHandle': handle, 'data': data, 'resultSetMetaData': {
                'numRows': len(r['rows']), 'format': 'jsonv2',
                'rowType': [{'name': f'C{i}', 'type': t} for i, t in enumerate(r['types'])],
                'partitionInfo': [{'rowCount': 1000} for _ in range(max(1, -(-len(r['rows']) // 1000)))]}}
        return {'data': data}

    def do_POST(self):
        if not check_auth(self.headers):
            return self.send(401, {'message': 'Authentication failed', 'code': '390100'})
        body = json.loads(self.rfile.read(int(self.headers.get('Content-Length', 0))) or b'{}')
        m = re.match(r'/api/v2/statements/([^/]+)/cancel', self.path)
        if m:
            seen['cancelled'].append(m.group(1))
            return self.send(200, {'message': 'cancelled'})
        if self.path == '/mock/seen':
            return self.send(200, seen)
        sql = body['statement']
        seen['statements'].append(sql)
        try:
            rows, types = answer(sql)
        except Exception as e:
            return self.send(422, {'message': f'SQL compilation error: {e}', 'sqlState': '42000', 'code': '001003'})
        handle = str(uuid.uuid4())
        # statements on READING "take a while": the first answer is 202, the result comes on a poll
        results[handle] = {'rows': rows, 'types': types, 'polls': 2 if 'READING' in sql else 0}
        if results[handle]['polls']:
            return self.send(202, {'statementHandle': handle, 'message': 'Asynchronous execution in progress.'})
        self.send(200, self.page(handle, 0))

    def do_GET(self):
        if not check_auth(self.headers):
            return self.send(401, {'message': 'Authentication failed'})
        m = re.match(r'/api/v2/statements/([^/?]+)(?:\?partition=(\d+))?', self.path)
        r = results.get(m.group(1)) if m else None
        if r is None:
            return self.send(404, {'message': 'no such statement'})
        if r['polls']:
            r['polls'] -= 1
            return self.send(202, {'statementHandle': m.group(1), 'message': 'Asynchronous execution in progress.'})
        self.send(200, self.page(m.group(1), int(m.group(2) or 0)))


ThreadingHTTPServer(('127.0.0.1', PORT), H).serve_forever()
