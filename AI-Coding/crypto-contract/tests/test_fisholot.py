"""
======================================================================
                           Crypto Contract
======================================================================

  Project: J. Apps - AI-Coding Tooling
  Module:  tests / test_fisholot.py
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 0.7.0
  Description: Tests for Sir Fisholot's mixer and feeder (fake devices, no pool writes).

  New in v0.5.0:
    - Block checks, mixing into a stand-in pool, counts-only stats, feeder rounds
      with phone away, broken files, batching and a refusing mixer

----------------------------------------------------------------------

  Copyright (c) 2026 J. Apps
  Licensed under the MIT License.

======================================================================
"""

from __future__ import annotations

import importlib.util
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1] / "infra" / "fisholot"


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


mixer = _load("fisholot_mix")
feeder = _load("fisholot_feeder")


def blocks(count: int, seed: int = 0) -> bytes:
    return b"".join(os.urandom(32) for _ in range(count)) if seed == 0 else bytes(range(32)) * count


class Mixer(unittest.TestCase):
    def test_checks(self):
        self.assertIsNone(mixer.check(blocks(4)))
        self.assertEqual(mixer.check(b""), "not whole 32-byte blocks")
        self.assertEqual(mixer.check(os.urandom(33)), "not whole 32-byte blocks")
        self.assertEqual(mixer.check(blocks(3000)), "too large")
        self.assertEqual(mixer.check(blocks(2, seed=1)), "repeated block")
        self.assertEqual(mixer.check(os.urandom(32) + b"\0" * 32), "constant block")

    def test_mix_writes_only_to_the_pool(self):
        with tempfile.TemporaryDirectory() as tmp:
            pool = Path(tmp) / "pool"
            pool.write_bytes(b"")
            data = blocks(2)
            mixer.mix(data, str(pool))
            self.assertEqual(pool.read_bytes(), data)

    @unittest.skipUnless(os.name == "posix", "flock is Linux only")
    def test_stats_hold_counts_not_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp) / "stats.json"
            mixer.record(state, 64, None, 1_800_000_000)
            mixer.record(state, 32, "repeated block", 1_800_000_100)
            stats = mixer.record(state, 96, None, 1_800_000_200)
            self.assertEqual((stats["bytes_today"], stats["mixes_today"], stats["rejected_today"]), (160, 2, 1))
            nextday = mixer.record(state, 32, None, 1_800_000_000 + 86400)
            self.assertEqual((nextday["bytes_today"], nextday["bytes_total"], nextday["rejected_today"]), (32, 192, 0))


class FakePhone:
    def __init__(self, files: dict[str, bytes], online=True, running=True):
        self.files, self.online, self.running, self.started, self.mixed = files, online, running, 0, []
        self.accept = True

    def __call__(self, command, **kwargs):
        if command[0] == "ssh":
            self.mixed.append(kwargs["input"])
            return SimpleNamespace(returncode=0 if self.accept else 1, stdout=b"", stderr=b"")
        args = command[3:] if command[1] == "-s" else command[1:]
        text = lambda out, code=0: SimpleNamespace(returncode=code, stdout=out, stderr="")  # noqa: E731
        if args[0] == "connect":
            return text("connected")
        if args[0] == "get-state":
            return text("device\n" if self.online else "", 0 if self.online else 1)
        if args[:2] == ["shell", "pidof"]:
            return text("123\n" if self.running else "")
        if args[:2] == ["shell", "input"]:
            return text("")
        if args[:2] == ["shell", "am"]:
            self.started += 1
            return text("")
        if args[:2] == ["shell", "ls"]:
            return text("\n".join(self.files) + "\n")
        if args[0] == "exec-out":
            return SimpleNamespace(returncode=0, stdout=self.files[args[2].rsplit("/", 1)[1]], stderr=b"")
        if args[:3] == ["shell", "rm", "-f"]:
            for path in args[3:]:
                self.files.pop(path.rsplit("/", 1)[1], None)
            return text("")
        raise AssertionError(command)


class Feeder(unittest.TestCase):
    CONFIG = {"serial": "192.0.2.20:5555", "ssh": "john@trust.example"}

    def test_rejects_bad_config(self):
        for bad in ({"serial": "x; rm", "ssh": "john@trust"}, {"serial": "abc", "ssh": "-oProxyCommand=x"}):
            with self.assertRaises(ValueError):
                feeder.Feeder(bad)

    def test_round(self):
        phone = FakePhone({"blocks-1700000000000.bin": blocks(2), "blocks-1700000060000.bin": blocks(1),
                           "blocks-1700000120000.bin": b"short", "notes.txt": b"x"}, running=False)
        result = feeder.Feeder(self.CONFIG, run=phone).round()
        self.assertEqual(result, {"online": True, "files": 2, "mixed": 96, "dropped": 1})
        self.assertEqual(phone.started, 1)
        self.assertEqual(list(phone.files), ["notes.txt"])  # only accepted or broken spool files are removed
        self.assertEqual(len(phone.mixed), 1)

    def test_refused_mix_keeps_files(self):
        phone = FakePhone({"blocks-1700000000000.bin": blocks(1)})
        phone.accept = False
        result = feeder.Feeder(self.CONFIG, run=phone).round()
        self.assertEqual(result["mixed"], 0)
        self.assertIn("blocks-1700000000000.bin", phone.files)

    def test_phone_away_is_quiet(self):
        phone = FakePhone({}, online=False)
        self.assertEqual(feeder.Feeder(self.CONFIG, run=phone).round(),
                         {"online": False, "files": 0, "mixed": 0, "dropped": 0})

    def test_batches_stay_under_limit(self):
        files = {f"blocks-17000000{i:05d}.bin": blocks(500) for i in range(5)}  # 16 KiB each
        phone = FakePhone(files)
        result = feeder.Feeder(self.CONFIG, run=phone).round()
        self.assertEqual(result["mixed"], 5 * 16000)
        self.assertTrue(all(len(batch) <= feeder.MAX_BATCH for batch in phone.mixed))
        self.assertEqual(len(phone.mixed), 2)


if __name__ == "__main__":
    unittest.main()
