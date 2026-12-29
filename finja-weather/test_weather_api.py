#!/usr/bin/env python3
"""
======================================================================
             Finja Weather API – Endpoint Unit Tests
======================================================================

  Project: Finja - Twitch Interactivity Suite
  Module:  finja-weather / tests
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 1.3.0
  Description: Unit tests for the FastAPI layer (weather_api.py) --
               auth, the location cache, the consensus cross-check
               merge, and error-to-HTTP-status mapping. All outbound
               provider calls are mocked (no real HTTP, no API key,
               no running container needed).

  New in v1.0.0:
    • Initial test suite for weather_api.py
    • Auth tests: open when no BEARER_TOKEN configured, 401 on
      missing/wrong token, 200 on a correct one
    • Cache tests: miss-then-hit for /current, /forecast, /pollen,
      /air-quality, each keyed independently
    • Consensus tests: agreement vs. disagreement merge, skipped when
      the second provider is unavailable
    • Provider-error -> 502 and unknown-provider -> 400 mapping
    • Pydantic request validation (lat/lon bounds, days bounds)

----------------------------------------------------------------------

  Copyright (c) 2026 J. Apps
  Licensed under the MIT License.

======================================================================
"""

import json
import os
from typing import Any

import pytest
from fastapi.testclient import TestClient

import weather_api
from jcomm import Receiver, sign_request
from providers import WeatherProviderError

V3 = "finja-nerven-zentrale-v3"
KEYS = {V3: os.urandom(32), "flare": os.urandom(32)}


class SignedClient(TestClient):
    """Signs every request the way Finja V3 does."""

    def post(self, path: str, json: Any = None, caller: str = V3) -> Any:  # noqa: A002 (same name as in httpx)
        return super().post(path, content=dumped(json), headers=signed("POST", path, json, caller))

    def ask(self, path: str, caller: str = V3) -> Any:
        return self.get(path, headers=sign_request("GET", path, b"", key_id=caller, key=KEYS[caller]))


def dumped(body: Any) -> bytes:
    return json.dumps(body).encode()


def signed(method: str, path: str, body: Any, caller: str = V3) -> dict:
    return {"Content-Type": "application/json",
            **sign_request(method, path, dumped(body), key_id=caller, key=KEYS[caller])}

LEIPZIG = {"latitude": 51.3397, "longitude": 12.3731}


class FakeProvider:
    """Stand-in for a WeatherProvider -- returns canned data, counts calls."""

    def __init__(self, name: str, current_data: dict | None = None,
                 forecast_data: dict | None = None,
                 current_error: Exception | None = None,
                 forecast_error: Exception | None = None) -> None:
        self.name = name
        self._current_data = current_data
        self._forecast_data = forecast_data
        self._current_error = current_error
        self._forecast_error = forecast_error
        self.current_calls = 0
        self.forecast_calls = 0

    def current(self, lat: float, lon: float) -> dict[str, Any]:
        self.current_calls += 1
        if self._current_error:
            raise self._current_error
        return dict(self._current_data)

    def forecast(self, lat: float, lon: float, days: int) -> dict[str, Any]:
        self.forecast_calls += 1
        if self._forecast_error:
            raise self._forecast_error
        return dict(self._forecast_data)


def _dry_current(provider: str = "open-meteo") -> dict:
    return {
        "provider": provider, "latitude": LEIPZIG["latitude"], "longitude": LEIPZIG["longitude"],
        "time": "2026-07-19T12:00", "is_day": True, "temperature_c": 22.0,
        "feels_like_c": 21.0, "humidity_pct": 55, "precipitation_mm": 0.0,
        "rain_now": False, "wind_kmh": 10.0, "wind_dir_deg": 180,
        "precip_prob_pct": None, "weather_code": 1, "condition": "Mainly clear",
    }


def _wet_current(provider: str = "google") -> dict:
    d = _dry_current(provider)
    d.update(rain_now=True, precipitation_mm=2.4, condition="Light rain")
    return d


