"""Read a HubSpot portal's structure, never a record.

The reader only carries: it calls a fixed set of definition endpoints and keeps their
JSON answers as they came, in a snapshot. Interpreting them is the converter's job, so
any other source of the same answers (a saved file, another client of the API) can feed
the conversion without a second reading of their meaning.
"""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterable
from typing import Any

API_BASE = "https://api.hubapi.com"
SNAPSHOT_FORMAT = "crm-semantic-model-snapshot"
SNAPSHOT_VERSION = 1
STANDARD_OBJECTS = ("deals", "companies", "contacts")

# An object type in a path: a standard name (deals) or a custom object's id (2-1234567).
_TYPE = r"(?:[a-z_]+|\d+-\d+)"
# Every endpoint this package may call. Each answers definitions, never records.
ALLOWED_ENDPOINTS = {
    "object_schemas": re.compile(r"/crm/v3/schemas"),
    "properties": re.compile(rf"/crm/v3/properties/{_TYPE}"),
    "pipelines": re.compile(rf"/crm/v3/pipelines/{_TYPE}"),
    "association_labels": re.compile(rf"/crm/v4/associations/{_TYPE}/{_TYPE}/labels"),
}
_CUSTOM_ID = re.compile(r"\d+-\d+")
# What a snapshot holds in place of the custom object schemas when the caller left them out.
# Not {"unavailable": ...}: HubSpot refusing them never leads here, only the caller does.
CUSTOM_OBJECTS_LEFT_OUT = {"left_out": "custom objects were not read, at the caller's request"}

Send = Callable[[str, dict[str, str]], tuple[int, bytes]]


class ForbiddenEndpoint(ValueError):
    """A path outside ALLOWED_ENDPOINTS: it could answer records."""


class ReadError(RuntimeError):
    """An answer the snapshot cannot hold as complete."""


class AccessRefused(ReadError):
    """HubSpot answered 403: the token lacks a scope, or the account the feature."""


def check_endpoint(path: str) -> str:
    if not any(pattern.fullmatch(path) for pattern in ALLOWED_ENDPOINTS.values()):
        raise ForbiddenEndpoint(f"{path!r} is not a structure endpoint this package may call")
    return path


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect is never followed. urllib would follow a 301, 302, 303, 307 or 308 with the
    original headers, Authorization included, to an address check_endpoint never saw. Here
    urllib raises HTTPError with the 3xx code instead, and Reader.get() refuses it."""

    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


_open = urllib.request.build_opener(_NoRedirect).open


def _urllib_send(url: str, headers: dict[str, str]) -> tuple[int, bytes]:
    request = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with _open(request, timeout=30) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        return error.code, b""


class Reader:
    def __init__(self, token: str, send: Send | None = None, base: str = API_BASE):
        if not isinstance(token, str) or not token:
            raise ValueError("a HubSpot access token is required")
        if urllib.parse.urlsplit(base).scheme != "https":
            raise ValueError(f"the API base must be an https URL, got {base!r}")
        self._headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
        self._send = send or _urllib_send
        self._base = base

    def get(self, path: str) -> dict[str, Any]:
        """One allowed endpoint's whole answer, or ReadError: never a partial list."""
        status, body = self._send(self._base + check_endpoint(path), self._headers)
        if 300 <= status < 400:
            raise ReadError(f"GET {path} answered a redirect ({status}); redirects are never followed")
        if status != 200:
            raise (AccessRefused if status == 403 else ReadError)(f"GET {path} answered {status}")
        try:
            data = json.loads(body)
        except ValueError as error:
            raise ReadError(f"GET {path} did not answer JSON") from error
        if not isinstance(data, dict) or not isinstance(data.get("results"), list):
            raise ReadError(f"GET {path} answered no list of results")
        if data.get("paging"):
            raise ReadError(f"GET {path} answered one page of several; the snapshot keeps whole lists only")
        return data


def _custom_object_schemas(reader: Reader) -> dict[str, Any]:
    try:
        return reader.get("/crm/v3/schemas")
    except AccessRefused as error:
        raise AccessRefused(f"{error}: this token cannot read custom objects (scope crm.schemas.custom.read, Enterprise "
                            "accounts only); to leave them out, pass --no-custom-objects (custom_objects=False)") from error


def fetch_snapshot(reader: Reader, objects: Iterable[str] = STANDARD_OBJECTS, *,
                   custom_objects: bool = True) -> dict[str, Any]:
    """The portal's structure for `objects` and every custom object.

    Object schemas and properties are required: a failed read stops the snapshot.
    Pipelines and association labels do not exist for every object type, so a failed
    read is kept as {"unavailable": <reason>} and never as an empty list.
    `custom_objects=False` does not ask for custom objects at all, and the snapshot says so.
    """
    objects = list(objects)
    if not custom_objects and any(_CUSTOM_ID.fullmatch(o) for o in objects):
        raise ReadError(f"custom objects are both named and left out: {objects}")
    responses: dict[str, Any] = {
        "/crm/v3/schemas": _custom_object_schemas(reader) if custom_objects else dict(CUSTOM_OBJECTS_LEFT_OUT)}
    custom = []
    for schema in responses["/crm/v3/schemas"]["results"] if custom_objects else ():
        type_id = schema.get("objectTypeId") if isinstance(schema, dict) else None
        if not isinstance(type_id, str) or not _CUSTOM_ID.fullmatch(type_id):
            raise ReadError(f"an object schema has no usable objectTypeId: {type_id!r}")
        custom.append(type_id)
    types = list(dict.fromkeys([*objects, *custom]))

    def optional(path: str) -> None:
        try:
            responses[path] = reader.get(path)
        except ReadError as error:
            responses[path] = {"unavailable": str(error)}

    for object_type in types:
        responses[f"/crm/v3/properties/{object_type}"] = reader.get(f"/crm/v3/properties/{object_type}")
        optional(f"/crm/v3/pipelines/{object_type}")
    for source in types:
        for target in types:
            if source != target:
                optional(f"/crm/v4/associations/{source}/{target}/labels")
    return {"format": SNAPSHOT_FORMAT, "format_version": SNAPSHOT_VERSION, "objects": types, "responses": responses}
