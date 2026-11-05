"""Tests for relinfer. Standard library only:

    python3 -m unittest test_relinfer          (from this directory)
    python3 -m pytest test_relinfer.py         (also works when pytest is around)
"""

import os
import random
import sys
import unittest
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import relinfer  # noqa: E402
from relinfer import infer, name_tokens, suggest_name, type_family  # noqa: E402


# ---------------------------------------------------------------------------
# A tiny in-memory database: catalog, first-N-rows stats and an overlap check.
# ---------------------------------------------------------------------------

def _text(v):
    if v is None:
        return None
    if isinstance(v, bool):
        return "true" if v else "false"
    return str(v)


class FakeDB:
    def __init__(self):
        self.tables = {}
        self.calls = []

    def add(self, table, columns, rows, label=None):
        """columns: [(name, type, key)], rows: list of tuples in column order."""
        names = [c[0] for c in columns]
        self.tables[table] = {
            "columns": columns,
            "rows": [dict(zip(names, r)) for r in rows],
            "label": label,
        }

    def catalog(self):
        out = []
        for name, t in self.tables.items():
            entry = {"table": name, "columns": [
                {"name": c, "type": ty, "nullable": not key, "key": key} for c, ty, key in t["columns"]]}
            if t["label"]:
                entry["label"] = t["label"]
            out.append(entry)
        return out

    def stats(self, n=1000):
        out = {}
        for name, t in self.tables.items():
            rows = t["rows"][:n]
            per = {}
            for col, _, _ in t["columns"]:
                vals = [_text(r[col]) for r in rows]
                nonnull = [v for v in vals if v is not None]
                counts = Counter(nonnull)
                samples = []
                for v in nonnull:
                    if v not in samples:
                        samples.append(v)
                    if len(samples) == 10:
                        break
                per[col] = {
                    "sampled": len(rows),
                    "nulls": len(vals) - len(nonnull),
                    "distinct": len(counts),
                    "unique": len(counts) == len(nonnull),
                    "top_values": [[v, c] for v, c in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:5]],
                    "samples": samples,
                }
            out[name] = per
        return out

    def overlap(self, ct, cc, pt, pc):
        self.calls.append((ct, cc, pt, pc))
        child = sorted({_text(r[cc]) for r in self.tables[ct]["rows"] if r[cc] is not None})[:200]
        parent_vals = [_text(r[pc]) for r in self.tables[pt]["rows"] if r[pc] is not None]
        parent = set(parent_vals)
        matched = sum(1 for v in child if v in parent)
        return {
            "sampled": len(child),
            "matched": matched,
            "ratio": matched / len(child) if child else 0.0,
            "parent_unique": len(parent) == len(parent_vals),
        }


