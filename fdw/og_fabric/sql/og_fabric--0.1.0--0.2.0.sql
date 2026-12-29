-- Mappings: which table a class of an ontology reads, which column a property is, and which columns
-- a relationship joins on. The graph store holds the ontology itself (what a class means, its place in
-- the hierarchy); this is the part of it that is about the sources, kept where every graph store's
-- project has it. A mapping comes as one JSON document and replaces the one of the same name whole.
--
-- This file is both the 0.1.0 → 0.2.0 upgrade and part of a new installation (lib.rs), so the two
-- cannot come apart. Tables are kept by name, not by oid: REFRESH DATASOURCE makes them anew.

CREATE TABLE fabric.mapping (
    mapping      text PRIMARY KEY,
    name         text NOT NULL,
    revision     text NOT NULL,             -- the publication it was taken from; whoever puts it compares
    format       int  NOT NULL,
    stored_at    timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE fabric.mapped_class (
    mapping        text NOT NULL REFERENCES fabric.mapping ON DELETE CASCADE,
    class          text NOT NULL,
    datasource     text NOT NULL,
    source_schema  text NOT NULL,
    source_table   text NOT NULL,
    key_columns    text[] NOT NULL,
    label_property text NOT NULL DEFAULT '',
    conditions     jsonb NOT NULL DEFAULT '[]'::jsonb,   -- [{column, op, value, value_type}], all of them always apply
    PRIMARY KEY (mapping, class)
);

CREATE TABLE fabric.mapped_property (
    mapping      text NOT NULL,
    class        text NOT NULL,
    property     text NOT NULL,
    column_name  text NOT NULL,
    type         text NOT NULL DEFAULT '',
    pii          bool NOT NULL DEFAULT false,            -- a reader does not hand these out
    position     int  NOT NULL,
    PRIMARY KEY (mapping, class, property),
    FOREIGN KEY (mapping, class) REFERENCES fabric.mapped_class ON DELETE CASCADE
);

-- Two rows of the classes are related when, in any one alternative, every pair of columns is equal and
-- the condition holds. A remark says that the columns are not all there is to it (a value is converted,
-- the way leads through a third table …): a reader does not join on them alone. A relationship whose
-- columns nobody has said has one row with empty lists.
CREATE TABLE fabric.mapped_relation (
    mapping      text NOT NULL REFERENCES fabric.mapping ON DELETE CASCADE,
    relation     text NOT NULL,
    from_class   text NOT NULL,
    to_class     text NOT NULL,
    alternative  int  NOT NULL,
    from_columns text[] NOT NULL,
    to_columns   text[] NOT NULL,
    condition    text NOT NULL DEFAULT '',               -- SQL over the columns of either side, as the ontology has it
    remark       text NOT NULL DEFAULT '',
    PRIMARY KEY (mapping, relation, from_class, to_class, alternative),
    CHECK (cardinality(from_columns) = cardinality(to_columns))
);

SELECT pg_catalog.pg_extension_config_dump('fabric.mapping', '');
SELECT pg_catalog.pg_extension_config_dump('fabric.mapped_class', '');
SELECT pg_catalog.pg_extension_config_dump('fabric.mapped_property', '');
SELECT pg_catalog.pg_extension_config_dump('fabric.mapped_relation', '');

-- The local relation a mapping names: a table of the datasource's own schema, or of the schema a
-- single import went to. As spelled, or the only one there is in another case. A view is one too
-- (Studio keeps joined views in a schema of their own). NULL when there is none, or no saying which.
CREATE FUNCTION fabric.find_table(datasource text, source_schema text, source_table text) RETURNS regclass
LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
    WITH c AS (
        SELECT c.oid, c.relname = $3 AS exact,
               CASE WHEN n.nspname = 'og_ext_' || $1 || '__' || $2 AND $2 NOT IN ('', $1) THEN 0 ELSE 1 END AS place
          FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
         WHERE lower(c.relname) = lower($3) AND c.relkind IN ('f', 'v', 'm', 'r', 'p')
           AND (n.nspname = $1 OR (n.nspname = 'og_ext_' || $1 || '__' || $2 AND $2 NOT IN ('', $1)))
    ), best AS (
        SELECT oid, count(*) OVER () AS n FROM c
         WHERE (place, exact) = (SELECT place, exact FROM c ORDER BY place, exact DESC LIMIT 1)
    )
    SELECT oid::regclass FROM best WHERE n = 1
$$;

-- A column of it, spelled as the source has it; the same rule.
CREATE FUNCTION fabric.find_column(relation regclass, wanted text) RETURNS text
LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
    WITH a AS (
        SELECT attname::text AS name, attname = $2 AS exact FROM pg_attribute
         WHERE attrelid = $1 AND attnum > 0 AND NOT attisdropped AND lower(attname) = lower($2)
    )
    SELECT CASE WHEN bool_or(exact) THEN $2 WHEN count(*) = 1 THEN min(name) END FROM a
$$;

CREATE VIEW fabric.mapped_table AS
SELECT mapping, class, datasource, source_schema, source_table,
       fabric.find_table(datasource, source_schema, source_table) AS relation
  FROM fabric.mapped_class;

-- What of the mappings does not fit the sources as they are now. Read when asked, not stored: a table
-- comes back with the next refresh.
CREATE VIEW fabric.mapping_issue AS
WITH t AS MATERIALIZED (SELECT * FROM fabric.mapped_table),
have AS MATERIALIZED (
    SELECT t.mapping, t.class, a.attname::text AS column_name FROM t JOIN pg_catalog.pg_attribute a
        ON a.attrelid = t.relation AND a.attnum > 0 AND NOT a.attisdropped
)
SELECT t.mapping, 'class' AS kind, t.class AS name, 'table_missing' AS problem,
       concat_ws('.', t.datasource, nullif(nullif(t.source_schema, ''), t.datasource), t.source_table) AS detail
  FROM t WHERE t.relation IS NULL
UNION ALL
SELECT p.mapping, 'class', p.class, 'column_missing', p.column_name
  FROM fabric.mapped_property p JOIN t USING (mapping, class)
 WHERE t.relation IS NOT NULL AND NOT EXISTS (SELECT 1 FROM have h WHERE (h.mapping, h.class, h.column_name) = (p.mapping, p.class, p.column_name))
UNION ALL
SELECT c.mapping, 'class', c.class, 'key_missing', k
  FROM fabric.mapped_class c JOIN t USING (mapping, class) CROSS JOIN unnest(c.key_columns) k
 WHERE t.relation IS NOT NULL AND NOT EXISTS (SELECT 1 FROM have h WHERE (h.mapping, h.class, h.column_name) = (c.mapping, c.class, k))
UNION ALL
SELECT mapping, 'class', class, 'no_key', '' FROM fabric.mapped_class WHERE cardinality(key_columns) = 0
UNION ALL
SELECT c.mapping, 'class', c.class, 'column_missing', k->>'column'
  FROM fabric.mapped_class c JOIN t USING (mapping, class) CROSS JOIN jsonb_array_elements(c.conditions) k
 WHERE t.relation IS NOT NULL AND NOT EXISTS (SELECT 1 FROM have h WHERE (h.mapping, h.class, h.column_name) = (c.mapping, c.class, k->>'column'))
UNION ALL
SELECT r.mapping, 'relation', format('%s (%s → %s)', r.relation, r.from_class, r.to_class), 'no_join', ''
  FROM fabric.mapped_relation r WHERE cardinality(r.from_columns) = 0 AND r.remark = ''
UNION ALL
SELECT r.mapping, 'relation', format('%s (%s → %s)', r.relation, r.from_class, r.to_class), 'join_unclear', r.remark
  FROM fabric.mapped_relation r WHERE r.remark <> ''
UNION ALL
SELECT r.mapping, 'relation', format('%s (%s → %s)', r.relation, r.from_class, r.to_class), 'column_missing', e.class || '.' || k
  FROM fabric.mapped_relation r
 CROSS JOIN LATERAL (VALUES (r.from_class, r.from_columns), (r.to_class, r.to_columns)) e(class, cols)
 CROSS JOIN LATERAL unnest(e.cols) k
  JOIN t ON t.mapping = r.mapping AND t.class = e.class
 WHERE t.relation IS NOT NULL AND NOT EXISTS (SELECT 1 FROM have h WHERE (h.mapping, h.class, h.column_name) = (r.mapping, e.class, k));

-- Store a mapping; the one of that name is replaced. Names are kept as the source spells them where
-- that can be told. What does not fit is stored as given and reported: a source that is away for a
-- minute is no reason to refuse a publication. A document that is not a mapping is refused.
CREATE FUNCTION fabric.put_mapping(document jsonb) RETURNS jsonb
LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    id text := document->>'mapping';
    c jsonb; r jsonb; p jsonb; alt jsonb;
    rel regclass; n int; i int;
    t0 timestamptz := clock_timestamp();
BEGIN
    IF jsonb_typeof(document) IS DISTINCT FROM 'object' OR coalesce(id, '') = '' OR coalesce(document->>'revision', '') = '' THEN
        RAISE EXCEPTION 'not a mapping: an object with "mapping" and "revision" is expected';
    END IF;
    IF document->>'format' IS DISTINCT FROM '1' THEN
        RAISE EXCEPTION 'mapping format % is not known to this og_fabric (it knows 1)', coalesce(document->>'format', 'null');
    END IF;
    IF jsonb_typeof(coalesce(document->'classes', '[]')) <> 'array' OR jsonb_typeof(coalesce(document->'relations', '[]')) <> 'array' THEN
        RAISE EXCEPTION 'not a mapping: "classes" and "relations" are lists';
    END IF;

    -- the row is locked until the end: two that store the same mapping follow one another
    INSERT INTO fabric.mapping AS m (mapping, name, revision, format)
        VALUES (id, coalesce(document->>'name', id), document->>'revision', 1)
        ON CONFLICT (mapping) DO UPDATE SET name = EXCLUDED.name, revision = EXCLUDED.revision, format = EXCLUDED.format, stored_at = now();
    DELETE FROM fabric.mapped_class WHERE mapping = id;
    DELETE FROM fabric.mapped_relation WHERE mapping = id;

    FOR c IN SELECT * FROM jsonb_array_elements(document->'classes') LOOP
        IF coalesce(c->>'class', '') = '' OR coalesce(c->>'datasource', '') = '' OR coalesce(c->>'table', '') = '' THEN
            RAISE EXCEPTION 'a class of mapping "%" lacks its class, datasource or table: %', id, left(c::text, 200);
        END IF;
        rel := fabric.find_table(c->>'datasource', coalesce(c->>'schema', ''), c->>'table');
        INSERT INTO fabric.mapped_class (mapping, class, datasource, source_schema, source_table, key_columns, label_property, conditions)
        VALUES (id, c->>'class', c->>'datasource', coalesce(c->>'schema', ''),
                coalesce((SELECT relname::text FROM pg_class WHERE oid = rel), c->>'table'),
                ARRAY(SELECT coalesce(fabric.find_column(rel, k), k)
                        FROM jsonb_array_elements_text(coalesce(c->'keys', '[]')) WITH ORDINALITY x(k, o) ORDER BY o),
                coalesce(c->>'label_property', ''),
                coalesce((SELECT jsonb_agg(k || jsonb_build_object('column', coalesce(fabric.find_column(rel, k->>'column'), k->>'column')) ORDER BY o)
                            FROM jsonb_array_elements(coalesce(c->'conditions', '[]')) WITH ORDINALITY x(k, o)), '[]'));
        i := 0;
        FOR p IN SELECT * FROM jsonb_array_elements(coalesce(c->'properties', '[]')) LOOP
            i := i + 1;
            INSERT INTO fabric.mapped_property (mapping, class, property, column_name, type, pii, position)
            VALUES (id, c->>'class', p->>'property', coalesce(fabric.find_column(rel, p->>'column'), p->>'column'),
                    coalesce(p->>'type', ''), coalesce((p->>'pii')::bool, false), i);
        END LOOP;
    END LOOP;

    FOR r IN SELECT * FROM jsonb_array_elements(document->'relations') LOOP
        n := 0;
        FOR alt IN SELECT * FROM jsonb_array_elements(coalesce(r->'joins', '[]')) LOOP
            n := n + 1;
            INSERT INTO fabric.mapped_relation (mapping, relation, from_class, to_class, alternative, condition, remark, from_columns, to_columns)
            SELECT id, r->>'relation', r->>'from', r->>'to', n, coalesce(alt->>'condition', ''), coalesce(alt->>'remark', ''),
                   coalesce(array_agg(coalesce(fabric.find_column(f.relation, x->>0), x->>0) ORDER BY o), '{}'),
                   coalesce(array_agg(coalesce(fabric.find_column(t.relation, x->>1), x->>1) ORDER BY o), '{}')
              FROM jsonb_array_elements(coalesce(alt->'on', '[]')) WITH ORDINALITY e(x, o)
              LEFT JOIN fabric.mapped_table f ON f.mapping = id AND f.class = r->>'from'
              LEFT JOIN fabric.mapped_table t ON t.mapping = id AND t.class = r->>'to';
        END LOOP;
        IF n = 0 THEN
            INSERT INTO fabric.mapped_relation (mapping, relation, from_class, to_class, alternative, from_columns, to_columns)
            VALUES (id, r->>'relation', r->>'from', r->>'to', 1, '{}', '{}');
        END IF;
    END LOOP;

    INSERT INTO fabric.audit (statement, duration_ms)
    VALUES (format('PUT MAPPING %I REVISION %L', id, document->>'revision'), extract(epoch FROM clock_timestamp() - t0) * 1000);
    RETURN jsonb_build_object(
        'mapping', id, 'revision', document->>'revision',
        'classes', (SELECT count(*) FROM fabric.mapped_class WHERE mapping = id),
        'properties', (SELECT count(*) FROM fabric.mapped_property WHERE mapping = id),
        'relations', (SELECT count(DISTINCT (relation, from_class, to_class)) FROM fabric.mapped_relation WHERE mapping = id),
        'issues', (SELECT coalesce(jsonb_agg(jsonb_build_object('kind', kind, 'name', name, 'problem', problem, 'detail', detail) ORDER BY kind, name, problem, detail), '[]')
                     FROM fabric.mapping_issue WHERE mapping = id));
END $$;

-- True when there was one.
CREATE FUNCTION fabric.drop_mapping(id text) RETURNS boolean
LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    DELETE FROM fabric.mapping WHERE mapping = id;
    IF NOT FOUND THEN RETURN false; END IF;
    INSERT INTO fabric.audit (statement) VALUES (format('DROP MAPPING %I', id));
    RETURN true;
END $$;

-- The document as it is stored: put_mapping() of it changes nothing. NULL when there is none.
CREATE FUNCTION fabric.mapping_document(id text) RETURNS jsonb
LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
    SELECT jsonb_build_object('format', m.format, 'mapping', m.mapping, 'name', m.name, 'revision', m.revision,
        'classes', (SELECT coalesce(jsonb_agg(jsonb_build_object('class', c.class, 'datasource', c.datasource, 'schema', c.source_schema,
                        'table', c.source_table, 'keys', to_jsonb(c.key_columns), 'label_property', c.label_property, 'conditions', c.conditions,
                        'properties', (SELECT coalesce(jsonb_agg(jsonb_build_object('property', p.property, 'column', p.column_name, 'type', p.type, 'pii', p.pii)
                                                         ORDER BY p.position), '[]')
                                         FROM fabric.mapped_property p WHERE (p.mapping, p.class) = (c.mapping, c.class)))
                        ORDER BY c.class COLLATE "C"), '[]')
                      FROM fabric.mapped_class c WHERE c.mapping = m.mapping),
        'relations', (SELECT coalesce(jsonb_agg(jsonb_build_object('relation', relation, 'from', from_class, 'to', to_class, 'joins', joins)
                                         ORDER BY relation COLLATE "C", from_class COLLATE "C", to_class COLLATE "C"), '[]')
                        FROM (SELECT r.relation, r.from_class, r.to_class,
                                     coalesce(jsonb_agg(jsonb_build_object('condition', r.condition, 'remark', r.remark,
                                                          'on', (SELECT coalesce(jsonb_agg(jsonb_build_array(f, t) ORDER BY o), '[]')
                                                                   FROM unnest(r.from_columns, r.to_columns) WITH ORDINALITY u(f, t, o)))
                                                        ORDER BY r.alternative) FILTER (WHERE cardinality(r.from_columns) > 0 OR r.remark <> ''), '[]') AS joins
                                FROM fabric.mapped_relation r WHERE r.mapping = m.mapping GROUP BY 1, 2, 3) x))
      FROM fabric.mapping m WHERE m.mapping = id
$$;

REVOKE EXECUTE ON FUNCTION fabric.put_mapping(jsonb), fabric.drop_mapping(text) FROM PUBLIC;
