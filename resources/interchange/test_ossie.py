"""Tests for ossie.py (Apache Ossie / NVIDIA Auto Ontology interchange). unittest, standard library + the
PyYAML that Studio's runtime already ships:

    runtime/studio/python/bin/python3 -I resources/interchange/test_ossie.py
    python3 -m unittest test_ossie            (from this directory, with PyYAML installed)

Studio itself is not needed: FakeStudio below stands in for session_store · tools · provenance and the
fabric, with the same storage rules (an empty description keeps the old one, binding overwrites the
property list with the column map, provenance is first-writer-wins …).
"""

from __future__ import annotations

import copy
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import yaml  # noqa: E402

import ossie  # noqa: E402

FIXTURES = os.path.join(HERE, "fixtures")
ALL_CAPS = {"class.synonyms", "class.certified", "behavior.synonyms", "behavior.certified", "behavior.cypher_template"}


def fixture(name: str) -> str:
    with open(os.path.join(FIXTURES, name), encoding="utf-8") as f:
        return f.read()


class FakeStudio:
    """In-memory Studio + data fabric with the adapter surface ossie.py uses."""

    graph = "ontology"

    def __init__(self, caps=ALL_CAPS, fabric=None, nodes=(), vrels=(), published=None):
        self._caps = set(caps)
        self.fabric = fabric or {}           # {datasource: {table: [columns]}}
        self.nodes = list(nodes)             # SHOW VIRTUAL NODES rows (+ graph)
        self.vrels = list(vrels)             # SHOW VIRTUAL RELATIONSHIPS rows (+ graph)
        self.published = published
        self.fabric_error = ""
        self.schemas: dict[str, dict] = {}
        self.bindings: dict[tuple, dict] = {}
        self.behaviors: dict[tuple, dict] = {}
        self.origin: dict[tuple, dict] = {}
        self.n = 0

    # Studio
    def caps(self):
        return set(self._caps)

    def list_schemas(self):
        return [self.get_schema(n) for n in self.schemas]

    def get_schema(self, name):
        s = self.schemas.get(name)
        if not s:
            return None
        out = {k: copy.deepcopy(v) for k, v in s.items() if k not in ("classes", "relationships")}
        out["classes"] = [copy.deepcopy(c) for c in s["classes"].values()]
        out["relationships"] = [copy.deepcopy(r) for r in s["relationships"].values()]
        return out

    def _by_id(self, sid):
        return next(s for s in self.schemas.values() if s["id"] == sid)

    def create_schema(self, name, description, intent, golden_questions):
        self.n += 1
        self.schemas[name] = {"id": f"s{self.n}", "name": name, "description": description, "intent": intent,
                              "golden_questions": list(golden_questions), "golden_commands": [],
                              "classes": {}, "relationships": {}}
        return self.get_schema(name)

    def update_brief(self, sid, intent, golden_questions, golden_commands):
        s = self._by_id(sid)
        s.update(intent=intent, golden_questions=list(golden_questions), golden_commands=list(golden_commands))

    def upsert_class(self, sid, class_name, description, properties, synonyms, certified):
        s = self._by_id(sid)
        c = s["classes"].setdefault(class_name, {"class_name": class_name, "description": "", "properties": [],
                                                 "binding_kind": "materialized"})
        if description:
            c["description"] = description
        if properties:
            c["properties"] = copy.deepcopy(properties)
        stored = set()
        if synonyms is not None and "class.synonyms" in self._caps:
            c["synonyms"], stored = list(synonyms), stored | {"synonyms"}
        if certified is not None and "class.certified" in self._caps:
            c["certified"], stored = bool(certified), stored | {"certified"}
        return stored

    def bind_class(self, schema_name, class_name, datasource, table, source_schema, column_map, key_columns):
        cols = self.fabric.get(datasource, {}).get(table)
        if cols is None:
            return {"error": "no such table"}
        unknown = [m["column"] for m in column_map if m["column"] not in cols]
        if unknown:
            return {"error": f"unknown columns {unknown}"}
        s = self.schemas[schema_name]
        self.bindings[(s["id"], class_name)] = {
            "schema_id": s["id"], "class_name": class_name, "datasource": datasource, "source_schema": source_schema,
            "table_name": table, "extra_tables": [], "key_columns": list(key_columns), "column_map": copy.deepcopy(column_map),
            "base_conditions": [], "label_property": "", "default_limit": 100, "notes": ""}
        c = s["classes"][class_name]
        c["binding_kind"] = "virtual"
        # like tools.class_bind_datasource: the property list becomes the column map's
        c["properties"] = [{"name": m["property"], "type": m.get("type", "string"), "description": m.get("description", ""),
                            "source_column": m["column"], "virtual": True} for m in column_map]
        return {"status": "ok"}

    def list_bindings(self, sid):
        return [copy.deepcopy(b) for (s, _), b in self.bindings.items() if s == sid]

    def list_behaviors(self, sid):
        return [copy.deepcopy(b) for (s, _, _), b in sorted(self.behaviors.items()) if s == sid]

    def upsert_behavior(self, sid, class_name, behavior):
        row = {"schema_id": sid, "class_name": class_name, "behavior_type": "sql", "parameters": [], "result_kind": "rows",
               "max_rows": 200, **{k: v for k, v in behavior.items() if k not in ("synonyms", "certified")}}
        stored = set()
        for k in ("synonyms", "certified"):
            if k in behavior and f"behavior.{k}" in self._caps:
                row[k], stored = behavior[k], stored | {k}
        self.behaviors[(sid, class_name, behavior["behavior_name"])] = row
        return stored

    def add_relationship(self, sid, name, from_class, to_class, description):
        s = self._by_id(sid)
        r = s["relationships"].setdefault((name, from_class, to_class), {
            "name": name, "from_class": from_class, "to_class": to_class, "description": "", "properties": []})
        if description:
            r["description"] = description

    def record_origin(self, sid, kind, key, evidence_kind, ref):
        self.origin.setdefault((sid, kind, key), {"element_kind": kind, "element_key": key, "strategy": "catalog_schema",
                                                 "evidence_kind": evidence_kind, "evidence_ref": ref})

    def origins(self, sid):
        return [copy.deepcopy(o) for (s, _, _), o in self.origin.items() if s == sid]

    def published_at(self, sid):
        return self.published

    # fabric
    def fabric_datasources(self):
        return list(self.fabric)

    def fabric_tables(self, ds):
        return list(self.fabric.get(ds, {}))

    def fabric_columns(self, ds, table):
        return [{"name": c, "type": "", "key": False} for c in self.fabric.get(ds, {}).get(table, [])]

    def fabric_graphs(self):
        return ["ontology", "shop"]

    def fabric_virtual_nodes(self):
        return list(self.nodes)

    def fabric_virtual_relationships(self):
        return list(self.vrels)