def erp_db():
    db = FakeDB()
    db.add("erp.supplier", [("supplier_id", "integer", True), ("supplier_code", "character varying(10)", False),
                            ("name", "text", False), ("status", "character(1)", False),
                            ("created_at", "timestamp without time zone", False)],
           [(i, f"S{i:03d}", f"Supplier {i}", "A" if i % 3 else "I", f"2024-01-{i % 28 + 1:02d} 10:00:00")
            for i in range(1, 31)])
    db.add("erp.customer", [("customer_id", "integer", True), ("customer_name", "text", False),
                            ("grade", "text", False), ("use_yn", "character(1)", False)],
           [(i, f"Customer {i}", "ABC"[i % 3], "Y" if i % 4 else "N") for i in range(1, 51)])
    db.add("erp.customer_profile", [("customer_id", "integer", True), ("loyalty_tier", "text", False)],
           [(i, ["gold", "silver"][i % 2]) for i in range(1, 21)])
    db.add("erp.purchase_order", [
        ("po_id", "integer", True), ("supplier_id", "integer", False),
        ("vendor_code", "character varying(10)", False), ("status", "character varying(10)", False),
        ("priority", "integer", False), ("use_yn", "character(1)", False),
        ("created_at", "timestamp without time zone", False), ("total_amount", "numeric(12,2)", False)],
        [(i, i % 30 + 1, f"S{(i * 7) % 30 + 1:03d}", ["OPEN", "CLOSED", "SHIPPED"][i % 3], i % 3 + 1,
          "Y" if i % 2 else "N", f"2024-02-{i % 28 + 1:02d} 09:00:00", f"{i * 10.5:.2f}") for i in range(1, 101)])
    db.add("erp.sales_order", [("so_id", "integer", True), ("customer_no", "integer", False),
                               ("note", "text", False)],
           [(i, i % 50 + 1, None) for i in range(1, 81)])
    db.add("erp.status_code", [("code", "character varying(10)", True), ("description", "text", False)],
           [("OPEN", "open"), ("CLOSED", "closed"), ("SHIPPED", "shipped"), ("CANCELLED", "cancelled")])
    db.add("erp.yn_code", [("yn", "character(1)", True), ("meaning", "text", False)],
           [("Y", "yes"), ("N", "no")])
    db.add("erp.region", [("id", "integer", True), ("region_name", "text", False)],
           [(i, f"Region {i}") for i in range(1, 26)])
    db.add("erp.branch", [("id", "integer", True), ("branch_name", "text", False)],
           [(i, f"Branch {i}") for i in range(1, 26)])
    db.add("erp.legacy_map", [("map_key", "integer", True), ("id", "integer", False)],
           [(i, i % 20 + 1) for i in range(1, 26)])
    db.add("erp.event_log", [("logged_at", "timestamp without time zone", True), ("message", "text", False)],
           [(f"2024-03-{i:02d} 00:00:00", f"event {i}") for i in range(1, 21)])
    db.add("erp.plant", [("plant_code", "character varying(4)", True), ("plant_name", "text", False)],
           [("P1", "one"), ("P1", "one again"), ("P2", "two"), ("P3", "three")])
    db.add("erp.work_center", [("wc_id", "integer", True), ("plant_code", "character varying(4)", False)],
           [(i, f"P{i % 3 + 1}") for i in range(1, 13)])
    db.add("erp.product", [("product_id", "integer", True), ("product_name", "text", False)],
           [(i, f"Product {i}") for i in range(1, 21)])
    db.add("erp.product_supplier", [("product_id", "integer", False), ("supplier_id", "integer", False),
                                    ("lead_days", "integer", False),
                                    ("created_at", "timestamp without time zone", False)],
           [(p, (p * 3 + k) % 30 + 1, (p + k) % 10 + 3, "2024-01-01 00:00:00") for p in range(1, 21) for k in (0, 1)])
    db.add("erp.warehouse", [("warehouse_id", "integer", True), ("wh_name", "text", False)],
           [(i, f"WH {i}") for i in range(1, 5)])
    db.add("erp.shipment", [("shipment_id", "integer", True), ("ship_from_wh_id", "integer", False),
                            ("ship_to_wh_id", "integer", False), ("po_id", "integer", False),
                            ("carrier", "text", False), ("tracking_no", "character varying(12)", False),
                            ("logged_at", "timestamp without time zone", False)],
           [(i, i % 4 + 1, (i + 1) % 4 + 1, i % 100 + 1, ["DHL", "UPS", "FEDEX"][i % 3], f"TRK{i:06d}",
             f"2024-03-{i % 20 + 1:02d} 00:00:00") for i in range(1, 61)])
    return db


def run(db, **kw):
    return infer(db.catalog(), db.stats(), db.overlap, **kw)


def rel(result, child_table, child_column):
    for r in result["relationships"]:
        if (r["child_table"], r["child_column"]) == (child_table, child_column):
            return r
    return None


def rejections(result, child_table, child_column, reason=None):
    return [r for r in result["rejected"]
            if (r["child_table"], r["child_column"]) == (child_table, child_column)
            and (reason is None or r["reason"] == reason)]


# ---------------------------------------------------------------------------
# Units
# ---------------------------------------------------------------------------

class HelperTests(unittest.TestCase):
    def test_type_family(self):
        cases = {
            "integer": "int", "bigint": "int", "numeric(10,0)": "int", "number(10)": "int",
            "numeric(12,2)": "float", "double precision": "float", "real": "float",
            "character varying(40)": "text", "text": "text", "varchar2(20)": "text", "char(1)": "text",
            "date": "temporal", "timestamp without time zone": "temporal", "time with time zone": "temporal",
            "boolean": "bool", "tinyint(1)": "bool", "uuid": "uuid", "jsonb": "json",
            "integer[]": "other", "bytea": "other", "int unsigned": "int", "": None, None: None,
        }
        for t, fam in cases.items():
            self.assertEqual(type_family(t), fam, t)

    def test_name_tokens_and_suggested_name(self):
        self.assertEqual(name_tokens("customerID"), ["customer", "id"])
        self.assertEqual(name_tokens("CustomerIds"), ["customer", "id"])
        self.assertEqual(name_tokens("PONo"), ["po", "no"])
        self.assertEqual(name_tokens("categories"), ["category"])
        self.assertEqual(name_tokens("warehouses"), ["warehouse"])
        self.assertEqual(suggest_name("supplier_id"), "SUPPLIER")
        self.assertEqual(suggest_name("ship_to_wh_id"), "SHIP_TO_WH")
        self.assertEqual(suggest_name("id", "erp.customers"), "CUSTOMER")
        self.assertEqual(suggest_name("parentId", "x.category"), "PARENT")


