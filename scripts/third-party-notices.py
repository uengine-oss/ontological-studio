#!/usr/bin/env python3
"""Third-party license texts and THIRD_PARTY_NOTICES.md for the app (macOS build).

    python3 scripts/third-party-notices.py          (build-all.sh runs it last; rerun any time)

Reads what the build produced — runtime/, the downloads in .cache/dl (or their unpacked copies), the Cargo
registry in .cache/cargo, node_modules/ — plus scripts/notices/ (texts the build does not produce, see
SOURCES.txt there), and writes

    legal/third-party/<component>/   license, notice and copyright files; packaged as Resources/legal/third-party
                                     (electron-builder.yml), opened from Help › License and open-source notices
    THIRD_PARTY_NOTICES.md           component · version · license · how it is combined · source, the copyleft
                                     components' source and the written offer, and what the Windows build adds

Nothing outside legal/third-party/ and THIRD_PARTY_NOTICES.md is changed. Warnings name anything missing.
"""
import glob
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
from email.parser import HeaderParser

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "legal", "third-party")
MD = os.path.join(ROOT, "THIRD_PARTY_NOTICES.md")
STATIC = os.path.join(ROOT, "scripts", "notices")
RT = os.path.join(ROOT, "runtime")
CACHE = os.path.join(ROOT, ".cache")
DL = os.path.join(CACHE, "dl")
CONTACT = "https://www.uengine.org/contents/contactus.html"

LICENSE_FILE = re.compile(r"^(LICEN[CS]E|COPYING|COPYRIGHT|NOTICE|UNLICENSE|AUTHORS|PATENTS)", re.I)
COPYLEFT = re.compile(r"\b(A?GPL|LGPL|MPL|EPL|CDDL|EUPL|OSL)", re.I)

warnings = []
rows = []          # main table: dict(component, version, license, combined, source, folder)
groups = {}        # detailed tables: group -> list of dict(name, version, license, source, folder, note)


def warn(msg):
    warnings.append(msg)


def rel(path):
    return os.path.relpath(path, ROOT)


def read(path, binary=False):
    with open(path, "rb" if binary else "r", **({} if binary else {"encoding": "utf-8", "errors": "replace"})) as f:
        return f.read()


def write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb" if isinstance(data, bytes) else "w", **({} if isinstance(data, bytes) else {"encoding": "utf-8"})) as f:
        f.write(data)


def safe(name):
    return re.sub(r"[^A-Za-z0-9._@+-]", "_", name.replace("/", "__"))


def copy_into(folder, files):
    """Copy files (source path or (source path, name)) into legal/third-party/<folder>/; returns how many."""
    n = 0
    for f in files:
        src, name = f if isinstance(f, tuple) else (f, os.path.basename(f))
        if os.path.isdir(src):
            shutil.copytree(src, os.path.join(OUT, folder, name), dirs_exist_ok=True)
            n += 1
        elif os.path.isfile(src):
            dst = os.path.join(OUT, folder, name)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copyfile(src, dst)
            n += 1
    return n


def license_files_in(d):
    try:
        return sorted(os.path.join(d, f) for f in os.listdir(d)
                      if LICENSE_FILE.match(f) and os.path.isfile(os.path.join(d, f)))
    except OSError:
        return []


def sniff(text):
    """A license name from a license text, for packages whose metadata does not say."""
    head = text[:3000]
    if "GNU LESSER GENERAL PUBLIC LICENSE" in head and "Version 3" in head:
        return "LGPL-3.0"
    if "Apache License" in head and "Version 2.0" in head:
        return "Apache-2.0"
    if "Mozilla Public License Version 2.0" in head:
        return "MPL-2.0"
    if "Permission is hereby granted, free of charge" in head:
        return "MIT"
    if "Redistribution and use in source and binary forms" in head:
        return "BSD"
    return ""


# packages that publish no license file inside the package: the project's own, from scripts/notices/upstream/
UPSTREAM = {"pgrx": "pgrx", "pgrx-pg-sys": "pgrx", "pgrx-sql-entity-graph": "pgrx", "seahash": "seahash",
            "objc2-core-foundation": "objc2", "objc2-system-configuration": "objc2", "deepagents": "deepagents",
            "langchain-core": "langchain", "langsmith": "langsmith", "sqlite-vec": "sqlite-vec"}


def upstream(folder, name):
    d = os.path.join(STATIC, "upstream", UPSTREAM.get(name, "-"))
    return copy_into(folder, sorted(glob.glob(os.path.join(d, "*")))) if os.path.isdir(d) else 0


def stub(folder, what, license_, details):
    write(os.path.join(OUT, folder, "LICENSE-NOT-INCLUDED.txt"),
          f"{what} is published without a license file in its package.\n"
          f"Declared license: {license_ or 'not declared'}\n{details}\n"
          "The standard text of that license applies (legal/third-party/_texts/ has Apache-2.0 and GPL-3.0).\n")


def tar_member(tarball, names):
    """{name: text} for the top-level files `names` (relative to the archive's top directory), and that directory."""
    found, top = {}, None
    try:
        with tarfile.open(tarball) as t:
            for m in t:
                parts = m.name.split("/")
                if len(parts) > 1:          # not pax_global_header (GitHub archives start with one)
                    top = top or parts[0]
                if len(parts) == 2 and parts[1] in names and m.isfile():
                    found[parts[1]] = t.extractfile(m).read()
    except (OSError, tarfile.TarError) as e:
        warn(f"cannot read {rel(tarball)}: {e}")
    return found, top


def from_source(folder, tarball, unpacked_glob, names):
    """License files of something we built from a downloaded archive: from the archive, else its unpacked copy.
    Returns the archive's top-level directory name (it carries the version), or None."""
    if tarball and os.path.isfile(tarball):
        found, top = tar_member(tarball, names)
        for n, data in found.items():
            write(os.path.join(OUT, folder, n), data)
        if found:
            return top
    for d in sorted(glob.glob(unpacked_glob)):
        if copy_into(folder, [os.path.join(d, n) for n in names]):
            return os.path.basename(d)
    warn(f"{folder}: no license file found ({rel(tarball) if tarball else unpacked_glob})")
    return None