@pytest.fixture(autouse=True)
def _isolated_state(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Each test gets a clean slate: known callers, consensus off by default
    (dedicated tests opt back in), and an empty cache -- otherwise a cache
    hit in one test could leak into the next.
    """
    monkeypatch.setattr(weather_api, "receiver", Receiver.from_contract(weather_api.ROOT, KEYS))
    monkeypatch.setattr(weather_api, "WEATHER_CONSENSUS", False)
    weather_api._cache._store.clear()
    weather_api._cache.hits = 0
    weather_api._cache.misses = 0


@pytest.fixture
def client() -> SignedClient:
    return SignedClient(weather_api.app)


# ==============================================================================
# Who may ask
# ==============================================================================

QUESTIONS = {"/current": LEIPZIG, "/forecast": {**LEIPZIG, "days": 3}, "/pollen": LEIPZIG, "/air-quality": LEIPZIG}


class TestWhoMayAsk:
    """Only declared services with a valid signature get an answer."""

    @pytest.mark.parametrize("path", QUESTIONS)
    def test_unsigned_questions_are_refused(self, path: str) -> None:
        plain = TestClient(weather_api.app)
        for headers in ({}, {"Authorization": "Bearer secret123"}):
            response = plain.post(path, json=QUESTIONS[path], headers=headers)
            assert response.status_code == 401
            assert set(response.json()) == {"status", "code", "reason"}

    def test_nobody_gets_in_when_no_key_is_configured(self, client: SignedClient, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(weather_api, "receiver", Receiver.from_contract(weather_api.ROOT, {}))
        assert client.post("/current", json=LEIPZIG).status_code == 401

    def test_flare_reads_the_statistics_but_no_weather(self, client: SignedClient) -> None:
        assert client.ask("/stats", "flare").status_code == 200
        assert client.post("/current", json=LEIPZIG, caller="flare").status_code == 403
        assert client.ask("/diagnostics/probe", V3).status_code == 403

    def test_a_changed_question_is_refused(self) -> None:
        response = TestClient(weather_api.app).post(
            "/current", content=dumped({"latitude": 1, "longitude": 1}), headers=signed("POST", "/current", LEIPZIG))
        assert response.status_code == 401

    def test_a_recorded_question_works_once(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(weather_api, "get_provider", lambda name=None: FakeProvider("open-meteo", current_data=_dry_current()))
        headers, plain = signed("POST", "/current", LEIPZIG), TestClient(weather_api.app)
        answers = [plain.post("/current", content=dumped(LEIPZIG), headers=headers).status_code for _ in range(2)]
        assert answers == [200, 409]

    def test_an_oversized_question_is_refused(self, client: SignedClient) -> None:
        assert client.post("/current", json={**LEIPZIG, "provider": "x" * 600}).status_code == 413

    def test_there_is_no_public_api_description(self, client: SignedClient) -> None:
        assert [client.get(path).status_code for path in ("/docs", "/redoc", "/openapi.json")] == [404] * 3


# ==============================================================================
# Places are personal data
# ==============================================================================

class PlaceProvider(FakeProvider):
    """Answers with the place it was asked for, like the real providers do."""

    def __init__(self) -> None:
        super().__init__("open-meteo")
        self.asked: list[tuple[float, float]] = []

    def current(self, lat: float, lon: float) -> dict[str, Any]:
        self.asked.append((lat, lon))
        return {**_dry_current(), "latitude": lat, "longitude": lon}


class TestPlaces:
    HOME = {"latitude": 51.339712, "longitude": 12.373145}
    NEIGHBOUR = {"latitude": 51.338001, "longitude": 12.371002}

    @pytest.fixture
    def provider(self, monkeypatch: pytest.MonkeyPatch) -> PlaceProvider:
        provider = PlaceProvider()
        monkeypatch.setattr(weather_api, "get_provider", lambda name=None: provider)
        return provider

    def test_nobody_learns_the_exact_place(self, client: SignedClient, provider: PlaceProvider) -> None:
        first = client.post("/current", json=self.HOME).json()
        second = client.post("/current", json=self.NEIGHBOUR).json()
        assert provider.asked == [(51.34, 12.37)]  # one question for both, and only the rounded place
        assert second["cached"] is True
        for answer in (first, second):
            assert (answer["latitude"], answer["longitude"]) == (51.34, 12.37)
        assert "51.3397" not in repr(weather_api._cache._store)

    def test_a_place_is_forgotten_when_its_time_is_over(self, client: SignedClient, provider: PlaceProvider,
                                                        monkeypatch: pytest.MonkeyPatch) -> None:
        client.post("/current", json=self.HOME)
        later = weather_api.time.time() + weather_api.CACHE_TTL_S["current"] + 1
        monkeypatch.setattr(weather_api.time, "time", lambda: later)
        weather_api._cache.expire()  # also runs every 30 seconds while nobody asks
        assert weather_api._cache._store == {}

    def test_no_setting_can_keep_a_place_longer_than_the_contract_says(self, monkeypatch: pytest.MonkeyPatch) -> None:
        contract = json.loads((weather_api.ROOT / "crypto_contract.json").read_text(encoding="utf-8"))
        minutes = contract["data"]["stores"][0]["lifecycle"]["retention_minutes"]
        monkeypatch.setenv("WEATHER_CACHE_POLLEN_TTL_S", "999999")
        assert weather_api._ttl("WEATHER_CACHE_POLLEN_TTL_S", 10800) == minutes * 60
        assert max(weather_api.CACHE_TTL_S.values()) <= minutes * 60

    def test_the_memory_has_a_limit(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(weather_api, "MAX_PLACES", 3)
        cache = weather_api._LocationCache()
        for number in range(5):
            cache.set(("current", "x", number, 0, 0), {"n": number}, 60)
        assert [key[2] for key in cache._store] == [2, 3, 4]

    def test_no_place_in_the_log_or_in_the_statistics(self, client: SignedClient, provider: PlaceProvider,
                                                      caplog: pytest.LogCaptureFixture) -> None:
        caplog.set_level("DEBUG")
        client.post("/current", json=self.HOME)
        text = caplog.text + client.ask("/stats").text
        assert "51.3" not in text
        assert "12.37" not in text


# ==============================================================================
# Health / Stats Tests
# ==============================================================================

class TestHealthAndStats:
    def test_health_needs_no_signature(self) -> None:
        response = TestClient(weather_api.app).get("/health")

        assert response.status_code == 200
        assert set(response.json()) == {"ok", "service", "uptime_s"}
        assert response.json()["service"] == "finja-weather"

    def test_stats_shape(self, client: SignedClient) -> None:
        data = client.ask("/stats").json()
        for name in ("counters", "avg_duration_ms", "last_error", "cache"):
            assert name in data


# ==============================================================================
# /current Tests
# ==============================================================================

class TestCurrentEndpoint:
    def test_returns_normalized_weather(self, client: SignedClient, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(weather_api, "get_provider", lambda name=None: FakeProvider("open-meteo", current_data=_dry_current()))

        response = client.post("/current", json=LEIPZIG)

        assert response.status_code == 200
        data = response.json()
        assert data["provider"] == "open-meteo"
        assert data["cached"] is False
        assert "duration_ms" in data

    def test_second_identical_call_is_a_cache_hit(self, client: SignedClient, monkeypatch: pytest.MonkeyPatch) -> None:
        provider = FakeProvider("open-meteo", current_data=_dry_current())
        monkeypatch.setattr(weather_api, "get_provider", lambda name=None: provider)

        first = client.post("/current", json=LEIPZIG)
        second = client.post("/current", json=LEIPZIG)

        assert first.json()["cached"] is False
        assert second.json()["cached"] is True
        assert "cache_age_s" in second.json()
        # The fake provider itself must only have been hit once -- the second
        # request should be served entirely from cache.
        assert provider.current_calls == 1

    def test_provider_error_maps_to_502(self, client: SignedClient, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(
            weather_api, "get_provider",
            lambda name=None: FakeProvider("open-meteo", current_error=WeatherProviderError("upstream down")),
        )

        response = client.post("/current", json=LEIPZIG)
        assert response.status_code == 502

    def test_an_unknown_provider_is_refused(self, client: SignedClient) -> None:
        assert client.post("/current", json={**LEIPZIG, "provider": "not-a-real-provider"}).status_code == 422


# ==============================================================================
# Consensus Cross-Check Tests
# ==============================================================================

class TestConsensus:
    """
    When WEATHER_CONSENSUS is on, /current also queries the OTHER provider
    and merges the two -- leaning toward rain on disagreement.
    """

    def test_agreement_keeps_original_condition(self, client: SignedClient, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(weather_api, "WEATHER_CONSENSUS", True)
        monkeypatch.setattr(weather_api, "_google_available", lambda: True)

        providers = {"open-meteo": FakeProvider("open-meteo", current_data=_dry_current("open-meteo")),
                     "google": FakeProvider("google", current_data=_dry_current("google"))}
        monkeypatch.setattr(weather_api, "get_provider", lambda name=None: providers[name or "open-meteo"])

        response = client.post("/current", json=LEIPZIG)

        data = response.json()
        assert data["consensus"]["agreement"] is True
        assert data["condition"] == "Mainly clear"

    def test_disagreement_reports_unsettled_and_leans_wet(self, client: SignedClient, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(weather_api, "WEATHER_CONSENSUS", True)
        monkeypatch.setattr(weather_api, "_google_available", lambda: True)

        providers = {"open-meteo": FakeProvider("open-meteo", current_data=_dry_current("open-meteo")),
                     "google": FakeProvider("google", current_data=_wet_current("google"))}
        monkeypatch.setattr(weather_api, "get_provider", lambda name=None: providers[name or "open-meteo"])

        response = client.post("/current", json=LEIPZIG)

        data = response.json()
        assert data["consensus"]["agreement"] is False
        assert data["rain_now"] is True
        assert "unsettled" in data["condition"]

    def test_skipped_when_google_unavailable(self, client: SignedClient, monkeypatch: pytest.MonkeyPatch) -> None:
        """Consensus must not blow up (or silently call Google) without a key."""
        monkeypatch.setattr(weather_api, "WEATHER_CONSENSUS", True)
        monkeypatch.setattr(weather_api, "_google_available", lambda: False)

        provider = FakeProvider("open-meteo", current_data=_dry_current("open-meteo"))
        monkeypatch.setattr(weather_api, "get_provider", lambda name=None: provider)

        response = client.post("/current", json=LEIPZIG)

        assert response.status_code == 200
        assert "consensus" not in response.json()


# ==============================================================================
# /forecast Tests
# ==============================================================================

class TestForecastEndpoint:
    def _forecast_data(self) -> dict:
        return {
            "provider": "open-meteo", "latitude": LEIPZIG["latitude"], "longitude": LEIPZIG["longitude"],
            "days": [{"date": "2026-07-20", "temp_max_c": 24.0, "temp_min_c": 14.0,
                      "precipitation_mm": 0.0, "precip_prob_pct": 10, "wind_max_kmh": 15.0,
                      "uv_index": 5.0, "weather_code": 1, "condition": "Mainly clear"}],
        }

    def test_returns_forecast_days(self, client: SignedClient, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(weather_api, "get_provider", lambda name=None: FakeProvider("open-meteo", forecast_data=self._forecast_data()))

        response = client.post("/forecast", json={**LEIPZIG, "days": 3})

        assert response.status_code == 200
        assert len(response.json()["days"]) == 1

    def test_second_identical_call_is_a_cache_hit(self, client: SignedClient, monkeypatch: pytest.MonkeyPatch) -> None:
        provider = FakeProvider("open-meteo", forecast_data=self._forecast_data())
        monkeypatch.setattr(weather_api, "get_provider", lambda name=None: provider)

        client.post("/forecast", json={**LEIPZIG, "days": 3})
        second = client.post("/forecast", json={**LEIPZIG, "days": 3})

        assert second.json()["cached"] is True
        assert provider.forecast_calls == 1

    def test_different_days_are_different_cache_keys(self, client: SignedClient, monkeypatch: pytest.MonkeyPatch) -> None:
        provider = FakeProvider("open-meteo", forecast_data=self._forecast_data())
        monkeypatch.setattr(weather_api, "get_provider", lambda name=None: provider)

        client.post("/forecast", json={**LEIPZIG, "days": 3})
        client.post("/forecast", json={**LEIPZIG, "days": 7})

        assert provider.forecast_calls == 2

    def test_provider_error_maps_to_502(self, client: SignedClient, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(
            weather_api, "get_provider",
            lambda name=None: FakeProvider("open-meteo", forecast_error=WeatherProviderError("upstream down")),
        )

        response = client.post("/forecast", json={**LEIPZIG, "days": 3})
        assert response.status_code == 502


# ==============================================================================
# /pollen and /air-quality Tests
# ==============================================================================

class TestPollenEndpoint:
    def test_returns_pollen_data(self, client: SignedClient, monkeypatch: pytest.MonkeyPatch) -> None:
        payload = {"provider": "google", "latitude": LEIPZIG["latitude"], "longitude": LEIPZIG["longitude"],
                   "days": [{"date": "2026-07-20", "types": [], "recommendations": []}]}
        monkeypatch.setattr(weather_api, "google_pollen", lambda lat, lon, days: dict(payload))

        response = client.post("/pollen", json={**LEIPZIG, "days": 1})

        assert response.status_code == 200
        assert response.json()["provider"] == "google"

    def test_provider_error_maps_to_502(self, client: SignedClient, monkeypatch: pytest.MonkeyPatch) -> None:
        def _raise(lat, lon, days):
            raise WeatherProviderError("GOOGLE_WEATHER_API_KEY not set")
        monkeypatch.setattr(weather_api, "google_pollen", _raise)

        response = client.post("/pollen", json={**LEIPZIG, "days": 1})
        assert response.status_code == 502


class TestAirQualityEndpoint:
    def test_returns_air_quality_data(self, client: SignedClient, monkeypatch: pytest.MonkeyPatch) -> None:
        payload = {"provider": "google", "latitude": LEIPZIG["latitude"], "longitude": LEIPZIG["longitude"],
                   "aqi": 42, "category": "Good", "recommendation": "Enjoy the outdoors"}
        monkeypatch.setattr(weather_api, "google_air_quality", lambda lat, lon: dict(payload))

        response = client.post("/air-quality", json=LEIPZIG)

        assert response.status_code == 200
        assert response.json()["aqi"] == 42

    def test_provider_error_maps_to_502(self, client: SignedClient, monkeypatch: pytest.MonkeyPatch) -> None:
        def _raise(lat, lon):
            raise WeatherProviderError("GOOGLE_WEATHER_API_KEY not set")
        monkeypatch.setattr(weather_api, "google_air_quality", _raise)

        response = client.post("/air-quality", json=LEIPZIG)
        assert response.status_code == 502


# ==============================================================================
# Request Validation Tests
# ==============================================================================

class TestRequestValidation:
    @pytest.mark.parametrize("field,value", [("latitude", 90.1), ("latitude", -90.1), ("longitude", 180.1), ("longitude", -180.1)])
    def test_coordinates_out_of_range_are_rejected(self, client: SignedClient, field: str, value: float) -> None:
        payload = {**LEIPZIG, field: value}
        response = client.post("/current", json=payload)
        assert response.status_code == 422

    @pytest.mark.parametrize("days", [0, 17])
    def test_forecast_days_out_of_range_are_rejected(self, client: SignedClient, days: int) -> None:
        response = client.post("/forecast", json={**LEIPZIG, "days": days})
        assert response.status_code == 422

    @pytest.mark.parametrize("days", [0, 6])
    def test_pollen_days_out_of_range_are_rejected(self, client: SignedClient, days: int) -> None:
        response = client.post("/pollen", json={**LEIPZIG, "days": days})
        assert response.status_code == 422


# ==============================================================================
# _merge_consensus() Unit Tests (pure function)
# ==============================================================================

class TestMergeConsensus:
    def test_agreement_is_reported(self) -> None:
        merged = weather_api._merge_consensus(_dry_current("open-meteo"), _dry_current("google"))
        assert merged["consensus"]["agreement"] is True
        assert merged["rain_now"] is False

    def test_disagreement_leans_toward_rain(self) -> None:
        merged = weather_api._merge_consensus(_dry_current("open-meteo"), _wet_current("google"))
        assert merged["consensus"]["agreement"] is False
        assert merged["rain_now"] is True
        assert "unsettled" in merged["condition"]
        assert "open-meteo" in merged["condition"]
        assert "google" in merged["condition"]


# ==============================================================================
# Test Runner
# ==============================================================================

if __name__ == "__main__":
    """
    Run tests with verbose output when executed directly.

    Usage:
        python test_weather_api.py

    Or with pytest:
        pytest test_weather_api.py -v
    """
    pytest.main([__file__, "-v", "--color=yes"])
