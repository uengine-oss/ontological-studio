# patches/ontological

Studio's own changes to the Ontological engine, applied by `scripts/fetch-sources.sh` on top of
ontological-db `main` (`patch -p1 --forward`, in file-name order).

None at the moment. Patches 0001–0016 (fabric statements and engines, one FDW server per
connection, Bolt reconnect, temporal and string functions, plain columns in projections, …) went
upstream on 2026-12-16 (ontological-db `39e8e2b`…`884c94c`) and were removed here; they are in
this repository's history before that date. Existing project databases need
`scripts/migrations/ontological-0005-engine-2026-12.sql` with the new engine.
