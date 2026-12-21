"""The pinned Ossie schema: a conforming document passes, an altered one is refused."""
from __future__ import annotations

import copy
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

import jsonschema

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import crm_semantic_model  # noqa: E402
from crm_semantic_model import validate as v  # noqa: E402

# The subset the converter emits: typed fields with a time flag, a key, a relationship
# with its cardinality, and vendor state under nonportable_extensions.
WITNESS = {
    "version": "0.3.0.dev0",
    "name": "crm_structure",
    "datasets": [
        {
            "name": "deals",
            "source": "hubspot.deals",
            "primary_key": ["hs_object_id"],
            "fields": [
                {"name": "hs_object_id", "expression": {"sql": "hs_object_id"}, "datatype": "Integer"},
                {"name": "closedate", "expression": {"sql": "closedate"}, "datatype": "DateTimeTz",
                 "dimension": {"is_time": True}, "display_name": "Close date"},
                {"name": "company_id", "expression": {"sql": "company_id"}, "datatype": "Integer"},
            ],
            "nonportable_extensions": [{"vendor_name": "HUBSPOT", "data": {"convention": 1}}],
        },
        {
            "name": "companies",
            "source": "hubspot.companies",
            "primary_key": ["hs_object_id"],
            "fields": [{"name": "hs_object_id", "expression": {"sql": "hs_object_id"}, "datatype": "Integer"}],
        },
    ],
    "relationships": [
        {"name": "deals_to_companies", "from": "deals", "to": "companies",
         "from_columns": ["company_id"], "to_columns": ["hs_object_id"], "cardinality": "ManyToOne"},
    ],
}


def mutated(change):
    doc = copy.deepcopy(WITNESS)
    change(doc)
    return doc


# Each mutant breaks one rule of the pinned version; the witness above passes all of them.
MUTANTS = {
    "a released 0.1.1 version string": lambda d: d.update(version="0.1.1"),
    "the legacy semantic_model wrapper": lambda d: d.update(semantic_model=[{"name": "x"}]),
    "the legacy custom_extensions key": lambda d: d["datasets"][0].update(
        custom_extensions=d["datasets"][0].pop("nonportable_extensions")),
    "extension data as a JSON string": lambda d: d["datasets"][0]["nonportable_extensions"][0].update(data="{}"),
    "a many-to-many cardinality": lambda d: d["relationships"][0].update(cardinality="ManyToMany"),
    "a vendor data type name": lambda d: d["datasets"][0]["fields"][1].update(datatype="datetime"),
    "a field without expression": lambda d: d["datasets"][0]["fields"][0].pop("expression"),
    "no dataset": lambda d: d.update(datasets=[]),
}


class PinnedSchema(unittest.TestCase):
    def test_vendored_schema_is_the_pinned_one(self):
        schema = v.load_schema()
        jsonschema.Draft202012Validator.check_schema(schema)
        self.assertEqual(schema["properties"]["version"]["const"], crm_semantic_model.OSSIE_VERSION)

    def test_an_edited_schema_copy_is_refused(self):
        with self.assertRaises(v.SchemaIntegrityError):
            v.load_schema(v.schema_bytes().replace(b'"ManyToOne"', b'"ManyToMany"'))

    def test_the_pinned_schema_is_read_once_per_process(self):
        reads = []
        real = v.schema_bytes
        v._pinned_validator.cache_clear()
        try:
            with mock.patch.object(v, "schema_bytes", lambda: reads.append(1) or real()):
                v.validate(WITNESS)
                v.validate(WITNESS)
        finally:
            v._pinned_validator.cache_clear()
        self.assertEqual(len(reads), 1)

    def test_the_vendored_schema_is_kept_byte_for_byte_by_git(self):
        attributes = (ROOT / ".gitattributes").read_text(encoding="utf-8")
        self.assertIn("src/crm_semantic_model/vendor/*.json -text", attributes)

    def test_source_note_names_the_pinned_revision(self):
        note = (ROOT / "src" / "crm_semantic_model" / "vendor" / "SOURCE.md").read_text(encoding="utf-8")
        for value in (crm_semantic_model.OSSIE_VERSION, crm_semantic_model.OSSIE_COMMIT, crm_semantic_model.OSSIE_SCHEMA_SHA256):
            self.assertIn(value, note)

    def test_package_version_has_one_source(self):
        pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        self.assertNotRegex(pyproject, re.compile(r'^version\s*=\s*"', re.M))
        self.assertIn('version = {attr = "crm_semantic_model.__version__"}', pyproject)


class Validate(unittest.TestCase):
    def test_witness_conforms(self):
        self.assertEqual(v.validate(WITNESS), [])

    def test_each_mutant_is_refused(self):
        for label, change in MUTANTS.items():
            with self.subTest(label):
                self.assertNotEqual(v.validate(mutated(change)), [], label)

    def test_a_non_object_is_reported_not_raised(self):
        for value in (None, [], "version: 0.3.0.dev0", 3):
            with self.subTest(value=value):
                errors = v.validate(value)
                self.assertEqual(len(errors), 1)
                self.assertIn("is not of type 'object'", errors[0])

    def test_violations_name_their_location(self):
        errors = v.validate(mutated(MUTANTS["a many-to-many cardinality"]))
        self.assertEqual(len(errors), 1)
        self.assertTrue(errors[0].startswith("$.relationships[0].cardinality: "), errors[0])


if __name__ == "__main__":
    unittest.main()
