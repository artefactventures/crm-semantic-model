"""The reader calls definition endpoints only, and keeps whole answers or none."""
from __future__ import annotations

import ast
import json
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "src" / "crm_semantic_model"
sys.path.insert(0, str(ROOT / "src"))

from crm_semantic_model import reader as r  # noqa: E402

# Endpoints that answer records or people: none may be called.
RECORD_PATHS = (
    "/crm/v3/objects/deals",
    "/crm/v3/objects/deals/search",
    "/crm/v3/objects/contacts/123",
    "/crm/v4/objects/deals/123/associations/companies",
    "/crm/v3/owners",
    "/settings/v3/users",
    "/crm/v3/properties/deals/batch/read",
    "/crm/v3/properties/deals?archived=true",
    "/crm/v3/pipelines/deals/default/stages",
    "/crm/v3/schemas/2-123",
)
ANSWER = json.dumps({"results": []}).encode()


class FakePortal:
    """Answers each path from a table and records every URL asked for."""

    def __init__(self, answers=None, default=(200, ANSWER)):
        self.answers = answers or {}
        self.default = default
        self.asked = []

    def __call__(self, url, headers):
        path = url.removeprefix(r.API_BASE)
        self.asked.append(path)
        return self.answers.get(path, self.default)


class Endpoints(unittest.TestCase):
    def test_record_endpoints_are_refused_before_any_call(self):
        portal = FakePortal()
        reader = r.Reader("token", send=portal)
        for path in RECORD_PATHS:
            with self.subTest(path), self.assertRaises(r.ForbiddenEndpoint):
                reader.get(path)
        self.assertEqual(portal.asked, [])

    def test_definition_endpoints_are_allowed(self):
        for path in ("/crm/v3/schemas", "/crm/v3/properties/deals", "/crm/v3/pipelines/2-123",
                     "/crm/v4/associations/deals/2-123/labels"):
            self.assertEqual(r.check_endpoint(path), path)

    def test_only_the_reader_reaches_the_network(self):
        """No module but reader.py imports a network client, and its sender is called from get() only."""
        for module in PACKAGE.glob("*.py"):
            tree = ast.parse(module.read_text(encoding="utf-8"))
            names = {a.name for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names}
            names |= {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
            network = {"urllib.request", "urllib.error", "http.client", "httpx", "requests", "socket", "aiohttp"} & names
            if module.name != "reader.py":
                self.assertEqual(network, set(), module.name)
        tree = ast.parse((PACKAGE / "reader.py").read_text(encoding="utf-8"))
        callers = {f.name for f in ast.walk(tree) if isinstance(f, ast.FunctionDef)
                   for c in ast.walk(f) if isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute)
                   and c.func.attr == "_send"}
        self.assertEqual(callers, {"get"})


class Answers(unittest.TestCase):
    def reader(self, answer):
        return r.Reader("token", send=FakePortal({"/crm/v3/schemas": answer}))

    def test_a_failed_or_partial_answer_is_an_error_never_a_list(self):
        cases = {
            "status": (401, ANSWER),
            "not JSON": (200, b"<html>"),
            "no results": (200, b'{"status": "error"}'),
            "results not a list": (200, b'{"results": {}}'),
            "one page of several": (200, b'{"results": [], "paging": {"next": {"after": "10"}}}'),
        }
        for label, answer in cases.items():
            with self.subTest(label), self.assertRaises(r.ReadError):
                self.reader(answer).get("/crm/v3/schemas")

    def test_the_token_is_required_and_sent_as_a_header_only(self):
        with self.assertRaises(ValueError):
            r.Reader("")
        seen = []
        r.Reader("secret", send=lambda url, headers: seen.append((url, headers)) or (200, ANSWER)).get("/crm/v3/schemas")
        self.assertNotIn("secret", seen[0][0])
        self.assertEqual(seen[0][1]["Authorization"], "Bearer secret")


