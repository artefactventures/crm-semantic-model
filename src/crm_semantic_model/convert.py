"""Turn a structure snapshot (see reader.py) into an Ossie semantic model.

A pure function of the snapshot: no network, no clock. One dataset per object, one field
per visible property. No property's option list is exported unless the caller asks for
it by name, and a property whose options are records of the portal (owners, users, teams,
companies) never exports them: they can name people.
"""
from __future__ import annotations

import re
from collections.abc import Collection
from typing import Any

from . import OSSIE_VERSION
from .associations import link_parts
from .pipelines import PipelineError, pipeline_properties, read_pipelines
from .reader import CUSTOM_OBJECTS_LEFT_OUT, SNAPSHOT_FORMAT, SNAPSHOT_VERSION

VENDOR = "HUBSPOT"
CONVENTION = 1
PRIMARY_KEY = "hs_object_id"
STANDARD_TYPE_IDS = {"contacts": "0-1", "companies": "0-2", "deals": "0-3", "tickets": "0-5"}
# HubSpot property type -> Ossie data type. A type missing here is left without a data type,
# as the spec asks for an unknown type, and keeps its HubSpot name in the extension.
DATATYPES = {
    "string": "String", "phone_number": "String", "enumeration": "String",
    "number": "Decimal", "bool": "Boolean", "date": "Date", "datetime": "DateTimeTz",
    "object_coordinates": "Opaque", "json": "Opaque",
}
TEMPORAL = {"Date", "DateTimeTz"}
_NAME = re.compile(r"[a-z][a-z0-9_]*")
STAGES_CONTEXT = ("Pipelines and their stages, in order, are under nonportable_extensions (HUBSPOT). A record is "
                  "won when its stage is closed with probability 1, lost when it is closed with probability 0.")


