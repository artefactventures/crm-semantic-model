"""The command line writes a model only when it is whole and valid, and keeps the token out of argv."""
from __future__ import annotations

import contextlib
import importlib
import io
import json
import os
import stat
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from crm_semantic_model import cli  # noqa: E402
from crm_semantic_model import convert as c  # noqa: E402
from test_convert import snapshot  # noqa: E402


def portal(url, headers):
    path = url.removeprefix("https://api.hubapi.com")
    return 200, json.dumps(snapshot()["responses"].get(path, {"results": []})).encode()


class Cli(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp()).resolve()  # macOS: /var is a link, and links are refused
        self.err = io.StringIO()

    def main(self, *argv, send=None):
        with contextlib.redirect_stderr(self.err):
            return cli.main(list(argv), send=send)

    def test_convert_writes_a_valid_model(self):
        snap, out = self.dir / "s.json", self.dir / "m.json"
        snap.write_text(json.dumps(snapshot()))
        self.assertEqual(self.main("convert", str(snap), "--out", str(out), "--name", "crm"), 0)
        self.assertEqual(json.loads(out.read_text())["name"], "crm")

    def test_a_broken_snapshot_writes_nothing(self):
        snap, out = self.dir / "s.json", self.dir / "m.json"
        snap.write_text(json.dumps({"format": "other"}))
        self.assertEqual(self.main("convert", str(snap), "--out", str(out)), cli.EXIT_CONVERT)
        self.assertEqual(list(self.dir.iterdir()), [snap])

    def test_an_invalid_model_writes_nothing(self):
        snap, out = self.dir / "s.json", self.dir / "m.json"
        snap.write_text(json.dumps(snapshot()))
        with mock.patch.object(c, "convert", return_value={"version": "0.1.1"}):
            self.assertEqual(self.main("convert", str(snap), "--out", str(out)), cli.EXIT_INVALID)
        self.assertFalse(out.exists())

    def test_run_reads_the_token_from_the_environment_only(self):
        out = self.dir / "m.json"
        with mock.patch.dict(os.environ, {cli.TOKEN_ENV: ""}):
            self.assertEqual(self.main("run", "--out", str(out), send=portal), cli.EXIT_READ)
        self.assertIn(cli.TOKEN_ENV, self.err.getvalue())
        with mock.patch.dict(os.environ, {cli.TOKEN_ENV: "secret"}):
            self.assertEqual(self.main("run", "--out", str(out), "--objects", "deals, companies", send=portal), 0)
        self.assertEqual(len(json.loads(out.read_text())["datasets"]), 4)
        self.assertNotIn("secret", out.read_text() + self.err.getvalue())

    def test_custom_objects_are_left_out_only_when_asked(self):
        def refused(url, headers):
            return (403, b"") if url.endswith("/crm/v3/schemas") else portal(url, headers)

        out = self.dir / "m.json"
        with mock.patch.dict(os.environ, {cli.TOKEN_ENV: "secret"}):
            self.assertEqual(self.main("run", "--out", str(out), "--objects", "deals", send=refused), cli.EXIT_READ)
            self.assertFalse(out.exists())
            self.assertIn("--no-custom-objects", self.err.getvalue())
            for command in ("run", "fetch"):
                self.assertEqual(self.main(command, "--out", str(out), "--objects", "deals", "--no-custom-objects",
                                           send=refused), 0)
                if command == "run":
                    data = json.loads(out.read_text())["nonportable_extensions"][0]["data"]
                    self.assertIs(data["custom_objects_read"], False)
        self.assertEqual(self.main("convert", str(out), "--out", str(self.dir / "again.json")), 0)

    def test_fetch_and_convert_write_files_readable_by_their_owner_only(self):
        snap, out = self.dir / "s.json", self.dir / "m.json"
        with mock.patch.dict(os.environ, {cli.TOKEN_ENV: "secret"}):
            self.assertEqual(self.main("fetch", "--out", str(snap), "--objects", "deals,companies", send=portal), 0)
        self.assertEqual(self.main("convert", str(snap), "--out", str(out)), 0)
        self.assertEqual(json.loads(snap.read_text())["format"], "crm-semantic-model-snapshot")
        for written in (snap, out):
            self.assertEqual(stat.S_IMODE(written.stat().st_mode), 0o600, written.name)

    def test_a_write_that_fails_says_so_and_leaves_nothing(self):
        snap = self.dir / "s.json"
        snap.write_text(json.dumps(snapshot()))
        missing = self.dir / "no-such-dir" / "m.json"
        self.assertEqual(self.main("convert", str(snap), "--out", str(missing)), cli.EXIT_WRITE)
        self.assertIn("cannot write", self.err.getvalue())
        with mock.patch.object(Path, "replace", side_effect=OSError("disk full")):
            self.assertEqual(self.main("convert", str(snap), "--out", str(self.dir / "m.json")), cli.EXIT_WRITE)
        with mock.patch.dict(os.environ, {cli.TOKEN_ENV: "secret"}):
            self.assertEqual(self.main("fetch", "--out", str(missing), "--objects", "deals", send=portal), cli.EXIT_WRITE)
        self.assertEqual(list(self.dir.iterdir()), [snap])

    def test_a_damaged_schema_copy_has_its_own_exit_code_and_writes_nothing(self):
        from crm_semantic_model import validate as v
        snap, out = self.dir / "s.json", self.dir / "m.json"
        snap.write_text(json.dumps(snapshot()))
        v._pinned_validator.cache_clear()
        try:
            with mock.patch.object(v, "schema_bytes", return_value=b"{}"):
                self.assertEqual(self.main("convert", str(snap), "--out", str(out)), cli.EXIT_DAMAGED)
        finally:
            v._pinned_validator.cache_clear()
        self.assertIn("schema is damaged", self.err.getvalue())
        self.assertFalse(out.exists())

    def test_no_write_through_a_link_or_into_a_directory_others_can_write(self):
        snap = self.dir / "s.json"
        snap.write_text(json.dumps(snapshot()))
        kept = self.dir / "kept.json"
        kept.write_text("untouched")
        (self.dir / "link.json").symlink_to(kept)
        real = self.dir / "real"
        (real / "deeper").mkdir(parents=True)
        (self.dir / "linked").symlink_to(real)
        shared = self.dir / "shared"
        shared.mkdir()
        shared.chmod(0o777)
        for out in (self.dir / "link.json", self.dir / "linked" / "m.json", self.dir / "linked" / "deeper" / "m.json",
                    shared / "m.json"):
            with self.subTest(out.name):
                self.assertEqual(self.main("convert", str(snap), "--out", str(out)), cli.EXIT_WRITE)
        self.assertEqual(kept.read_text(), "untouched")
        self.assertEqual((list(real.iterdir()), list((real / "deeper").iterdir()), list(shared.iterdir())),
                         ([real / "deeper"], [], []))
        self.assertIn(str(real.resolve() / "deeper" / "m.json"), self.err.getvalue())
        shared.chmod(0o1777)  # sticky, as /tmp: others cannot swap the file
        self.assertEqual(self.main("convert", str(snap), "--out", str(shared / "m.json")), 0)

    def test_the_package_imports_only_itself_the_standard_library_and_jsonschema(self):
        import ast
        outside = sorted({(path.name, name) for path in (ROOT / "src" / "crm_semantic_model").glob("*.py")
                          for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
                          for name in ([a.name for a in node.names] if isinstance(node, ast.Import) else
                                       [node.module] if isinstance(node, ast.ImportFrom) and not node.level else [])
                          if name.split(".")[0] not in sys.stdlib_module_names | {"jsonschema"}})
        self.assertEqual(outside, [])

    def test_the_declared_command_is_this_main(self):
        scripts = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["scripts"]
        module, _, function = scripts["crm-semantic-model"].partition(":")
        self.assertIs(getattr(importlib.import_module(module), function), cli.main)

    def test_every_command_in_the_readme_parses(self):
        import shlex
        lines = [line for line in (ROOT / "README.md").read_text(encoding="utf-8").splitlines()
                 if line.startswith("crm-semantic-model ")]
        self.assertGreater(len(lines), 3)
        for line in lines:
            with self.subTest(line):
                cli._parser().parse_args(shlex.split(line, comments=True)[1:])

    def test_export_options_take_dataset_dot_property(self):
        snap = self.dir / "s.json"
        snap.write_text(json.dumps(snapshot()))
        with self.assertRaises(SystemExit):
            self.main("convert", str(snap), "--out", str(self.dir / "m.json"), "--export-options", "dealtype")


if __name__ == "__main__":
    unittest.main()
