"""
======================================================================
                        Communication Contract
======================================================================

  Project: J. Apps - AI-Coding Tooling
  Module:  jcomm / schema.py
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 0.2.0
  Description: Strict validator for the JSON Schema subset the contract
               allows (rule C5). Errors name the field, never the value.

  New in v0.2.0:
    - type, enum, const, properties, required, additionalProperties,
      string/number/array/object limits, pattern

----------------------------------------------------------------------

  Copyright (c) 2026 J. Apps
  Licensed under the MIT License.

======================================================================
"""

from __future__ import annotations

import math
import re
from typing import Any

# Keywords the runtime enforces. Anything else in a schema is refused when the
# receiver starts, so no constraint is ever silently ignored.
SUPPORTED = frozenset({
    "$schema", "$id", "$comment", "title", "description",
    "type", "enum", "const",
    "properties", "required", "additionalProperties", "minProperties", "maxProperties",
    "minLength", "maxLength", "pattern",
    "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum",
    "items", "minItems", "maxItems", "uniqueItems",
})
TYPES = frozenset({"object", "array", "string", "integer", "number", "boolean", "null"})
MAX_DEPTH = 32


class SchemaError(ValueError):
    """The instance does not match. ``path`` is a JSON-pointer-like location."""

    def __init__(self, path: str, keyword: str) -> None:
        self.path = path
        self.keyword = keyword
        super().__init__(f"{path}: {keyword}")


def check_supported(schema: Any, where: str = "$") -> None:
    """Raise ValueError when a schema uses a keyword or type the runtime cannot enforce."""
    if isinstance(schema, bool):
        return
    if not isinstance(schema, dict):
        raise ValueError(f"{where}: schema must be an object")
    unknown = set(schema) - SUPPORTED
    if unknown:
        raise ValueError(f"{where}: unsupported keyword(s) {sorted(unknown)}")
    kinds = schema.get("type")
    for kind in kinds if isinstance(kinds, list) else [kinds] if kinds is not None else []:
        if kind not in TYPES:
            raise ValueError(f"{where}: unknown type {kind!r}")
    if "pattern" in schema:
        re.compile(schema["pattern"])
    for name, sub in (schema.get("properties") or {}).items():
        check_supported(sub, f"{where}.{name}")
    if isinstance(schema.get("additionalProperties"), dict):
        check_supported(schema["additionalProperties"], f"{where}.*")
    if "items" in schema:
        check_supported(schema["items"], f"{where}[]")


def _type_ok(value: Any, kind: str) -> bool:
    if kind == "object":
        return isinstance(value, dict)
    if kind == "array":
        return isinstance(value, list)
    if kind == "string":
        return isinstance(value, str)
    if kind == "boolean":
        return isinstance(value, bool)
    if kind == "null":
        return value is None
    if isinstance(value, bool):
        return False
    if kind == "integer":
        return isinstance(value, int) or (isinstance(value, float) and value.is_integer())
    return isinstance(value, (int, float)) and math.isfinite(value)  # number


def _equal(value: Any, expected: Any) -> bool:
    # JSON true is not 1: keep booleans and numbers apart.
    return value == expected and isinstance(value, bool) == isinstance(expected, bool)


def validate(value: Any, schema: Any, path: str = "$", depth: int = 0) -> None:
    """Raise :class:`SchemaError` when ``value`` does not match ``schema``."""
    if depth > MAX_DEPTH:
        raise SchemaError(path, "depth")
    if schema is True:
        return
    if schema is False:
        raise SchemaError(path, "false")
    kinds = schema.get("type")
    if kinds is not None:
        options = kinds if isinstance(kinds, list) else [kinds]
        if not any(_type_ok(value, kind) for kind in options):
            raise SchemaError(path, "type")
    if "const" in schema and not _equal(value, schema["const"]):
        raise SchemaError(path, "const")
    if "enum" in schema and not any(_equal(value, option) for option in schema["enum"]):
        raise SchemaError(path, "enum")
    if isinstance(value, str):
        if len(value) < schema.get("minLength", 0):
            raise SchemaError(path, "minLength")
        if "maxLength" in schema and len(value) > schema["maxLength"]:
            raise SchemaError(path, "maxLength")
        if "pattern" in schema and not re.search(schema["pattern"], value):
            raise SchemaError(path, "pattern")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            raise SchemaError(path, "minimum")
        if "maximum" in schema and value > schema["maximum"]:
            raise SchemaError(path, "maximum")
        if "exclusiveMinimum" in schema and value <= schema["exclusiveMinimum"]:
            raise SchemaError(path, "exclusiveMinimum")
        if "exclusiveMaximum" in schema and value >= schema["exclusiveMaximum"]:
            raise SchemaError(path, "exclusiveMaximum")
    if isinstance(value, list):
        if len(value) < schema.get("minItems", 0):
            raise SchemaError(path, "minItems")
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            raise SchemaError(path, "maxItems")
        if schema.get("uniqueItems") and len({repr(item) for item in value}) != len(value):
            raise SchemaError(path, "uniqueItems")
        if "items" in schema:
            for index, item in enumerate(value):
                validate(item, schema["items"], f"{path}[{index}]", depth + 1)
    if isinstance(value, dict):
        if len(value) < schema.get("minProperties", 0):
            raise SchemaError(path, "minProperties")
        if "maxProperties" in schema and len(value) > schema["maxProperties"]:
            raise SchemaError(path, "maxProperties")
        for name in schema.get("required", []):
            if name not in value:
                raise SchemaError(f"{path}.{name}", "required")
        properties = schema.get("properties") or {}
        extra = schema.get("additionalProperties", True)
        for name, item in value.items():
            if name in properties:
                validate(item, properties[name], f"{path}.{name}", depth + 1)
            elif extra is False:
                raise SchemaError(path, "additionalProperties")
            elif isinstance(extra, dict):
                validate(item, extra, f"{path}.*", depth + 1)
