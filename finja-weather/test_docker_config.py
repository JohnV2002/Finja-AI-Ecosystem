#!/usr/bin/env python3
"""
======================================================================
            Finja Weather API – Docker Config Tests
======================================================================

  Project: Finja - Twitch Interactivity Suite
  Module:  finja-weather / tests
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 1.3.0
  Description: Validates the Docker/Compose setup by inspecting file
               content -- no Docker daemon required, so this runs
               anywhere (including plain CI without Docker-in-Docker).

  Note: Unlike finja-youtube/finja-instagram, this Dockerfile does NOT
        use `COPY . .` -- it COPYs only the exact files it needs
        it names. That means
        there's no "secrets baked into the image" class of bug here
        by construction. The important regression test is the inverse
        of the other modules': assert the Dockerfile keeps using an
        explicit file list and never regresses to a blanket COPY that
        would silently start pulling in .env/test files/.git.

  New in v1.3.0:
    • Pinned base image, locked wheels, unprivileged user, loopback port,
      healthcheck, no secrets as environment

  New in v1.0.0:
    • Initial Docker test suite for finja-weather
    • Dockerfile: explicit COPY list (not `COPY . .`), no secrets
      possible in the build context, EXPOSE 80, correct CMD
    • docker-compose.yml structure via PyYAML: port mapping, env_file,
      restart policy
    • .dockerignore / .gitignore existence and secret-pattern checks
    • requirements.txt completeness vs. actual imports

----------------------------------------------------------------------

  Copyright (c) 2026 J. Apps
  Licensed under the MIT License.

======================================================================
"""

import os
import re

import pytest
import yaml

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def _read(filename: str) -> str:
    path = os.path.join(BASE_DIR, filename)
    assert os.path.exists(path), f"{filename} missing!"
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


# ==============================================================================
# Dockerfile Tests
# ==============================================================================

class TestDockerfile:
    """Validates the Dockerfile content."""

    def test_does_not_use_blanket_copy(self) -> None:
        """
        Regression test (inverse of the other Finja modules): this Dockerfile
        must keep copying an explicit file list. A `COPY . .` here would start
        baking .env, test files, and .git into every image build with no
        .dockerignore-shaped safety net currently relied upon.
        """
        content = _read("Dockerfile")
        assert "COPY . ." not in content, (
            "Dockerfile now uses a blanket 'COPY . .' -- add a .dockerignore "
            "exclusion for .env/test_*.py/.git before this ships, the current "
            "explicit-file-list design is what keeps secrets out of the image!"
        )

    def test_copies_only_required_application_files(self) -> None:
        copied = [line.split()[1:-1] for line in _read("Dockerfile").splitlines() if line.startswith("COPY ")]
        assert [name for names in copied for name in names] == [
            "requirements.lock", "weather_api.py", "providers.py", "weather_stats.py", "analytics_sender.py",
            "analytics_contract.json", "communication_contract.json", "contracts/communication", "core", "jcomm"]

    def test_the_base_image_is_pinned(self) -> None:
        assert re.search(r"^ARG BASE_IMAGE=python:3\.\d+-slim@sha256:[0-9a-f]{64}$", _read("Dockerfile"), re.MULTILINE)

    def test_dependencies_are_hash_checked_wheels(self) -> None:
        content = _read("Dockerfile")
        assert "--only-binary=:all: --require-hashes -r requirements.lock" in content
        assert content.index("COPY requirements.lock") < content.index("COPY weather_api.py")  # layer cache

    def test_runs_as_an_unprivileged_user(self) -> None:
        lines = _read("Dockerfile").splitlines()
        assert "USER weather" in lines
        assert lines.index("USER weather") < next(i for i, line in enumerate(lines) if line.startswith("CMD"))

    def test_starts_uvicorn_with_the_correct_app(self) -> None:
        content = _read("Dockerfile")
        assert "EXPOSE 8095" in content
        assert 'CMD ["uvicorn", "weather_api:app", "--host", "0.0.0.0", "--port", "8095", "--no-access-log"]' in content


# ==============================================================================
# docker-compose.yml Tests
# ==============================================================================

class TestDockerComposeStructure:
    """Validates docker-compose.yml parses and has the expected shape."""

    @pytest.fixture
    def compose(self) -> dict:
        content = _read("docker-compose.yml")
        return yaml.safe_load(content)

    def test_parses_as_valid_yaml(self, compose: dict) -> None:
        assert isinstance(compose, dict)
        assert "services" in compose

    def test_weather_service_present(self, compose: dict) -> None:
        assert "weather" in compose["services"]

    def test_the_port_stays_on_loopback(self, compose: dict) -> None:
        assert compose["services"]["weather"]["ports"] == ["127.0.0.1:8095:8095"]

    def test_no_secret_reaches_the_container_as_environment(self, compose: dict) -> None:
        assert "env_file" not in compose["services"]["weather"]
        assert "environment" not in compose["services"]["weather"]

    def test_docker_watches_the_service(self, compose: dict) -> None:
        assert "http://127.0.0.1:8095/health" in compose["services"]["weather"]["healthcheck"]["test"][-1]

    def test_the_container_is_hardened(self, compose: dict) -> None:
        weather = compose["services"]["weather"]
        assert weather["read_only"] is True
        assert weather["cap_drop"] == ["ALL"]
        assert weather["security_opt"] == ["no-new-privileges:true"]

    def test_restarts_unless_stopped(self, compose: dict) -> None:
        assert compose["services"]["weather"].get("restart") == "unless-stopped"


# ==============================================================================
# .dockerignore Tests
# ==============================================================================

class TestIgnoreFiles:
    """
    Makes sure .env can never end up in a Docker image build context. (.gitignore
    is GitHub-repo-only -- it doesn't exist in the Production copy these tests
    run from, so it isn't checked here; see finja-weather-docker-build.yml /
    the repo's own .gitignore for that side of the safety net.)
    """

    def test_dockerignore_excludes_env(self) -> None:
        content = _read(".dockerignore")
        assert ".env" in content.splitlines()


# ==============================================================================
# requirements.txt Tests
# ==============================================================================

class TestRequirements:
    """Checks that every top-level import actually used by the app is declared."""

    @pytest.fixture
    def requirements(self) -> str:
        return _read("requirements.txt").lower()

    @pytest.mark.parametrize("package", ["fastapi", "uvicorn", "requests"])
    def test_required_package_declared(self, requirements: str, package: str) -> None:
        assert package in requirements, f"{package} is imported but missing from requirements.txt!"
        assert f"\n{package}==" in "\n" + _read("requirements.lock")


# ==============================================================================
# Test Runner
# ==============================================================================

if __name__ == "__main__":
    """
    Run tests with verbose output when executed directly.

    Usage:
        python test_docker_config.py

    Or with pytest:
        pytest test_docker_config.py -v
    """
    pytest.main([__file__, "-v", "--color=yes"])
