"""The package carries its license, credits the Ossie schema it copies, and declares both."""
from __future__ import annotations

import hashlib
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# apache/ossie, LICENSE at the pinned commit: the unmodified text of the Apache License 2.0.
LICENSE_SHA256 = "c71d239df91726fc519c6eb72d318ec65820627232b2f796219e87dcf35d0ab4"
# apache/ossie, NOTICE at the same commit, word for word.
OSSIE_NOTICE = """\
Apache Ossie (incubating)
Copyright 2026 The Apache Software Foundation

This product includes software developed at
The Apache Software Foundation (http://www.apache.org/).
"""


class License(unittest.TestCase):
    def setUp(self):
        self.pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        self.notice = (ROOT / "NOTICE").read_text(encoding="utf-8")

    def test_the_license_text_is_unmodified(self):
        self.assertEqual(hashlib.sha256((ROOT / "LICENSE").read_bytes()).hexdigest(), LICENSE_SHA256)

    def test_the_package_declares_the_license_and_ships_both_files(self):
        project = self.pyproject["project"]
        self.assertEqual(project["license"], "Apache-2.0")
        self.assertEqual(project["license-files"], ["LICENSE", "NOTICE"])

    def test_no_published_name_carries_a_third_party_mark(self):
        """HubSpot's and the ASF's trademark rules allow their names in a description, not in a product name."""
        project = self.pyproject["project"]
        modules = [path.name for path in (ROOT / "src").iterdir() if (path / "__init__.py").exists()]
        self.assertTrue(modules)
        for name in (project["name"], *project["scripts"], *modules):
            self.assertNotRegex(name.lower(), "hub|spot|ossie|apache")

    def test_the_notice_keeps_the_ossie_notice(self):
        self.assertTrue(self.notice.endswith("\n\n" + OSSIE_NOTICE))

    def test_the_notice_names_every_vendored_schema(self):
        schemas = sorted((ROOT / "src" / "crm_semantic_model" / "vendor").glob("*.json"))
        self.assertTrue(schemas)
        for schema in schemas:
            self.assertIn(schema.relative_to(ROOT).as_posix(), self.notice)


if __name__ == "__main__":
    unittest.main()