# ---------------------------------------------------------------------------
# Inference on the ERP fixture
# ---------------------------------------------------------------------------

class ErpInferenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db = erp_db()
        cls.result = run(cls.db)

    def test_exact_name_fk(self):
        r = rel(self.result, "erp.purchase_order", "supplier_id")
        self.assertIsNotNone(r)
        self.assertEqual((r["parent_table"], r["parent_column"]), ("erp.supplier", "supplier_id"))
        self.assertEqual(r["evidence"]["name_rule"], "table_key")
        self.assertEqual(r["evidence"]["name_score"], 1.0)
        self.assertEqual(r["cardinality"], "N:1")
        self.assertEqual(r["suggested_name"], "SUPPLIER")
        self.assertTrue(r["primary"])
        self.assertGreaterEqual(r["confidence"], 0.95)
        self.assertEqual(r["evidence"]["ratio"], 1.0)
        self.assertTrue(r["evidence"]["parent_unique"])
        self.assertFalse(r["evidence"]["llm"])

    def test_fk_with_different_name(self):
        r = rel(self.result, "erp.sales_order", "customer_no")
        self.assertEqual((r["parent_table"], r["parent_column"]), ("erp.customer", "customer_id"))
        self.assertEqual(r["evidence"]["name_rule"], "table_suffix")
        r = rel(self.result, "erp.purchase_order", "vendor_code")
        self.assertEqual((r["parent_table"], r["parent_column"]), ("erp.supplier", "supplier_code"))
        self.assertTrue(r["evidence"]["name_rule"].startswith("abbrev:"))
        self.assertEqual(r["evidence"]["name_score"], 0.75)
        self.assertEqual(r["suggested_name"], "VENDOR")
        r = rel(self.result, "erp.shipment", "po_id")
        self.assertEqual((r["parent_table"], r["parent_column"]), ("erp.purchase_order", "po_id"))

    def test_id_to_id_rejected(self):
        for t in ("erp.region", "erp.branch", "erp.legacy_map"):
            self.assertIsNone(rel(self.result, t, "id"))
        for r in self.result["relationships"]:
            self.assertFalse(r["child_column"] == "id" and r["parent_column"] == "id")
        # a table's own key named "id" is never even value-checked against another "id"
        self.assertFalse([c for c in self.db.calls if c[1] == "id"])
        # a non-key generic "id" column is reported
        self.assertTrue(rejections(self.result, "erp.legacy_map", "id", "generic_name"))

    def test_status_and_yn_rejected(self):
        for col in ("status", "use_yn"):
            self.assertIsNone(rel(self.result, "erp.purchase_order", col))
            self.assertTrue(rejections(self.result, "erp.purchase_order", col, "trap_name"), col)
        self.assertIsNone(rel(self.result, "erp.customer", "use_yn"))
        self.assertIsNone(rel(self.result, "erp.supplier", "status"))

    def test_small_integer_codes_rejected(self):
        self.assertIsNone(rel(self.result, "erp.purchase_order", "priority"))
        self.assertTrue(rejections(self.result, "erp.purchase_order", "priority", "low_cardinality"))
        self.assertIsNone(rel(self.result, "erp.customer", "grade"))

    def test_timestamps_never_related(self):
        for r in self.result["relationships"]:
            self.assertNotIn(r["child_column"], ("created_at", "logged_at"))
            self.assertNotEqual(r["parent_column"], "logged_at")
        for call in self.db.calls:
            self.assertNotIn("logged_at", (call[1], call[3]))
            self.assertNotIn("created_at", (call[1], call[3]))

    def test_parent_not_unique_rejected(self):
        self.assertIsNone(rel(self.result, "erp.work_center", "plant_code"))
        rej = rejections(self.result, "erp.work_center", "plant_code", "parent_not_unique")
        self.assertEqual([(r["parent_table"], r["parent_column"]) for r in rej], [("erp.plant", "plant_code")])

    def test_junction(self):
        j = [x for x in self.result["junctions"] if x["table"] == "erp.product_supplier"]
        self.assertEqual(len(j), 1)
        self.assertEqual(j[0]["links"], [["product_id", "erp.product", "product_id"],
                                         ["supplier_id", "erp.supplier", "supplier_id"]])
        self.assertEqual(j[0]["suggested_name"], "PRODUCT_SUPPLIER")
        # the links stay in relationships, and the value-only payload column is not linked
        self.assertIsNotNone(rel(self.result, "erp.product_supplier", "product_id"))
        self.assertIsNone(rel(self.result, "erp.product_supplier", "lead_days"))
        self.assertTrue(rejections(self.result, "erp.product_supplier", "lead_days", "ambiguous"))
        tables = [x["table"] for x in self.result["junctions"]]
        self.assertNotIn("erp.shipment", tables)
        self.assertNotIn("erp.purchase_order", tables)

    def test_role_playing(self):
        a = rel(self.result, "erp.shipment", "ship_from_wh_id")
        b = rel(self.result, "erp.shipment", "ship_to_wh_id")
        for r in (a, b):
            self.assertEqual((r["parent_table"], r["parent_column"]), ("erp.warehouse", "warehouse_id"))
            self.assertEqual(r["evidence"]["name_rule"], "abbrev:table_token")
        self.assertTrue(a["primary"])
        self.assertFalse(b["primary"])
        self.assertEqual(b["suggested_name"], "SHIP_TO_WH")

    def test_one_to_one(self):
        r = rel(self.result, "erp.customer_profile", "customer_id")
        self.assertEqual((r["parent_table"], r["parent_column"]), ("erp.customer", "customer_id"))
        self.assertEqual(r["cardinality"], "1:1")
        self.assertIsNone(rel(self.result, "erp.customer", "customer_id"))
        self.assertTrue(rejections(self.result, "erp.customer", "customer_id", "low_overlap"))

    def test_exactly_the_expected_relationships(self):
        got = sorted((r["child_table"], r["child_column"], r["parent_table"], r["parent_column"])
                     for r in self.result["relationships"])
        self.assertEqual(got, sorted([
            ("erp.customer_profile", "customer_id", "erp.customer", "customer_id"),
            ("erp.product_supplier", "product_id", "erp.product", "product_id"),
            ("erp.product_supplier", "supplier_id", "erp.supplier", "supplier_id"),
            ("erp.purchase_order", "supplier_id", "erp.supplier", "supplier_id"),
            ("erp.purchase_order", "vendor_code", "erp.supplier", "supplier_code"),
            ("erp.sales_order", "customer_no", "erp.customer", "customer_id"),
            ("erp.shipment", "po_id", "erp.purchase_order", "po_id"),
            ("erp.shipment", "ship_from_wh_id", "erp.warehouse", "warehouse_id"),
            ("erp.shipment", "ship_to_wh_id", "erp.warehouse", "warehouse_id"),
        ]))
        self.assertEqual(self.result["checks"], len(self.db.calls))
        for r in self.result["relationships"]:
            self.assertTrue(0.0 <= r["confidence"] <= 1.0)

    def test_deterministic(self):
        again = run(erp_db())
        self.assertEqual(again, self.result)
        db = erp_db()
        catalog = db.catalog()
        random.Random(7).shuffle(catalog)
        for t in catalog:
            random.Random(3).shuffle(t["columns"])
        shuffled = infer(catalog, db.stats(), db.overlap)
        self.assertEqual(shuffled["relationships"], self.result["relationships"])
        self.assertEqual(shuffled["rejected"], self.result["rejected"])

    def test_existing_skipped(self):
        db = erp_db()
        res = run(db, existing=[("erp.purchase_order", "supplier_id", "erp.supplier", "supplier_id")])
        self.assertIsNone(rel(res, "erp.purchase_order", "supplier_id"))
        self.assertNotIn(("erp.purchase_order", "supplier_id", "erp.supplier", "supplier_id"), db.calls)
        self.assertTrue(any("declared relationship" in n for n in res["notes"]))


