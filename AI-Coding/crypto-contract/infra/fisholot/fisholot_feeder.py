#!/usr/bin/env python3
"""
======================================================================
                           Crypto Contract
======================================================================

  Project: J. Apps - AI-Coding Tooling
  Module:  infra/fisholot / fisholot_feeder.py
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 0.7.0
  Description: Carries Sir Fisholot's conditioned camera blocks from the phone
               (ADB over WLAN or USB) to the trust VM's mixer.

  New in v0.5.0:
    - Every interval: connect to the phone, start the collector app if it is not
      running, pull finished spool files (blocks-<ms>.bin), send up to 64 KiB per
      call over the "sir-fisholot" SSH key (forced command: mix only), delete the
      files on the phone only after the mixer accepted them
    - Phone away, asleep or the trust VM unreachable: nothing happens and nothing
      breaks; the kernel generator does not depend on Sir Fisholot
    - Counts only in the log; the bytes are never written anywhere else

----------------------------------------------------------------------

  Copyright (c) 2026 J. Apps
  Licensed under the MIT License.

======================================================================
"""

from __future__ import annotations

import json
import logging
import re
import subprocess  # fixed argument lists, never a shell
import sys
import time
from pathlib import Path

LOG = logging.getLogger("fisholot.feeder")
PACKAGE = "org.androidentropy.camera"
SPOOL = f"/sdcard/Android/data/{PACKAGE}/files/spool"
FILE_RE = re.compile(r"^blocks-\d{10,16}\.bin$")
BLOCK = 32
MAX_BATCH = 64 * 1024
CONFIG = Path.home() / ".config/fisholot/feeder.json"
SERIAL_RE = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")
TARGET_RE = re.compile(r"^[a-z_][a-z0-9_-]{0,31}@[A-Za-z0-9.-]{1,253}$")


class Feeder:
    def __init__(self, config: dict, run=subprocess.run):
        serial = str(config.get("serial", ""))
        target = str(config.get("ssh", ""))
        if not SERIAL_RE.match(serial) or not TARGET_RE.match(target):
            raise ValueError("feeder config needs a valid serial and ssh target")
        self.serial, self.target, self.run = serial, target, run
        self.adb_bin = str(config.get("adb", "adb"))
        self.identity = str(Path(config.get("identity_file", "~/.ssh/fisholot")).expanduser())
        self.known_hosts = str(Path(config.get("known_hosts", "~/.ssh/fisholot.known_hosts")).expanduser())
        self.wireless = ":" in serial

    def adb(self, *args: str, binary: bool = False, timeout: int = 30):
        return self.run([self.adb_bin, "-s", self.serial, *args], capture_output=True, text=not binary,
                        timeout=timeout, check=False)

    def online(self) -> bool:
        if self.wireless:
            self.run([self.adb_bin, "connect", self.serial], capture_output=True, text=True, timeout=15, check=False)
        state = self.adb("get-state", timeout=15)
        return state.returncode == 0 and state.stdout.strip() == "device"

    def ensure_app(self) -> None:
        if self.adb("shell", "pidof", PACKAGE).stdout.strip():
            return
        LOG.info("collector app not running, starting it")
        self.adb("shell", "input", "keyevent", "KEYCODE_WAKEUP")  # the camera preview needs a lit screen
        self.adb("shell", "am", "start", "-n", f"{PACKAGE}/.MainActivity", "--ez", "autostart", "true")

    def spool_files(self) -> list[str]:
        listing = self.adb("shell", "ls", SPOOL)
        if listing.returncode != 0:
            return []
        return sorted(name for name in listing.stdout.split() if FILE_RE.match(name))

    def mix(self, data: bytes) -> bool:
        command = ["ssh", "-i", self.identity, "-o", "BatchMode=yes", "-o", "IdentitiesOnly=yes",
                   "-o", "StrictHostKeyChecking=yes", "-o", "UserKnownHostsFile=" + self.known_hosts,
                   "-o", "ConnectTimeout=10", self.target, "mix"]
        done = self.run(command, input=data, capture_output=True, timeout=60, check=False)
        return done.returncode == 0

    def round(self) -> dict:
        result = {"online": False, "files": 0, "mixed": 0, "dropped": 0}
        if not self.online():
            return result
        result["online"] = True
        self.ensure_app()
        batch, names = b"", []
        for name in self.spool_files()[:200]:
            pulled = self.adb("exec-out", "cat", f"{SPOOL}/{name}", binary=True)
            data = pulled.stdout if pulled.returncode == 0 else b""
            if not data or len(data) % BLOCK or len(data) > MAX_BATCH:
                self.adb("shell", "rm", "-f", f"{SPOOL}/{name}")  # broken file: never retried
                result["dropped"] += 1
                continue
            if len(batch) + len(data) > MAX_BATCH and batch:
                result["mixed"] += self._send(batch, names)
                batch, names = b"", []
            batch += data
            names.append(name)
            result["files"] += 1
        if batch:
            result["mixed"] += self._send(batch, names)
        return result

    def _send(self, batch: bytes, names: list[str]) -> int:
        if not self.mix(batch):
            return 0  # files stay on the phone for the next round
        self.adb("shell", "rm", "-f", *(f"{SPOOL}/{name}" for name in names))
        return len(batch)


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        config = json.loads(CONFIG.read_text())
        feeder = Feeder(config)
    except (OSError, ValueError) as err:
        LOG.error("fisholot feeder: config %s unusable (%s)", CONFIG, type(err).__name__)
        return 2
    interval = max(30, int(config.get("interval_seconds", 60)))
    once = "--once" in sys.argv[1:]
    while True:
        try:
            result = feeder.round()
        except (OSError, subprocess.SubprocessError) as err:
            LOG.warning("fisholot feeder: round failed (%s)", type(err).__name__)
            result = {}
        if result.get("mixed") or result.get("dropped"):
            LOG.info("fisholot: %d files, %d bytes mixed, %d dropped",
                     result["files"], result["mixed"], result["dropped"])
        if once:
            return 0 if result.get("online") else 1
        time.sleep(interval)


if __name__ == "__main__":
    sys.exit(main())
