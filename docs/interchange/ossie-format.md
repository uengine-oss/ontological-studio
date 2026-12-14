# Semantic-model interchange with NVIDIA Auto Ontology (Apache Ossie YAML)

Ontological Studio exchanges semantic models with NVIDIA Auto Ontology through
**File › Export / Import Semantic Model (Ossie YAML)…**. The converter is
`resources/interchange/ossie.py`. Its tests are in `resources/interchange/test_ossie.py`.
This page describes the format in our own words and gives the mapping onto a Studio ontology.

Sources (read, not copied; all Apache-2.0):

| What | Where |
|---|---|
| NVIDIA Auto Ontology, commit `2a24f5d` | [`auto_ontology/server/model_interchange/schemas.py`](https://github.com/NVIDIA/auto-ontology/blob/2a24f5d34ef6b6e168a7f22d308504d3ab36a198/auto_ontology/server/model_interchange/schemas.py), [`router.py`](https://github.com/NVIDIA/auto-ontology/blob/2a24f5d34ef6b6e168a7f22d308504d3ab36a198/auto_ontology/server/model_interchange/router.py), [`service.py`](https://github.com/NVIDIA/auto-ontology/blob/2a24f5d34ef6b6e168a7f22d308504d3ab36a198/auto_ontology/server/model_interchange/service.py), [`tests/test_model_interchange.py`](https://github.com/NVIDIA/auto-ontology/blob/2a24f5d34ef6b6e168a7f22d308504d3ab36a198/auto_ontology/server/model_interchange/tests/test_model_interchange.py), README "Apache Ossie" |
| The Ossie ↔ Auto Ontology converter NVIDIA pins (`pyproject.toml`) | [apache/ossie-converters `nvidia/` @ `cb4b46b`](https://github.com/apache/ossie-converters/tree/cb4b46b97bcdb9f2685ef2f7023b9134a4426da2/nvidia) (README, `native_converter.py`, `tests/fixtures/sales.*.yaml`) |
| The Ossie spec the converter validates against (submodule) | [apache/ossie @ `01a5488`](https://github.com/apache/ossie/tree/01a5488d840deda309aac68cc0b312c195369b8d): `core-spec/ossie-schema.json`, `core-spec/spec.md`, `validation/validate.py` |

## 1. Two dialects, one endpoint

Auto Ontology reads and writes two YAML vocabularies:

| `format` | Root | Written by |
|---|---|---|
| `auto_ontology` (native, the default) | `data_layer`, `semantic_layer`, `zones` | `AutoOntologyModelDocument` in `schemas.py` |
| `ossie` (Apache Ossie, the open standard formerly called Open Semantic Interchange) | `version`, `name`, `datasets`, … | `ossie_nvidia_auto_ontology.convert_auto_ontology_to_ossie` |

- `POST /api/model/export`: JSON body `{databases: [catalog db ids] (empty = all), format: "auto_ontology"|"ossie", include_ontology: bool}`.
  It returns YAML. With `include_ontology` (Ossie only), it returns a zip of `semantic_model.yaml`, `ontology.yaml` and `mapping.yaml`.
  Permission is `modelInterchange:export`.
- `POST /api/model/import?replace=true&embed=true` takes a multipart `file` or a raw body.
  A root holding any native key (`data_layer`, `semantic_layer`, `zones`) is read as native. Anything else goes through the Ossie converter, which rejects what it cannot read.
  `replace` defaults to **true**. Permission is `modelInterchange:import`. Every database named in the file needs a configured connection there, because SQL attributes are validated against its dialect.

**Studio exports Ossie and imports both.**

## 2. Apache Ossie document (version marker `0.2.0.dev0`)

One model per document, with its properties at the root. The legacy `semantic_model: [...]`
wrapper is rejected by NVIDIA; Studio unwraps a single-model wrapper with a note.
**Every object is `additionalProperties: false` except `ai_context`.** An unknown key anywhere else,
including a top-level `x-…` key, makes the file invalid. Vendor data goes only in `custom_extensions`.

| Object | Required | Optional |
|---|---|---|
| root | `version` (string, `const "0.2.0.dev0"`), `name` (string ≥1), `datasets` (≥1) | `description`, `ai_context`, `relationships[]`, `metrics[]` (model-scoped), `custom_extensions[]` |
| Dataset | `name` (≥1), `source` (≥1; `database.schema.table` or a query) | `primary_key` (string[] ≥1, field names), `unique_keys` (string[][] ≥1), `description`, `ai_context`, `fields[]`, `metrics[]` (dataset-scoped), `custom_extensions[]` |
| Field | `name` (≥1), `expression` | `dimension {is_time: bool}`, `label`, `description`, `datatype`, `ai_context`, `custom_extensions[]` |
| Expression | `dialects` (≥1 of DialectExpression) | — |
| DialectExpression | `dialect` (enum), `expression` (string) | — |
| Metric | `name` (≥1), `expression` | `description`, `datatype`, `ai_context`, `custom_extensions[]` |
| Relationship | `name`, `from`, `to` (dataset names), `from_columns` (≥1), `to_columns` (≥1) | `ai_context`, `custom_extensions[]` |
| CustomExtension | `vendor_name` (any string), `data` (string; JSON by convention) | — |
| AIContext | — (a string, or an object) | `instructions` (string), `synonyms` (string[]), `examples` (string[]); **extra keys allowed** |

- `dialect` enum: `ANSI_SQL`, `SNOWFLAKE`, `MDX`, `TABLEAU`, `DATABRICKS`, `MAQL`, `BIGQUERY`, `SIGMA`,
  `THOUGHTSPOT`, `DAX`, `HOLISTICS_AQL`, `OSSIE_SQL_2026`. There is no Cypher dialect.
- `datatype` enum: `String`, `Integer`, `Decimal`, `Float`, `Boolean`, `Date`, `Time`, `DateTime`,
  `DateTimeTz`, `Opaque`. `Opaque` plus a custom extension means a known type outside the vocabulary.
  `is_time` defaults to true for temporal datatypes.

Rules beyond the JSON schema (`validate.py`):

- Names are unique for datasets, model metrics and relationships, and for fields within a dataset.
- A dataset's fields and its dataset metrics share one namespace.
- A relationship's `from` and `to` must name datasets, and the two column lists must have equal length.
- `to_columns` not covering a declared key of `to` is a warning.
- A dataset metric may reference only its dataset's fields, unqualified.

What NVIDIA's reader additionally needs (`native_converter.py`):

- The version must be `0.2.x`.
- Each dataset `source` must resolve to `database.schema.table`, and must not be a query, because REST imports pass no default database.
- A field whose expression is a bare ASCII identifier, optionally qualified by the dataset or table name, is a column attribute. Any other field is a computed (SQL) attribute.
- A key or relationship column naming a field stands for that field's column.

NVIDIA's own vendor extension is `vendor_name: NVIDIA_AUTO_ONTOLOGY` (legacy `NVIDIA_GSF`).
On the root, its `data.native_document` holds a full native snapshot. On a computed field, it holds `{entity: "sql_attribute", sql, sql_source, …}`.

## 3. Native document (`AutoOntologyModelDocument`, `schemas.py` @ `2a24f5d`)

All objects are pydantic models with defaults. Only the fields marked required have none.

| Model | Required | Optional (default) |
|---|---|---|
| root | — | `data_layer`, `semantic_layer`, `zones: list[dict[str,str]]` |
| `data_layer` | — | `databases[]`, `foreign_keys[]`, `joins[]` |
| ModelDatabase | `id` | `dialect ""`, `schemas[]` |
| ModelSchema | `id` | `name ""`, `database_name ""`, `tables[]` |
| ModelTable | `id` | `name`, `description`, `pk: str[]`, `type`, `columns[]` |
| ModelColumn | `id` | `name`, `description`, `type`, `sample_values: any[]`, `is_nullable true`, `is_unique false` |
| ModelForeignKey | `source_column_id`, `target_column_id` | — |
| ModelJoin | `source_table_id`, `target_table_id` | `join_columns: [{source, target}]` |
| `semantic_layer` | — | `terms[]`, `semantic_fks[]`, `sql_attributes {manual, table, sql, bridge_table}`, `custom_analyses[]` |
| ModelTerm | `id` | `name`, `description`, `represents: table ids`, `columns_attributes[]` |
| ModelColumnAttribute | `id` | `name`, `description`, `column_id` |
| ModelSemanticFk | `column_attribute_id`, `column_id` | `use_in_join_paths true` |
| ModelSqlAttribute | `id` | `name`, `description`, `sql`, `sql_column_is: column ids`, `term_id` |
| ModelCustomAnalysis | `id` | `name`, `description`, `sql`, `sql_column_is` |

There is no version marker. Certification (`certified`, `name_certified`, `description_certified`)
exists in NVIDIA's database and APIs, but neither interchange dialect carries it.

## 4. Mapping onto a Studio ontology

| NVIDIA (Ossie / native) | Studio | Notes |
|---|---|---|
| model `name`, `description` | schema name (or the one you choose), description | |
| root `ai_context.instructions` / `.examples` | build intent / Golden Questions | merged on import |
| dataset / term | class (`pascal(name)`: `order_line_item` → `OrderLineItem`) | the original name stays a synonym when the identifier does not spell it out |
| dataset `ai_context.synonyms` | class `synonyms` | stored only when the Studio build has the field (patch 0006); otherwise reported as not stored |
| `source` `db.schema.table` | **binding** (`class_bind_datasource`: datasource, table, `column_map`, `key_columns`) when our fabric has the table (datasource named like `db` or `schema`, else a unique table name) | existing graph classes are never re-bound (their instances are kept); the source is also recorded in provenance |
| field with a column expression / column attribute | property `{name, type, description, datatype, source_column, key, unique, synonyms, certified, is_time, label}` | columns missing from the fabric table stay properties with a note |
| computed field / SQL attribute (`manual`/`table`/`sql`/`bridge_table`) | behavior whose `sql_template` keeps the SQL as documentation | first line: "reference SQL, not executed on the desktop". Then a `-- ossie: {json}` meta line (kind, name, all dialect expressions, `sql_source`). Simple arithmetic on a bound class is reported as Cypher-translatable, not translated |
| dataset metric / model metric / custom analysis | behavior (`kind: metric`), anchored on its dataset, on the dataset it references, or on the first class | |
| relationship / join / FK / semantic FK | relationship `(name, from, to)`, with the join columns recorded in provenance (`catalog_schema`/`foreign_key`, `from.cols->to.cols`) | both ends in the fabric → suggested `CREATE VIRTUAL NODE` / `CREATE VIRTUAL RELATIONSHIP` (single-column keys only) |
| `x-ontological` `certified` | class / property / behavior `certified` | properties: always (JSON). Classes and behaviors: when the field exists; otherwise behaviors keep it on the meta line and classes report it |
| `zones`, sample values, nullability, dialect | — | reported or ignored |

Export is the reverse. A dataset `source` comes from the binding, else the recorded import source,
else an Ontological virtual node of the same name (`ds.ds.table`), else `ontological.<graph>.<class>`
(a graph class, flagged).

Relationship columns come from provenance, else a fabric virtual relationship with the same name and ends, else a same-named key. If none of these exist, the relationship goes only into the extension.

### The `x-ontological` extension

These are Studio-only values that Ossie has no place for. They travel as `custom_extensions: [{vendor_name: "x-ontological", data: "<compact JSON>"}]`, never as new keys:

- **root**: `golden_commands`, `published_at`, `relationships` (those without known columns)
- **dataset**: `certified`, `class_name` (when `snake` does not round-trip), `binding` (`base_conditions`, `extra_tables`, `label_property`), `virtual_node`, `graph_class`, `behaviors` (Cypher behaviors (`cypher_template`) and parameterized SQL behaviors, whole)
- **field / metric**: `certified`, `type: "list"` (with `datatype: Opaque`), `pii`, `behavior_name`, `sql` + `sql_source` (an NVIDIA SQL attribute's own SQL), `class_name` (a model metric's anchor), `entity: key_column`

Exports are validated before they are written: the full `ossie-schema.json` rules, `validate.py` rules, and the NVIDIA reader rules above. A file that fails is not written.

## 5. Known losses

- Ossie → Studio:
  - The NVIDIA native snapshot is ignored; the Ossie body is authoritative, as in NVIDIA's converter.
  - Non-ANSI dialect variants live only in the behavior meta line.
  - `zones`, sample values and nullability are not imported.
  - A term representing several tables keeps the table with the most attributes, as NVIDIA's exporter does.
- Studio → Ossie:
  - Kinetic actions are not exported.
  - Cypher and parameterized behaviors are extension-only, because Ossie has no Cypher dialect.
  - Non-identifier (e.g. Korean) column names are double-quoted, and NVIDIA reads them as computed fields.
  - Composite keys cannot become virtual relationships.
- SQL behaviors never run on the desktop: the fabric bridge offers no direct SQL.
