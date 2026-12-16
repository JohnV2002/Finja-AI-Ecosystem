"""
======================================================================
                        Communication Contract
======================================================================

  Project: J. Apps - AI-Coding Tooling
  Module:  communication_contract / schema_lint.py
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 0.4.0
  Description: Strictness check for action schemas (rule C5): closed
               objects, bounded strings and arrays, runtime-enforced
               keywords only.

  New in v0.3.0:
    - linter split per JSON type
  New in v0.2.0:
    - lint_schema with the same keyword set as jcomm.schema

----------------------------------------------------------------------

  Copyright (c) 2026 J. Apps
  Licensed under the MIT License.

======================================================================
"""

from __future__ import annotations

import re
from typing import Any

DRAFT = "https://json-schema.org/draft/2020-12/schema"
# Must equal jcomm.schema.SUPPORTED (a test keeps both in sync).
SUPPORTED = frozenset({
    "$schema", "$id", "$comment", "title", "description",
    "type", "enum", "const",
    "properties", "required", "additionalProperties", "minProperties", "maxProperties",
    "minLength", "maxLength", "pattern",
    "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum",
    "items", "minItems", "maxItems", "uniqueItems",
})
TYPES = frozenset({"object", "array", "string", "integer", "number", "boolean", "null"})


def _kinds(schema: dict[str, Any]) -> list[str]:
    kinds = schema.get("type")
    if kinds is None:
        return []
    return list(kinds) if isinstance(kinds, list) else [kinds]


def _walk_kinds(schema: dict[str, Any], kinds: list[str], where: str, problems: list[str]) -> None:
    bounded = "enum" in schema or "const" in schema
    if not kinds and not bounded:
        problems.append(f"{where}: needs a type (or enum/const)")
    problems.extend(f"{where}: unknown type {kind!r}" for kind in kinds if kind not in TYPES)
    if "string" in kinds and not bounded and not isinstance(schema.get("maxLength"), int):
        problems.append(f"{where}: strings need maxLength")
    if "pattern" in schema:
        try:
            re.compile(str(schema["pattern"]))
        except re.error:
            problems.append(f"{where}: pattern does not compile")


def _walk_array(schema: dict[str, Any], where: str, problems: list[str]) -> None:
    if not isinstance(schema.get("maxItems"), int):
        problems.append(f"{where}: arrays need maxItems")
    if "items" not in schema:
        problems.append(f"{where}: arrays need items")
    else:
        _walk(schema["items"], f"{where}[]", problems)


def _walk_object(schema: dict[str, Any], where: str, problems: list[str]) -> None:
    extra = schema.get("additionalProperties")
    open_map = isinstance(extra, dict) and isinstance(schema.get("maxProperties"), int)
    if extra is not False and not open_map:
        problems.append(f"{where}: objects need additionalProperties: false "
                        "(or a value schema plus maxProperties)")
    if isinstance(extra, dict):
        _walk(extra, f"{where}.*", problems)
    properties = schema.get("properties") or {}
    problems.extend(f"{where}: required field {name!r} is not in properties"
                    for name in schema.get("required", []) if name not in properties)
    for name, sub in properties.items():
        _walk(sub, f"{where}.{name}", problems)


def _walk(schema: Any, where: str, problems: list[str]) -> None:
    if not isinstance(schema, dict):
        problems.append(f"{where}: every schema must be an object")
        return
    unknown = sorted(set(schema) - SUPPORTED)
    if unknown:
        problems.append(f"{where}: keyword(s) the runtime cannot enforce: {', '.join(unknown)}")
    kinds = _kinds(schema)
    _walk_kinds(schema, kinds, where, problems)
    if "array" in kinds:
        _walk_array(schema, where, problems)
    if "object" in kinds:
        _walk_object(schema, where, problems)


def lint_schema(schema: Any, name: str = "$") -> list[str]:
    """Problems that make a schema too loose for the contract (empty list = fine)."""
    if not isinstance(schema, dict):
        return [f"{name}: schema must be a JSON object"]
    problems: list[str] = []
    if schema.get("$schema") != DRAFT:
        problems.append(f"{name}: $schema must be {DRAFT}")
    _walk(schema, name, problems)
    return problems
