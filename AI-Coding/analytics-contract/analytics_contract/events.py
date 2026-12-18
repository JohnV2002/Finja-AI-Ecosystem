"""
======================================================================
                         Analytics Contract
======================================================================

  Project: J. Apps - AI-Coding Tooling
  Module:  analytics_contract / events.py
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 1.3.0
  Description: Validate the stable language-neutral analytics event envelope.

  New in v1.3.0:
    - One validator: delegates to the sender template, which projects and the collector run too

  New in v1.0.1:
    - Separates delivery IDs from fingerprints and bounds tags/extensions

----------------------------------------------------------------------

  Copyright (c) 2026 J. Apps
  Licensed under the MIT License.

======================================================================
"""

from __future__ import annotations

from typing import Any, Iterable

from .sender_template import (
    EXTENSION_KEY,
    SAFE_TAGS,
    SENSITIVE_KEY_PARTS,
    validate_batch as _validate_batch,
    validate_event as _validate_event,
)

# One rule set for engine, project senders and collector: everything lives in sender_template.py.
DEFAULT_ALLOWED_TAGS = set(SAFE_TAGS)
__all__ = ["DEFAULT_ALLOWED_TAGS", "EXTENSION_KEY", "SENSITIVE_KEY_PARTS", "validate_batch", "validate_event"]


def validate_event(event: dict[str, Any], *, allowed_tags: Iterable[str] | None = None) -> list[str]:
    return _validate_event(event, allowed_tags=allowed_tags or SAFE_TAGS)


def validate_batch(events: list[dict[str, Any]], *, allowed_tags: Iterable[str] | None = None) -> list[str]:
    """Validate the same batch at producer and collector boundaries."""
    return _validate_batch(events, allowed_tags=allowed_tags or SAFE_TAGS)
