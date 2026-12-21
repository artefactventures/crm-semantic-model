"""Associations between objects, as Ossie can carry them.

A HubSpot association joins many records to many: a deal can have several companies, and
a company several deals. Ossie has no many-to-many relationship, so each pair of objects
that can be associated becomes a link dataset (one row per associated pair of records and
association type) and two many-to-one relationships, one towards each object. A pair is
taken in the alphabetical order of its dataset names, so a link keeps its name whatever the
order in which the objects were read.
"""
from __future__ import annotations

from typing import Any

from .pipelines import PipelineError as _Unreadable  # one error family for vendor answers
from .pipelines import _not_a_flag  # one guard: a JSON true or false is never a number


class AssociationError(_Unreadable):
    """An association labels answer this package cannot read completely."""


def _labels(answer: Any, where: str) -> list[dict[str, Any]] | None:
    if isinstance(answer, dict) and "unavailable" in answer:
        return None
    if not isinstance(answer, dict) or not isinstance(answer.get("results"), list):
        raise AssociationError(f"{where}: association labels answer without a list of results")
    labels = []
    for item in answer["results"]:
        type_id = _not_a_flag(item.get("typeId") if isinstance(item, dict) else None, "typeId", where,
                              AssociationError)
        if not isinstance(type_id, int):
            raise AssociationError(f"{where}: an association type without an integer typeId")
        texts = {key: item.get(key) for key in ("label", "category")}
        for key, value in texts.items():
            if value is not None and not isinstance(value, str):
                raise AssociationError(f"{where}: association type {type_id} has a {key} that is not text")
        labels.append({"type_id": type_id, **texts})
    return sorted(labels, key=lambda x: x["type_id"])


def _id_field(name: str, column: str) -> dict[str, Any]:
    return {"name": name, "expression": {"sql": column}, "datatype": "Integer"}


def link_parts(responses: dict, names: dict[str, str], key: str, source_schema: str, vendor: str, convention: int):
    """(link datasets, relationships, unavailable pairs) for every pair of objects in `names`.
    `key` is the column every object dataset is keyed by: the caller's, never a second copy.
    A pair without any association type is unavailable unless both directions answered."""
    datasets, relationships, unavailable = [], [], []
    types = sorted(names, key=names.__getitem__)
    for i, first in enumerate(types):
        for second in types[i + 1:]:
            a, b = names[first], names[second]
            forward = _labels(responses.get(f"/crm/v4/associations/{first}/{second}/labels"), f"{a} to {b}")
            backward = _labels(responses.get(f"/crm/v4/associations/{second}/{first}/labels"), f"{b} to {a}")
            if not forward and not backward:
                if forward is None or backward is None:
                    unavailable.append(f"{a}/{b}")
                continue
            link = f"{a}_{b}_links"
            datasets.append({
                "name": link,
                "source": {"kind": "table", "identifier": [source_schema, link]},
                "primary_key": [f"{a}_id", f"{b}_id", "association_type_id"],
                "fields": [_id_field(f"{a}_id", "from_object_id"), _id_field(f"{b}_id", "to_object_id"),
                           _id_field("association_type_id", "association_type_id")],
                "ai_context": f"One row per {a} and {b} associated, and per association type. "
                              "The labels of each type are under nonportable_extensions.",
                "nonportable_extensions": [{"vendor_name": vendor, "data": {
                    "convention": convention, "from_object": a, "to_object": b,
                    "labels": forward, "reverse_labels": backward}}],
            })
            for side in (a, b):
                relationships.append({"name": f"{link}_to_{side}", "from": link, "to": side,
                                      "from_columns": [f"{side}_id"], "to_columns": [key],
                                      "cardinality": "ManyToOne"})
    return datasets, relationships, unavailable
