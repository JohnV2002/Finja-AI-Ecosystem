"""
============================================================================
Project: J. Apps - AI-Coding Tooling
Module: AI-Coding/crypto-contract / infra/docker-vm/homebox/check_data.py
Author: J. Apps (JohnV2002 / Sodakiller1)
Version: 0.9.0
Description: Did everything survive a Homebox update? Compares the data folder before and after:
  every row that had an id still has one, every item, location and label keeps its name, every
  file is still there with the same content. Prints numbers only.
New in v0.9.0: first version.
Copyright (c) 2026 J. Apps - Licensed under the MIT License.
============================================================================

Usage: python3 check_data.py <folder before> <folder after>   -> exit 0 only when nothing is missing
"""
from __future__ import annotations

import hashlib
import sqlite3
import sys
from pathlib import Path

DATABASE = "homebox.db"
# Logins and invitations run out by themselves; the rest of these is bookkeeping of the database.
SHORT_LIVED = {"auth_tokens", "auth_roles", "group_invitation_tokens"}
BOOKKEEPING = ("sqlite_", "goose_")
# Items and locations became entities, labels became tags.
NAMED = {"items": "entities", "locations": "entities", "labels": "tags"}


def read(folder: Path) -> tuple[dict[str, set[str]], dict[str, dict[str, str]]]:
    """Per table all ids, and for the named tables the name of every id."""
    connection = sqlite3.connect((folder / DATABASE).resolve().as_uri() + "?mode=ro", uri=True)  # as_uri escapes ? and #
    try:
        if connection.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise SystemExit(f"FAILED: the database in {folder.name} is damaged")
        ids, names = {}, {}
        for (table,) in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall():
            columns = {row[1] for row in connection.execute(f'PRAGMA table_info("{table}")')}
            if table.startswith(BOOKKEEPING) or "id" not in columns:
                continue
            ids[table] = {str(row[0]) for row in connection.execute(f'SELECT id FROM "{table}"')}
            if table in NAMED or table in NAMED.values():
                names[table] = {str(key): name for key, name in connection.execute(f'SELECT id, name FROM "{table}"')}
        return ids, names
    finally:
        connection.close()


def contents(folder: Path) -> set[str]:
    """Checksums of all files besides the database; an update may move a file."""
    return {hashlib.sha256(path.read_bytes()).hexdigest() for path in folder.rglob("*")
            if path.is_file() and not path.name.startswith(DATABASE)}


def main(before: Path, after: Path) -> int:
    old_ids, old_names = read(before)
    new_ids, new_names = read(after)
    everything = set().union(*new_ids.values()) if new_ids else set()
    missing = 0
    for table, rows in sorted(old_ids.items()):
        if table in SHORT_LIVED:
            continue
        lost = len(rows - everything)
        missing += lost
        print(f"  {table}: {len(rows)} before, {lost} missing")
    for table, successor in NAMED.items():
        now = new_names.get(successor, new_names.get(table, {}))
        changed = sum(now.get(key) != name for key, name in old_names.get(table, {}).items())
        missing += changed
        if changed:
            print(f"  {table}: {changed} without their old name")
    old_files = contents(before)
    lost = len(old_files - contents(after))
    missing += lost
    print(f"  files: {len(old_files)} before, {lost} missing")
    if not old_ids.get("users"):
        print("FAILED: the folder before the update holds no users, that cannot be right")
        return 1
    print("OK: nothing is missing" if not missing else f"FAILED: {missing} missing")
    return 1 if missing else 0


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    raise SystemExit(main(Path(sys.argv[1]), Path(sys.argv[2])))
