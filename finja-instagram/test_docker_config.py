"""
Project: Finja - Twitch Interactivity Suite
Module: finja-instagram / test_docker_config.py
Author: J. Apps (JohnV2002 / Sodakiller1)
Version: 2.0.0
Description: The Docker files: pinned, locked, unprivileged, nothing leaves beside the VPN.
New in v2.0.0: First version.
Copyright (c) 2026 J. Apps - Licensed under the MIT License.
"""
import re
from pathlib import Path

import pytest
import yaml

HERE = Path(__file__).resolve().parent


def read(name):
    return (HERE / name).read_text(encoding="utf-8")


@pytest.fixture
def services():
    return yaml.safe_load(read("docker-compose.yml"))["services"]


def test_only_named_files_reach_the_image():
    copied = [name for line in read("Dockerfile").splitlines() if line.startswith("COPY ")
              for name in line.split()[1:-1] if not name.startswith("--")]
    assert copied == ["requirements.lock", "instagram_api.py", "browser_api.py", "reel_stats.py", "analytics_sender.py",
                      "analytics_contract.json", "communication_contract.json", "core", "jcomm", "entrypoint.sh"]
    assert {".env", "private/", "*cookies*"} <= set(read(".dockerignore").splitlines())


def test_images_are_pinned_and_the_browser_is_unprivileged(services):
    dockerfile = read("Dockerfile")
    assert re.search(r"^ARG BASE_IMAGE=python:3\.\d+-slim@sha256:[0-9a-f]{64}$", dockerfile, re.MULTILINE)
    assert re.search(r"gluetun:v[\d.]+@sha256:[0-9a-f]{64}\}$", services["vpn"]["image"])
    assert dockerfile.index("USER browser") < dockerfile.index("ENTRYPOINT")
    assert "--only-binary=:all: --require-hashes -r requirements.lock" in dockerfile


def test_the_browser_has_no_way_beside_the_vpn(services):
    browser = services["browser"]
    assert browser["network_mode"] == "service:vpn"
    assert browser["depends_on"]["vpn"]["condition"] == "service_healthy"
    assert not {"ports", "networks", "extra_hosts"} & set(browser)
    assert services["vpn"]["ports"] == ["127.0.0.1:8061:8061"]


def test_the_browser_never_learns_the_vpn_login(services):
    assert not [name for name in services["browser"]["environment"] if "OPENVPN" in name]
    assert not [name for name in services["vpn"]["environment"] if "KEY" in name or "COOKIES" in name]


def test_containers_are_hardened_and_watched(services):
    browser = services["browser"]
    assert browser["read_only"] is True
    assert browser["cap_drop"] == ["ALL"]
    for service in services.values():
        assert service["security_opt"] == ["no-new-privileges:true"]
        assert service["healthcheck"]["test"]
        assert service["restart"] == "unless-stopped"


def test_nothing_of_the_browser_reaches_a_disk(services):
    assert "volumes" not in services["browser"]
    assert "--user-data-dir=/tmp/profile" in read("entrypoint.sh")
    assert services["browser"]["tmpfs"][0].startswith("/tmp:")


def test_chromium_gets_a_clean_environment_and_a_closed_control_port():
    script = read("entrypoint.sh")
    assert "env -i PATH=" in script
    assert "--remote-debugging-address=127.0.0.1" in script
    assert "remote-allow-origins" not in script
    assert "\r" not in script