def row(component, version, license_, combined, source, folder=""):
    rows.append(dict(component=component, version=version, license=license_, combined=combined,
                     source=source, folder=folder))


def run(cmd, cwd=None, env=None):
    try:
        return subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError) as e:
        warn(f"{' '.join(cmd[:3])}…: {getattr(e, 'stderr', '') or e}".strip()[:300])
        return ""


def script_var(path, pattern, default=""):
    m = re.search(pattern, read(path)) if os.path.isfile(path) else None
    return m.group(1) if m else default


# ── Electron ─────────────────────────────────────────────────────────────────────────────────────

def electron():
    pkg = os.path.join(ROOT, "node_modules", "electron")
    if not os.path.isdir(pkg):
        warn("node_modules/electron missing — npm ci first")
        return
    ver = json.loads(read(os.path.join(pkg, "package.json")))["version"]
    env = dict(os.environ, ELECTRON_RUN_AS_NODE="1")
    out = run([os.path.join(ROOT, "node_modules", ".bin", "electron"), "-p",
               "process.versions.chrome + ' ' + process.versions.node"], env=env).split()
    chrome, node = (out + ["?", "?"])[:2]
    copy_into("electron", [os.path.join(pkg, "dist", "LICENSE"), os.path.join(pkg, "dist", "LICENSES.chromium.html")])
    copy_into("electron", sorted(glob.glob(os.path.join(STATIC, "electron-macos", "*"))))
    src = f"https://github.com/electron/electron/tree/v{ver}"
    row("Electron", ver, "MIT", "application runtime: the app's own JavaScript runs on it", src, "electron")
    row("Chromium (in Electron Framework)", chrome,
        "BSD-3-Clause and the licenses listed in LICENSES.chromium.html (incl. LGPL-2.1 Blink, MPL-2.0 NSS)",
        "statically linked into Electron Framework", f"https://chromium.googlesource.com/chromium/src/+/refs/tags/{chrome}",
        "electron")
    row("FFmpeg (Chromium build)", f"Chromium {chrome}", "LGPL-2.1-or-later",
        "dynamic library Electron Framework.framework/Libraries/libffmpeg.dylib",
        "https://chromium.googlesource.com/chromium/third_party/ffmpeg (revision in Chromium's DEPS)", "electron")
    row("Node.js (in Electron)", node, "MIT (+ bundled components, see LICENSES.chromium.html)",
        "statically linked into Electron Framework", f"https://github.com/nodejs/node/tree/v{node}", "electron")
    row("Squirrel.Mac, Mantle, ReactiveObjC", f"Electron {ver}", "MIT (Squirrel.Mac also BSD-2-Clause bsdiff)",
        "macOS frameworks inside the app bundle (Electron's auto-update support)",
        "https://github.com/Squirrel/Squirrel.Mac", "electron")


# ── npm packages ─────────────────────────────────────────────────────────────────────────────────

def npm_group(group, lock_path, modules_root, combined, note=""):
    """Every non-dev package of a lock file that is installed under modules_root."""
    if not os.path.isfile(lock_path):
        warn(f"{group}: {rel(lock_path)} missing")
        return []
    pkgs = json.loads(read(lock_path)).get("packages", {})
    items = []
    for key, meta in sorted(pkgs.items()):
        if not key or meta.get("dev") or meta.get("link"):
            continue
        d = os.path.join(modules_root, key)
        if not os.path.isdir(d):
            if not meta.get("optional"):
                warn(f"{group}: {key} in the lock file but not installed")
            continue
        pj = json.loads(read(os.path.join(d, "package.json")))
        name, ver = pj.get("name") or key.split("node_modules/")[-1], pj.get("version") or meta.get("version", "")
        lic = pj.get("license") or meta.get("license") or ""
        if isinstance(lic, dict):
            lic = lic.get("type", "")
        if not lic and isinstance(pj.get("licenses"), list):
            lic = " OR ".join(x.get("type", "") for x in pj["licenses"])
        folder = f"{group}/{safe(name)}@{ver}"
        note_ = ""
        if not copy_into(folder, license_files_in(d)):
            readme = next((os.path.join(d, f) for f in os.listdir(d) if f.lower() == "readme.md"), None)
            if readme and re.search(r"(?im)^#+\s*licen[cs]e", read(readme)) and copy_into(folder, [readme]):
                note_ = "license text in its README"
            else:
                stub(folder, f"{name} {ver}", lic, f"https://www.npmjs.com/package/{name}/v/{ver}")
                note_ = "no license file in package"
        items.append(dict(name=name, version=ver, license=lic, source=f"https://www.npmjs.com/package/{name}/v/{ver}",
                          folder=folder, note=note_))
    groups[group] = dict(items=items, combined=combined, note=note)
    return items


def frontend_paths():
    fb = os.path.join(CACHE, "build", "frontend")
    studio = os.environ.get("ONTOLOGY_STUDIO_SRC") or (
        "/Users/uengine/ontologic/ontology-studio" if os.path.isdir("/Users/uengine/ontologic/ontology-studio")
        else os.path.join(ROOT, "sources", "ontology-studio"))
    for base in (fb, os.path.join(studio, "frontend")):
        if os.path.isdir(os.path.join(base, "node_modules")):
            return os.path.join(base, "package-lock.json"), base
    return os.path.join(fb, "package-lock.json"), fb


