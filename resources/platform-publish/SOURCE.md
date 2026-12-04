# Platform publisher (bundled copy)

`ogp_*` here is Ontologic Platform's publisher, copied so that the packages this app makes are the ones
Platform validates (same hash rule, normalisation and delta rules). Do not edit them here: change them in
Platform — or, for what only this app needs, in a patch — then run `scripts/fetch-platform-publish.sh`
(copies the files below and applies `patches/platform-publish/*.patch`) and update this table.

Copied 2026-11-18 from the `ontologic-platform` working tree, `tools/` (that repository had no commit yet,
so the files are named by their sha256). Refreshed the same day for code app agents (Platform specs/010 —
`agents/agents.json`, `counts.agents`, `agent_problems`):

| file | sha256 (original) |
|---|---|
| `ogp_bundle/__init__.py` | `ec6eb35d3423b0b773bc5158e2d34e6510190bc06783af0b4c109e25bc536225` |
| `ogp_export/__init__.py` | `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855` |
| `ogp_export/fabric.py` | `fccbb5bb7bc6f85da45db8242c7f4e081880a5a2a59dcf13e4e6bfb0b4773902` |
| `ogp_export/graph_reader.py` | `4c45456b3eb0ae3141cff72d5edde1ddbf17c05297d3a24418cc1a27f3c39737` |
| `ogp_export/studio_source.py` | `33e282b873e4c3b2a2250e1577ce061c9f992f10c059377545908070ae2a5ca3` |
| `ogp_import/__init__.py` | `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855` |
| `ogp_import/chain.py` | `b7612c83ec37b8ed96939f9f6eb19cbc58c8a0d021b8c788add19a3a39146e5d` |
| `ogp_import/validate.py` | `b6dab0fb95164ba087301f897d878504c0216057699879add5fba27193463960` |
| `ogp_publish/__init__.py` | `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855` |
| `ogp_publish/__main__.py` | `e429c319f0a8510b874e5de0333002ba9ef06e7e4c47f5587d01eac615a3341b` |
| `ogp_publish/package.py` | `8dabe239e1f1429413b0776d3753ea77576a1943c30250a8ec62532f0be9f010` |

Not copied: `ogp_export/__main__.py` (the older ogp-bundle/1 exporter) and the rest of `ogp_import`
(Platform's import side) — `ogp_publish` does not import them.

Local changes (`patches/platform-publish/`) — the two files below differ from the table, the other nine are
byte for byte Platform's:

- `0001` `ogp_publish/package.py` — the manifest's `studio` also carries the app version
  (`OGP_STUDIO_VERSION`); `commit` only from a source checkout. Platform reads `studio.commit` only.
  Patched: `cffc985a06f91886d13aba3430664eb79298db85ad2ac659980c4144056aa8c4`
- `0002` `ogp_publish/__main__.py` — no sign-in, no organisation folder. Platform's CLI signs in with a
  Process GPT account (`/auth/v1/token`, `--email`, `--apikey`, a password prompt) and uploads into the folder
  of the organisation that account belongs to; this app is personal and has neither. Here the Supabase key
  ("token") comes from the environment only (`OGP_PUBLISH_TOKEN`, removed once read) and is sent as both
  `apikey` and `Authorization: Bearer` on every Storage call (list, download for a re-sync, upload); objects
  go to `<project key>/<name>.ogpp`, so the key must be unique in the bucket; `--published-by` is the
  manifest's `published_by` (free text, default: the OS user name); the `server.env` / `SUPABASE_*` fallback
  is gone. What goes into the package is untouched.
  Patched: `7875b5b7ce3ff163e1178ec6b85721ae09ab69ea08c01827e20d6a9bb622a78f`

This package's own: `studio_publish.py` — the entry the app runs (`src/main/platform-publish.js`). It calls
`ogp_publish` (as patched above) and adds one JSON line per stage and for the result or the failure, with
the failure turned into a sentence for the screen. It never writes the token.

Also this package's own: `studio_pull.py` — "Platform 에서 받아오기". Ontologic Platform now adds steps of its
own to the same chain (data-only deltas, manifest `origin.kind = "platform"`, Platform specs/012); this
module downloads the steps this PC has not taken, merges them three ways (base = this PC's last published or
pulled state, remote = the chain's head, local = the graph) and writes the result to the graph over Bolt.
`studio_publish.py` runs it (`remote`, `pull`) and refuses a publish that would overwrite a Platform step that
was not pulled (`behind`) — it does that in front of the tool's `storage_base`, so the copied `ogp_*` files
stay as they are. It uses `ogp_import/chain.py` (replay) and `ogp_publish` (Storage listing, download, local
state) only through their functions.
