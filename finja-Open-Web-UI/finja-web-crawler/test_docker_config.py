"""
Project: Finja - Twitch Interactivity Suite
Module: finja-web-crawler / test_docker_config.py
Author: J. Apps (JohnV2002 / Sodakiller1)
Version: 3.0.0
Description: The Docker files: pinned, locked, unprivileged, no Docker access, Tor is not published.
New in v3.0.0: First version.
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
    copied = [name for line in read("Dockerfile").splitlines() if line.startswith("COPY ") for name in line.split()[1:-1]]
    assert copied == ["requirements.lock", "search_api.py", "sources.py", "crawler_stats.py", "analytics_sender.py",
                      "analytics_contract.json", "communication_contract.json", "contracts/communication", "core", "jcomm"]
    assert ".env" in read(".dockerignore").splitlines()


@pytest.mark.parametrize(("name", "image", "user"), [
    ("Dockerfile", r"python:3\.\d+-slim", "crawler"), ("Dockerfile.tor", r"alpine:3\.\d+", "tor")])
def test_images_are_pinned_and_run_unprivileged(name, image, user):
    assert re.search(rf"^ARG BASE_IMAGE={image}@sha256:[0-9a-f]{{64}}$", read(name), re.MULTILINE)
    lines = read(name).splitlines()
    assert lines.index(f"USER {user}") < next(i for i, line in enumerate(lines) if line.startswith("CMD"))


def test_dependencies_are_hash_checked_wheels():
    assert "--only-binary=:all: --require-hashes -r requirements.lock" in read("Dockerfile")
    for package in ("fastapi", "uvicorn", "requests", "beautifulsoup4", "pysocks"):
        assert f"\n{package}==" in read("requirements.lock")


def test_both_containers_are_hardened_and_watched(services):
    assert set(services) == {"tor", "web-crawler"}
    for service in services.values():
        assert service["read_only"] is True
        assert service["cap_drop"] == ["ALL"]
        assert service["security_opt"] == ["no-new-privileges:true"]
        assert service["restart"] == "unless-stopped"
        assert service["healthcheck"]["test"]
        assert "environment" not in service
        assert "env_file" not in service


def test_nobody_reaches_docker_or_tor_from_outside(services):
    assert "docker.sock" not in read("docker-compose.yml") + read("docker-compose.dockervm.yml")
    assert "ports" not in services["tor"]
    assert services["tor"]["networks"] == ["tor"]
    assert services["web-crawler"]["ports"] == ["127.0.0.1:8090:8090"]


def test_tor_is_a_client_and_tells_when_it_is_ready(services):
    torrc = read("torrc").splitlines()
    assert "ClientOnly 1" in torrc
    assert "Log notice file /tmp/tor.log" in torrc
    assert "/tmp/tor.log" in services["tor"]["healthcheck"]["test"][-1]