def npm():
    npm_group("npm-app", os.path.join(ROOT, "package-lock.json"), ROOT,
              "JavaScript module in app.asar, loaded by the Electron main process")
    npm_group("npm-portal", os.path.join(RT, "portal", "package-lock.json"), os.path.join(RT, "portal"),
              "JavaScript module of the Ontological portal server (separate process on Electron's Node.js)")
    lock, base = frontend_paths()
    items = npm_group("npm-frontend", lock, base,
                      "bundled into the Studio web app (runtime/frontend/assets)",
                      "vue's runtime dependencies in the lock file include its template compiler (@vue/compiler-*, "
                      "@babel/parser, postcss …), which Vite runs at build time; they are listed for completeness.")
    # resources/codeapp/runtime: vue.js and echarts.min.js as files, served to generated code apps
    cr = os.path.join(ROOT, "resources", "codeapp", "runtime")
    have = {i["name"]: i for i in items}
    for fname, pkg, pat in (("vue.js", "vue", r"vue v([\d.]+)"), ("echarts.min.js", "echarts", r'version:"([\d.]+)"')):
        p = os.path.join(cr, fname)
        if not os.path.isfile(p):
            continue
        m = re.search(pat, read(p)[:400000])
        ver = m.group(1) if m else "?"
        src = have.get(pkg)
        folder = f"codeapp-runtime/{pkg}@{ver}"
        if src and src["version"] == ver:
            copy_into(folder, sorted(glob.glob(os.path.join(OUT, src["folder"], "*"))))
        else:
            warn(f"resources/codeapp/runtime/{fname} is {pkg} {ver}; the frontend has {src and src['version']} — "
                 "its license files were not found")
        row(f"{pkg} (resources/codeapp/runtime/{fname})", ver, (src or {}).get("license", ""),
            "script file served to the code apps the app generates", f"https://www.npmjs.com/package/{pkg}/v/{ver}",
            folder)
    # Leaflet: not in any lock file — the folder carries its own LICENSE
    lf = os.path.join(cr, "leaflet")
    if os.path.isfile(os.path.join(lf, "leaflet.js")):
        m = re.search(r"Leaflet ([\d.]+)", read(os.path.join(lf, "leaflet.js"))[:400])
        ver = m.group(1) if m else "?"
        folder = f"codeapp-runtime/leaflet@{ver}"
        copy_into(folder, [os.path.join(lf, "LICENSE")])
        row("leaflet (resources/codeapp/runtime/leaflet)", ver, "BSD-2-Clause",
            "script, stylesheet and images served to the code apps the app generates (maps)",
            f"https://www.npmjs.com/package/leaflet/v/{ver}", folder)


# ── PostgreSQL, extensions, FDWs and client libraries ────────────────────────────────────────────

def postgres():
    pg = os.path.join(RT, "pg")
    if not os.path.isdir(pg):
        warn("runtime/pg missing — scripts/build-all.sh first")
        return
    env_sh = os.path.join(ROOT, "scripts", "env.sh")
    fdw_sh = os.path.join(ROOT, "scripts", "build-fdw.sh")
    pgv = (run([os.path.join(pg, "bin", "pg_config"), "--version"]).split() or ["", ""])[-1] \
        or script_var(env_sh, r"PG_VERSION:-([\d.]+)")
    vec = script_var(env_sh, r"PGVECTOR_VERSION:-([\d.]+)")
    from_source("postgresql", os.path.join(DL, f"postgresql-{pgv}.tar.bz2"),
                os.path.join(CACHE, "src", f"postgresql-{pgv}"), ["COPYRIGHT"])
    row("PostgreSQL (server, client tools, libpq, postgres_fdw)", pgv, "PostgreSQL",
        "separate process (server and client tools); built from source without readline, ICU, OpenSSL",
        f"https://ftp.postgresql.org/pub/source/v{pgv}/postgresql-{pgv}.tar.bz2", "postgresql")
    if os.path.isfile(os.path.join(pg, "lib", "postgresql", "vector.dylib")):
        from_source("pgvector", os.path.join(DL, f"pgvector-{vec}.tar.gz"),
                    os.path.join(CACHE, "src", f"pgvector-{vec}"), ["LICENSE"])
        row("pgvector", vec, "PostgreSQL", "extension module loaded by the PostgreSQL server",
            f"https://github.com/pgvector/pgvector/archive/refs/tags/v{vec}.tar.gz", "pgvector")

    fdw_src = {
        "mysql_fdw": "https://github.com/EnterpriseDB/mysql_fdw/archive/refs/tags/REL-{u}.tar.gz",
        "oracle_fdw": "https://github.com/laurenz/oracle_fdw/archive/refs/tags/ORACLE_FDW_{u}.tar.gz",
        "tds_fdw": "https://github.com/tds-fdw/tds_fdw/archive/refs/tags/v{v}.tar.gz",
    }
    fdw_lic = {"mysql_fdw": "PostgreSQL (EnterpriseDB)", "oracle_fdw": "PostgreSQL (CYBERTEC, Stadt Wien)",
               "tds_fdw": "PostgreSQL (Geoff Montee)"}
    lib = os.path.join(pg, "lib")
    for name, url in fdw_src.items():
        if not os.path.isfile(os.path.join(lib, "postgresql", f"{name}.dylib")):
            continue
        v = script_var(fdw_sh, rf"{name}-([\d.]+)\.tar\.gz")
        from_source(name, os.path.join(DL, f"{name}-{v}.tar.gz"), os.path.join(CACHE, "fdw", "b", f"{name}-*"), ["LICENSE"])
        row(name, v, fdw_lic[name], "extension module loaded by the PostgreSQL server",
            url.format(v=v, u=v.replace(".", "_")), name)

    if os.path.isfile(os.path.join(lib, "libmariadb.3.dylib")):
        v = script_var(fdw_sh, r"MDB=mariadb-connector-c-([\d.]+)")
        from_source("mariadb-connector-c", os.path.join(DL, f"mariadb-connector-c-{v}.tar.gz"),
                    os.path.join(CACHE, "fdw", "src", f"mariadb-connector-c-{v}"), ["COPYING.LIB", "README"])
        row("MariaDB Connector/C", v, "LGPL-2.1-or-later",
            "dynamic library lib/libmariadb.3.dylib, loaded at run time by mysql_fdw; built unmodified "
            "(auth plugins compiled in, no parsec)",
            f"https://github.com/mariadb-corporation/mariadb-connector-c/archive/refs/tags/v{v}.tar.gz",
            "mariadb-connector-c")
    if os.path.isfile(os.path.join(lib, "libsybdb.5.dylib")):
        top = from_source("freetds", os.path.join(DL, "freetds-patched.tar.gz"),
                          os.path.join(CACHE, "fdw", "src", "freetds-*"), ["COPYING_LIB.txt", "AUTHORS.md"])
        v = (top or "freetds-?").split("-", 1)[1]
        row("FreeTDS (DB-Library, libsybdb)", v, "LGPL-2.0-or-later",
            "dynamic library lib/libsybdb.5.dylib, linked by tds_fdw; built unmodified (no tools, no ODBC)",
            f"https://www.freetds.org/files/stable/freetds-{v}.tar.gz", "freetds")
    if os.path.isfile(os.path.join(lib, "libssl.3.dylib")):
        v = script_var(fdw_sh, r"OSSL=openssl-([\d.]+)")
        from_source("openssl", os.path.join(DL, f"openssl-{v}.tar.gz"),
                    os.path.join(CACHE, "fdw", "src", f"openssl-{v}"), ["LICENSE.txt"])
        row("OpenSSL (libssl, libcrypto)", v, "Apache-2.0",
            "dynamic libraries lib/libssl.3.dylib, libcrypto.3.dylib, used by MariaDB Connector/C and FreeTDS",
            f"https://github.com/openssl/openssl/releases/download/openssl-{v}/openssl-{v}.tar.gz", "openssl")
    oracle(os.path.join(lib, "oracle"))


