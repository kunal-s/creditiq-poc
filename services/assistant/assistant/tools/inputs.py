"""A small check of tool inputs against the JSON schemas in tools.yaml: object, string, integer, number, boolean and
array types; required, additionalProperties false, enum, pattern, minimum, maximum, minLength, maxLength, minItems and maxItems.
That is all the nine tools use. Returns the first problem in plain words, or None."""

from __future__ import annotations

import re
from typing import Any

_TYPES = {"object": dict, "string": str, "boolean": bool, "array": list}


def problem(schema: dict, value: Any, where: str = "input") -> str | None:
    t = schema.get("type")
    if t == "integer":
        if isinstance(value, bool) or not isinstance(value, int):
            return f"{where} must be a whole number"
    elif t == "number":
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return f"{where} must be a number"
    elif t in _TYPES and not isinstance(value, _TYPES[t]):
        return f"{where} must be {'an' if t in ('object', 'array') else 'a'} {t}"
    if "enum" in schema and value not in schema["enum"]:
        return f"{where} must be one of: {', '.join(map(str, schema['enum']))}"
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            return f"{where} must be at least {schema['minimum']}"
        if "maximum" in schema and value > schema["maximum"]:
            return f"{where} must be at most {schema['maximum']}"
    if isinstance(value, str):
        if "minLength" in schema and len(value) < schema["minLength"]:
            return f"{where} is too short"
        if "maxLength" in schema and len(value) > schema["maxLength"]:
            return f"{where} is longer than {schema['maxLength']} characters"
        if "pattern" in schema and not re.search(schema["pattern"], value):
            return f"{where} is not in the expected form"
    if isinstance(value, list):
        if "minItems" in schema and len(value) < schema["minItems"]:
            return f"{where} needs at least {schema['minItems']} item(s)"
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            return f"{where} has more than {schema['maxItems']} items"
        for i, item in enumerate(value):
            if (p := problem(schema.get("items") or {}, item, f"{where}[{i}]")):
                return p
    if isinstance(value, dict):
        props = schema.get("properties") or {}
        for name in schema.get("required") or []:
            if name not in value:
                return f"{name} is required"
        for name, v in value.items():
            if name not in props:
                if schema.get("additionalProperties") is False:
                    return f"{name} is not an input of this tool"
                continue
            if (p := problem(props[name], v, name)):
                return p
    return None
