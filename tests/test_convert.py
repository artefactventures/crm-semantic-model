"""From a snapshot of a fictional portal to an Ossie model: types, keys, and no names of people."""
from __future__ import annotations

import copy
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from crm_semantic_model import convert as c  # noqa: E402
from crm_semantic_model.reader import CUSTOM_OBJECTS_LEFT_OUT  # noqa: E402
from crm_semantic_model.validate import validate  # noqa: E402

PEOPLE_NAMES = ("Jeanne Example", "Marc Sample")
COMPANY_NAME = "Acme Example Ltd"
# Properties whose options are records, each by one marker alone, as measured on a portal:
# hs_all_owner_ids and the user ids carry externalOptions but no referencedObjectType.
RECORD_OPTIONS = ("hubspot_owner_id", "owner_lowercase", "primary_company", "all_owner_ids", "team_menu")


def prop(name, type_, **extra):
    return {"name": name, "type": type_, "fieldType": extra.pop("fieldType", "text"), "label": name.title(), **extra}


def answer(*results):
    return {"results": list(results)}


def snapshot():
    people = [{"value": "11", "label": PEOPLE_NAMES[0]}, {"value": "12", "label": PEOPLE_NAMES[1]}]
    return {
        "format": "crm-semantic-model-snapshot", "format_version": 1,
        "objects": ["deals", "companies", "2-77"],
        "responses": {
            "/crm/v3/schemas": answer({"objectTypeId": "2-77", "name": "Machines"}),
            "/crm/v3/properties/deals": answer(
                prop("hs_object_id", "number", hidden=True),
                prop("amount", "number", fieldType="number", description="Deal value"),
                prop("closedate", "datetime", fieldType="date"),
                prop("dealtype", "enumeration", fieldType="select", externalOptions=False,
                     options=[{"value": "new", "label": "New"}]),
                prop("dealstage", "enumeration", fieldType="radio", externalOptions=True),
                prop("pipeline", "enumeration", fieldType="select", externalOptions=True),
                prop("hubspot_owner_id", "enumeration", fieldType="select", referencedObjectType="OWNER",
                     options=people),
                prop("owner_lowercase", "enumeration", fieldType="select", referencedObjectType="owner",
                     options=people),
                prop("primary_company", "enumeration", fieldType="select", referencedObjectType="COMPANY",
                     options=[{"value": "9", "label": COMPANY_NAME}]),
                prop("all_owner_ids", "enumeration", fieldType="checkbox", externalOptions=True, options=people),
                prop("team_menu", "enumeration", fieldType="select", externalOptions="true", options=people),
                prop("rep_menu", "enumeration", fieldType="select", options=people),
                prop("internal_flag", "bool", hidden=True),
                prop("geo", "a_type_from_later", calculated=True),
            ),
            "/crm/v3/properties/companies": answer(
                prop("hs_object_id", "number"), prop("founded", "date", fieldType="date"),
                prop("tax_id", "string", dataSensitivity="sensitive")),
            "/crm/v3/properties/2-77": answer(prop("hs_object_id", "number"), prop("serial", "string")),
            "/crm/v3/pipelines/deals": answer({"id": "sales", "label": "Sales", "displayOrder": 0, "stages": [
                {"id": "won", "label": "Won", "displayOrder": 1, "metadata": {"isClosed": "true", "probability": "1.0"}}]}),
            "/crm/v3/pipelines/companies": {"unavailable": "GET /crm/v3/pipelines/companies answered 400"},
            "/crm/v3/pipelines/2-77": answer(),
            "/crm/v4/associations/deals/companies/labels": answer(
                {"typeId": 341, "label": None}, {"typeId": 5, "label": "Primary", "category": "HUBSPOT_DEFINED"}),
            "/crm/v4/associations/companies/deals/labels": answer({"typeId": 342, "label": None}),
            "/crm/v4/associations/deals/2-77/labels": {"unavailable": "GET ... answered 400"},
            "/crm/v4/associations/2-77/deals/labels": {"unavailable": "GET ... answered 400"},
            "/crm/v4/associations/companies/2-77/labels": answer(),
            "/crm/v4/associations/2-77/companies/labels": answer(),
        },
    }


def fields(model, dataset):
    return {f["name"]: f for d in model["datasets"] if d["name"] == dataset for f in d["fields"]}


def extension(field):
    return field["nonportable_extensions"][0]["data"]


