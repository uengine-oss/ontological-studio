# patches/ontological

Studio's own changes to the Ontological engine, applied by `scripts/fetch-sources.sh` on top of
ontological-db `main` (`patch -p1 --forward`, in file-name order).

| patch | what |
|---|---|
| 0017 | Datasources leave the engine for the `og_fabric` extension (`fdw/og_fabric`; ADR-030 in ontological-db, branch `work/fabric-split`, not upstream yet). A project database is moved when Studio opens it: `resources/migrations/ontological-0006-datasources-to-og-fabric.sql`, `src/main/postgres.js` `migrateFabric` |
| 0018 | One MATCH crosses a relationship once — two hops of a virtual relationship, and of an OPTIONAL MATCH, did not check it; `STARTS WITH`/`ENDS WITH` take `_` and `%` as characters. No change to a project database |
| 0019 | An undirected virtual relationship between nodes of one type is read both ways (half its rows were missing), a stored one from a node to itself is matched once; `exists((a)-[:R]->(b))` is whether the pattern matches (it was always true). No change to a project database |
| 0020 | A pattern over virtual relationships that can be crossed in several ways — `-[r]-`, `-[:A\|B]-`, no direction between nodes of one type — is one statement for each way, which a source is sent whole (untyped ones found nothing; undirected ones with other hops took 11 s or did not finish). `EXISTS { MATCH … }`; a variable-length walk takes a node's relationship to itself once; `-[r {k: v}]-` without a type keeps its condition; what cannot be read whole is an error. No change to a project database |
| 0021 | The check that a new virtual relationship joins any rows reads that relationship, and one row of it: it did not see the one its own statement registered, read both source tables whole, and said that nothing joins. No change to a project database |
| 0022 | Over virtual nodes: variable-length walks, `(n:A\|B)`, untyped relationships after a `WITH`, and patterns of more than 64 ways (errors, or nothing found, before); the nodes a `WITH` handed on go to the source as a list of keys. Over stored ones, three wrong answers: a fixed and a variable-length hop of one MATCH crossing the same relationship, OPTIONAL MATCH keeping the first hop of a match that failed later, `x IN [nodes]` always false. No change to a project database |
| 0023 | `count(e)` over virtual nodes is counted at the source: by the key column, not by the id the engine makes of it, which had every joined row sent over (1.7 million rows, 12–21 s → about 1 s). `count(DISTINCT e)` too for integer keys, and text keys of `postgres_fdw`/`databricks_fdw`; `count(r)` of a virtual relationship without building its value. No change to a project database |
| 0024 | Rows of virtual nodes are grouped at the source after a `WITH` too: by the columns themselves, not by their JSON (`WITH o.nm AS k, count(e)`: 13.6 s → 2.1 s for 1.7 million rows), and a node by its key and properties (`WITH o, count(e)`, `RETURN o, count(e)`: 54 s → 5 s). A `WHERE` on the groups stays above them. Not for text of `mysql_fdw`, whose source takes `a` and `A` for one. Needs the connectors built with `sort.rs` of `fdw/vendor/supabase-wrappers-0.2.4.patch`: before it, grouping by a `numeric(p,s)` column ended the server process. No change to a project database |
| 0025 | Groups sorted by a constant (`RETURN 'x' AS a, count(*) ORDER BY a`) are no longer an error. No change to a project database |
| 0026 | The engine compiles with MSVC again: an enum was compared as `u32`, which is `i32` there. The Windows build had failed since the engine update of 2026-12-16. Nothing changes on Linux and macOS |
| 0027 | A virtual relationship can be several pairs of properties, all equal; have conditions on the rows of either end; or be any of several joins (`FROM A(x, y) WHERE c = 'v' TO B(u, v) OR FROM …`). Studio makes these from an ontology's mapping by itself. **Adds to a project database** one column (`og_catalog.virtual_rel.joins`) and one function (`og_create_virtual_join`): `resources/migrations/ontological-0007-virtual-joins.sql`, run by Studio when it opens a project. An engine from before this finds no rows for such a relationship. Also: `MATCH (a)-[:R]-(b) RETURN 1` over a virtual relationship was a syntax error |

Patches 0001–0016 (fabric statements and engines, one FDW server per
connection, Bolt reconnect, temporal and string functions, plain columns in projections, …) went
upstream on 2026-12-16 (ontological-db `39e8e2b`…`884c94c`) and were removed here; they are in
this repository's history before that date. Existing project databases need
`scripts/migrations/ontological-0005-engine-2026-12.sql` with the new engine.
