-- Groups sorted by a constant, by its name or itself. It went into GROUP BY, where a string or a
-- null is an error and a number a position in the select list: an aggregate there, or none. (A
-- query nothing can match, over virtual relationships, has nulls for what it groups by.)
\set ON_ERROR_STOP 1
SELECT og_create_graph('g') \gset
SELECT count(*) AS a FROM og_cypher('g', 'UNWIND [1, 1, 2] AS x CREATE (:T {x: x})') \gset
CREATE FUNCTION pg_temp.is(q text, want jsonb) RETURNS void LANGUAGE plpgsql AS $$
DECLARE got jsonb;
BEGIN
    SELECT coalesce(jsonb_agg(r), '[]') INTO got FROM og_cypher('g', q) r;
    IF got <> want THEN RAISE EXCEPTION '%: %', q, got; END IF;
END $$;
SELECT pg_temp.is('MATCH (n:T) RETURN ''x'' AS a, count(*) AS c ORDER BY a', '[{"a": "x", "c": 3}]');
SELECT pg_temp.is('MATCH (n:T) RETURN null AS a, count(*) AS c ORDER BY a', '[{"a": null, "c": 3}]');
SELECT pg_temp.is('MATCH (n:T) RETURN count(*) AS c, 1 AS a ORDER BY a DESC', '[{"a": 1, "c": 3}]');
SELECT pg_temp.is('MATCH (n:T) RETURN count(*) AS c ORDER BY 1', '[{"c": 3}]');
SELECT pg_temp.is('MATCH (n:T) RETURN n.x AS x, count(*) AS c, -1 AS a ORDER BY a, x DESC', '[{"a": -1, "c": 1, "x": 2}, {"a": -1, "c": 2, "x": 1}]');
SELECT pg_temp.is('MATCH (n:T) WITH ''x'' AS a, n.x AS x, count(*) AS c ORDER BY a, c DESC LIMIT 1 RETURN a, x, c', '[{"a": "x", "c": 2, "x": 1}]');
SELECT pg_temp.is('MATCH (n:T) WHERE n.x > 5 RETURN ''x'' AS a, count(*) AS c ORDER BY a', '[]');
SELECT 'OG_TEST_END';
