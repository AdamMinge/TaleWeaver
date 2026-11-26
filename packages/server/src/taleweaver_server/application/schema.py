"""JSON schemas in the strict form model providers require for structured replies:
every object closed (`additionalProperties: false`) and every property required."""

from typing import Any

from pydantic import BaseModel


def _close(node: Any, path: str) -> None:
    if isinstance(node, dict):
        if "properties" in node:
            props = set(node["properties"])
            optional = props - set(node.get("required", []))
            if optional:
                raise TypeError(
                    f"{path}: fields with defaults can't be strict: {sorted(optional)} "
                    "(make them required and nullable instead)"
                )
            node["additionalProperties"] = False
            node["required"] = list(node["properties"])
        for key, value in node.items():
            _close(value, f"{path}.{key}")
    elif isinstance(node, list):
        for i, value in enumerate(node):
            _close(value, f"{path}[{i}]")


def strict_json_schema(model: type[BaseModel]) -> dict[str, Any]:
    schema = model.model_json_schema()
    _close(schema, model.__name__)
    return schema
