"""
======================================================================
                        Communication Contract
======================================================================

  Project: Finja - Twitch Interactivity Suite
  Module:  jcomm / schema.py
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 1.7.0
  Description: Strict validator for the JSON Schema subset the contract
               allows (rule C5). Errors name the field, never the value.

  New in v0.7.0:
    - nesting_depth; uniqueItems compares by JSON equality

  New in v0.3.0:
    - validator split per JSON type (same behaviour, lower complexity)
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
from collections.abc import Callable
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


def _kinds(schema: dict[str, Any]) -> list[Any]:
    kinds = schema.get("type")
    if kinds is None:
        return []
    return kinds if isinstance(kinds, list) else [kinds]


def check_supported(schema: Any, where: str = "$") -> None:
    """Raise ValueError when a schema uses a keyword or type the runtime cannot enforce."""
    if isinstance(schema, bool):
        return
    if not isinstance(schema, dict):
        raise ValueError(f"{where}: schema must be an object")
    unknown = set(schema) - SUPPORTED
    if unknown:
        raise ValueError(f"{where}: unsupported keyword(s) {sorted(unknown)}")
    bad = [kind for kind in _kinds(schema) if kind not in TYPES]
    if bad:
        raise ValueError(f"{where}: unknown type {bad[0]!r}")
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


def _canonical(value: Any) -> Any:
    """JSON equality: key order does not matter, 1 equals 1.0, true is not 1."""
    if isinstance(value, bool) or value is None or isinstance(value, str):
        return (type(value).__name__, value)
    if isinstance(value, (int, float)):
        return ("number", float(value) if isinstance(value, float) and not value.is_integer() else int(value))
    if isinstance(value, list):
        return ("array", tuple(_canonical(item) for item in value))
    return ("object", tuple(sorted((key, _canonical(item)) for key, item in value.items())))


def _distinct(items: list[Any]) -> bool:
    return len({_canonical(item) for item in items}) == len(items)


_JSON_STRING = re.compile(rb'"(?:[^"\\]|\\.)*"', re.DOTALL)
_BRACKET = re.compile(rb"[\[\]{}]")


def nesting_depth(body: bytes) -> int:
    """Deepest array/object nesting of a JSON text, without parsing it (strings are skipped)."""
    depth = deepest = 0
    for match in _BRACKET.finditer(_JSON_STRING.sub(b"", body)):
        if match.group() in (b"[", b"{"):
            depth += 1
            deepest = max(deepest, depth)
        else:
            depth -= 1
    return deepest


# keyword -> "is broken" test, per JSON type.
_STRING: tuple[tuple[str, Callable[[Any, Any], bool]], ...] = (
    ("minLength", lambda value, limit: len(value) < limit),
    ("maxLength", lambda value, limit: len(value) > limit),
    ("pattern", lambda value, pattern: re.search(pattern, value) is None),
)
_NUMBER: tuple[tuple[str, Callable[[Any, Any], bool]], ...] = (
    ("minimum", lambda value, limit: value < limit),
    ("maximum", lambda value, limit: value > limit),
    ("exclusiveMinimum", lambda value, limit: value <= limit),
    ("exclusiveMaximum", lambda value, limit: value >= limit),
)
_ARRAY: tuple[tuple[str, Callable[[Any, Any], bool]], ...] = (
    ("minItems", lambda value, limit: len(value) < limit),
    ("maxItems", lambda value, limit: len(value) > limit),
    ("uniqueItems", lambda value, on: bool(on) and not _distinct(value)),
)
_OBJECT: tuple[tuple[str, Callable[[Any, Any], bool]], ...] = (
    ("minProperties", lambda value, limit: len(value) < limit),
    ("maxProperties", lambda value, limit: len(value) > limit),
)


def _bounds(value: Any, schema: dict[str, Any], path: str,
            checks: tuple[tuple[str, Callable[[Any, Any], bool]], ...]) -> None:
    for keyword, broken in checks:
        if keyword in schema and broken(value, schema[keyword]):
            raise SchemaError(path, keyword)


def _kind(value: Any, schema: dict[str, Any], path: str) -> None:
    kinds = _kinds(schema)
    if kinds and not any(_type_ok(value, kind) for kind in kinds):
        raise SchemaError(path, "type")
    if "const" in schema and not _equal(value, schema["const"]):
        raise SchemaError(path, "const")
    if "enum" in schema and not any(_equal(value, option) for option in schema["enum"]):
        raise SchemaError(path, "enum")


def _object(value: dict[str, Any], schema: dict[str, Any], path: str, depth: int) -> None:
    _bounds(value, schema, path, _OBJECT)
    missing = [name for name in schema.get("required", []) if name not in value]
    if missing:
        raise SchemaError(f"{path}.{missing[0]}", "required")
    properties = schema.get("properties") or {}
    extra = schema.get("additionalProperties", True)
    for name, item in value.items():
        if name in properties:
            validate(item, properties[name], f"{path}.{name}", depth + 1)
        elif extra is False:
            raise SchemaError(path, "additionalProperties")
        elif isinstance(extra, dict):
            validate(item, extra, f"{path}.*", depth + 1)


def _array(value: list[Any], schema: dict[str, Any], path: str, depth: int) -> None:
    _bounds(value, schema, path, _ARRAY)
    if "items" in schema:
        for index, item in enumerate(value):
            validate(item, schema["items"], f"{path}[{index}]", depth + 1)


def validate(value: Any, schema: Any, path: str = "$", depth: int = 0) -> None:
    """Raise :class:`SchemaError` when ``value`` does not match ``schema``."""
    if depth > MAX_DEPTH:
        raise SchemaError(path, "depth")
    if schema is True:
        return
    if schema is False:
        raise SchemaError(path, "false")
    _kind(value, schema, path)
    if isinstance(value, str):
        _bounds(value, schema, path, _STRING)
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        _bounds(value, schema, path, _NUMBER)
    elif isinstance(value, list):
        _array(value, schema, path, depth)
    elif isinstance(value, dict):
        _object(value, schema, path, depth)
