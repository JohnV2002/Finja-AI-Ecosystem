"""
Project: Finja - Twitch Interactivity Suite
Module: finja-photos / core / exceptions.py
Author: J. Apps (JohnV2002 / Sodakiller1)
Version: 1.1.0
Description: Structured FINJA errors of the photo service (module finja-photos). The numbers are
    reserved in the repository-root error_contract.json.
New in v1.0.0: First version.
Copyright (c) 2026 J. Apps - Licensed under the MIT License.
"""
from __future__ import annotations

import traceback
from typing import Any, Optional

CODE_PREFIX = "FINJA"


def set_code_prefix(prefix: str) -> None:
    global CODE_PREFIX
    CODE_PREFIX = (prefix or "APP").strip().upper()


class AppError(Exception):
    """Non-numbered base; concrete module errors own the numeric codes."""

    code_num: Optional[int] = None
    to_inbox: bool = True

    def __init__(self, message: str, module: str = "unknown", cause: Optional[Exception] = None, **context: Any) -> None:
        self.module = module
        self.context = context
        self.cause = cause
        super().__init__(message)

    @property
    def code(self) -> str:
        if self.code_num is None:
            raise TypeError("AppError base classes do not own an error code")
        return f"{CODE_PREFIX}-{self.code_num}"

    def for_dashboard(self) -> dict[str, Any]:
        target = self.cause if self.cause is not None else self
        trace = ""
        if getattr(target, "__traceback__", None) is not None:
            trace = "".join(traceback.format_exception(type(target), target, target.__traceback__, limit=4))
        return {
            "code": self.code,
            "message": str(self),
            "module": self.module,
            "context": self.context,
            "cause": f"{type(self.cause).__name__}: {self.cause}" if self.cause else None,
            "traceback": trace,
            "to_inbox": self.to_inbox,
        }


# Add concrete module errors only through `error-contract create`.


# --- FINJA-512 [analytics] shared with Finja (ledger owner: analytics) ---
class AnalyticsDeliveryError(AppError):
    """Analytics events could not be delivered (never to the inbox)."""

    code_num = 512
    to_inbox = False

    def __init__(self, message: str = "Analytics events could not be delivered.", **kw):
        super().__init__(message, module=kw.pop("module", "finja-photos"), **kw)

# --- FINJA-545 [tool] owner=finja-photos module=finja-photos ---
# Ledger-reserved: do not reuse this number under prefix FINJA
class PhotoLibraryError(AppError):
    code_num = 545
    to_inbox = False  # Immich is off or busy: logged with its code, not sent to Flare
    def __init__(self, message: str = 'Immich did not answer.', **kw):
        super().__init__(message, module=kw.pop('module', 'finja-photos'), **kw)

# --- FINJA-546 [tool] owner=finja-photos module=finja-photos ---
# Ledger-reserved: do not reuse this number under prefix FINJA
class PhotosApiUnexpectedError(AppError):
    code_num = 546
    def __init__(self, message: str = 'A request to the photo service failed unexpectedly.', **kw):
        super().__init__(message, module=kw.pop('module', 'finja-photos'), **kw)

# --- FINJA-547 [tool] owner=finja-photos module=finja-photos ---
# Ledger-reserved: do not reuse this number under prefix FINJA
class PhotosSettingsError(AppError):
    code_num = 547
    def __init__(self, message: str = 'The photo service could not get its settings, or Immich refuses its key.', **kw):
        super().__init__(message, module=kw.pop('module', 'finja-photos'), **kw)
