"""Associations: a link dataset and two many-to-one relationships per associable pair."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from crm_semantic_model import associations as a  # noqa: E402
from crm_semantic_model import convert as c  # noqa: E402
from crm_semantic_model.validate import validate  # noqa: E402
from test_convert import snapshot  # noqa: E402

LINKS = "/crm/v4/associations/deals/companies/labels"
LINK = "companies_deals_links"


class Links(unittest.TestCase):
    def test_each_associable_pair_has_a_link_dataset_and_two_many_to_one_relationships(self):
        model = c.convert(snapshot())
        self.assertEqual(validate(model), [])
        link = next(d for d in model["datasets"] if d["name"] == LINK)
        self.assertEqual(link["primary_key"], ["companies_id", "deals_id", "association_type_id"])
        self.assertEqual([(r["from"], r["to"], r["from_columns"], r["to_columns"], r["cardinality"])
                          for r in model["relationships"]],
                         [(LINK, "companies", ["companies_id"], ["hs_object_id"], "ManyToOne"),
                          (LINK, "deals", ["deals_id"], ["hs_object_id"], "ManyToOne")])
        data = link["nonportable_extensions"][0]["data"]
        self.assertEqual((data["from_object"], data["to_object"]), ("companies", "deals"))
        self.assertEqual([x["type_id"] for x in data["labels"]], [342])
        self.assertEqual([x["type_id"] for x in data["reverse_labels"]], [5, 341])
        self.assertEqual(data["reverse_labels"][0]["label"], "Primary")

    def test_links_keep_their_names_whatever_the_order_the_objects_were_read_in(self):
        snap = snapshot()
        snap["objects"].reverse()
        reordered, model = c.convert(snap), c.convert(snapshot())
        self.assertEqual(reordered.get("relationships"), model.get("relationships"))
        self.assertEqual([d for d in reordered["datasets"] if d["name"].endswith("_links")],
                         [d for d in model["datasets"] if d["name"].endswith("_links")])

    def test_a_pair_without_association_types_has_no_link(self):
        names = [d["name"] for d in c.convert(snapshot())["datasets"]]
        self.assertNotIn("companies_machines_links", names)

    def test_an_unavailable_pair_is_named_not_dropped(self):
        data = c.convert(snapshot())["nonportable_extensions"][0]["data"]
        self.assertEqual(data["associations_unavailable"], ["deals/machines"])

    def test_an_empty_direction_does_not_confirm_a_pair_whose_other_direction_is_unavailable(self):
        snap = snapshot()
        snap["responses"]["/crm/v4/associations/companies/2-77/labels"] = {"unavailable": "GET ... answered 400"}
        model = c.convert(snap)
        self.assertNotIn("companies_machines_links", [d["name"] for d in model["datasets"]])
        self.assertEqual(model["nonportable_extensions"][0]["data"]["associations_unavailable"],
                         ["companies/machines", "deals/machines"])

    def test_one_object_still_says_there_is_nothing_to_relate(self):
        snap = snapshot()
        snap["objects"] = ["deals"]
        model = c.convert(snap)
        self.assertEqual((model["relationships"], model["nonportable_extensions"][0]["data"]["associations_unavailable"]),
                         ([], []))
        self.assertEqual(validate(model), [])

    def test_a_boolean_type_id_is_an_association_error(self):
        with self.assertRaises(a.AssociationError):
            a._labels({"results": [{"typeId": True}]}, "deals to companies")

    def test_one_readable_direction_is_enough(self):
        snap = snapshot()
        snap["responses"][LINKS] = {"unavailable": "GET ... answered 400"}
        link = next(d for d in c.convert(snap)["datasets"] if d["name"] == LINK)
        self.assertIsNone(link["nonportable_extensions"][0]["data"]["reverse_labels"])

    def test_an_unreadable_answer_or_a_name_clash_stops_the_conversion(self):
        cases = {
            "labels not read": lambda s: s["responses"].pop(LINKS),
            "type id not an integer": lambda s: s["responses"][LINKS]["results"].append({"typeId": "5"}),
            "type id a boolean": lambda s: s["responses"][LINKS]["results"].append({"typeId": True}),
            "a label not text": lambda s: s["responses"][LINKS]["results"].append({"typeId": 7, "label": 7}),
            "a category not text": lambda s: s["responses"][LINKS]["results"].append({"typeId": 8, "category": []}),
            "a link named like an object": lambda s: s["responses"]["/crm/v3/schemas"]["results"][0].update(
                name=LINK),
        }
        for label, change in cases.items():
            snap = snapshot()
            change(snap)
            with self.subTest(label), self.assertRaises(c.SnapshotError):
                c.convert(snap)


if __name__ == "__main__":
    unittest.main()