def retail_fabric() -> FakeStudio:
    """Our fabric has the retail tables (not the warehouse one) and a Customer virtual node in graph shop."""
    return FakeStudio(
        fabric={"retail": {"customers": ["customer_id", "name", "segment"],
                           "orders": ["order_id", "customer_id", "order_date", "status", "subtotal", "discount"]}},
        nodes=[{"node": "Customer", "source": "retail.customers", "graph": "shop"}])


def semantic(doc: dict) -> dict:
    """What a round trip must keep: the Ossie content, without NVIDIA's own snapshot extensions and the
    `dimension: {is_time: false}` defaults its exporter writes."""
    def ai(x):
        a = ossie._ai(x.get("ai_context"))
        return {k: v for k, v in a.items() if v}

    def cert(x):
        return ossie.ext_data(x).get("certified")

    def exprs(x):
        return [(e["dialect"], e["expression"]) for e in x["expression"]["dialects"]]

    out = {"version": doc["version"], "name": doc["name"], "description": doc.get("description"), "ai": ai(doc),
           "datasets": {}, "relationships": {}, "metrics": {}}
    for ds in doc["datasets"]:
        out["datasets"][ds["name"]] = {
            "source": ds["source"], "description": ds.get("description"), "primary_key": ds.get("primary_key"),
            "ai": ai(ds), "certified": cert(ds),
            "fields": {f["name"]: {"expr": exprs(f), "datatype": f.get("datatype"), "description": f.get("description"),
                                   "ai": ai(f), "certified": cert(f),
                                   "is_time": (f.get("dimension") or {}).get("is_time") is True}
                       for f in ds.get("fields") or []},
        }
    for r in doc.get("relationships") or []:
        out["relationships"][r["name"]] = (r["from"], r["to"], r["from_columns"], r["to_columns"], ai(r))
    for m in doc.get("metrics") or []:
        out["metrics"][m["name"]] = (exprs(m), m.get("description"), cert(m), ai(m))
    return out