class BudgetAndErrorTests(unittest.TestCase):
    def test_max_checks_budget(self):
        db = erp_db()
        res = run(db, options={"max_checks": 2})
        self.assertEqual(res["checks"], 2)
        self.assertEqual(len(db.calls), 2)
        self.assertTrue([r for r in res["rejected"] if r["reason"] == "budget"])
        # the two checks went to the strongest name evidence (score 1.0)
        self.assertTrue(all(r["evidence"]["name_score"] == 1.0 for r in res["relationships"]))

    def test_overlap_error(self):
        db = erp_db()

        def overlap(ct, cc, pt, pc):
            if (ct, cc) == ("erp.purchase_order", "supplier_id"):
                raise RuntimeError("connection reset")
            return db.overlap(ct, cc, pt, pc)

        res = infer(db.catalog(), db.stats(), overlap)
        self.assertIsNone(rel(res, "erp.purchase_order", "supplier_id"))
        rej = rejections(res, "erp.purchase_order", "supplier_id", "overlap_error")
        self.assertEqual(len(rej), 1)
        self.assertIn("connection reset", rej[0]["detail"])
        self.assertIsNotNone(rel(res, "erp.sales_order", "customer_no"))

    def test_overlap_reports_parent_not_unique(self):
        db = erp_db()

        def overlap(ct, cc, pt, pc):
            res = db.overlap(ct, cc, pt, pc)
            if pt == "erp.warehouse":
                res["parent_unique"] = False  # duplicates beyond the sampled rows
            return res

        res = infer(db.catalog(), db.stats(), overlap)
        self.assertIsNone(rel(res, "erp.shipment", "ship_to_wh_id"))
        self.assertTrue(rejections(res, "erp.shipment", "ship_to_wh_id", "parent_not_unique"))

    def test_low_overlap_and_too_few_matches(self):
        db = FakeDB()
        db.add("s.customer", [("customer_id", "integer", True)], [(i,) for i in range(1, 11)])
        db.add("s.invoice", [("invoice_id", "integer", True), ("customer_id", "integer", False)],
               [(i, i + 100) for i in range(1, 21)])
        db.add("s.note", [("note_id", "integer", True), ("customer_id", "integer", False)],
               [(1, 1), (2, 1)])
        res = run(db, options={"min_matched": 3})
        self.assertTrue(rejections(res, "s.invoice", "customer_id", "low_overlap"))
        # one sampled value that matches: fewer than min_matched sampled, all matched -> accepted
        self.assertIsNotNone(rel(res, "s.note", "customer_id"))
        res = run(db, options={"min_ratio": 0.5, "min_matched": 3})
        self.assertIsNone(rel(res, "s.invoice", "customer_id"))