ORACLE = None   # (version, terms title, license file name) for the Oracle section


def oracle(d):
    global ORACLE
    if not os.path.isdir(d):
        return
    shipped = sorted(glob.glob(os.path.join(d, "BASIC_*LICENSE*")))
    if not shipped:
        warn("runtime/pg/lib/oracle has no BASIC_*LICENSE — rerun `bash scripts/build-fdw.sh install`: Oracle's "
             "terms allow redistribution only with a copy of the license (taking it from .cache for legal/ now)")
    src = shipped or sorted(glob.glob(os.path.join(CACHE, "fdw", "prefix", "instantclient", "BASIC_*LICENSE*")))
    if not src:
        warn("Oracle Instant Client: license file not found anywhere — do not ship this build")
        return
    readme = sorted(glob.glob(os.path.join(os.path.dirname(src[0]), "BASIC_*README*")))
    copy_into("oracle-instant-client", src + readme)
    text = read(src[0])
    title = next((t for t in ("Oracle Free Distribution, Hosting, and Use Terms and Conditions",
                              "Oracle Free Use Terms and Conditions") if t in text), "Oracle license")
    m = re.search(r"Client Shared Library 64-bit - ([\d.]+)", read(readme[0])) if readme else None
    clnt = sorted(glob.glob(os.path.join(d, "libclntsh.dylib.*.*")), key=len)
    ver = m.group(1) if m else (os.path.basename(clnt[-1]).split("dylib.")[-1] if clnt else "?")
    ORACLE = (ver, title, os.path.basename(src[0]))
    row("Oracle Instant Client Basic Light", ver, f"Proprietary — {title}",
        "dynamic libraries in lib/oracle, linked by oracle_fdw; redistributed unmodified",
        "https://www.oracle.com/database/technologies/instant-client.html (no source; not open source)",
        "oracle-instant-client")


# ── Ontological DB (Rust) and its crates ─────────────────────────────────────────────────────────

def ontological_src():
    for d in (os.path.join(ROOT, "vendor", "ontological"), os.path.join(ROOT, "sources", "ontological")):
        if os.path.isdir(os.path.join(d, "engine")):
            return d
    return None


def cargo_toml_version(path):
    return script_var(path, r'(?m)^version\s*=\s*"([^"]+)"', "?")


