-- Virtual fabric checks: what og_create_virtual_rel refuses or warns about.
-- (What a refresh notices has gone from a source is og_fabric's: 65.)
--
-- The source is this database again, through a postgres_fdw loopback, as in
-- 13 and 14. A source that is "down" is a second server
-- pointed at a port nothing listens on.
--
-- What this file cannot assert: the NOTICEs and WARNINGs themselves. PL/pgSQL
-- has no way to catch a message below ERROR, and run.sh only counts errors.
-- They show up in the output for a reader; the asserts below pin down the
-- parts that are state — what was created, refused, left alone, cleaned up —
-- and that a failed probe does not leave the transaction unusable.
\set ON_ERROR_STOP on

CREATE SCHEMA src;
CREATE TABLE src.supplier (code text PRIMARY KEY, name text);
CREATE TABLE src.purchase (po_no text PRIMARY KEY, supplier_code text, amount numeric, note text);
CREATE TABLE src.item (id integer PRIMARY KEY, name text);
CREATE TABLE src.stock (sku bigint PRIMARY KEY, qty integer);
CREATE TABLE src.memo (memo_id text PRIMARY KEY, body text);
INSERT INTO src.supplier VALUES ('S1','Acme'), ('S2','Bolt');
INSERT INTO src.purchase VALUES ('P1','S1',100,'a'), ('P2','S2',50,'b');
INSERT INTO src.item VALUES (1,'bolt'), (2,'nut');
INSERT INTO src.stock VALUES (1,10), (2,20), (9,90);
INSERT INTO src.memo VALUES ('M1','x'), ('M2','y');

SELECT og_create_graph('fab');
-- The foreign tables are made by hand here: virtual nodes need tables, not the
-- og_fabric extension that keeps datasources (64 and 65 are about the two together).
CREATE EXTENSION IF NOT EXISTS postgres_fdw;
CREATE SCHEMA loop;
DO $$ BEGIN
    EXECUTE format('CREATE SERVER loop_srv FOREIGN DATA WRAPPER postgres_fdw OPTIONS (host ''localhost'', port %L, dbname %L)',
                   current_setting('port'), current_database());
    EXECUTE format('CREATE USER MAPPING FOR CURRENT_USER SERVER loop_srv OPTIONS (user %L, password '''')', current_user);
END $$;
IMPORT FOREIGN SCHEMA src FROM SERVER loop_srv INTO loop;
-- The second source is a server of its own, so that it can break alone.
CREATE SCHEMA flaky;
DO $$ BEGIN
    EXECUTE format('CREATE SERVER flaky_srv FOREIGN DATA WRAPPER postgres_fdw OPTIONS (host ''127.0.0.1'', port %L, dbname %L)',
                   current_setting('port'), current_database());
    EXECUTE format('CREATE USER MAPPING FOR CURRENT_USER SERVER flaky_srv OPTIONS (user %L, password '''')', current_user);
END $$;
IMPORT FOREIGN SCHEMA src LIMIT TO (supplier) FROM SERVER flaky_srv INTO flaky;

SELECT og_map_relation('fab', 'Supplier', 'loop.supplier', 'code');
SELECT og_map_relation('fab', 'Purchase', 'loop.purchase', 'po_no');
SELECT og_map_relation('fab', 'Item',     'loop.item', 'id');
SELECT og_map_relation('fab', 'Stock',    'loop.stock', 'sku');
-- Memo leaves `body` unmapped, so losing it at the source touches no type.
SELECT og_map_relation('fab', 'Memo',     'loop.memo', 'memo_id', '{"memo_id": "memo_id"}');
SELECT og_map_relation('fab', 'FlakySupplier', 'flaky.supplier', 'code');

-- The flaky source goes away. postgres_fdw drops its cached connection when
-- the server's options change, so the next use really tries port 1.
ALTER SERVER flaky_srv OPTIONS (SET port '1');

DO $$
DECLARE n int; got jsonb;
BEGIN
    -- Types PostgreSQL can compare without a cast stay accepted: int8 against int4.
    PERFORM og_create_virtual_rel('fab', 'STOCK_OF', 'Stock', 'sku', 'Item', 'id');
    SELECT count(*) INTO n FROM og_cypher('fab', 'MATCH (s:Stock)-[:STOCK_OF]->(i:Item) RETURN s.sku');
    IF n <> 2 THEN RAISE EXCEPTION 'int8 = int4 relationship: expected 2 rows, got %', n; END IF;

    -- A relationship that joins nothing is still created; it only draws a NOTICE.
    PERFORM og_create_virtual_rel('fab', 'MEMO_OF', 'Memo', 'memo_id', 'Supplier', 'code');
    IF NOT EXISTS (SELECT 1 FROM og_catalog.virtual_rel v JOIN og_catalog.type t USING (type_id)
                    WHERE t.name = 'MEMO_OF') THEN
        RAISE EXCEPTION 'a relationship that joins no rows should still be created';
    END IF;

    -- A source that cannot be reached does not stop the definition: the probe
    -- fails in its own subtransaction and becomes a WARNING.
    PERFORM og_create_virtual_rel('fab', 'FLAKY_OF', 'Purchase', 'supplier_code', 'FlakySupplier', 'code');
    IF NOT EXISTS (SELECT 1 FROM og_catalog.virtual_rel v JOIN og_catalog.type t USING (type_id)
                    WHERE t.name = 'FLAKY_OF') THEN
        RAISE EXCEPTION 'an unreachable source should not prevent the relationship';
    END IF;

    -- ...and the same transaction carries on, through the healthy source too.
    PERFORM og_create_virtual_rel('fab', 'FROM_SUPPLIER', 'Purchase', 'supplier_code', 'Supplier', 'code');
    SELECT og_cypher('fab', 'MATCH (p:Purchase)-[:FROM_SUPPLIER]->(s:Supplier {code: ''S1''}) RETURN sum(p.amount) AS t') INTO got;
    IF (got->>'t')::numeric <> 100 THEN RAISE EXCEPTION 'query after a failed probe: %', got; END IF;
END
$$;

-- The source drops a column a node type reads.
ALTER TABLE src.purchase DROP COLUMN note;

-- The two refusals are caught here rather than left to the suite's error
-- count: an expected error that does not happen and an unexpected one that
-- does add up to the same count, and the file would pass either way.
DO $$
DECLARE refused bool := false;
BEGIN
    -- No `=` between numeric and text: refused before anything is created.
    BEGIN
        PERFORM og_create_virtual_rel('fab', 'BAD', 'Purchase', 'amount', 'Supplier', 'code');
    EXCEPTION WHEN OTHERS THEN
        refused := true;
    END;
    IF NOT refused THEN
        RAISE EXCEPTION 'a relationship joining numeric to text was accepted';
    END IF;
    IF EXISTS (SELECT 1 FROM og_catalog.type WHERE name = 'BAD') THEN
        RAISE EXCEPTION 'a refused relationship left its type behind';
    END IF;

    -- A column the source has dropped is the source's refusal.
    refused := false;
    BEGIN
        PERFORM og_cypher('fab', 'MATCH (p:Purchase) RETURN p.note');
    EXCEPTION WHEN OTHERS THEN
        refused := true;
    END;
    IF NOT refused THEN
        RAISE EXCEPTION 'reading a column the source dropped should fail';
    END IF;
END
$$;

-- The suite counts a file as run only if this prints: a file that dies on its
-- first statement produces one error and stops, which by count alone looks the
-- same as a file that reached its one expected error (tests/run.sh).
\echo 'OG_TEST_END'
