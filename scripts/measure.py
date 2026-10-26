"""Measure the packaged app on a real run: cold/warm start, RSS per process,
idle CPU, disk. Run with the app's own Python (it has the neo4j driver):

  runtime/studio/python/bin/python3 -I scripts/measure.py [--user-data DIR] [--runs 2]
"""
import argparse, json, os, platform, signal, subprocess, sys, time, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP = os.path.join(ROOT, "dist/mac-arm64" if platform.machine() == "arm64" else "dist/mac", "Ontological Studio.app")
EXE = os.path.join(APP, "Contents/MacOS/Ontological Studio")


def du(path):
    out = subprocess.run(["du", "-sk", path], capture_output=True, text=True).stdout.split()
    return int(out[0]) * 1024 if out else 0


def ps_table():
    out = subprocess.run(["ps", "-axo", "pid=,ppid=,rss=,time=,command="], capture_output=True, text=True).stdout
    rows = {}
    for line in out.splitlines():
        parts = line.split(None, 4)
        if len(parts) < 5:
            continue
        pid, ppid, rss, t, cmd = parts
        rows[int(pid)] = dict(pid=int(pid), ppid=int(ppid), rss=int(rss) * 1024, cpu=cpu_seconds(t), cmd=cmd)
    return rows


def cpu_seconds(t):
    # [[dd-]hh:]mm:ss.cc
    days = 0
    if "-" in t:
        d, t = t.split("-", 1); days = int(d)
    parts = [float(p) for p in t.split(":")]
    while len(parts) < 3:
        parts.insert(0, 0.0)
    h, m, s = parts
    return days * 86400 + h * 3600 + m * 60 + s


def tree(root_pid):
    rows = ps_table()
    keep, frontier = {}, [root_pid]
    while frontier:
        p = frontier.pop()
        if p in rows and p not in keep:
            keep[p] = rows[p]
            frontier += [r["pid"] for r in rows.values() if r["ppid"] == p]
    return keep


def label(cmd):
    c = cmd
    if "ontological-bolt" in c: return "ontological-bolt"
    if "/runtime/pg/bin/postgres" in c: return "postgres (postmaster)"
    if c.startswith("postgres:"): return "postgres (backend/worker)"
    if "portal/server/index.js" in c: return "ontological-portal (node)"
    if "uvicorn" in c: return "studio-backend (python)"
    if "ontology_mcp" in c: return "studio-mcp (python)"
    if "Helper (Renderer)" in c: return "electron renderer"
    if "Helper (GPU)" in c: return "electron gpu"
    if "Helper" in c: return "electron helper (network/utility)"
    if "MacOS/Ontological Studio" in c: return "electron main"
    return c[:60]


def group(procs):
    g = {}
    for r in procs.values():
        k = label(r["cmd"])
        e = g.setdefault(k, {"count": 0, "rss_mb": 0.0})
        e["count"] += 1; e["rss_mb"] += r["rss"] / 2**20
    return {k: {"count": v["count"], "rss_mb": round(v["rss_mb"], 1)} for k, v in sorted(g.items())}


def status(ud):
    try:
        ports = json.load(open(os.path.join(ud, "ports.json")))
        with urllib.request.urlopen(f"http://127.0.0.1:{ports['web']}/app/status", timeout=1) as r:
            return json.load(r)
    except Exception:
        return None


