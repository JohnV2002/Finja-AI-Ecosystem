"""
Project: Finja - Twitch Interactivity Suite
Module: finja-photos / test_docker_config.py
Author: J. Apps (JohnV2002 / Sodakiller1)
Version: 1.1.0
Description: The Docker files: pinned, locked, unprivileged, nothing to keep anything in.
New in v1.0.0: First version.
Copyright (c) 2026 J. Apps - Licensed under the MIT License.
"""
import re
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent


def read(name):
    return (HERE / name).read_text(encoding="utf-8")


def test_only_named_files_reach_the_image():
    copied = [name for line in read("Dockerfile").splitlines() if line.startswith("COPY ") for name in line.split()[1:-1]]
    assert copied == ["requirements.lock", "photos_api.py", "immich.py", "trips.py", "analytics_sender.py",
                      "analytics_contract.json", "communication_contract.json", "contracts/communication", "core", "jcomm"]
    assert ".env" in read(".dockerignore").splitlines()


def test_the_image_is_pinned_and_runs_unprivileged():
    assert re.search(r"^ARG BASE_IMAGE=python:3\.\d+-slim@sha256:[0-9a-f]{64}$", read("Dockerfile"), re.MULTILINE)
    lines = read("Dockerfile").splitlines()
    assert lines.index("USER photos") < next(i for i, line in enumerate(lines) if line.startswith("CMD"))
    assert "--only-binary=:all: --require-hashes -r requirements.lock" in read("Dockerfile")
    for package in ("fastapi", "uvicorn", "requests", "pillow"):
        assert f"\n{package}==" in read("requirements.lock")


def test_the_container_is_hardened_and_keeps_nothing():
    compose = yaml.safe_load(read("docker-compose.yml"))
    [service] = compose["services"].values()
    assert service["read_only"] is True
    assert service["cap_drop"] == ["ALL"]
    assert service["security_opt"] == ["no-new-privileges:true"]
    assert service["healthcheck"]["test"]
    assert service["ports"] == ["127.0.0.1:8092:8092"]
    assert not {"environment", "env_file", "volumes"} & set(service)
    assert compose["networks"]["immich"]["external"] is True
    [more] = yaml.safe_load(read("docker-compose.dockervm.yml"))["services"].values()
    assert [one["read_only"] for one in more["volumes"]] == [True]