class OssieImportTest(unittest.TestCase):
    def setUp(self):
        self.studio = retail_fabric()
        self.report = ossie.import_yaml(fixture("retail.ossie.yaml"), "", "merge", self.studio, "retail.ossie.yaml")
        self.assertTrue(self.report["ok"], self.report.get("errors"))
        self.schema = self.studio.get_schema("retail")
        self.classes = {c["class_name"]: c for c in self.schema["classes"]}

    def prop(self, cls, name):
        return next(p for p in self.classes[cls]["properties"] if p["name"] == name)

    def test_terms_become_classes(self):
        self.assertEqual(sorted(self.classes), ["Customers", "Orders", "Shipments"])
        self.assertEqual(self.classes["Customers"]["description"], "People and companies that buy from us")
        self.assertEqual(self.classes["Customers"]["synonyms"], ["clients", "buyers"])
        self.assertIs(self.classes["Customers"]["certified"], True)
        self.assertEqual(self.schema["intent"], "Prefer certified fields and metrics when answering revenue questions")
        self.assertEqual(len(self.schema["golden_questions"]), 2)

    def test_column_attributes_become_properties_and_bindings(self):
        p = self.prop("Customers", "customer_name")
        self.assertEqual((p["type"], p["datatype"], p["source_column"]), ("string", "String", "name"))
        self.assertEqual(p["synonyms"], ["client name"])
        self.assertIs(p["certified"], True)
        self.assertIs(p["virtual"], True)
        self.assertIs(self.prop("Customers", "customer_id")["key"], True)
        self.assertEqual(self.prop("Orders", "order_date")["type"], "date")
        self.assertIs(self.prop("Orders", "order_date")["is_time"], True)
        b = {x["class_name"]: x for x in self.studio.list_bindings("s1")}
        self.assertEqual((b["Customers"]["datasource"], b["Customers"]["table_name"]), ("retail", "customers"))
        self.assertIn({"property": "customer_name", "column": "name", "type": "string",
                       "description": "Registered legal name"}, b["Customers"]["column_map"])
        self.assertEqual(b["Orders"]["key_columns"], ["order_id"])
        self.assertEqual(self.classes["Customers"]["binding_kind"], "virtual")

    def test_table_missing_from_fabric_keeps_properties_with_a_note(self):
        self.assertEqual(self.classes["Shipments"]["binding_kind"], "materialized")
        self.assertEqual(self.prop("Shipments", "order_id")["source_column"], "order_ref")
        self.assertTrue(any(u.startswith("Shipments ← wms.main.shipments") for u in self.report["unbound"]))

    def test_sql_attributes_become_reference_behaviors(self):
        rows = {b["behavior_name"]: b for b in self.studio.list_behaviors("s1")}
        self.assertEqual(sorted(rows), ["average_order_value", "is_open", "net_total"])
        net = rows["net_total"]
        self.assertEqual(net["class_name"], "Orders")
        self.assertIn('SELECT subtotal - discount AS "net_total" FROM "retail"."main"."orders"', net["sql_template"])
        self.assertTrue(net["sql_template"].startswith("-- "))  # the not-executed marker comes first
        meta = ossie.parse_reference_sql(net["sql_template"])
        self.assertEqual(meta["sql_source"], "manual")
        self.assertEqual([e["dialect"] for e in meta["expressions"]], ["ANSI_SQL", "SNOWFLAKE"])
        self.assertEqual(net["output_columns"], [{"name": "net_total", "type": "float", "datatype": "Decimal"}])
        self.assertEqual(net["golden_question"], "What is the net total of order 1042?")
        self.assertIs(net["certified"], True)
        self.assertEqual(net["synonyms"], ["net revenue"])
        self.assertEqual(rows["average_order_value"]["class_name"], "Orders")  # model metric anchored where it reads
        self.assertTrue(any("net_total" in b and "Cypher" in b for b in self.report["behaviors"]))

    def test_relationships_and_virtual_relationship_suggestion(self):
        rels = {r["name"]: r for r in self.schema["relationships"]}
        self.assertEqual((rels["orders_customer_id_to_customers"]["from_class"],
                          rels["orders_customer_id_to_customers"]["to_class"]), ("Orders", "Customers"))
        self.assertEqual(rels["orders_customer_id_to_customers"]["description"], "The customer who placed the order")
        o = self.studio.origin[("s1", "relationship", "shipments_order_id_to_orders:Shipments:Orders")]
        self.assertEqual(o["evidence_ref"], "shipments.order_ref->orders.order_id")
        self.assertEqual(self.report["suggestions"], [
            "CREATE VIRTUAL NODE Orders IN shop FROM retail.orders KEY order_id",
            "CREATE VIRTUAL RELATIONSHIP orders_customer_id_to_customers IN shop FROM Orders(customer_id) TO Customer(customer_id)",
        ])  # shipments are not in the fabric, so no suggestion for them

    def test_report_text_is_readable(self):
        text = self.report["text"]
        self.assertIn("retail", text)
        self.assertIn("CREATE VIRTUAL RELATIONSHIP", text)
        json.dumps(self.report, ensure_ascii=False)

    def test_reimport_updates_instead_of_duplicating(self):
        before = (len(self.studio.behaviors), len(self.schema["relationships"]), len(self.schema["classes"]))
        again = ossie.import_yaml(fixture("retail.ossie.yaml"), "retail", "merge", self.studio)
        self.assertTrue(again["ok"], again.get("errors"))
        s = self.studio.get_schema("retail")
        self.assertEqual(before, (len(self.studio.behaviors), len(s["relationships"]), len(s["classes"])))
        self.assertFalse(again["created"])
        self.assertEqual(len(s["golden_questions"]), 2)

    def test_new_mode_refuses_an_existing_schema(self):
        r = ossie.import_yaml(fixture("retail.ossie.yaml"), "retail", "new", self.studio)
        self.assertFalse(r["ok"])
        self.assertTrue(r["errors"])