def rust():
    og = ontological_src()
    if not og:
        warn("Ontological sources missing (vendor/ontological, sources/ontological)")
        return
    ver = cargo_toml_version(os.path.join(og, "engine", "Cargo.toml"))
    write(os.path.join(OUT, "ontological-db", "LICENSE"), read(os.path.join(STATIC, "Apache-2.0.txt")))
    write(os.path.join(OUT, "ontological-db", "NOTICE"),
          "Ontological DB (PostgreSQL extension `ontological`, Bolt gateway `ontological-bolt`, portal)\n"
          "Copyright 2026 uEngine Solutions and the Ontological DB contributors.\n\n"
          "Licensed under the Apache License, Version 2.0 (LICENSE in this folder), as declared by its repository:\n"
          "https://github.com/uengine-oss/ontological-db\n")
    row("Ontological DB: extension `ontological`, `ontological-bolt`, portal (uEngine Solutions)", ver, "Apache-2.0",
        "extension module loaded by the PostgreSQL server; Bolt gateway and portal are separate processes",
        "https://github.com/uengine-oss/ontological-db (build: sources/ontological in this repository)", "ontological-db")

    cargo = os.path.join(CACHE, "cargo", "bin", "cargo")
    if not os.path.isfile(cargo):
        cargo = shutil.which("cargo") or ""
    if not cargo:
        warn("cargo not found — Rust crate licenses not collected (scripts/build-toolchain.sh)")
        return
    env = dict(os.environ, CARGO_HOME=os.path.join(CACHE, "cargo"), RUSTUP_HOME=os.path.join(CACHE, "rustup"))
    env["PATH"] = os.path.dirname(cargo) + os.pathsep + env.get("PATH", "")
    triple = ("aarch64" if platform.machine() == "arm64" else "x86_64") + "-apple-darwin"
    crates = {}
    pg16 = ["--no-default-features", "--features", "pg16"]
    parts = [(os.path.join(og, "engine"), "extension", pg16), (os.path.join(og, "bolt"), "bolt", [])]
    # the data fabric's Rust connectors (scripts/build-connectors.sh), each its own extension module
    for c in ("og_connectors", "databricks_fdw", "og_fabric"):
        if os.path.isfile(os.path.join(ROOT, "fdw", c, "Cargo.lock")):
            parts.append((os.path.join(ROOT, "fdw", c), c, pg16))
    for d, label, extra in parts:
        out = run([cargo, "tree", "--offline", "--locked", "-e", "normal,no-proc-macro", "--target", triple,
                   "--prefix", "none", "--format", "{p}|{l}|{r}"] + extra, cwd=d, env=env)
        meta = run([cargo, "metadata", "--offline", "--locked", "--format-version", "1", "--filter-platform", triple]
                   + extra, cwd=d, env=env)
        dirs = {}
        if meta:
            for p in json.loads(meta)["packages"]:
                dirs[(p["name"], p["version"])] = (os.path.dirname(p["manifest_path"]), p.get("license_file"))
        for line in out.splitlines():
            line = line.replace(" (*)", "").strip()
            m = re.match(r"^(\S+) v(\S+)(?: \(([^)]*)\))?\|([^|]*)\|(.*)$", line)
            if not m or (m.group(3) and not m.group(3).startswith("proc-macro")):
                continue   # the workspace crate itself (a path dependency)
            name, v, lic, repo = m.group(1), m.group(2), m.group(4), m.group(5)
            c = crates.setdefault((name, v), dict(name=name, version=v, license=lic, repo=repo, used=set()))
            c["used"].add(label)
            c["dir"] = dirs.get((name, v), (None, None))
    items = []
    for (name, v), c in sorted(crates.items()):
        folder = f"rust-crates/{name}-{v}"
        cdir, lfile = c.get("dir") or (None, None)
        if not cdir:
            hits = glob.glob(os.path.join(CACHE, "cargo", "registry", "src", "*", f"{name}-{v}"))
            cdir = hits[0] if hits else None
        files = license_files_in(cdir) if cdir else []
        if cdir and lfile:
            files.append(os.path.join(cdir, lfile))
        if cdir and os.path.isdir(os.path.join(cdir, "LICENSES")):
            files.append(os.path.join(cdir, "LICENSES"))
        note = ""
        if not copy_into(folder, sorted(set(files))):
            if upstream(folder, name):
                note = "license file from the project's repository"
            else:
                stub(folder, f"Rust crate {name} {v}", c["license"], f"https://crates.io/crates/{name}/{v}  {c['repo']}")
                note = "no license file in package"
        items.append(dict(name=name, version=v, license=c["license"], source=f"https://crates.io/crates/{name}/{v}",
                          folder=folder, note=(" + ".join(sorted(c["used"])) + ("; " + note if note else ""))))
    # supabase-wrappers is built from a patched copy (a path dependency, so not in the tree above)
    if any(label in ("og_connectors", "databricks_fdw") for _, label, _ in parts):
        hits = glob.glob(os.path.join(CACHE, "cargo", "registry", "src", "*", "supabase-wrappers-0.2.4"))
        copy_into("rust-crates/supabase-wrappers-0.2.4", sorted(set(license_files_in(hits[0])))) if hits else \
            stub("rust-crates/supabase-wrappers-0.2.4", "Rust crate supabase-wrappers 0.2.4", "Apache-2.0",
                 "https://crates.io/crates/supabase-wrappers/0.2.4")
        items.append(dict(name="supabase-wrappers", version="0.2.4", license="Apache-2.0",
                          source="https://crates.io/crates/supabase-wrappers/0.2.4", folder="rust-crates/supabase-wrappers-0.2.4",
                          note="og_connectors + databricks_fdw; modified (fdw/vendor/supabase-wrappers-0.2.4.patch)"))
    groups["rust-crates"] = dict(items=items, combined="statically linked into ontological.dylib (extension), "
                                 "runtime/bin/ontological-bolt (bolt), og_connectors and databricks_fdw (data fabric "
                                 "connectors); the note column says which", note="")


# ── Python ───────────────────────────────────────────────────────────────────────────────────────

CLASSIFIER = {"MIT License": "MIT", "BSD License": "BSD", "Apache Software License": "Apache-2.0",
              "Mozilla Public License 2.0 (MPL 2.0)": "MPL-2.0", "ISC License (ISCL)": "ISC",
              "Python Software Foundation License": "PSF-2.0",
              "GNU Lesser General Public License v3 (LGPLv3)": "LGPL-3.0"}


