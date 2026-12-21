# crm-semantic-model

Convert the structure of a HubSpot portal into an [Apache Ossie](https://ossie.apache.org/)
semantic model: one dataset per object, one field per property, pipelines and their stages,
and a link dataset with two relationships per pair of objects that can be associated.

**Status: early.** The package is tested, but it targets a draft of Ossie: its output may change
until Ossie 0.3.0 is released. It has run against one HubSpot portal so far, which has no custom
objects: only the tests cover those, on made-up data.

## Quick start

Python 3.11 or later.

```bash
pip install git+https://github.com/artefactventures/crm-semantic-model
export HUBSPOT_ACCESS_TOKEN=...   # the key described below
crm-semantic-model run --out model.json --name crm
```

`model.json` is an Ossie semantic model in JSON, checked against the pinned Ossie schema before it is
written.

## The HubSpot key

Create a [service key](https://developers.hubspot.com/docs/apps/developer-platform/build-apps/authentication/account-service-keys)
in HubSpot (Development > Keys > Service keys) with these scopes and no others:

| Scope | What it opens |
|---|---|
| `crm.schemas.deals.read` | deal properties and pipelines |
| `crm.schemas.companies.read` | company properties and pipelines |
| `crm.schemas.contacts.read` | contact properties and pipelines |
| `crm.schemas.custom.read` | custom object definitions; Enterprise accounts only |

HubSpot refuses this key on every deal, company, and contact: it cannot read a record. If your account
cannot grant the last scope, leave it out and add `--no-custom-objects`.

HubSpot opens association labels only to keys that can also read records
(`crm.objects.<object>.read`). With the key above, the model has no links between objects, and it
names each pair it could not read under `associations_unavailable`. Adding those scopes brings the
links back, at the cost of a key that can read records; this package still never asks for one.

## What it reads, and what it never reads

These rules hold for every part of the converter; each part brings the tests that enforce
its share of them.

- It reads structure only: object schemas, property definitions, pipelines and their stages,
  association labels.
- It never reads a record (a deal, a company, a contact). A model of definitions needs no
  personal information.
- It never exports a property's list of options, except pipeline stages: an option list can
  hold people's names. A property whose options are records of the portal (owners, users,
  teams, companies) never exports them, even when asked.

## Ossie version

The package targets **Ossie 0.3.0.dev0, pinned at commit
[`55e6f902`](https://github.com/apache/ossie/tree/55e6f902c86d84d2a1f01a67b7254a7e0a40ab4c)**,
a draft. The only Ossie release, 0.1.1, has no field data types, no relationship cardinality,
and no `nonportable_extensions`, and the converter needs all three. Other Ossie converters
make the same choice. The schema of the pinned commit is copied under
`src/crm_semantic_model/vendor/` (see `SOURCE.md` there); the package moves to 0.3.0 when it is
released.

## Reading a portal

```python
from crm_semantic_model.reader import Reader, fetch_snapshot

snapshot = fetch_snapshot(Reader(token))   # token: the HubSpot key described above
```

The reader calls only the endpoints listed in `reader.ALLOWED_ENDPOINTS`, each of which answers
definitions; any other path is refused before a request is sent. The snapshot keeps each answer
as HubSpot sent it. A required read that fails stops the snapshot; an optional one (pipelines,
association labels) is kept as `{"unavailable": <reason>}`, never as an empty list.

Custom objects are read with the others. When HubSpot refuses them, the snapshot stops: a portal that
has custom objects never passes for one that has none. To leave them out, say so with
`fetch_snapshot(..., custom_objects=False)` or `--no-custom-objects`. HubSpot is then not asked for
them, and the model carries `custom_objects_read: false` in its extension.

## Rendering the model

```python
from crm_semantic_model.convert import convert

model = convert(snapshot, model_name="crm", export_options={("deals", "dealtype")})
```

One dataset per object, keyed by `hs_object_id`; one field per visible property, typed through
`convert.DATATYPES`, with the HubSpot details under `nonportable_extensions` (vendor `HUBSPOT`).
No option list is exported unless named in `export_options`, and a property that references
another object or has `externalOptions` set never exports its options, whatever the case of the
reference. A snapshot the converter cannot read completely raises `SnapshotError`.

Ossie has no notion of a pipeline stage. Each object's pipelines and their stages, in display
order, go under the dataset's `nonportable_extensions` (vendor `HUBSPOT`), each stage with the
meaning HubSpot gives it; `pipelines.py` holds the rule (won, lost, closed, open). Pipeline
stages are exported by default, the one exception to the options rule above, and they come from
the pipelines endpoint, never from a property. The properties that hold a record's pipeline and
stage carry their `pipeline_role` in their field's extension, and a dataset with won or lost
stages gets an `ai_context` that says so. Pipelines HubSpot could not answer stay `null`, never
an empty list.

A HubSpot association joins many records to many, and Ossie has no many-to-many relationship.
Each pair of objects that can be associated becomes a link dataset, named after the pair in
alphabetical order (`companies_deals_links`) whatever the order the objects were read in, with
one row per associated pair of records and association type, and two many-to-one relationships,
one towards each object. The labels of each association type go under the link's
`nonportable_extensions`. A pair with no association type that HubSpot did not answer in both
directions is named in the model's extension (`associations_unavailable`), never dropped; the
model always carries `relationships` and that extension, empty or not. `associations.py` holds
the rule.

## Command line

```bash
crm-semantic-model fetch --out snapshot.json              # read the structure only
crm-semantic-model convert snapshot.json --out model.json --name crm
crm-semantic-model run --out model.json --objects deals,companies   # both at once
crm-semantic-model run --out model.json --no-custom-objects         # an account without custom objects
```

The token is read from the environment only, never from an argument. `--export-options
DATASET.PROPERTY` names the option lists to export, under the rule above. A model is written only
after it passes the pinned Ossie schema, and nothing is written when a step fails: the exit code
says which one (`cli.EXIT_*`). Files are written readable by their owner only, never through a
symbolic link anywhere in the path nor into a directory others can write to (on macOS, `/tmp` is
a link: write under `/private/tmp`, which the error message names). A snapshot keeps HubSpot's answers as
sent, option lists included, so keep it to yourself and share the model.

## Checking a document

```python
from crm_semantic_model.validate import validate

errors = validate(document)   # a dict loaded from YAML or JSON
# [] when the document conforms; otherwise one line per violation, with its location
```

## Development

```bash
pip install .
python3 -m unittest discover -s tests -p 'test_*.py' -v
```

## License

[Apache License 2.0](LICENSE), the license of Apache Ossie, whose schema this package copies: see
[NOTICE](NOTICE).

HubSpot is a trademark of HubSpot, Inc.; Apache Ossie is a trademark of the Apache Software
Foundation. This is an independent project, not affiliated with, endorsed or sponsored by either.
