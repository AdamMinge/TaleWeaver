"""JSON schemas in the strict form model providers require for structured replies.

Every object is closed (`additionalProperties: false`) and every property is required.
Only the keywords structured outputs accept are kept (the same set the Anthropic SDK's
`transform_schema` keeps); other constraints (`minimum`, `maxLength`, `maxItems`, ...) move
into the node's description, where the model can still read them. Pydantic validates the
reply against the full model afterwards, so the constraints are still enforced.

Shapes the providers can't express at all (free-form dict fields, tuples) are rejected
when the schema is built, with the field's path in the message.
"""

from typing import Any

from pydantic import BaseModel

STRING_FORMATS = frozenset(
    {"date-time", "time", "date", "duration", "email", "hostname", "uri", "ipv4", "ipv6", "uuid"}
)


def _primitive(value: object) -> bool:
    return value is None or isinstance(value, str | int | float | bool)


def _literals(node: dict[str, Any], out: dict[str, Any]) -> None:
    for key in ("enum", "const"):
        value = node.get(key)
        literal = all(map(_primitive, value)) if isinstance(value, list) else _primitive(value)
        if key in node and literal:  # a const is a one-value enum: every provider takes that
            value = node.pop(key)
            out["enum"] = value if key == "enum" else [value]


def _object(node: dict[str, Any], out: dict[str, Any], path: str) -> None:
    extra = node.pop("additionalProperties", None)
    if isinstance(extra, dict):
        raise TypeError(f"{path}: free-form maps can't be strict (use a list of models)")
    props: dict[str, Any] = node.pop("properties", {})
    optional = set(props) - set(node.pop("required", []))
    if optional:
        raise TypeError(
            f"{path}: fields with defaults can't be strict: {sorted(optional)} "
            "(make them required and nullable instead)"
        )
    out["properties"] = {name: _strict(sub, f"{path}.{name}") for name, sub in props.items()}
    out["required"] = list(props)
    out["additionalProperties"] = False


def _array(node: dict[str, Any], out: dict[str, Any], path: str) -> None:
    if "prefixItems" in node:
        raise TypeError(f"{path}: tuples can't be strict (use a list or a model)")
    items = node.pop("items", None)
    if items is not None:
        out["items"] = _strict(items, f"{path}[]")
    if node.get("minItems") in (0, 1):
        out["minItems"] = node.pop("minItems")


def _strict(schema: dict[str, Any], path: str) -> dict[str, Any]:
    node = dict(schema)  # never mutate pydantic's schema
    out: dict[str, Any] = {}
    defs = node.pop("$defs", None)
    if defs is not None:
        out["$defs"] = {name: _strict(sub, name) for name, sub in defs.items()}
    if "$ref" in node:
        out["$ref"] = node["$ref"]
        return out
    _literals(node, out)
    type_ = node.pop("type", None)
    for key, target in (("anyOf", "anyOf"), ("oneOf", "anyOf"), ("allOf", "allOf")):
        if key in node:
            out[target] = [_strict(sub, path) for sub in node.pop(key)]
    if type_ is not None:  # kept beside an enum too, as OpenAI's own strict helper does
        out["type"] = type_
    for key in ("title", "description"):
        if key in node:
            out[key] = node.pop(key)
    if type_ == "object":
        _object(node, out, path)
    elif type_ == "array":
        _array(node, out, path)
    elif type_ == "string" and node.get("format") in STRING_FORMATS:
        out["format"] = node.pop("format")
    node.pop("discriminator", None)  # pydantic's tagged-union hint: the anyOf says it all
    if node:  # unsupported keywords: tell the model in words
        hint = "{" + ", ".join(f"{key}: {value}" for key, value in node.items()) + "}"
        out["description"] = f"{out['description']}\n\n{hint}" if "description" in out else hint
    return out


def strict_json_schema(model: type[BaseModel]) -> dict[str, Any]:
    return _strict(model.model_json_schema(), model.__name__)