class RoundTripTest(unittest.TestCase):
    def test_ossie_import_then_export_keeps_the_model(self):
        studio = retail_fabric()
        self.assertTrue(ossie.import_yaml(fixture("retail.ossie.yaml"), "", "merge", studio)["ok"])
        doc, report = ossie.export_document("retail", studio)
        self.assertEqual(report["errors"], [])
        original = yaml.safe_load(fixture("retail.ossie.yaml"))
        self.assertEqual(semantic(doc), semantic(original))
        # NVIDIA's SQL attribute survives through our own extension, so a second import restores it
        net = next(f for d in doc["datasets"] for f in d.get("fields") or [] if f["name"] == "net_total")
        ext = ossie.ext_data(net)
        self.assertEqual(ext["sql_source"], "manual")
        self.assertIn('"retail"."main"."orders"', ext["sql"])
        self.assertNotIn("NVIDIA_AUTO_ONTOLOGY", ossie.dump_yaml(doc))  # we do not forge NVIDIA's snapshot

    def test_second_round_is_byte_identical(self):
        a = retail_fabric()
        ossie.import_yaml(fixture("retail.ossie.yaml"), "", "merge", a)
        first = ossie.export_schema("retail", a)
        b = retail_fabric()
        self.assertTrue(ossie.import_yaml(first, "", "merge", b)["ok"])
        self.assertEqual(ossie.export_schema("retail", b), first)

    def test_without_the_0006_fields_class_flags_are_reported_and_field_flags_kept(self):
        studio = FakeStudio(caps=set(), fabric=retail_fabric().fabric)
        r = ossie.import_yaml(fixture("retail.ossie.yaml"), "", "merge", studio)
        self.assertTrue(r["ok"])
        self.assertEqual(len([d for d in r["dropped"] if d.startswith("Customers:")]), 2)  # synonyms + certification
        doc, report = ossie.export_document("retail", studio)
        self.assertEqual(report["errors"], [])
        sem = semantic(doc)
        self.assertIsNone(sem["datasets"]["customers"]["certified"])               # lost: no class field
        self.assertIs(sem["datasets"]["customers"]["fields"]["customer_name"]["certified"], True)  # property JSON
        self.assertIs(sem["datasets"]["orders"]["fields"]["net_total"]["certified"], True)     # SQL meta line
        self.assertEqual(sem["datasets"]["orders"]["fields"]["net_total"]["ai"]["synonyms"], ["net revenue"])