def one_run(ud, idle_s, workload):
    env = {k: v for k, v in os.environ.items() if k != "ELECTRON_RUN_AS_NODE"}
    env["ONTOLOGY_LITE_USER_DATA"] = ud
    fresh = not os.path.exists(os.path.join(ud, "pgdata", "PG_VERSION"))
    timings_file = os.path.join(ud, "logs", "boot-timings.json")
    before = os.path.getmtime(timings_file) if os.path.exists(timings_file) else 0
    t0 = time.time()
    p = subprocess.Popen([EXE], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    peak = 0
    while time.time() - t0 < 300:
        procs = tree(p.pid)
        peak = max(peak, sum(r["rss"] for r in procs.values()))
        if os.path.exists(timings_file) and os.path.getmtime(timings_file) > before:
            break
        time.sleep(0.25)
    ui_ready = time.time() - t0
    boot = json.load(open(timings_file))
    st = status(ud)
    # idle
    time.sleep(idle_s / 2)
    a = tree(p.pid); ta = time.time()
    time.sleep(idle_s / 2)
    b = tree(p.pid); tb = time.time()
    cpu_pct = {}
    for pid, r in b.items():
        if pid in a:
            k = label(r["cmd"])
            cpu_pct[k] = cpu_pct.get(k, 0) + (r["cpu"] - a[pid]["cpu"]) / (tb - ta) * 100
    idle = {"processes": len(b), "rss_total_mb": round(sum(r["rss"] for r in b.values()) / 2**20, 1),
            "by_process": group(b), "cpu_percent_total": round(sum(cpu_pct.values()), 2),
            "cpu_percent_by_process": {k: round(v, 2) for k, v in sorted(cpu_pct.items())}}
    work = None
    if workload and st:
        from neo4j import GraphDatabase
        sec = json.load(open(os.path.join(ud, "secrets.json")))
        d = GraphDatabase.driver(f"bolt://127.0.0.1:{st['ports']['bolt']}", auth=("og", sec["pgPassword"]))
        q = ("MATCH (c:Claim)-[:ABOUT]->(so:SalesOrder)-[:PLACED_BY]->(cu:Customer) "
             "RETURN c.ticket_no, c.severity, so.so_no, cu.name ORDER BY c.ticket_no")
        q2 = ("MATCH (sh:Shipment)-[:SHIPS]->(po:PurchaseOrder)-[:ORDERED_FROM]->(s:Supplier) "
              "WHERE sh.delay_days > 0 RETURN sh.shipment_no, s.name ORDER BY sh.delay_days DESC")
        lat = []
        with d.session(database="ontology") as s:
            for i in range(200):
                t = time.perf_counter(); rows = list(s.run(q if i % 2 else q2)); lat.append((time.perf_counter() - t) * 1000)
        d.close()
        lat.sort()
        w = tree(p.pid)
        work = {"queries": 200, "p50_ms": round(lat[100], 2), "p95_ms": round(lat[190], 2),
                "rss_total_mb_after": round(sum(r["rss"] for r in w.values()) / 2**20, 1), "by_process": group(w)}
    # quit
    tq = time.time()
    p.send_signal(signal.SIGTERM)
    p.wait(timeout=60)
    left = [r for r in ps_table().values() if ud in r["cmd"] or "Ontological Studio.app" in r["cmd"]]
    return {"fresh_data_dir": fresh, "ui_ready_s": round(ui_ready, 2), "boot_timings_ms": boot["timings"],
            "peak_rss_during_boot_mb": round(peak / 2**20, 1), "idle_after_s": idle_s, "idle": idle,
            "workload": work, "quit_s": round(time.time() - tq, 2), "leftover_processes": len(left)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--user-data", default=os.path.join(ROOT, ".cache", "measure-userdata"))
    ap.add_argument("--runs", type=int, default=2)
    ap.add_argument("--idle", type=int, default=60)
    ap.add_argument("--fresh", action="store_true")
    a = ap.parse_args()
    if a.fresh and os.path.exists(a.user_data):
        subprocess.run(["rm", "-rf", a.user_data])
    runs = [one_run(a.user_data, a.idle, workload=(i == a.runs - 1)) for i in range(a.runs)]
    out = {
        "machine": subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"], capture_output=True, text=True).stdout.strip(),
        "ram_gb": int(subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True).stdout) // 2**30,
        "macos": subprocess.run(["sw_vers", "-productVersion"], capture_output=True, text=True).stdout.strip(),
        "disk": {"app_bundle_mb": round(du(APP) / 2**20, 1),
                 "zip_mb": round(sum(du(os.path.join(ROOT, "dist", f)) for f in os.listdir(os.path.join(ROOT, "dist")) if f.endswith(".zip")) / 2**20, 1),
                 "user_data_mb": round(du(a.user_data) / 2**20, 1),
                 "pgdata_mb": round(du(os.path.join(a.user_data, "pgdata")) / 2**20, 1)},
        "runs": runs,
    }
    with open(os.path.join(ROOT, "docs", "measurements.json"), "w") as f:
        json.dump(out, f, indent=2, ensure_ascii=False)
    print(json.dumps(out, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
