"""
======================================================================
                           Crypto Contract
======================================================================

  Project: J. Apps - AI-Coding Tooling
  Module:  crypto_contract / contract.py
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 0.9.0
  Description: Create, load and validate the project crypto_contract.json.

  New in v0.1.0:
    - Profile pq-hybrid-2026, data-store inventory, key provider, reasoned exceptions

----------------------------------------------------------------------

  Copyright (c) 2026 J. Apps
  Licensed under the MIT License.

======================================================================
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .detect import CONTRACT_FILE, detect_project
from .rules import RULES_BY_ID

SCHEMA_VERSION = "1.0"
PROFILE = "pq-hybrid-2026"
STORE_KINDS = frozenset({"database", "json", "docker_volume", "file", "external"})
PROTECTIONS = frozenset({
    "planned", "field_encryption", "file_encryption", "storage_encryption", "processor_agreement", "none_needed",
})
KEY_PROVIDERS = frozenset({"env-transitional", "openbao"})
# Data lifecycle per store: how long it stays, how one person's data is erased, how long backups keep it.
RETENTION_UNTIL = frozenset({"account_deleted", "project_retired"})
ERASURE = frozenset({"planned", "command", "documented_manual", "automatic_expiry", "not_personal"})
MAX_DAYS = 3650


def default_lifecycle() -> dict[str, Any]:
    return {"retention_days": None, "until": "", "erasure": "planned", "backup_days": None}
SECRET_SOURCES = frozenset({"env", "openbao"})


def build_contract(path: str | Path) -> dict[str, Any]:
    profile = detect_project(path)
    stores = [{
        "name": hint,
        "kind": "external" if hint == "external" else ("json" if hint == "json files" else "database"),
        "location": "",
        "personal_fields": [],
        "protection": "planned",
        "lifecycle": default_lifecycle(),
    } for hint in profile.data_store_hints]
    return {
        "schema_version": SCHEMA_VERSION,
        "profile": PROFILE,
        "project": {"id": profile.project_id, "languages": profile.languages},
        "data": {
            "customer_data": None,
            "stores": stores,
        },
        "keys": {
            "provider": "env-transitional",
            "kek_env_prefix": "JCRYPTO_KEK_",
            "rotation_days": 90,
        },
        "secrets": {
            "source": "env",
            "env_files": profile.env_files,
        },
        "exceptions": [],
        "scan_exclude": [],
    }


def write_contract(path: str | Path, *, force: bool = False) -> tuple[Path, bool]:
    root = Path(path).expanduser().resolve()
    target = root / CONTRACT_FILE
    if target.exists() and not force:
        return target, False
    target.write_text(json.dumps(build_contract(root), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return target, True


def load_contract(path: str | Path) -> dict[str, Any] | None:
    target = Path(path).expanduser().resolve() / CONTRACT_FILE
    if not target.is_file():
        return None
    try:
        data = json.loads(target.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def _reasoned_list(data: dict[str, Any], key: str, problems: list[str], *, needs_rule: bool) -> None:
    items = data.get(key, [])
    if not isinstance(items, list):
        problems.append(f"{key} must be a list")
        return
    for index, item in enumerate(items):
        where = f"{key}[{index}]"
        if not isinstance(item, dict):
            problems.append(f"{where} must be an object")
            continue
        if not str(item.get("path", "")).strip():
            problems.append(f"{where}.path is required")
        if not str(item.get("reason", "")).strip():
            problems.append(f"{where}.reason is required (entries without a reason are ignored)")
        if needs_rule:
            rule = item.get("rule")
            if rule != "*" and rule not in RULES_BY_ID:
                problems.append(f"{where}.rule must be a known rule ID or '*'")


def _days(value: Any, low: int) -> bool:
    return value is None or (isinstance(value, int) and not isinstance(value, bool) and low <= value <= MAX_DAYS)


def _check_lifecycle(store: dict[str, Any], where: str, customer: bool, problems: list[str]) -> None:
    """Required for customer data (fields may stay undecided); checked whenever present."""
    if "lifecycle" not in store:
        if customer:
            problems.append(f"{where}.lifecycle is required for customer data (undecided values are allowed)")
        return
    life = store["lifecycle"]
    if not isinstance(life, dict):
        problems.append(f"{where}.lifecycle must be an object")
        return
    if not _days(life.get("retention_days"), 1):
        problems.append(f"{where}.lifecycle.retention_days must be null or 1..{MAX_DAYS}")
    until = life.get("until", "") or ""
    if until and until not in RETENTION_UNTIL:
        problems.append(f"{where}.lifecycle.until must be one of {sorted(RETENTION_UNTIL)} or empty")
    if until and life.get("retention_days") is not None:
        problems.append(f"{where}.lifecycle: choose retention_days or until, not both")
    if life.get("erasure", "planned") not in ERASURE:
        problems.append(f"{where}.lifecycle.erasure must be one of {sorted(ERASURE)}")
    if not _days(life.get("backup_days"), 0):
        problems.append(f"{where}.lifecycle.backup_days must be null or 0..{MAX_DAYS}")


def lifecycle_open(store: dict[str, Any]) -> list[str]:
    """Undecided parts of one store's lifecycle (empty when fully decided)."""
    life = store.get("lifecycle") if isinstance(store.get("lifecycle"), dict) else default_lifecycle()
    missing = []
    if life.get("retention_days") is None and not life.get("until"):
        missing.append("how long the data stays (retention_days or until)")
    if life.get("erasure", "planned") == "planned":
        missing.append("how one person's data is erased (erasure)")
    if life.get("backup_days") is None:
        missing.append("how long backups keep it (backup_days)")
    return missing


