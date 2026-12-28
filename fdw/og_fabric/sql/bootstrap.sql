-- A datasource is a foreign server. Its credentials live in a user mapping,
-- which only a superuser can read; this table records what is safe to show.
CREATE TABLE fabric.datasource (
    name        text PRIMARY KEY,
    engine      text NOT NULL,          -- 'postgres' | 'mysql' | 'databricks' | …
    server_name text NOT NULL,
    options     jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at  timestamptz NOT NULL DEFAULT now()
);
SELECT pg_catalog.pg_extension_config_dump('fabric.datasource', '');

-- The datasource behind each foreign table, and the zone its zone-less date-times are in (null: not
-- said). This is what others build on: the graph engine asks it about a table and needs to know
-- nothing else of how datasources are kept. A table is a datasource's by its schema: the datasource's
-- own, or og_ext_<datasource>__<remote schema> of a single import (datasource.rs, owns_sql).
CREATE VIEW fabric.source_table AS
SELECT ft.ftrelid::regclass AS relation, c.relname::text AS name, d.name AS datasource, d.options->>'timezone' AS timezone
  FROM pg_foreign_table ft
  JOIN pg_class c ON c.oid = ft.ftrelid
  JOIN pg_namespace n ON n.oid = c.relnamespace
  JOIN fabric.datasource d
    ON n.nspname = d.name
    OR (n.nspname LIKE 'og\_ext\_' || replace(d.name, '_', '\_') || '\_\_%'
        AND NOT EXISTS (SELECT 1 FROM fabric.datasource d2
                         WHERE length(d2.name) > length(d.name)
                           AND n.nspname LIKE 'og\_ext\_' || replace(d2.name, '_', '\_') || '\_\_%'));

-- The fabric reads sources; it does not write to them. A foreign table would
-- pass an INSERT, UPDATE, DELETE or TRUNCATE on to its source if the source
-- account allowed it, so every table a datasource brings in carries a trigger
-- that refuses first.
CREATE FUNCTION fabric.refuse_source_write() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'datasource table %.% is read-only: the fabric does not write to source systems',
        TG_TABLE_SCHEMA, TG_TABLE_NAME
        USING HINT = 'Write through the source system itself.';
END $$;

-- Statements that change the fabric, parameter blocks blanked. Reads are not
-- recorded: SHOW runs on every visit to a datasource screen, and has to work
-- in a read-only transaction.
CREATE TABLE fabric.audit (
    audit_id    bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    at          timestamptz NOT NULL DEFAULT now(),
    principal   text NOT NULL DEFAULT session_user,
    db_user     text NOT NULL DEFAULT current_user,
    statement   text NOT NULL,
    duration_ms double precision
);
CREATE INDEX audit_at_idx ON fabric.audit (at DESC);
