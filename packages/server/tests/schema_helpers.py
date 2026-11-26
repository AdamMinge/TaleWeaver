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