def validate_contract(path: str | Path) -> list[str]:
    target = Path(path).expanduser().resolve() / CONTRACT_FILE
    if not target.is_file():
        return [f"missing {CONTRACT_FILE} (run: crypto-contract init .)"]
    try:
        data = json.loads(target.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as exc:
        return [f"invalid contract JSON: {exc}"]
    if not isinstance(data, dict):
        return ["contract must be a JSON object"]
    if data.get("exempt") is True:
        return [] if str(data.get("reason", "")).strip() else ["exempt contracts need a reason"]

    problems: list[str] = []
    if data.get("schema_version") != SCHEMA_VERSION:
        problems.append(f"schema_version must be {SCHEMA_VERSION}")
    if data.get("profile") != PROFILE:
        problems.append(f"profile must be {PROFILE}")
    data_block = data.get("data") or {}
    customer = data_block.get("customer_data")
    if not isinstance(customer, bool):
        problems.append("data.customer_data must be decided: true or false")
    stores = data_block.get("stores", [])
    if not isinstance(stores, list):
        problems.append("data.stores must be a list")
        stores = []
    if customer is True and not stores:
        problems.append("data.stores must list every place customer data lives")
    for index, store in enumerate(stores):
        where = f"data.stores[{index}]"
        if not isinstance(store, dict):
            problems.append(f"{where} must be an object")
            continue
        if not str(store.get("name", "")).strip():
            problems.append(f"{where}.name is required")
        if store.get("kind") not in STORE_KINDS:
            problems.append(f"{where}.kind must be one of {sorted(STORE_KINDS)}")
        if store.get("protection") not in PROTECTIONS:
            problems.append(f"{where}.protection must be one of {sorted(PROTECTIONS)}")
        if store.get("kind") == "external" and customer is True and store.get("protection") not in (
                "processor_agreement", "planned"):
            problems.append(f"{where}: external customer data needs protection 'processor_agreement'")
        _check_lifecycle(store, where, customer is True, problems)
    keys = data.get("keys") or {}
    if keys.get("provider") not in KEY_PROVIDERS:
        problems.append(f"keys.provider must be one of {sorted(KEY_PROVIDERS)}")
    rotation = keys.get("rotation_days")
    if not isinstance(rotation, int) or not 1 <= rotation <= 365:
        problems.append("keys.rotation_days must be an integer between 1 and 365")
    secrets = data.get("secrets") or {}
    if secrets.get("source") not in SECRET_SOURCES:
        problems.append(f"secrets.source must be one of {sorted(SECRET_SOURCES)}")
    _reasoned_list(data, "exceptions", problems, needs_rule=True)
    _reasoned_list(data, "scan_exclude", problems, needs_rule=False)
    return problems


def open_items(data: dict[str, Any]) -> list[str]:
    """Human-readable migration items derived from the contract (used by plan/preflight)."""
    items: list[str] = []
    data_block = data.get("data") or {}
    if not isinstance(data_block.get("customer_data"), bool):
        items.append("Decide data.customer_data (true/false) and list every data store.")
    for store in data_block.get("stores", []) or []:
        if isinstance(store, dict) and store.get("protection") == "planned":
            items.append(f"Protect data store '{store.get('name')}' ({store.get('kind')}): "
                         "protection is still 'planned'.")
        if isinstance(store, dict) and (data_block.get("customer_data") is True or "lifecycle" in store):
            missing = lifecycle_open(store)
            if missing:
                items.append(f"Decide the lifecycle of data store '{store.get('name')}': " + "; ".join(missing) + ".")
    if (data.get("keys") or {}).get("provider") == "env-transitional":
        items.append("Keys come from the environment (transitional): move to the trust tier (openbao) in phase 3.")
    if (data.get("secrets") or {}).get("source") == "env":
        items.append("Secrets come from .env files: fetch them from the trust tier once it exists.")
    return items
