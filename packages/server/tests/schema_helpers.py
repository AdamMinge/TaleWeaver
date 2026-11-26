"""Checks shared by the tests of reply schemas."""

# What structured outputs accept (the SDK's own transform_schema keeps exactly these).
ALLOWED_KEYS = {
    "type",
    "properties",
    "required",
    "additionalProperties",
    "items",
    "anyOf",
    "allOf",
    "enum",
    "const",
    "$ref",
    "$defs",
    "description",
    "title",
    "format",
    "minItems",
}


def schema_nodes(schema: dict) -> list[dict]:  # type: ignore[type-arg]
    """Every schema node (not the name-keyed `properties` / `$defs` maps themselves)."""
    nodes = [schema]
    for sub in schema.get("properties", {}).values():
        nodes += schema_nodes(sub)
    for sub in schema.get("$defs", {}).values():
        nodes += schema_nodes(sub)
    for key in ("anyOf", "allOf"):
        for sub in schema.get(key, []):
            nodes += schema_nodes(sub)
    if "items" in schema:
        nodes += schema_nodes(schema["items"])
    return nodes


# Anthropic's structured-outputs limits, summed over every strict schema in one request
# (platform.claude.com/docs/en/build-with-claude/structured-outputs, "Explicit limits").
MAX_UNION_PARAMS = 16
MAX_OPTIONAL_PARAMS = 24


def union_params(schema: dict) -> int:  # type: ignore[type-arg]
    """Nodes using anyOf or a type array: each is a 'parameter with a union type'."""
    return sum(
        1 for node in schema_nodes(schema) if "anyOf" in node or isinstance(node.get("type"), list)
    )


def optional_params(schema: dict) -> int:  # type: ignore[type-arg]
    return sum(
        len(set(node.get("properties", {})) - set(node.get("required", [])))
        for node in schema_nodes(schema)
    )
