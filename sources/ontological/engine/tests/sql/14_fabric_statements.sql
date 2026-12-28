-- Fabric statements: the SQL dialect the gateway relays, translated here.
--
-- `og_fabric(text)` translates and runs one statement, so the grammar is
-- tested without a gateway in front of it. The source is this database again,
-- through a postgres_fdw loopback, as in 13. Statements about datasources are
-- og_fabric's and are tested with it in 64.
\set ON_ERROR_STOP on

CREATE SCHEMA src;
CREATE TABLE src.supplier (code text PRIMARY KEY, name text, country text);
CREATE TABLE src.purchase (po_no text PRIMARY KEY, supplier_code text, amount numeric);
INSERT INTO src.supplier VALUES ('S1','Acme','KR'), ('S2','Bolt','CN');
INSERT INTO src.purchase VALUES ('P1','S1',100), ('P2','S1',300), ('P3','S2',50);

SELECT og_fabric('CREATE GRAPH fab');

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

DO $$
DECLARE n int; got jsonb; sql text;
BEGIN
    PERFORM og_fabric('CREATE VIRTUAL NODE Supplier FROM loop.supplier KEY code');
    PERFORM og_fabric('create virtual node Purchase from loop.purchase key po_no properties (po_no, supplier_code, amount AS total);');
    PERFORM og_fabric('CREATE VIRTUAL RELATIONSHIP FROM_SUPPLIER FROM Purchase(supplier_code) TO Supplier(code)');

    SELECT og_fabric('SHOW VIRTUAL RELATIONSHIPS') INTO got;
    IF got->>'from' <> 'Purchase.supplier_code' OR got->>'to' <> 'Supplier.code' THEN
        RAISE EXCEPTION 'SHOW VIRTUAL RELATIONSHIPS: %', got;
    END IF;

    -- A Cypher query is a statement too; PROPERTIES renamed a column.
    SELECT og_fabric('MATCH (p:Purchase)-[:FROM_SUPPLIER]->(s:Supplier {code: ''S1''}) RETURN s.name AS supplier, sum(p.total) AS total') INTO got;
    IF got->>'supplier' <> 'Acme' OR (got->>'total')::numeric <> 400 THEN
        RAISE EXCEPTION 'Cypher through og_fabric: %', got;
    END IF;

    -- The translation is plain SQL with one column per RETURN item, in order.
    sql := og_fabric_translate('MATCH (s:Supplier) RETURN s.name, count(*) AS n');
    IF sql NOT LIKE 'SELECT r ->> ''s.name'' AS "s.name", r ->> ''n'' AS "n" FROM og_cypher(%' THEN
        RAISE EXCEPTION 'translation shape: %', sql;
    END IF;

    -- Leading comments and a trailing semicolon are not part of the statement.
    SELECT count(*) INTO n FROM og_fabric(E'-- which graphs?\n  SHOW GRAPHS ;');
    IF n <> 1 THEN RAISE EXCEPTION 'SHOW GRAPHS: expected 1, got %', n; END IF;

    SELECT count(*) INTO n FROM og_fabric('EXPLAIN FABRIC MATCH (p:Purchase)-[:FROM_SUPPLIER]->(s:Supplier) RETURN s.name')
     WHERE og_fabric->>'place' = 'remote:loop_srv';
    IF n < 1 THEN RAISE EXCEPTION 'EXPLAIN FABRIC should report a remote step'; END IF;

    -- The same statements arrive wherever Cypher does — the Studio and Bolt
    -- both call og_cypher — with the caller's graph and its parameters.
    SELECT count(*) INTO n FROM og_cypher('fab', 'SHOW VIRTUAL NODES');
    IF n <> 2 THEN RAISE EXCEPTION 'SHOW VIRTUAL NODES through og_cypher: expected 2, got %', n; END IF;
    IF og_cypher_columns('SHOW DATASOURCES') <> ARRAY['name','engine','host','tables'] THEN
        RAISE EXCEPTION 'column order of a fabric statement: %', og_cypher_columns('SHOW DATASOURCES');
    END IF;
    IF (og_cypher_check('SHOW DATASOURCES')->>'write')::bool OR NOT (og_cypher_check('DROP DATASOURCE x')->>'write')::bool THEN
        RAISE EXCEPTION 'read/write verdict of fabric statements is wrong';
    END IF;

    -- The SQL shown for CREATE DATASOURCE never carries its parameters, with or without og_fabric.
    IF og_cypher_sql('fab', 'CREATE DATASOURCE z WITH ENGINE = ''mysql'', PARAMETERS = {host: ''h'', user: ''u'', password: ''p''}') LIKE '%''p''%' THEN
        RAISE EXCEPTION 'the shown SQL of CREATE DATASOURCE must not carry its parameters';
    END IF;

    -- A node defined by a query: the join and the aggregate, as a label.
    PERFORM og_cypher('fab', 'CREATE VIRTUAL NODE Spend KEY code AS
        SELECT s.code, sum(p.amount) AS total FROM loop.supplier s JOIN loop.purchase p ON p.supplier_code = s.code GROUP BY s.code');
    PERFORM og_cypher('fab', 'CREATE VIRTUAL RELATIONSHIP SPEND_OF FROM Spend(code) TO Supplier(code)');
    SELECT og_cypher('fab', 'MATCH (x:Spend)-[:SPEND_OF]->(s:Supplier {code: ''S1''}) RETURN x.total AS total') INTO got;
    IF (got->>'total')::numeric <> 400 THEN RAISE EXCEPTION 'query-defined node: expected 400, got %', got; END IF;
    IF obj_description('og_views.fab__spend'::regclass, 'pg_class') IS DISTINCT FROM 'query of node type fab.Spend' THEN
        RAISE EXCEPTION 'the view of a query-defined node should say whose it is';
    END IF;
    PERFORM og_cypher('fab', 'DROP VIRTUAL RELATIONSHIP SPEND_OF');
    PERFORM og_cypher('fab', 'DROP VIRTUAL NODE Spend');
    IF to_regclass('og_views.fab__spend') IS NOT NULL THEN RAISE EXCEPTION 'the view of a dropped query-defined node remains'; END IF;

    -- Materialized, a node type is listed as such and can be written.
    PERFORM og_fabric('MATERIALIZE VIRTUAL NODE Supplier');
    SELECT og_fabric('SHOW VIRTUAL NODES') INTO got;  -- first row: Purchase, still virtual
    SELECT count(*) INTO n FROM og_fabric('SHOW VIRTUAL NODES') r WHERE r->>'storage' = 'materialized';
    IF n <> 1 THEN RAISE EXCEPTION 'one node type should be materialized, got %', n; END IF;
    PERFORM og_fabric('MATCH (s:Supplier {code: ''S2''}) SET s.name = ''Bolt Ltd''');
END
$$;

-- What must be refused, each reached in turn.
\set ON_ERROR_STOP off

-- EXPECT_ERROR: datasources are og_fabric's; without it the statement says what to install.
SELECT og_fabric('SHOW DATASOURCES');
-- EXPECT_ERROR: a node type that a relationship still joins on cannot be dropped.
SELECT og_fabric('DROP VIRTUAL NODE Purchase');
-- EXPECT_ERROR: a statement that stops short says what it expected.
SELECT og_fabric('CREATE VIRTUAL NODE X FROM loop.supplier');
-- EXPECT_ERROR: ordinary SQL is not the translator's to run.
SELECT og_fabric('SELECT 1');
-- EXPECT_ERROR: the query of a node is one SELECT; nothing may ride behind it.
SELECT og_cypher('fab', 'CREATE VIRTUAL NODE Sneaky KEY code AS SELECT 1 AS code; DROP TABLE src.purchase');
-- And in the right order it all comes apart cleanly.
SELECT og_fabric('DROP VIRTUAL RELATIONSHIP FROM_SUPPLIER');
SELECT og_fabric('DROP VIRTUAL NODE Purchase');
SELECT 1 / (SELECT (count(*) = 0)::int FROM og_fabric('SHOW VIRTUAL RELATIONSHIPS')) AS no_relationship_left;

-- The suite counts a file as run only if this prints: a file that dies on its
-- first statement produces one error and stops, which by count alone looks the
-- same as a file that reached its one expected error (tests/run.sh).
\echo 'OG_TEST_END'
