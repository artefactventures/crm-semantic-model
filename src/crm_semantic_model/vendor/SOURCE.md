# Vendored Apache Ossie schema

`ossie-schema-0.3.0.dev0.json` is a byte-for-byte copy of `core-spec/ossie-schema.json` from
[apache/ossie](https://github.com/apache/ossie), licensed under the Apache License 2.0 by the
Apache Software Foundation.

| | |
|---|---|
| Version | 0.3.0.dev0 (draft) |
| Commit | `55e6f902c86d84d2a1f01a67b7254a7e0a40ab4c` (13 December 2026, the last change to the schema at copy time) |
| SHA-256 | `b19c09a4f917130f0027e97904497cf72fd643e6c88d4d7631c7f36f0862e244` |
| Source | <https://github.com/apache/ossie/blob/55e6f902c86d84d2a1f01a67b7254a7e0a40ab4c/core-spec/ossie-schema.json> |

Do not edit the copy: `validate.load_schema()` refuses a file whose digest differs from
`OSSIE_SCHEMA_SHA256`. To move to another revision, copy that revision's schema, then update
`OSSIE_VERSION`, `OSSIE_COMMIT` and `OSSIE_SCHEMA_SHA256` in `__init__.py` and this note together.