class ExportTest(unittest.TestCase):
    """A schema made in Studio (like the sample 「공급망 운영」): graph classes read from virtual nodes."""

    def setUp(self):
        s = FakeStudio(nodes=[
            {"node": "Supplier", "source": "erp.supplier", "graph": "sample"},
            {"node": "PurchaseOrder", "source": "erp.purchase_order", "graph": "sample"},
            {"node": "Shipment", "source": "wms.shipment", "graph": "sample"},
        ], vrels=[{"relationship": "SHIPS", "from": "Shipment.ref_po_no", "to": "PurchaseOrder.po_id", "graph": "sample"}],
            published=1793000000.0)
        sch = s.create_schema("공급망 운영 (예제)", "예제 업무 DB", "늦어진 입고를 묻는다", ["늦은 선적은?"])
        s.update_brief(sch["id"], "늦어진 입고를 묻는다", ["늦은 선적은?"], ["긴급 처리해 줘"])
        sid = sch["id"]
        s.upsert_class(sid, "Supplier", "협력사", [{"name": "supplier_id", "type": "string", "key": True},
                                                 {"name": "name", "type": "string", "description": "이름"}], ["vendor"], True)
        s.upsert_class(sid, "PurchaseOrder", "발주", [{"name": "po_id", "type": "string", "key": True},
                                                    {"name": "supplier_id", "type": "string"},
                                                    {"name": "amount_usd", "type": "float"},
                                                    {"name": "order_date", "type": "date"},
                                                    {"name": "tags", "type": "list"}], None, None)
        s.upsert_class(sid, "Shipment", "선적", [{"name": "shipment_no", "type": "string", "key": True},
                                               {"name": "ref_po_no", "type": "string"},
                                               {"name": "vendor_code", "type": "string"}], None, None)
        s.upsert_class(sid, "메모", "그래프에만 있는 클래스", [{"name": "본문", "type": "string"}], None, None)
        s.add_relationship(sid, "ORDERED_FROM", "PurchaseOrder", "Supplier", "발주한 협력사")
        s.add_relationship(sid, "SHIPS", "Shipment", "PurchaseOrder", "")
        s.add_relationship(sid, "SHIPPED_BY", "Shipment", "Supplier", "")
        s.upsert_behavior(sid, "PurchaseOrder", {"behavior_name": "late_orders", "description": "늦은 발주",
                                                 "sql_template": "SELECT * FROM purchase_order WHERE order_date < {{d}}",
                                                 "output_columns": []})
        s.behaviors[(sid, "Shipment", "late_shipments")] = {
            "schema_id": sid, "class_name": "Shipment", "behavior_name": "late_shipments", "behavior_type": "cypher",
            "cypher_template": "MATCH (s:Shipment) WHERE s.delay_days > $days RETURN s", "sql_template": "",
            "parameters": [{"name": "days", "type": "integer"}], "certified": True, "synonyms": ["delayed"]}
        self.studio = s
        self.doc, self.report = ossie.export_document("공급망 운영 (예제)", s)

    def test_export_is_valid_ossie(self):
        self.assertEqual(self.report["errors"], [])
        self.assertEqual(ossie.validate_ossie(self.doc), ([], []))
        self.assertEqual(self.doc["version"], "0.2.0.dev0")
        self.assertEqual(list(self.doc)[:2], ["version", "name"])

    def test_sources_come_from_virtual_nodes_or_the_graph(self):
        ds = {d["name"]: d for d in self.doc["datasets"]}
        self.assertEqual(ds["purchase_order"]["source"], "erp.erp.purchase_order")
        self.assertEqual(ds["메모"]["source"], "ontological.ontology.메모")
        self.assertEqual(ds["supplier"]["primary_key"], ["supplier_id"])
        self.assertEqual(ds["supplier"]["ai_context"], {"synonyms": ["vendor"]})
        self.assertIs(ossie.ext_data(ds["supplier"])["certified"], True)
        self.assertNotIn("class_name", ossie.ext_data(ds["purchase_order"]))  # purchase_order spells PurchaseOrder
        self.assertTrue(ossie.ext_data(ds["메모"])["graph_class"])
        tags = next(f for f in ds["purchase_order"]["fields"] if f["name"] == "tags")
        self.assertEqual((tags["datatype"], ossie.ext_data(tags)["type"]), ("Opaque", "list"))

    def test_relationship_columns(self):
        rels = {r["name"]: r for r in self.doc["relationships"]}
        self.assertEqual((rels["SHIPS"]["from_columns"], rels["SHIPS"]["to_columns"]), (["ref_po_no"], ["po_id"]))
        self.assertEqual(rels["ORDERED_FROM"]["from_columns"], ["supplier_id"])       # inferred: same-named key
        self.assertEqual(rels["ORDERED_FROM"]["ai_context"], {"instructions": "발주한 협력사"})
        self.assertNotIn("SHIPPED_BY", rels)                                            # columns unknown
        root = ossie.ext_data(self.doc)
        self.assertEqual(root["relationships"], [{"name": "SHIPPED_BY", "from": "Shipment", "to": "Supplier"}])
        self.assertEqual(root["golden_commands"], ["긴급 처리해 줘"])
        self.assertEqual(root["published_at"], 1793000000.0)
        self.assertEqual(self.doc["ai_context"]["examples"], ["늦은 선적은?"])

    def test_cypher_and_parameterized_behaviors_ride_in_the_extension(self):
        ds = {d["name"]: d for d in self.doc["datasets"]}
        ship = ossie.ext_data(ds["shipment"])["behaviors"][0]
        self.assertEqual(ship["cypher_template"], "MATCH (s:Shipment) WHERE s.delay_days > $days RETURN s")
        self.assertIs(ship["certified"], True)
        self.assertEqual(ossie.ext_data(ds["purchase_order"])["behaviors"][0]["behavior_name"], "late_orders")
        self.assertEqual(sorted(self.report["ext_only"]), sorted([
            "PurchaseOrder.late_orders", "Shipment.late_shipments", "SHIPPED_BY (Shipment → Supplier)"]))

    def test_a_schema_without_classes_is_not_written(self):
        self.studio.create_schema("empty", "", "", [])
        with self.assertRaises(ossie.InterchangeError):
            ossie.export_schema("empty", self.studio)