def python_group(group, site, combined):
    if not site or not os.path.isdir(site):
        warn(f"{group}: site-packages missing ({site})")
        return
    items = []
    for di in sorted(glob.glob(os.path.join(site, "*.dist-info"))):
        mp = os.path.join(di, "METADATA")
        if not os.path.isfile(mp):
            continue
        msg = HeaderParser().parsestr(read(mp))
        name, ver = msg.get("Name", ""), msg.get("Version", "")
        lic = (msg.get("License-Expression") or "").strip()
        field = (msg.get("License") or "").strip()
        if not lic and field and len(field) < 80 and "\n" not in field:
            lic = field
        if not lic:
            cls = [c.split(" :: ")[-1] for c in msg.get_all("Classifier") or [] if c.startswith("License ::")]
            lic = " OR ".join(CLASSIFIER.get(c, c) for c in cls if c != "OSI Approved")
        folder = f"{group}/{safe(name)}-{ver}"
        files = license_files_in(di)
        if os.path.isdir(os.path.join(di, "licenses")):
            files.append(os.path.join(di, "licenses"))
        for lf in msg.get_all("License-File") or []:
            for cand in (os.path.join(di, lf), os.path.join(di, "licenses", lf)):
                if os.path.isfile(cand) and not cand.startswith(os.path.join(di, "licenses") + os.sep):
                    files.append((cand, os.path.basename(lf)))
        note = ""
        if copy_into(folder, files):
            if not lic:
                first = next((f for f in glob.glob(os.path.join(OUT, folder, "**", "*"), recursive=True)
                              if os.path.isfile(f)), None)
                lic = sniff(read(first)) if first else ""
                note = "license from its license file"
        else:
            if not lic and field:
                lic = sniff(field) or field.splitlines()[0][:60]
            if upstream(folder, name):
                note = "license file from the project's repository"
            else:
                stub(folder, f"Python package {name} {ver}", lic,
                     f"https://pypi.org/project/{name}/{ver}/  author: {msg.get('Author') or msg.get('Author-email') or '?'}")
                note = "no license file in package"
        if name.lower().startswith("psycopg"):
            copy_into(folder, [(os.path.join(STATIC, "GPL-3.0.txt"), "GPL-3.0.txt")])
            note = (note + "; " if note else "") + "LGPL-3.0 with the GPL-3.0 text it builds on"
        items.append(dict(name=name, version=ver, license=lic, source=f"https://pypi.org/project/{name}/{ver}/",
                          folder=folder, note=note))
    groups[group] = dict(items=items, combined=combined, note="")


def cpython():
    py = os.path.join(RT, "studio", "python")
    exe = os.path.join(py, "bin", "python3")
    if not os.path.isfile(exe):
        warn("runtime/studio/python missing")
        return
    info = run([exe, "-I", "-S", "-c",
                "import json, platform, ssl, sqlite3, pyexpat, _decimal; print(json.dumps(dict("
                "py=platform.python_version(), ssl=ssl.OPENSSL_VERSION.split()[1], sqlite=sqlite3.sqlite_version, "
                "expat=pyexpat.EXPAT_VERSION.split('_')[-1], mpdec=_decimal.__libmpdec_version__)))"])
    v = json.loads(info) if info.strip() else {}
    build = read(os.path.join(py, "BUILD")).strip() if os.path.isfile(os.path.join(py, "BUILD")) else "?"
    static_rel = script_var(os.path.join(STATIC, "SOURCES.txt"), r"\+(\d{8})-")
    if static_rel and build != "?" and static_rel != build:
        warn(f"runtime/studio/python is python-build-standalone {build}, scripts/notices/python-build-standalone "
             f"is from {static_rel} — refresh it (scripts/notices/SOURCES.txt)")
    copy_into("cpython", [p for p in glob.glob(os.path.join(py, "lib", "python3.*", "LICENSE.txt"))])
    copy_into("cpython", sorted(glob.glob(os.path.join(STATIC, "python-build-standalone", "*"))))
    pyv = v.get("py", "?")
    row("CPython (python-build-standalone build)", f"{pyv} ({build})", "PSF-2.0",
        "separate processes: Studio backend, kinetic-action, sample services",
        f"https://www.python.org/downloads/source/ · https://github.com/astral-sh/python-build-standalone/releases/tag/{build}",
        "cpython")
    tcl = os.path.isfile(os.path.join(py, "lib", "libtcl8.6.dylib"))
    for comp, ver_, lic in (("OpenSSL (in CPython)", v.get("ssl", "?"), "Apache-2.0"),
                            ("SQLite (in CPython)", v.get("sqlite", "?"), "blessing (public domain)"),
                            ("expat (in CPython)", v.get("expat", "?"), "MIT"),
                            ("mpdecimal (in CPython)", v.get("mpdec", "?"), "BSD-2-Clause"),
                            ("libffi, bzip2, xz (liblzma), libuuid (in CPython)", "", "MIT · bzip2-1.0.6 · 0BSD · BSD-3-Clause")) \
            + ((("Tcl/Tk (libtcl8.6, libtk8.6)", "8.6", "TCL"),) if tcl else ()):
        row(comp, ver_, lic, "compiled into libpython / its extension modules" if "Tcl" not in comp
            else "dynamic libraries in python/lib (tkinter's, unused)", "see CPython", "cpython")


def python():
    site = sorted(glob.glob(os.path.join(RT, "studio", "python", "lib", "python3.*", "site-packages")))
    python_group("python-studio", site[0] if site else None,
                 "Python package imported by the Studio backend (runtime/studio, separate process)")
    python_group("python-kinetic", os.path.join(RT, "kinetic", "site"),
                 "Python package imported by kinetic-action and the sample services (runtime/kinetic/site)")


def uengine_other():
    studio = os.environ.get("ONTOLOGY_STUDIO_SRC") or os.path.join(ROOT, "sources", "ontology-studio")
    ver = script_var(os.path.join(studio, "cliagents", "pyproject.toml"), r'(?m)^version\s*=\s*"([^"]+)"', "?")
    write(os.path.join(OUT, "cliagents", "LICENSE"),
          "MIT License\n\nCopyright (c) 2026 uEngine\n\n"
          "Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated "
          "documentation files (the \"Software\"), to deal in the Software without restriction, including without "
          "limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the "
          "Software, and to permit persons to whom the Software is furnished to do so, subject to the following "
          "conditions:\n\nThe above copyright notice and this permission notice shall be included in all copies or "
          "substantial portions of the Software.\n\nTHE SOFTWARE IS PROVIDED \"AS IS\", WITHOUT WARRANTY OF ANY KIND, "
          "EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR "
          "PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, "
          "DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN "
          "CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.\n\n"
          "(License as declared by https://github.com/uengine-oss/cliagents — pyproject.toml and README.)\n")
    row("cliagents (uEngine Solutions)", ver, "MIT", "Python package inside the Studio backend (runtime/studio/app/cliagents)",
        "https://github.com/uengine-oss/cliagents", "cliagents")
    row("Roboto Bold (glyph outlines in the wordmark artwork)", "2.x", "Apache-2.0",
        "converted to SVG paths in src/renderer/brand-lockup.svg; no font file ships",
        "https://github.com/googlefonts/roboto", "_texts")


