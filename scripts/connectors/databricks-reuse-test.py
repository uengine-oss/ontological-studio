#!/usr/bin/env python3
"""databricks_fdw keeps its HTTP connections between statements — checked against a mock warehouse that
counts connections and breaks them on request. Scratch PostgreSQL in a temp directory; nothing else is touched.

  python3 scripts/connectors/databricks-reuse-test.py <pg prefix> <libdatabricks_fdw.so>
"""
import json, os, shutil, socket, subprocess, sys, tempfile, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PREFIX, SO = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])


class Mock(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self):
        super().__init__(("127.0.0.1", 0), Handler)
        self.reset(); self.socks = []; self.store = None

    def reset(self):
        self.conns, self.posts, self.cancels, self.tokens, self.mode = 0, 0, 0, [], ""

    def hang_up(self):  # the server's idle timeout: closes what is open
        for s in self.socks:
            try: s.shutdown(socket.SHUT_RDWR)
            except OSError: pass
        self.socks = []; time.sleep(0.2)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a): pass

    def setup(self):
        super().setup(); self.server.conns += 1; self.server.socks.append(self.connection)

    def reply(self, obj, code=200):
        b = json.dumps(obj).encode()
        self.send_response(code); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

    def do_GET(self):
        if self.path.startswith("/store"):
            assert "Authorization" not in self.headers
            return self.reply([["1"]])
        self.reply({"statement_id": "s", "status": {"state": "RUNNING"}})

    def do_POST(self):
        m = self.server
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path.endswith("/cancel"):
            m.cancels += 1; return self.reply({})
        m.posts += 1; m.tokens.append(self.headers["Authorization"].split()[-1])
        if m.mode in ("drop-once", "drop"):  # takes the request, closes without an answer
            if m.mode == "drop-once": m.mode = ""
            self.close_connection = True; self.connection.shutdown(socket.SHUT_RDWR); return
        if m.mode == "400":
            return self.reply({"message": "mock says no"}, 400)
        if m.mode == "running":
            return self.reply({"statement_id": "s", "status": {"state": "RUNNING"}})
        res = {"data_array": [["1"]]} if body["disposition"] == "INLINE" else {
            "external_links": [{"external_link": f"http://127.0.0.1:{m.store.server_address[1]}/store"}]}
        self.reply({"statement_id": "s", "status": {"state": "SUCCEEDED"}, "result": res})


api, store = Mock(), Mock(); api.store = store
for m in (api, store): threading.Thread(target=m.serve_forever, daemon=True).start()
T = tempfile.mkdtemp(prefix="dbx-reuse-"); pg = T + "/pg"; fails = []
shutil.copytree(PREFIX, pg, symlinks=True)
shutil.copy(SO, pg + "/lib/postgresql/databricks_fdw.so")
with socket.socket() as s: s.bind(("127.0.0.1", 0)); PORT = s.getsockname()[1]
run = lambda *a: subprocess.run(a, check=True, capture_output=True, text=True)


class Session:
    """one psql = one backend"""
    def __init__(self):
        self.p = subprocess.Popen([pg + "/bin/psql", "-XqAt", "-h", "127.0.0.1", "-p", str(PORT), "-U", "og", "postgres"],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

    def q(self, sql):
        self.p.stdin.write(sql + "\n\\echo @@\n"); self.p.stdin.flush(); out = []
        for line in self.p.stdout:
            if line.strip() == "@@": break
            out.append(line.strip())
        return "\n".join(out)

    def close(self): self.p.stdin.close(); return self.p.wait(20)


def check(name, got, want):
    ok = got == want; print(("ok   " if ok else "FAIL ") + name, "" if ok else f"got {got!r}, want {want!r}")
    if not ok: fails.append(name)


try:
    run(pg + "/bin/initdb", "-D", T + "/data", "-U", "og", "--auth=trust", "-E", "UTF8", "--no-locale")
    run(pg + "/bin/pg_ctl", "-D", T + "/data", "-l", T + "/log", "-w", "-o", f"-p {PORT} -c listen_addresses=127.0.0.1 -c unix_socket_directories=", "start")
    s = Session()
    print(s.q(f"""CREATE EXTENSION databricks_fdw;
CREATE SERVER w FOREIGN DATA WRAPPER databricks_fdw OPTIONS (host 'http://127.0.0.1:{api.server_address[1]}', warehouse_id 'x');
CREATE ROLE r2; GRANT USAGE ON FOREIGN SERVER w TO r2;
CREATE USER MAPPING FOR og SERVER w OPTIONS (password 'tok-og');
CREATE USER MAPPING FOR r2 SERVER w OPTIONS (password 'tok-r2');
CREATE FOREIGN TABLE t (a int) SERVER w OPTIONS (table 'c.s.t'); GRANT SELECT ON t TO r2;"""))
    Q = "SELECT a FROM t;"
    api.reset(); store.reset()
    check("five statements answer", [s.q(Q) for _ in range(5)], ["1"] * 5)
    check("five statements, one connection to the warehouse and one to the store", (api.conns, store.conns), (1, 1))
    s2 = Session(); s2.q(Q); check("another session has its own", (api.conns, store.conns), (2, 2)); check("session ends cleanly", s2.close(), 0)

    api.hang_up(); store.hang_up(); api.reset(); store.reset()
    check("closed while idle: next statement answers", s.q(Q), "1")
    check("closed while idle: sent once, on a new connection", (api.posts, api.conns), (1, 1))

    api.reset(); api.mode = "drop-once"
    check("closed on receipt: answered after one resend", (s.q(Q), api.posts), ("1", 2))
    api.reset(); api.mode = "drop"
    r = s.q(Q); check("warehouse keeps closing: an error after one resend", ("ERROR" in r, api.posts), (True, 2))
    s3 = Session(); api.reset(); api.mode = "drop"
    r = s3.q(Q); check("new connection closed: an error, not resent", ("ERROR" in r, api.posts), (True, 1)); s3.close()

    api.reset(); check("recovers", s.q(Q), "1")
    api.reset(); api.mode = "400"
    r = s.q(Q); check("HTTP 400: message kept, not resent", ("mock says no" in r, api.posts), (True, 1))
    api.mode = ""; check("HTTP 400: connection still good", (s.q(Q), api.conns), ("1", 0))

    api.reset(); api.mode = "running"
    r = s.q("SET statement_timeout='700ms'; " + Q + " RESET statement_timeout;")
    check("statement_timeout: cancelled on the warehouse too", ("statement timeout" in r, api.cancels), (True, 1))
    api.mode = ""; check("statement_timeout: next statement gets its own answer", s.q(Q), "1")

    api.reset(); s.q(Q); s.q("SET ROLE r2;"); s.q(Q); s.q("RESET ROLE;"); s.q(Q)
    check("each role's own token on the shared connection", (api.tokens, api.conns), (["tok-og", "tok-r2", "tok-og"], 0))
    check("session ends cleanly after all this", s.close(), 0)
    log = open(T + "/log").read(); check("no crash in the server log", "terminated by signal" in log, False)
finally:
    subprocess.run([pg + "/bin/pg_ctl", "-D", T + "/data", "-m", "immediate", "stop"], capture_output=True)
    shutil.rmtree(T, ignore_errors=True)
print("FAILED: " + ", ".join(fails) if fails else "all passed"); sys.exit(bool(fails))
