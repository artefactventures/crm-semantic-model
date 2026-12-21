"""Pipelines and their stages, kept as vendor state.

Ossie has no notion of a pipeline stage. Each object's pipelines, their stages in order
and what HubSpot says a closed stage means go under the dataset's nonportable_extensions:
a closed stage with probability 1 is won, with probability 0 lost, otherwise just closed.
"""
from __future__ import annotations

from typing import Any

# The properties that hold a record's pipeline and stage. Deals name them apart.
PIPELINE_PROPERTIES = {"deals": ("pipeline", "dealstage")}
DEFAULT_PIPELINE_PROPERTIES = ("hs_pipeline", "hs_pipeline_stage")


class PipelineError(ValueError):
    """A pipelines answer this package cannot read completely."""


def _flag(value: Any, where: str) -> bool:
    if isinstance(value, bool):
        return value
    if value in ("true", "false"):
        return value == "true"
    raise PipelineError(f"{where}: isClosed is {value!r}, not true or false")


def _not_a_flag(value: Any, key: str, where: str, error: type[PipelineError] = PipelineError) -> Any:
    """A JSON true or false is never a number here, though Python counts bool as an int.
    `error` is the caller's own class, so a caller that catches it catches this case too."""
    if isinstance(value, bool):
        raise error(f"{where}: {key} is {value!r}, a flag, not a number")
    return value


def _probability(value: Any, where: str) -> float | None:
    if value is None or value == "":
        return None
    _not_a_flag(value, "probability", where)
    try:
        number = float(value)
    except (TypeError, ValueError) as error:
        raise PipelineError(f"{where}: probability {value!r} is not a number") from error
    if not 0 <= number <= 1:
        raise PipelineError(f"{where}: probability {number} is outside [0, 1]")
    return number


def _text(item: dict, key: str, where: str) -> str:
    value = item.get(key)
    if not isinstance(value, str) or not value:
        raise PipelineError(f"{where}: no {key}")
    return value


def _order(item: dict, where: str) -> int:
    value = _not_a_flag(item.get("displayOrder"), "displayOrder", where)
    if not isinstance(value, int):
        raise PipelineError(f"{where}: displayOrder {value!r} is not an integer")
    return value


def _stage(item: Any, where: str) -> dict[str, Any]:
    if not isinstance(item, dict) or not isinstance(item.get("metadata"), dict):
        raise PipelineError(f"{where}: a stage without metadata")
    stage_id = _text(item, "id", where)
    where = f"{where} stage {stage_id}"
    closed = _flag(item["metadata"].get("isClosed"), where)
    probability = _probability(item["metadata"].get("probability"), where)
    outcome = "open"
    if closed:
        outcome = {1.0: "won", 0.0: "lost"}.get(probability, "closed")
    return {"id": stage_id, "label": _text(item, "label", where), "display_order": _order(item, where),
            "probability": probability, "is_closed": closed, "outcome": outcome}


def read_pipelines(answer: Any, object_type: str) -> list[dict[str, Any]] | None:
    """The object's pipelines in display order, or None when the snapshot says they are unavailable."""
    if isinstance(answer, dict) and "unavailable" in answer:
        return None
    if not isinstance(answer, dict) or not isinstance(answer.get("results"), list):
        raise PipelineError(f"{object_type}: pipelines answer without a list of results")
    pipelines = []
    for item in answer["results"]:
        if not isinstance(item, dict) or not isinstance(item.get("stages"), list):
            raise PipelineError(f"{object_type}: a pipeline without stages")
        where = f"{object_type} pipeline {_text(item, 'id', object_type)}"
        stages = sorted((_stage(s, where) for s in item["stages"]), key=lambda s: (s["display_order"], s["id"]))
        pipelines.append({"id": item["id"], "label": _text(item, "label", where),
                          "display_order": _order(item, where), "stages": stages})
    return sorted(pipelines, key=lambda p: (p["display_order"], p["id"]))


def pipeline_properties(object_type: str) -> tuple[str, str]:
    """(pipeline property, stage property) of an object type."""
    return PIPELINE_PROPERTIES.get(object_type, DEFAULT_PIPELINE_PROPERTIES)