# ── THIRD_PARTY_NOTICES.md ───────────────────────────────────────────────────────────────────────

def cell(s):
    return str(s or "").replace("|", "\\|").replace("\n", " ")


def notices_md():
    app = json.loads(read(os.path.join(ROOT, "package.json")))
    arch = "arm64" if platform.machine() == "arm64" else "x64"
    by_group = {g: groups[g]["items"] for g in groups}
    L = []
    a = L.append
    a("# Third-party notices — Ontological Studio")
    a("")
    a(f"Ontological Studio {app.get('version', '')} for macOS ({arch}) contains the components below. Each keeps its "
      "own license; the app's own license (`LICENSE`, with `LICENSE-ADDITIONAL-TERMS.md`) does not change theirs.")
    a("The full license, notice and copyright texts are in `legal/third-party/<folder>/` — in the app: "
      "**Help › License and open-source notices**, folder `third-party`.")
    a("")
    a("This file and `legal/third-party/` are generated from the build by `scripts/third-party-notices.py`; "
      "do not edit them by hand.")
    a("")
    a("## uEngine Solutions components under their own licenses")
    a("")
    a("- **Ontological DB** (the `ontological` PostgreSQL extension, the Bolt gateway `ontological-bolt` and the "
      "portal): **Apache-2.0** — <https://github.com/uengine-oss/ontological-db>. Folder `ontological-db`.")
    a("- **cliagents**: **MIT** — <https://github.com/uengine-oss/cliagents>. Folder `cliagents`.")
    a("")
    a("## Components")
    a("")
    a("| Component | Version | License | How it is combined | Source | Folder |")
    a("|---|---|---|---|---|---|")
    for r in rows:
        a(f"| {cell(r['component'])} | {cell(r['version'])} | {cell(r['license'])} | {cell(r['combined'])} | "
          f"{cell(r['source'])} | `{cell(r['folder'])}` |")
    titles = {"rust-crates": "Rust crates", "python-studio": "Python packages — Studio backend",
              "python-kinetic": "Python packages — kinetic-action", "npm-frontend": "npm packages — Studio web app",
              "npm-portal": "npm packages — Ontological portal", "npm-app": "npm packages — Electron main process"}
    for g in ("npm-app", "rust-crates", "python-studio", "python-kinetic", "npm-portal", "npm-frontend"):
        if g not in groups:
            continue
        a(f"| {titles[g]} ({len(by_group[g])}) | see below | see below | {cell(groups[g]['combined'])} | see below | `{g}/` |")
    a("")
    for g in ("npm-app", "rust-crates", "python-studio", "python-kinetic", "npm-portal", "npm-frontend"):
        if g not in groups:
            continue
        a(f"### {titles[g]}")
        a("")
        a(f"{groups[g]['combined'][0].upper() + groups[g]['combined'][1:]}." + (f" {groups[g]['note']}" if groups[g]['note'] else ""))
        a("")
        a("| Name | Version | License | Source | Note |")
        a("|---|---|---|---|---|")
        for i in by_group[g]:
            flag = " **(copyleft)**" if COPYLEFT.search(i["license"] or "") else ""
            a(f"| {cell(i['name'])} | {cell(i['version'])} | {cell(i['license'])}{flag} | {cell(i['source'])} | {cell(i['note'])} |")
        a("")

    # copyleft: where to get the source, and the written offer
    copyleft = [i for g in ("python-studio", "python-kinetic", "npm-frontend", "npm-portal", "npm-app", "rust-crates")
                for i in by_group.get(g, []) if COPYLEFT.search(i["license"] or "")]
    built = [r for r in rows if r["folder"] in ("postgresql", "pgvector", "mysql_fdw", "oracle_fdw", "tds_fdw",
                                                 "mariadb-connector-c", "freetds", "openssl", "ontological-db")]
    a("## Source code")
    a("")
    a("### Copyleft components")
    a("")
    a("These components are under licenses (LGPL, MPL) that give you the right to their source code. This is where to "
      "get the exact versions in this app:")
    a("")
    a("| Component | Version | License | Source | How we use it |")
    a("|---|---|---|---|---|")
    for r in rows:
        if COPYLEFT.search(r["license"]) and "Proprietary" not in r["license"]:
            a(f"| {cell(r['component'])} | {cell(r['version'])} | {cell(r['license'])} | {cell(r['source'])} | {cell(r['combined'])} |")
    for i in copyleft:
        a(f"| {cell(i['name'])} | {cell(i['version'])} | {cell(i['license'])} | {cell(i['source'])} (source distribution "
          "under *Download files*) | unmodified package from PyPI/npm |")
    a("")
    a("You may replace any of these libraries with your own build of the same interface: they are separate files in the "
      "app (`Contents/Resources/runtime/pg/lib/*.dylib`, the Python packages in `runtime/studio` and `runtime/kinetic/site`, "
      "`Electron Framework.framework/Libraries/libffmpeg.dylib`), and nothing in this app's terms forbids modifying them "
      "or reverse engineering the app to debug such modifications.")
    a("")
    a("### Components we build from source")
    a("")
    a("Built from the unmodified upstream archives listed in the table above, with the options in `scripts/build-postgres.sh`, "
      "`scripts/build-fdw.sh` and `scripts/build-ontological.sh` (mysql_fdw: its Makefile is pointed at the bundled client "
      "library; Ontological DB: `sources/ontological` with the patches in `patches/ontological`):")
    a("")
    for r in built:
        a(f"- {r['component']} {r['version']} — {r['source']}")
    a("")
    a("### Written offer")
    a("")
    a("For at least three years after we last distribute this version of Ontological Studio, uEngine Solutions "
      "(유엔진솔루션즈) will give anyone who asks a complete machine-readable copy of the corresponding source code of "
      "every component listed under *Copyleft components* and *Components we build from source*, in the versions in this "
      "app, together with the scripts used to build and install them, on a medium customarily used for software "
      "interchange, for a charge no more than our cost of physically performing that distribution. Ask through "
      f"<{CONTACT}>, naming the app version and platform ({app.get('version', '')}, macOS {arch}). This offer is valid "
      "for anyone in receipt of this information.")
    a("")
    if ORACLE:
        ver, title, fname = ORACLE
        a("## Oracle Instant Client")
        a("")
        a(f"`runtime/pg/lib/oracle` holds Oracle Instant Client Basic Light {ver}, used by `oracle_fdw` to reach Oracle "
          f"Database. It is not open source: it is Oracle's software under the **{title}**, whose full text ships next to "
          f"the libraries (`runtime/pg/lib/oracle/{fname}`) and in `legal/third-party/oracle-instant-client/`. "
          "We redistribute it unmodified and charge no fee for it. Under those terms you may not reverse engineer, "
          "disassemble or decompile it, must keep Oracle's notices, and must comply with U.S. and other applicable export "
          "control and sanctions laws. This app's own license does not apply to it.")
        a("")
    a("## Windows build")
    a("")
    a("The Windows installer (`scripts/win/build-windows.sh`) is assembled differently. This script runs on macOS "
      "builds only, so `legal/third-party/` does not yet cover it. Before a Windows release:")
    a("")
    a("- **PostgreSQL** comes from EDB's binaries zip (`postgresql-<version>-1-windows-x64-binaries.zip`), not from source. "
      "The zip carries third-party DLLs; verify the list against the zip. Expected: OpenSSL 3 (`libssl-3-x64.dll`, "
      "`libcrypto-3-x64.dll`, Apache-2.0); ICU (`icu*.dll`, Unicode); libxml2 and libxslt (MIT); zlib (`zlib1.dll`); "
      "lz4 (BSD-2-Clause); zstd (BSD-3-Clause); MIT Kerberos (`krb5_64.dll`, `comerr64.dll`, `gssapi64.dll`, "
      "`k5sprt64.dll`); gettext's **libintl** (`libintl-*.dll`, **LGPL-2.1-or-later**); GNU **libiconv** "
      "(`libiconv-2.dll`, **LGPL-2.1-or-later**); libwinpthread; and the Microsoft Visual C++ runtime "
      "(`vcruntime140.dll`, `msvcp140.dll`, under Microsoft's redistributable terms). Needed: their license texts "
      "(electron-builder's `runtime/pg` filter drops `doc/**`, where EDB keeps its notices), PostgreSQL's COPYRIGHT, and "
      "LGPL source for the exact libintl and libiconv versions in the zip, with the written offer above extended to them.")
    a("- **busybox-w32** (`runtime/bin/bash.exe`, also copied next to `python.exe`) is **GPL-2.0-only**. It is a separate "
      "program — Studio's local sandbox runs `bash -lc` as a subprocess — so it does not affect the license of anything "
      "else. The version is pinned (FRP-6354-g5f09fb446, checked by sha256); the binary and that version's source "
      "(`busybox-w32-FRP-6354-g5f09fb446.tgz`) are kept on this repository's `build-deps` release, which CI downloads "
      "from. Still needed: ship the GPL-2.0 text, and ship that source next to the installer or cover it with the written "
      "offer — a link to upstream alone is not enough for distribution under GPL-2.0 section 3.")
    a("- **CPython** is python-build-standalone's Windows build (OpenSSL, SQLite, libffi, bzip2, xz, zlib, mpdecimal, "
      "expat, Tcl/Tk; no GPL parts). The Python packages are their Windows wheels; `psycopg-binary` for Windows bundles "
      "libpq and OpenSSL DLLs.")
    a("- **Electron**: on Windows electron-builder writes `LICENSE.electron.txt` and `LICENSES.chromium.html` next to the "
      "executable; check `dist/win-unpacked/`.")
    a("- **No data-fabric connectors** on Windows: no Oracle Instant Client, MariaDB Connector/C, FreeTDS or their FDWs.")
    a("- pgvector and the Ontological extension are built from `sources/` as on macOS; the Rust crates are the same "
      "crates for the Windows target.")
    a("")
    write(MD, "\n".join(L))


def main():
    if not os.path.isdir(RT):
        sys.exit("runtime/ missing — build first (scripts/build-all.sh)")
    if os.path.isdir(OUT):
        shutil.rmtree(OUT)
    os.makedirs(OUT)
    copy_into("_texts", [os.path.join(STATIC, "Apache-2.0.txt"), os.path.join(STATIC, "GPL-3.0.txt")])
    electron()
    postgres()
    rust()
    cpython()
    python()
    npm()
    uengine_other()
    notices_md()
    n_files = sum(len(fs) for _, _, fs in os.walk(OUT))
    stubs = sorted(rel(os.path.dirname(p)) for p in glob.glob(os.path.join(OUT, "**", "LICENSE-NOT-INCLUDED.txt"), recursive=True))
    print(f"{rel(OUT)}: {n_files} files · {rel(MD)}: {len(rows)} components, "
          + ", ".join(f"{g} {len(v['items'])}" for g, v in groups.items()))
    if stubs:
        print(f"no license file in the package ({len(stubs)}): " + ", ".join(s.split('third-party/')[-1] for s in stubs))
    for w in warnings:
        print("WARNING:", w, file=sys.stderr)


if __name__ == "__main__":
    main()