class NativeImportTest(unittest.TestCase):
    def setUp(self):
        self.studio = FakeStudio()
        self.report = ossie.import_yaml(fixture("retail.auto_ontology.yaml"), "", "merge", self.studio)
        self.assertTrue(self.report["ok"], self.report.get("errors"))
        self.assertEqual(self.report["format"], "auto_ontology")
        self.schema = self.studio.get_schema("retail")

    def test_terms_attributes_and_types(self):
        cls = {c["class_name"]: c for c in self.schema["classes"]}
        self.assertEqual(sorted(cls), ["Customer", "SalesOrder"])
        props = {p["name"]: p for p in cls["SalesOrder"]["properties"]}
        self.assertEqual(sorted(props), ["order_id", "placed_at", "total"])
        self.assertEqual((props["total"]["datatype"], props["total"]["type"]), ("Decimal", "float"))
        self.assertEqual(props["placed_at"]["datatype"], "DateTimeTz")
        self.assertIs(props["order_id"]["key"], True)
        name = next(p for p in cls["Customer"]["properties"] if p.get("source_column") == "full_name")
        self.assertEqual((name["name"], name["synonyms"]), ("full_name_legal", ["Full Name (legal)"]))

    def test_joins_fks_and_semantic_fks_collapse_to_one_relationship(self):
        self.assertEqual([(r["name"], r["from_class"], r["to_class"]) for r in self.schema["relationships"]],
                         [("sales_order_customer_id_to_customer", "SalesOrder", "Customer")])

    def test_sql_attributes_and_custom_analyses(self):
        rows = {b["behavior_name"]: b for b in self.studio.list_behaviors("s1")}
        self.assertEqual(sorted(rows), ["big_order", "orders_per_customer", "total_with_tax"])
        self.assertEqual(ossie.parse_reference_sql(rows["big_order"]["sql_template"])["expressions"],
                         [{"dialect": "ANSI_SQL", "expression": "total > 1000"}])
        self.assertEqual(rows["big_order"]["output_columns"][0]["datatype"], "Boolean")
        self.assertTrue(any("zones" in n for n in self.report["notes"]))

    def test_exports_as_valid_ossie(self):
        doc, report = ossie.export_document("retail", self.studio)
        self.assertEqual(report["errors"], [])
        ds = {d["name"]: d for d in doc["datasets"]}
        self.assertEqual(ds["sales_order"]["source"], "retail.main.orders")
        fields = {f["name"]: f for f in ds["sales_order"]["fields"]}
        self.assertEqual(fields["total_with_tax"]["expression"]["dialects"][0]["expression"], "total * 1.1")
        self.assertEqual(fields["big_order"]["datatype"], "Boolean")
        self.assertNotIn("ai_context", ds["sales_order"])  # "Sales Order" is spelled out by sales_order
        self.assertEqual(report["ext_only"], ["SalesOrder.orders_per_customer"])   # a full query, not an expression
        kept = ossie.ext_data(ds["sales_order"])["behaviors"][0]
        self.assertIn("COUNT(DISTINCT customer_id)", kept["sql_template"])


