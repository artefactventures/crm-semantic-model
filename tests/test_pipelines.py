"""Pipelines: stages kept in order with their meaning, and an unreadable answer refused."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from crm_semantic_model import convert as c  # noqa: E402
from crm_semantic_model import pipelines as p  # noqa: E402
from crm_semantic_model.validate import validate  # noqa: E402
from test_convert import snapshot  # noqa: E402


def stage(id_, order, closed, probability):
    return {"id": id_, "label": id_.title(), "displayOrder": order,
            "metadata": {"isClosed": closed, "probability": probability}}


def deals_pipelines(*stages):
    return {"results": [{"id": "sales", "label": "Sales", "displayOrder": 0, "stages": list(stages)}]}


SALES = deals_pipelines(stage("closedlost", 4, "true", "0.0"), stage("proposal", 1, "false", "0.4"),
                        stage("closedwon", 3, "true", "1.0"), stage("parked", 2, "true", ""))


class Reading(unittest.TestCase):
    def test_stages_come_in_display_order_with_their_outcome(self):
        stages = p.read_pipelines(SALES, "deals")[0]["stages"]
        self.assertEqual([(s["id"], s["outcome"]) for s in stages],
                         [("proposal", "open"), ("parked", "closed"), ("closedwon", "won"), ("closedlost", "lost")])
        self.assertEqual((stages[0]["probability"], stages[1]["probability"]), (0.4, None))

    def test_pipelines_come_in_display_order(self):
        answer = {"results": [{"id": "b", "label": "B", "displayOrder": 2, "stages": []},
                              {"id": "a", "label": "A", "displayOrder": 1, "stages": []}]}
        self.assertEqual([x["id"] for x in p.read_pipelines(answer, "deals")], ["a", "b"])

    def test_unavailable_stays_unavailable(self):
        self.assertIsNone(p.read_pipelines({"unavailable": "GET ... answered 400"}, "contacts"))

    def test_an_unreadable_answer_is_refused(self):
        cases = {
            "absent": None,
            "no results": {"status": "error"},
            "isClosed not a flag": deals_pipelines(stage("s", 0, "yes", "1.0")),
            "probability not a number": deals_pipelines(stage("s", 0, "true", "high")),
            "probability above 1": deals_pipelines(stage("s", 0, "true", "100")),
            "probability a flag": deals_pipelines(stage("s", 0, "true", True)),
            "order not an integer": deals_pipelines(stage("s", "1", "true", "1.0")),
            "order a flag": deals_pipelines(stage("s", True, "true", "1.0")),
            "stage without id": deals_pipelines({"label": "S", "displayOrder": 0, "metadata": {}}),
            "stage without metadata": deals_pipelines({"id": "s", "label": "S", "displayOrder": 0}),
        }
        for label, answer in cases.items():
            with self.subTest(label), self.assertRaises(p.PipelineError):
                p.read_pipelines(answer, "deals")


class InTheModel(unittest.TestCase):
    def model(self, pipelines=SALES):
        snap = snapshot()
        snap["responses"]["/crm/v3/pipelines/deals"] = pipelines
        return c.convert(snap)

    def test_pipelines_ride_in_the_dataset_extension_and_the_model_still_conforms(self):
        model = self.model()
        self.assertEqual(validate(model), [])
        deals, companies = model["datasets"][0], model["datasets"][1]
        self.assertEqual(deals["nonportable_extensions"][0]["data"]["pipelines"], p.read_pipelines(SALES, "deals"))
        self.assertIn("won when its stage is closed with probability 1", deals["ai_context"])
        self.assertIsNone(companies["nonportable_extensions"][0]["data"]["pipelines"])
        self.assertNotIn("ai_context", companies)

    def test_stage_and_pipeline_properties_carry_their_role(self):
        roles = {f["name"]: f["nonportable_extensions"][0]["data"].get("pipeline_role")
                 for f in self.model()["datasets"][0]["fields"]}
        self.assertEqual((roles["dealstage"], roles["pipeline"], roles["amount"]), ("stage", "pipeline", None))

    def test_an_unreadable_pipelines_answer_stops_the_conversion(self):
        with self.assertRaises(c.SnapshotError):
            self.model(deals_pipelines(stage("s", 0, "maybe", "1.0")))


if __name__ == "__main__":
    unittest.main()