class Redirects(unittest.TestCase):
    def serve(self, handler):
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server

    def test_a_redirect_is_not_followed_and_the_token_never_reaches_the_other_host(self):
        received = []

        class Other(BaseHTTPRequestHandler):
            def do_GET(self):
                received.append(self.headers.get("Authorization"))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(ANSWER)

            def log_message(self, *args):
                pass

        other = self.serve(Other)

        class First(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(self.server.code)
                self.send_header("Location", f"http://127.0.0.1:{other.server_port}/crm/v3/schemas")
                self.end_headers()

            def log_message(self, *args):
                pass

        first = self.serve(First)
        for code in (301, 302, 303, 307, 308):
            first.code = code
            with self.subTest(code=code):
                status, _ = r._urllib_send(f"http://127.0.0.1:{first.server_port}/crm/v3/schemas",
                                           {"Authorization": "Bearer secret"})
                self.assertEqual(status, code)
        self.assertEqual(received, [])

    def test_the_reader_refuses_a_redirect_by_name(self):
        with self.assertRaisesRegex(r.ReadError, "redirect"):
            r.Reader("token", send=lambda url, headers: (302, b"")).get("/crm/v3/schemas")

    def test_the_api_base_must_be_https(self):
        for base in ("http://api.hubapi.com", "ftp://api.hubapi.com", "api.hubapi.com"):
            with self.subTest(base), self.assertRaises(ValueError):
                r.Reader("token", base=base)


class Snapshot(unittest.TestCase):
    def test_it_reads_each_object_and_every_custom_one(self):
        schemas = json.dumps({"results": [{"objectTypeId": "2-77"}]}).encode()
        portal = FakePortal({"/crm/v3/schemas": (200, schemas), "/crm/v3/pipelines/contacts": (400, b"")})
        snapshot = r.fetch_snapshot(r.Reader("token", send=portal), objects=("deals", "contacts"))
        self.assertEqual(snapshot["objects"], ["deals", "contacts", "2-77"])
        self.assertTrue(all(any(p.fullmatch(path) for p in r.ALLOWED_ENDPOINTS.values()) for path in portal.asked))
        self.assertEqual(len(portal.asked), 1 + 3 * 2 + 3 * 2)
        self.assertEqual(set(snapshot["responses"]), set(portal.asked))
        self.assertEqual(snapshot["responses"]["/crm/v3/pipelines/contacts"],
                         {"unavailable": "GET /crm/v3/pipelines/contacts answered 400"})

    def test_a_failed_required_read_stops_the_snapshot(self):
        portal = FakePortal({"/crm/v3/properties/deals": (403, b"")})
        with self.assertRaises(r.ReadError):
            r.fetch_snapshot(r.Reader("token", send=portal), objects=("deals",))

    def test_refused_custom_objects_stop_the_snapshot_and_the_error_names_the_option(self):
        for status, named in ((403, True), (500, False)):
            portal = FakePortal({"/crm/v3/schemas": (status, b"")})
            with self.subTest(status), self.assertRaisesRegex(r.ReadError, f"answered {status}") as caught:
                r.fetch_snapshot(r.Reader("token", send=portal), objects=("deals",))
            self.assertEqual("--no-custom-objects" in str(caught.exception), named)
            self.assertEqual(portal.asked, ["/crm/v3/schemas"])

    def test_custom_objects_left_out_are_never_asked_for_and_the_snapshot_says_so(self):
        portal = FakePortal({"/crm/v3/schemas": (403, b"")})
        snapshot = r.fetch_snapshot(r.Reader("token", send=portal), objects=("deals", "contacts"), custom_objects=False)
        self.assertNotIn("/crm/v3/schemas", portal.asked)
        self.assertEqual((snapshot["objects"], snapshot["responses"]["/crm/v3/schemas"]),
                         (["deals", "contacts"], r.CUSTOM_OBJECTS_LEFT_OUT))

    def test_a_custom_object_cannot_be_both_named_and_left_out(self):
        portal = FakePortal()
        with self.assertRaisesRegex(r.ReadError, "2-77"):
            r.fetch_snapshot(r.Reader("token", send=portal), objects=("deals", "2-77"), custom_objects=False)
        self.assertEqual(portal.asked, [])

    def test_a_custom_object_without_a_usable_id_stops_the_snapshot(self):
        for schema in ({"objectTypeId": "../objects/deals"}, {"name": "cars"}, "2-77"):
            portal = FakePortal({"/crm/v3/schemas": (200, json.dumps({"results": [schema]}).encode())})
            with self.subTest(schema=schema), self.assertRaises(r.ReadError):
                r.fetch_snapshot(r.Reader("token", send=portal), objects=())


if __name__ == "__main__":
    unittest.main()