class ValidationTest(unittest.TestCase):
    def setUp(self):
        self.doc = yaml.safe_load(fixture("retail.ossie.yaml"))

    def broken(self, mutate) -> list[str]:
        d = copy.deepcopy(self.doc)
        mutate(d)
        return ossie.validate_ossie(d)[0]

    def test_fixture_is_valid(self):
        self.assertEqual(ossie.validate_ossie(self.doc), ([], []))
        self.assertEqual(ossie.validate_native(yaml.safe_load(fixture("retail.auto_ontology.yaml"))), [])

    def test_every_required_property_is_checked(self):
        cases = {
            "version": lambda d: d.pop("version"),
            "name": lambda d: d.pop("name"),
            "datasets": lambda d: d.pop("datasets"),
            "dataset name": lambda d: d["datasets"][0].pop("name"),
            "dataset source": lambda d: d["datasets"][0].pop("source"),
            "field name": lambda d: d["datasets"][0]["fields"][0].pop("name"),
            "field expression": lambda d: d["datasets"][0]["fields"][0].pop("expression"),
            "dialects": lambda d: d["datasets"][0]["fields"][0]["expression"].pop("dialects"),
            "dialect": lambda d: d["datasets"][0]["fields"][0]["expression"]["dialects"][0].pop("dialect"),
            "dialect expression": lambda d: d["datasets"][0]["fields"][0]["expression"]["dialects"][0].pop("expression"),
            "relationship from": lambda d: d["relationships"][0].pop("from"),
            "relationship to_columns": lambda d: d["relationships"][0].pop("to_columns"),
            "metric expression": lambda d: d["metrics"][0].pop("expression"),
            "extension data": lambda d: d["custom_extensions"][0].pop("data"),
        }
        for label, mutate in cases.items():
            with self.subTest(label):
                self.assertTrue(any("missing required" in e or "needs" in e for e in self.broken(mutate)), label)

    def test_shapes_and_rules(self):
        cases = {
            "exact version": lambda d: d.update(version="0.2.1"),
            "unknown root key": lambda d: d.update({"x-ontological": {}}),
            "unknown field key": lambda d: d["datasets"][0]["fields"][0].update(synonyms=["a"]),
            "dialect enum": lambda d: d["datasets"][0]["fields"][0]["expression"]["dialects"][0].update(dialect="CYPHER"),
            "datatype enum": lambda d: d["datasets"][0]["fields"][0].update(datatype="Money"),
            "empty datasets": lambda d: d.update(datasets=[]),
            "empty primary key": lambda d: d["datasets"][0].update(primary_key=[]),
            "arity": lambda d: d["relationships"][0]["to_columns"].append("x"),
            "unknown dataset": lambda d: d["relationships"][0].update(to="nowhere"),
            "duplicate field": lambda d: d["datasets"][0]["fields"].append(copy.deepcopy(d["datasets"][0]["fields"][0])),
            "duplicate dataset": lambda d: d["datasets"].append(copy.deepcopy(d["datasets"][0])),
            "duplicate metric": lambda d: d["metrics"].append(copy.deepcopy(d["metrics"][0])),
            "is_time boolean": lambda d: d["datasets"][0]["fields"][0].update(dimension={"is_time": "yes"}),
            "nvidia needs db.schema.table": lambda d: d["datasets"][0].update(source="customers"),
            "nvidia reads no query source": lambda d: d["datasets"][0].update(source="SELECT * FROM t"),
        }
        for label, mutate in cases.items():
            with self.subTest(label):
                self.assertTrue(self.broken(mutate), label)

    def test_native_required_ids(self):
        native = yaml.safe_load(fixture("retail.auto_ontology.yaml"))
        cases = {
            "table id": lambda d: d["data_layer"]["databases"][0]["schemas"][0]["tables"][0].pop("id"),
            "column id": lambda d: d["data_layer"]["databases"][0]["schemas"][0]["tables"][0]["columns"][0].pop("id"),
            "fk target": lambda d: d["data_layer"]["foreign_keys"][0].pop("target_column_id"),
            "join source": lambda d: d["data_layer"]["joins"][0].pop("source_table_id"),
            "term id": lambda d: d["semantic_layer"]["terms"][0].pop("id"),
            "attribute id": lambda d: d["semantic_layer"]["terms"][0]["columns_attributes"][0].pop("id"),
            "semantic fk": lambda d: d["semantic_layer"]["semantic_fks"][0].pop("column_id"),
            "sql attribute id": lambda d: d["semantic_layer"]["sql_attributes"]["manual"][0].pop("id"),
            "custom analysis id": lambda d: d["semantic_layer"]["custom_analyses"][0].pop("id"),
        }
        for label, mutate in cases.items():
            with self.subTest(label):
                d = copy.deepcopy(native)
                mutate(d)
                self.assertTrue(ossie.validate_native(d), label)

    def test_bad_files_are_rejected_before_touching_studio(self):
        studio = FakeStudio()
        for text in ("- just\n- a list\n", "version: 0.2.0.dev0\nname: x\ndatasets: []\n", "datasets: [\n"):
            with self.subTest(text):
                r = ossie.import_yaml(text, "x", "merge", studio)
                self.assertFalse(r["ok"])
        self.assertEqual(studio.schemas, {})