class Model(unittest.TestCase):
    def test_the_model_passes_the_pinned_schema(self):
        model = c.convert(snapshot())
        self.assertEqual(validate(model), [])
        self.assertEqual([d["name"] for d in model["datasets"]],
                         ["deals", "companies", "machines", "companies_deals_links"])

    def test_types_time_flags_and_key(self):
        deals, companies = fields(c.convert(snapshot()), "deals"), fields(c.convert(snapshot()), "companies")
        self.assertEqual(deals["hs_object_id"]["datatype"], "Integer")
        self.assertEqual((deals["amount"]["datatype"], deals["amount"]["description"]), ("Decimal", "Deal value"))
        self.assertEqual((deals["closedate"]["datatype"], deals["closedate"]["dimension"]), ("DateTimeTz", {"is_time": True}))
        self.assertEqual(companies["founded"]["datatype"], "Date")
        self.assertNotIn("datatype", deals["geo"])
        self.assertEqual(extension(deals["geo"])["type"], "a_type_from_later")
        self.assertEqual(extension(companies["tax_id"])["data_sensitivity"], "sensitive")

    def test_hidden_properties_are_left_out_except_the_key(self):
        deals = fields(c.convert(snapshot()), "deals")
        self.assertIn("hs_object_id", deals)
        self.assertNotIn("internal_flag", deals)

    def test_custom_objects_take_their_schema_name(self):
        machines = next(d for d in c.convert(snapshot())["datasets"] if d["name"] == "machines")
        self.assertEqual(machines["source"], {"kind": "table", "identifier": ["hubspot", "machines"]})
        self.assertEqual(machines["nonportable_extensions"][0]["data"]["object_type_id"], "2-77")

    def test_the_model_says_whether_custom_objects_were_read(self):
        """Only the reader's own mark counts as left out: a refusal kept in a snapshot does not."""
        portal = snapshot()
        self.assertIs(extension(c.convert(portal))["custom_objects_read"], True)
        portal["objects"].remove("2-77")
        portal["responses"]["/crm/v3/schemas"] = answer()
        self.assertIs(extension(c.convert(portal))["custom_objects_read"], True)
        portal["responses"]["/crm/v3/schemas"] = {"unavailable": "GET /crm/v3/schemas answered 403"}
        with self.assertRaises(c.SnapshotError):
            c.convert(portal)
        portal["responses"]["/crm/v3/schemas"] = dict(CUSTOM_OBJECTS_LEFT_OUT)
        model = c.convert(portal)
        self.assertIs(extension(model)["custom_objects_read"], False)
        self.assertEqual((validate(model), [d["name"] for d in model["datasets"]]),
                         ([], ["deals", "companies", "companies_deals_links"]))

    def test_the_conversion_is_pure(self):
        before = snapshot()
        kept = copy.deepcopy(before)
        self.assertEqual(c.convert(before), c.convert(before))
        self.assertEqual(before, kept)


class Options(unittest.TestCase):
    def assert_no_people(self, model):
        text = json.dumps(model, ensure_ascii=False)
        for name in PEOPLE_NAMES:
            self.assertNotIn(name, text)

    def test_no_option_list_leaves_by_default(self):
        model = c.convert(snapshot())
        self.assert_no_people(model)
        self.assertNotIn("New", json.dumps(model))
        self.assertFalse(any(extension(f)["options_exported"] for f in fields(model, "deals").values()))

    def test_options_asked_for_by_name_leave(self):
        deals = fields(c.convert(snapshot(), export_options={("deals", "dealtype")}), "deals")
        self.assertEqual(extension(deals["dealtype"])["options"], [{"value": "new", "label": "New"}])

    def test_an_owner_property_never_exports_its_options_even_when_asked(self):
        model = c.convert(snapshot(), export_options={("deals", "hubspot_owner_id")})
        self.assert_no_people(model)
        self.assertFalse(extension(fields(model, "deals")["hubspot_owner_id"])["options_exported"])

    def test_options_that_are_records_never_leave_whatever_the_marker(self):
        for name in RECORD_OPTIONS:
            with self.subTest(name):
                model = c.convert(snapshot(), export_options={("deals", name)})
                self.assert_no_people(model)
                self.assertNotIn(COMPANY_NAME, json.dumps(model))
                self.assertFalse(extension(fields(model, "deals")[name])["options_exported"])


class OneKey(unittest.TestCase):
    def test_the_key_column_is_named_once_in_the_package(self):
        import ast
        sites = [(path.name, node.lineno) for path in sorted((ROOT / "src" / "crm_semantic_model").glob("*.py"))
                 for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
                 if isinstance(node, ast.Constant) and node.value == c.PRIMARY_KEY]
        self.assertEqual(len(sites), 1, sites)


class BrokenSnapshot(unittest.TestCase):
    def test_an_incomplete_snapshot_is_refused_never_half_converted(self):
        cases = {
            "not a snapshot": lambda s: s.update(format="other"),
            "a later format": lambda s: s.update(format_version=2),
            "properties not read": lambda s: s["responses"].pop("/crm/v3/properties/companies"),
            "properties unavailable": lambda s: s["responses"].update({"/crm/v3/properties/companies": {"unavailable": "403"}}),
            "custom objects unknown": lambda s: (s.update(objects=["deals", "companies"]),
                                                 s["responses"].update({"/crm/v3/schemas": {"unavailable": "403"}})),
            "a property without type": lambda s: s["responses"]["/crm/v3/properties/deals"]["results"].append({"name": "x"}),
            "no primary key": lambda s: s["responses"]["/crm/v3/properties/2-77"]["results"].pop(0),
            "a custom object without name": lambda s: s["responses"]["/crm/v3/schemas"]["results"][0].pop("name"),
            "two objects, one name": lambda s: s["responses"]["/crm/v3/schemas"]["results"][0].update(name="Deals"),
        }
        for label, change in cases.items():
            broken = snapshot()
            change(broken)
            with self.subTest(label), self.assertRaises(c.SnapshotError):
                c.convert(broken)
        with self.assertRaises(c.SnapshotError):
            c.convert(None)


if __name__ == "__main__":
    unittest.main()
