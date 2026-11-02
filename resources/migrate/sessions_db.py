"""Copy Ontology Studio's sessions.db (schema registry, chat sessions, quality runs) into
Ontological Studio's — the half of an ontology that lives outside the graph.

    runtime/studio/python/bin/python3 resources/migrate/sessions_db.py OLD_SESSIONS_DB [--dry-run]

Studio lists schemas from `ontology_schemas` / `schema_classes` / `schema_relationships`, not from
the graph, so a migrated graph without these shows nothing. Every table both files have is
copied over the columns both have; a row whose key is already there is kept as it is
(INSERT OR IGNORE), so running it twice changes nothing. Stop the app first: the backend holds
the target open.
"""

from __future__ import annotations

import argparse
import os
import sqlite3
import sys
from pathlib import Path


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("source")
    ap.add_argument("--data", default=os.environ.get("ONTOLOGICAL_STUDIO_USER_DATA",
                                                     str(Path.home() / ".local/share/ontological-studio")))
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    src = sqlite3.connect(f"file:{args.source}?mode=ro", uri=True)
    dst = sqlite3.connect(Path(args.data) / "sessions.db")
    tables = lambda c: {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
    cols = lambda c, t: [r[1] for r in c.execute(f'PRAGMA table_info("{t}")')]

    for t in sorted(tables(src) & tables(dst)):
        common = [c for c in cols(src, t) if c in set(cols(dst, t))]
        rows = src.execute(f'SELECT {", ".join(f"[{c}]" for c in common)} FROM "{t}"').fetchall()
        if not rows:
            continue
        before = dst.execute(f'SELECT count(*) FROM "{t}"').fetchone()[0]
        if not args.dry_run:
            dst.executemany(
                f'INSERT OR IGNORE INTO "{t}" ({", ".join(f"[{c}]" for c in common)}) VALUES ({", ".join("?" * len(common))})',
                rows,
            )
        after = dst.execute(f'SELECT count(*) FROM "{t}"').fetchone()[0]
        print(f"{t:28s} source {len(rows):6d}  target {before} → {after}")
    if not args.dry_run:
        dst.commit()
    else:
        print("dry run — nothing written")
    return 0


if __name__ == "__main__":
    sys.exit(main())