class HelpersTest(unittest.TestCase):
    def test_names(self):
        self.assertEqual(ossie.snake("PurchaseOrder"), "purchase_order")
        self.assertEqual(ossie.snake("HTTPServer"), "http_server")
        self.assertEqual(ossie.pascal("order_line_item"), "OrderLineItem")
        self.assertEqual(ossie.pascal("Order Line Item"), "OrderLineItem")
        self.assertEqual(ossie.pascal("협력사"), "협력사")
        self.assertTrue(ossie.spells("Order Line Item", "OrderLineItem"))
        self.assertFalse(ossie.spells("Full Name (legal)", "full_name"))
        self.assertEqual(ossie.behavior_ident("Net Total"), "net_total")
        self.assertEqual(ossie.behavior_ident("순매출"), "attr")
        self.assertEqual(ossie.behavior_ident("x"), "attr_x")

    def test_sources_and_expressions(self):
        self.assertEqual(ossie.parse_source('"my db".main.orders')["database"], "my db")
        self.assertEqual(ossie.parse_source("main.orders")["schema"], "main")
        self.assertTrue(ossie.parse_source("SELECT 1")["query"])
        self.assertEqual(ossie.simple_column("orders.status", "orders", "orders"), "status")
        self.assertIsNone(ossie.simple_column("other.status", "orders", "orders"))
        self.assertIsNone(ossie.simple_column("a + b", "orders", "orders"))
        self.assertEqual(ossie.sql_expression('SELECT a - b AS "net" FROM "x"."y"."z" AS "z"'), ("a - b", "net"))
        self.assertEqual(ossie.sql_expression("SELECT CAST(a AS INT) AS n FROM t"), ("CAST(a AS INT)", "n"))
        self.assertEqual(ossie.sql_expression("SELECT * FROM t WHERE a > 1"), ("a > 1", None))
        self.assertIsNone(ossie.sql_expression("SELECT a AS b FROM t JOIN u ON t.x = u.x"))
        self.assertIsNone(ossie.sql_expression("SELECT a AS b FROM t WHERE c = {{p}}"))
        self.assertEqual(ossie.sql_type_to_datatype("NUMBER(38,0)"), "Integer")
        self.assertEqual(ossie.sql_type_to_datatype("timestamp_ntz"), "DateTime")
        self.assertEqual(ossie.parse_fk_ref("a.x,y->b.p,q"), (["x", "y"], ["p", "q"]))


class EntryPointTest(unittest.TestCase):
    def test_ops_return_json(self):
        studio = retail_fabric()
        text = fixture("retail.ossie.yaml")
        info = ossie.handle({"op": "inspect", "yaml": text}, studio)
        self.assertEqual((info["ok"], info["format"], info["suggested_new"], info["datasets"]), (True, "ossie", "retail", 3))
        out = ossie.handle({"op": "import", "yaml": text, "schema": info["suggested_new"], "mode": "new", "file": "r.yaml"}, studio)
        self.assertTrue(out["ok"])
        self.assertEqual(ossie.handle({"op": "inspect", "yaml": text}, studio)["suggested_new"], "retail (2)")
        self.assertEqual(ossie.handle({"op": "list"}, studio)["schemas"], [{"name": "retail", "classes": 3, "relationships": 2}])
        exp = ossie.handle({"op": "export", "schema": "retail"}, studio)
        self.assertTrue(exp["ok"])
        self.assertEqual(yaml.safe_load(exp["yaml"])["version"], "0.2.0.dev0")
        self.assertFalse(ossie.handle({"op": "export", "schema": "nope"}, studio)["ok"])
        for o in (info, out, exp):
            json.dumps(o, ensure_ascii=False)

    def test_english_mode_report(self):
        os.environ["STUDIO_LANG"] = "en"
        try:
            studio = retail_fabric()
            r = ossie.import_yaml(fixture("retail.ossie.yaml"), "", "merge", studio)
            self.assertIn("Imported the Apache Ossie semantic model", r["text"])
            self.assertNotRegex(r["text"], "[가-힣]{2}")  # no Korean UI words (data values may still be Korean)
            for b in studio.behaviors.values():
                self.assertTrue(b["sql_template"].startswith("-- Reference SQL — not executed on the desktop"))
        finally:
            os.environ.pop("STUDIO_LANG", None)


if __name__ == "__main__":
    unittest.main(verbosity=1)