class LlmTests(unittest.TestCase):
    def db(self):
        db = FakeDB()
        db.add("hr.employee", [("employee_id", "integer", True), ("full_name", "text", False),
                               ("manager_id", "integer", False)],
               [(i, f"E{i}", None if i <= 3 else i % 3 + 1) for i in range(1, 21)])
        db.add("crm.customer", [("customer_id", "integer", True), ("label", "text", False)],
               [(i, f"C{i}") for i in range(1, 51)], label="Customer")
        db.add("crm.order", [("order_id", "integer", True), ("buyer", "integer", False),
                             ("approver", "integer", False)],
               [(i, i % 12 + 1, i % 10 + 1) for i in range(1, 41)])
        return db

    def test_without_llm_value_only_is_ambiguous(self):
        res = run(self.db())
        self.assertIsNone(rel(res, "crm.order", "buyer"))
        self.assertTrue(rejections(res, "crm.order", "buyer", "ambiguous"))

    def test_self_reference(self):
        res = run(self.db())
        r = rel(res, "hr.employee", "manager_id")
        self.assertEqual((r["parent_table"], r["parent_column"]), ("hr.employee", "employee_id"))
        self.assertEqual(r["evidence"]["name_rule"], "self_parent")

    def test_llm_choice_validated(self):
        prompts = []

        def llm(prompt):
            prompts.append(prompt)
            return ('```json\n{"choices": ['
                    '{"child_table": "crm.order", "child_column": "buyer", '
                    '"parent_table": "crm.customer", "parent_column": "customer_id"},'
                    '{"child_table": "crm.order", "child_column": "approver", '
                    '"parent_table": "hr.person", "parent_column": "person_id"},'
                    '{"child_table": "crm.order", "child_column": "order_id", '
                    '"parent_table": "crm.customer", "parent_column": "customer_id"}'
                    ']}\n```')

        res = run(self.db(), llm=llm)
        self.assertEqual(len(prompts), 1)
        self.assertIn("crm.order . buyer", prompts[0])
        self.assertIn("crm.customer [Customer] . customer_id", prompts[0])
        self.assertNotIn("manager_id", prompts[0])  # strong-name children never go to the LLM
        r = rel(res, "crm.order", "buyer")
        self.assertEqual((r["parent_table"], r["parent_column"]), ("crm.customer", "customer_id"))
        self.assertTrue(r["evidence"]["llm"])
        self.assertLessEqual(r["confidence"], 0.6)
        self.assertEqual(r["evidence"]["name_rule"], "value_only")
        self.assertTrue(rejections(res, "crm.order", "buyer", "weaker_than"))
        # the invalid choice (hr.person was never offered) is ignored -> deterministic fallback
        self.assertIsNone(rel(res, "crm.order", "approver"))
        self.assertTrue(rejections(res, "crm.order", "approver", "ambiguous"))
        self.assertIsNone(rel(res, "crm.order", "order_id"))
        self.assertTrue(any("not among the offered candidates" in n for n in res["notes"]))
        for r in res["relationships"]:
            self.assertNotEqual(r["parent_table"], "hr.person")

    def test_llm_decline_and_failure(self):
        res = run(self.db(), llm=lambda p: '{"choices": [{"child_table": "crm.order", "child_column": "buyer",'
                                           ' "parent_table": null, "parent_column": null}]}')
        self.assertTrue(rejections(res, "crm.order", "buyer", "llm_declined"))

        def broken(prompt):
            raise TimeoutError("slow")

        res = run(self.db(), llm=broken)
        self.assertTrue(rejections(res, "crm.order", "buyer", "ambiguous"))
        self.assertTrue(any("llm call failed" in n for n in res["notes"]))
        res = run(self.db(), llm=lambda p: "I think buyer is a customer.")
        self.assertTrue(any("not the expected JSON" in n for n in res["notes"]))