class SnapshotError(ValueError):
    """The snapshot is not one this converter can read completely."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise SnapshotError(message)


def _list(responses: dict, path: str) -> list:
    answer = responses.get(path)
    _require(isinstance(answer, dict) and isinstance(answer.get("results"), list), f"{path}: no list of results")
    return answer["results"]


def _custom_objects_read(responses: dict) -> bool:
    """False only for the exact mark fetch_snapshot leaves when the caller left them out; any other
    answer without a list, a refusal included, is refused by _list()."""
    return responses.get("/crm/v3/schemas") != CUSTOM_OBJECTS_LEFT_OUT


def _dataset_names(snapshot: dict) -> dict[str, str]:
    """Object type as the snapshot names it -> dataset name, stable across runs."""
    custom = {}
    responses = snapshot["responses"]
    for schema in _list(responses, "/crm/v3/schemas") if _custom_objects_read(responses) else ():
        schema = schema if isinstance(schema, dict) else {}
        type_id, name = schema.get("objectTypeId"), schema.get("name")
        _require(isinstance(type_id, str) and isinstance(name, str) and _NAME.fullmatch(name.lower()) is not None,
                 f"custom object {type_id!r} has no usable id or name")
        custom[type_id] = name.lower()
    names = {t: custom.get(t, t) for t in snapshot["objects"]}
    _require(all(_NAME.fullmatch(n) for n in names.values()), f"unusable object names: {sorted(names.values())}")
    _require(len(set(names.values())) == len(names), f"two objects share a dataset name: {sorted(names.values())}")
    return names


def _options_are_records(prop: dict) -> bool:
    """True when a property's options are records of the portal rather than fixed values: it
    references another object (an owner, a company), or HubSpot fills its options from outside
    the definition (`externalOptions`, as on user and team ids that name no object). Fails
    closed: any marker other than absent, or `externalOptions` exactly false, counts."""
    return prop.get("referencedObjectType") is not None or prop.get("externalOptions") not in (None, False)


def _field(prop: Any, object_type: str, export_options: Collection[tuple[str, str]],
           roles: dict[str, str]) -> dict | None:
    _require(isinstance(prop, dict) and isinstance(prop.get("name"), str) and isinstance(prop.get("type"), str),
             f"{object_type}: a property without a name or a type")
    if prop.get("hidden") is True and prop["name"] != PRIMARY_KEY:
        return None
    datatype = "Integer" if prop["name"] == PRIMARY_KEY else DATATYPES.get(prop["type"])
    options = prop.get("options") if isinstance(prop.get("options"), list) else []
    exported = (object_type, prop["name"]) in export_options and not _options_are_records(prop) and bool(options)
    data = {"convention": CONVENTION, "type": prop["type"], "field_type": prop.get("fieldType"),
            "referenced_object_type": prop.get("referencedObjectType"), "options_exported": exported,
            "data_sensitivity": prop.get("dataSensitivity"), "calculated": prop.get("calculated") is True}
    if prop["name"] in roles:
        data["pipeline_role"] = roles[prop["name"]]
    if exported:
        data["options"] = [{"value": o.get("value"), "label": o.get("label")} for o in options if isinstance(o, dict)]
    field = {"name": prop["name"], "expression": {"sql": prop["name"]}}
    if datatype:
        field["datatype"] = datatype
        if datatype in TEMPORAL:
            field["dimension"] = {"is_time": True}
    if isinstance(prop.get("label"), str) and prop["label"]:
        field["display_name"] = prop["label"]
    if isinstance(prop.get("description"), str) and prop["description"]:
        field["description"] = prop["description"]
    field["nonportable_extensions"] = [{"vendor_name": VENDOR, "data": data}]
    return field


def convert(snapshot: Any, *, model_name: str = "hubspot", source_schema: str = "hubspot",
            export_options: Collection[tuple[str, str]] = ()) -> dict[str, Any]:
    """The Ossie model of `snapshot`. `export_options` names (dataset, property) pairs whose
    option list the caller wants; a property whose options are records never exports them."""
    _require(isinstance(snapshot, dict) and snapshot.get("format") == SNAPSHOT_FORMAT
             and snapshot.get("format_version") == SNAPSHOT_VERSION, "not a crm-semantic-model snapshot of a known version")
    _require(isinstance(snapshot.get("objects"), list) and isinstance(snapshot.get("responses"), dict),
             "snapshot without objects or responses")
    names = _dataset_names(snapshot)
    datasets = []
    for object_type, dataset in names.items():
        pipeline, stage = pipeline_properties(object_type)
        roles = {pipeline: "pipeline", stage: "stage"}
        fields = [f for p in _list(snapshot["responses"], f"/crm/v3/properties/{object_type}")
                  if (f := _field(p, dataset, export_options, roles)) is not None]
        try:
            pipelines = read_pipelines(snapshot["responses"].get(f"/crm/v3/pipelines/{object_type}"), dataset)
        except PipelineError as error:
            raise SnapshotError(str(error)) from error
        _require(any(f["name"] == PRIMARY_KEY for f in fields), f"{dataset}: no {PRIMARY_KEY} property")
        datasets.append({
            "name": dataset,
            "source": {"kind": "table", "identifier": [source_schema, dataset]},
            "primary_key": [PRIMARY_KEY],
            "fields": fields,
            "nonportable_extensions": [{"vendor_name": VENDOR, "data": {
                "convention": CONVENTION, "object_type": object_type,
                "object_type_id": STANDARD_TYPE_IDS.get(object_type, object_type), "pipelines": pipelines}}],
        })
        if any(s["outcome"] in ("won", "lost") for p in pipelines or () for s in p["stages"]):
            datasets[-1]["ai_context"] = STAGES_CONTEXT
    try:
        links, relationships, unavailable = link_parts(snapshot["responses"], names, PRIMARY_KEY, source_schema,
                                                       VENDOR, CONVENTION)
    except PipelineError as error:
        raise SnapshotError(str(error)) from error
    datasets += links
    all_names = [d["name"] for d in datasets]
    _require(len(set(all_names)) == len(all_names), f"two datasets share a name: {sorted(all_names)}")
    # relationships and the model's extension are always there, whatever they hold: a reader never
    # has to tell a missing key from "nothing to relate", "every pair was read" or "no custom object".
    return {"version": OSSIE_VERSION, "name": model_name, "datasets": datasets, "relationships": relationships,
            "nonportable_extensions": [{"vendor_name": VENDOR, "data": {
                "convention": CONVENTION, "custom_objects_read": _custom_objects_read(snapshot["responses"]),
                "associations_unavailable": unavailable}}]}
