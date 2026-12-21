"""Check a document against the pinned Apache Ossie JSON schema."""
from __future__ import annotations

import hashlib
import json
from functools import lru_cache
from importlib import resources
from typing import Any

import jsonschema

from . import OSSIE_SCHEMA_SHA256, OSSIE_VERSION

SCHEMA_FILE = f"ossie-schema-{OSSIE_VERSION}.json"


class SchemaIntegrityError(RuntimeError):
    """The vendored schema is not the pinned one."""


def schema_bytes() -> bytes:
    """The vendored schema, byte for byte."""
    return resources.files(__package__).joinpath("vendor", SCHEMA_FILE).read_bytes()


def load_schema(raw: bytes | None = None) -> dict[str, Any]:
    """Parse the vendored schema after checking its digest against the pinned one.

    An edited copy is refused rather than trusted: a schema that drifted from the pinned
    commit would let a document pass that the pinned Ossie version rejects.
    """
    raw = schema_bytes() if raw is None else raw
    digest = hashlib.sha256(raw).hexdigest()
    if digest != OSSIE_SCHEMA_SHA256:
        raise SchemaIntegrityError(
            f"vendored Ossie schema has sha256 {digest}, expected {OSSIE_SCHEMA_SHA256}; "
            "a line-ending conversion (core.autocrlf) is a likely cause"
        )
    return json.loads(raw)


@lru_cache(maxsize=1)
def _pinned_validator() -> jsonschema.Draft202012Validator:
    """Built once per process: the digest is checked on the first call only."""
    return jsonschema.Draft202012Validator(load_schema())


def validate(document: Any, schema: dict[str, Any] | None = None) -> list[str]:
    """Return the schema violations of `document`, one line each, sorted by location.

    An empty list means the document conforms. Any value is accepted as input: a list,
    a string or None is reported as a violation, never raised.
    """
    validator = _pinned_validator() if schema is None else jsonschema.Draft202012Validator(schema)
    errors = sorted(validator.iter_errors(document), key=lambda e: (list(map(str, e.absolute_path)), e.message))
    return [f"{e.json_path}: {e.message}" for e in errors]