class EdgeCaseTests(unittest.TestCase):
    def test_reverse_pair_keeps_one_direction(self):
        db = FakeDB()
        db.add("a.order", [("order_id", "integer", True), ("amount_total", "numeric(10,2)", False)],
               [(i, "1.50") for i in range(1, 31)])
        db.add("a.order_summary", [("order_id", "integer", True), ("lines", "integer", False)],
               [(i, 1) for i in range(1, 31)])
        res = run(db)
        r = rel(res, "a.order_summary", "order_id")
        self.assertEqual((r["parent_table"], r["parent_column"]), ("a.order", "order_id"))
        self.assertIsNone(rel(res, "a.order", "order_id"))
        self.assertTrue(rejections(res, "a.order", "order_id", "reverse_of"))

    def test_missing_stats_and_types(self):
        db = FakeDB()
        db.add("x.customer", [("customer_id", "", True)], [(i,) for i in range(1, 11)])
        db.add("x.invoice", [("invoice_id", "integer", True), ("customer_id", None, False)],
               [(i, i % 10 + 1) for i in range(1, 31)])
        res = infer(db.catalog(), db.stats(), db.overlap)
        self.assertIsNotNone(rel(res, "x.invoice", "customer_id"))
        self.assertTrue(any("inferred from samples" in n for n in res["notes"]))
        # no stats at all: declared keys are trusted as parents, overlap still decides
        typed = [{"table": "x.customer", "columns": [{"name": "customer_id", "type": "integer", "key": True}]},
                 {"table": "x.invoice", "columns": [{"name": "invoice_id", "type": "integer", "key": True},
                                                    {"name": "customer_id", "type": "integer", "key": False}]}]
        res = infer(typed, {}, db.overlap)
        self.assertIsNotNone(rel(res, "x.invoice", "customer_id"))
        # without a type and without stats the family is unknown: nothing is guessed
        res = infer(db.catalog(), {}, db.overlap)
        self.assertEqual(res["relationships"], [])

    def test_options_and_empty_input(self):
        res = infer([], {}, lambda *a: {}, options={"bogus": 1})
        self.assertEqual(res["relationships"], [])
        self.assertEqual(res["checks"], 0)
        self.assertTrue(any("unknown option" in n for n in res["notes"]))
        self.assertEqual(relinfer.DEFAULT_OPTIONS["max_checks"], 200)


if __name__ == "__main__":
    unittest.main()
