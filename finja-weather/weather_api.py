"""
======================================================================
         Finja Weather API – Service
======================================================================

  Project: Finja - Twitch Interactivity Suite
  Module:  finja-weather / weather_api
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 1.3.0

----------------------------------------------------------------------

  Copyright (c) 2026 J. Apps
  Licensed under the MIT License

  Made with ❤️ by Sodakiller1 (J. Apps / JohnV2002)
  Website: https://jappshome.de
  Support: https://buymeacoffee.com/J.Apps

----------------------------------------------------------------------
 Description:
----------------------------------------------------------------------
  Weather microservice for Finja. Fetches normalized weather for given
  coordinates via a pluggable provider (Open-Meteo or Google).

  Main Responsibilities:
  - /current, /forecast, /pollen and /air-quality for a place.
  - Only declared services may ask (signed requests, jcomm).
  - No user data: a place is rounded before anything else happens, kept
    in memory without any name and gone after three hours at the latest.

 New in v1.3.0:
  - Signed requests instead of one shared token; without a key nobody gets in.
  - Places are rounded to about 1 km before they reach a provider, the memory
    or an answer. Before, an answer from memory carried the exact place of
    whoever had asked first.
  - Remembered places really go away when their time is over.
  - Settings come from OpenBao (FINJA-543 when they cannot be read).
  - A slow provider no longer blocks the other requests and /health.

 New in v1.1.0:
  - Provider failures are logged with FINJA-535 (not sent to Flare: Open-Meteo
    and Google are external); a missing Google key is FINJA-108 (a person fixes
    it); unexpected request failures FINJA-536; diagnostics probe (FINJA-537).
  - Analytics Contract sender (off unless ANALYTICS_ENABLED).
======================================================================
"""

from __future__ import annotations

import asyncio
import collections
import logging
import os
import threading
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Any

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from analytics_sender import AnalyticsConfig, AnalyticsSender
from core.exceptions import (
    AnalyticsDeliveryError,
    AppError,
    WeatherApiUnexpectedError,
    WeatherDiagnosticsProbeError,
    WeatherNotConfiguredError,
    WeatherProviderFailedError,
)
from core.settings import option, settings
from jcomm import Accepted, Receiver, Refusal, env_keys
from providers import (
    WeatherNotConfiguredProviderError,
    WeatherProviderError,
    get_provider,
    google_air_quality,
    google_key,
    google_pollen,
)
from weather_stats import rain_share

SERVICE_NAME = "finja-weather"
ROOT = Path(__file__).resolve().parent
logging.basicConfig(
    level=getattr(logging, option("LOG_LEVEL", "INFO").upper(), logging.INFO),
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)
logger = logging.getLogger("finja.weather")
DEFAULT_PROVIDER = option("WEATHER_PROVIDER", "open-meteo").lower()

# ── Error reports ──────────────────────────────────────────────────────────────
_errors_log = logging.getLogger("finja.weather.errors")
_last_reported: dict[str, float] = {}


def _report_analytics_problem(problem: dict[str, Any]) -> None:
    error = AnalyticsDeliveryError(str(problem.get("message") or "analytics delivery failed"),
                                   reason=problem.get("reason"), retry=problem.get("retry"))
    _errors_log.warning("%s %s context=%s", error.code, error, error.context)


_analytics_config, _analytics_problem = AnalyticsConfig.from_environment(ROOT, settings, version="1.3.0")
analytics = AnalyticsSender(_analytics_config, root=ROOT, on_failure=_report_analytics_problem)


def report_failure(error: AppError) -> None:
    """One structured log line and, unless the code is log-only, one error.occurrence event."""
    _errors_log.error("%s %s context=%s", error.code, error, error.context)
    analytics.record_exception(error)  # skips FINJA-535 (to_inbox=False)


def report_throttled(error: AppError, every_s: float = 60.0) -> None:
    """Same code and cause type at most once per minute."""
    cause = getattr(error, "cause", None)
    key = f"{error.code}:{type(cause).__name__ if cause else ''}:{error.context.get('endpoint', '')}"
    now = time.time()
    if now - _last_reported.get(key, 0.0) >= every_s:
        _last_reported[key] = now
        report_failure(error)


def report_provider_failure(exc: WeatherProviderError, endpoint: str) -> None:
    """A missing key asks a person (FINJA-108); an outage of the external provider is logged only (FINJA-535)."""
    if isinstance(exc, WeatherNotConfiguredProviderError):
        error: AppError = WeatherNotConfiguredError(str(exc), module=SERVICE_NAME, cause=exc, endpoint=endpoint,
                                                    setting="GOOGLE_WEATHER_API_KEY")
    else:
        error = WeatherProviderFailedError(str(exc), module=SERVICE_NAME, cause=exc, endpoint=endpoint)
    report_throttled(error)


# ── Telemetry (self-contained, in-process counters exposed via /stats) ─────────
_METRICS_LOCK = threading.Lock()
_COUNTERS: dict[str, int] = collections.defaultdict(int)
_DUR_SUM: dict[str, float] = collections.defaultdict(float)
_DUR_CNT: dict[str, int] = collections.defaultdict(int)
_STARTED_AT = time.time()
_LAST_ERROR: dict[str, object] = {"msg": None, "at": None}


def _m_incr(key: str, n: int = 1) -> None:
    """Increment a named counter."""
    with _METRICS_LOCK:
        _COUNTERS[key] += n


def _m_observe(key: str, ms: float) -> None:
    """Record a duration sample (ms) for averaging."""
    with _METRICS_LOCK:
        _DUR_SUM[key] += ms
        _DUR_CNT[key] += 1


def _m_error(msg: object) -> None:
    """Remember the most recent error for /stats."""
    with _METRICS_LOCK:
        _LAST_ERROR["msg"] = str(msg)[:300]
        _LAST_ERROR["at"] = int(time.time())


def _m_snapshot() -> dict:
    """Return a JSON-safe telemetry snapshot."""
    with _METRICS_LOCK:
        avg = {k: round(_DUR_SUM[k] / _DUR_CNT[k]) for k in _DUR_CNT if _DUR_CNT[k]}
        return {
            "service": SERVICE_NAME,
            "uptime_s": int(time.time() - _STARTED_AT),
            "provider": DEFAULT_PROVIDER,
            "counters": dict(_COUNTERS),
            "avg_duration_ms": avg,
            "last_error": dict(_LAST_ERROR),
        }


# ── Places ─────────────────────────────────────────────────────────────────────
# Weather barely changes per minute and is identical for everyone at the same spot, so
# 10 people in the same town share ONE upstream call per TTL window. A place is personal
# data: it is rounded at the door, remembered without any name and never longer than this.
LONGEST_MEMORY_S = 3 * 3600
MAX_PLACES = 5000
PLACE_DECIMALS = 2  # about 1.1 km


def _ttl(name: str, default: int) -> int:
    return max(0, min(int(option(name, str(default))), LONGEST_MEMORY_S))


CACHE_TTL_S = {
    "current": _ttl("WEATHER_CACHE_CURRENT_TTL_S", 600),        # 10 min
    "air_quality": _ttl("WEATHER_CACHE_AQ_TTL_S", 1800),        # 30 min
    "forecast": _ttl("WEATHER_CACHE_FORECAST_TTL_S", 3600),     # 1 h
    "pollen": _ttl("WEATHER_CACHE_POLLEN_TTL_S", 10800),        # 3 h (daily data)
}
Place = tuple[float, float]


def rounded(latitude: float, longitude: float) -> Place:
    """The only form in which a place enters this service (+ 0.0 turns -0.0 into 0.0)."""
    return round(latitude, PLACE_DECIMALS) + 0.0, round(longitude, PLACE_DECIMALS) + 0.0


class _LocationCache:
    """Thread-safe TTL cache keyed by (kind, provider, rounded place, days)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._store: dict[tuple, dict] = {}
        self.hits = 0
        self.misses = 0

    def expire(self) -> None:
        """Forget every place whose time is over."""
        now = time.time()
        with self._lock:
            for key in [key for key, entry in self._store.items() if entry["exp"] <= now]:
                del self._store[key]

    def get(self, key: tuple) -> tuple[dict, int] | None:
        """Return (data, age_seconds) on a fresh hit, else None."""
        self.expire()
        with self._lock:
            entry = self._store.get(key)
            if entry is None:
                self.misses += 1
                return None
            self.hits += 1
            return entry["data"], int(time.time() - entry["born"])

    def set(self, key: tuple, data: dict, ttl: int) -> None:
        """Store an answer; the oldest place makes room when there are too many."""
        now = time.time()
        with self._lock:
            self._store.pop(key, None)
            while len(self._store) >= MAX_PLACES:
                del self._store[next(iter(self._store))]
            self._store[key] = {"born": now, "exp": now + ttl, "data": data}

    def snapshot(self) -> dict:
        """Cache metrics for /stats."""
        self.expire()
        with self._lock:
            total = self.hits + self.misses
            return {
                "entries": len(self._store),
                "hits": self.hits,
                "misses": self.misses,
                "hit_rate": round(self.hits / total, 3) if total else 0.0,
            }


_cache = _LocationCache()


async def _expire_while_idle() -> None:
    """Places also go away when nobody asks any more."""
    while True:
        _cache.expire()
        await asyncio.sleep(30)


# ── Consensus ──────────────────────────────────────────────────────────────────
# Cross-check /current against the OTHER provider and lean toward rain on disagreement.
# Fires only when the second provider is usable (Google needs a key).
WEATHER_CONSENSUS = option("WEATHER_CONSENSUS", "1").lower() in {"1", "true", "yes", "on"}


def _google_available() -> bool:
    """True when a Google key is configured (so the google provider can be used)."""
    return bool(google_key())


def _merge_consensus(primary: dict[str, Any], secondary: dict[str, Any]) -> dict[str, Any]:
    """
    Merge two providers' current weather. Rain is the OR of both (a missed rain is
    worse than a false alarm); on disagreement the condition is reported honestly
    as 'unsettled' and leans toward the wet source.
    """
    pr, sr = bool(primary.get("rain_now")), bool(secondary.get("rain_now"))
    agree = pr == sr
    merged = dict(primary)
    merged["rain_now"] = pr or sr
    merged["consensus"] = {
        "agreement": agree,
        "rain_now": pr or sr,
        "sources": [
            {"provider": primary.get("provider"), "condition": primary.get("condition"),
             "precipitation_mm": primary.get("precipitation_mm"), "rain": pr},
            {"provider": secondary.get("provider"), "condition": secondary.get("condition"),
             "precipitation_mm": secondary.get("precipitation_mm"), "rain": sr},
        ],
    }
    if not agree:
        wet, dry = (primary, secondary) if pr else (secondary, primary)
        merged["condition"] = (
            f"unsettled — {wet.get('provider')} sees {wet.get('condition')}, "
            f"{dry.get('provider')} sees {dry.get('condition')}"
        )
    return merged


def _cross_checked(result: dict[str, Any], provider: str, place: Place) -> dict[str, Any]:
    """The result, compared with the other provider when that one can be asked."""
    other = "google" if provider == "open-meteo" else "open-meteo"
    if not WEATHER_CONSENSUS or (other == "google" and not _google_available()):
        return result
    try:
        second = get_provider(other).current(*place)
    except WeatherProviderError as exc:
        logger.warning("Consensus provider %s unavailable: %s", other, exc)
        _m_incr("consensus_skip")
        return {**result, "consensus": {"agreement": None, "note": f"{other} unavailable"}}
    merged = _merge_consensus(result, second)
    _m_incr("consensus_ok")
    logger.info("Consensus: %s+%s agree=%s rain_now=%s", provider, other,
                merged["consensus"]["agreement"], merged["consensus"]["rain_now"])
    return merged


# ── Application ────────────────────────────────────────────────────────────────
@asynccontextmanager
async def _lifespan(_app: FastAPI) -> AsyncIterator[None]:
    if _analytics_problem:
        _report_analytics_problem({"message": "analytics stays off", "reason": _analytics_problem})
    analytics.start()
    cleaner = asyncio.create_task(_expire_while_idle())
    try:
        yield
    finally:
        cleaner.cancel()
        await asyncio.gather(cleaner, return_exceptions=True)
        analytics.stop()


# No public API description: only declared services call this one (communication_contract.json).
app = FastAPI(title="Finja Weather API", lifespan=_lifespan, docs_url=None, redoc_url=None, openapi_url=None)
receiver = Receiver.from_contract(ROOT, env_keys(environ={**os.environ, **settings}),
                                  observer=analytics.enqueue if analytics.enabled else None,
                                  project_id=SERVICE_NAME)
MAX_BODY_BYTES = 512


async def signed_call(request: Request) -> Accepted:
    """Who calls and with which checked values; anything unsigned is refused before it is used."""
    body = b""
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_BODY_BYTES:
            raise Refusal("too-large")
    query = request.url.query
    return receiver.check(request.method, request.url.path + (f"?{query}" if query else ""), request.headers, body)


SignedCall = Annotated[Accepted, Depends(signed_call)]
REFUSALS: dict[int | str, dict[str, Any]] = {
    401: {"description": "Signature required"}, 403: {"description": "Caller refused"},
    502: {"description": "The weather provider failed"},
}


@app.exception_handler(Refusal)
async def _refused(_request: Request, exc: Refusal) -> JSONResponse:
    return JSONResponse(status_code=exc.status, content=exc.to_dict())


@app.exception_handler(AppError)
async def _structured_error(_request: Request, exc: AppError) -> JSONResponse:
    report_failure(exc)
    return JSONResponse(status_code=500, content={"error": {"code": exc.code}})


@app.exception_handler(Exception)
async def _unexpected_error(request: Request, exc: Exception) -> JSONResponse:
    """Anything an endpoint did not expect is reported once with its cause, then answered with 500."""
    error = WeatherApiUnexpectedError(f"{request.method} {request.url.path} failed unexpectedly",
                                      module=SERVICE_NAME, cause=exc, endpoint=request.url.path)
    report_failure(error)
    return JSONResponse(status_code=500, content={"error": {"code": error.code}})


@app.get("/health")
def health() -> dict[str, Any]:
    """Whether the service answers; Docker and Flare ask here."""
    return {"ok": True, "service": SERVICE_NAME, "uptime_s": int(time.time() - _STARTED_AT)}


@app.get("/stats", responses=REFUSALS)
def stats(_call: SignedCall) -> dict[str, Any]:
    """Telemetry snapshot (counters + avg durations + cache + last error), never a place."""
    return {**_m_snapshot(), "cache": _cache.snapshot()}


@app.get("/diagnostics/probe", responses=REFUSALS)
def diagnostics_probe(_call: SignedCall) -> dict[str, Any]:
    """Flare only: the rain share before any hour was looked at (the onboarding pilot's real bug)."""
    try:
        value = rain_share(0, 0)
    except ZeroDivisionError as exc:
        raise WeatherDiagnosticsProbeError("Diagnostics probe hit a real bug", module=SERVICE_NAME,
                                           probe="rain_share") from exc
    return {"probe": "rain_share", "value": value}


def _answer(kind: str, provider: str, call: Accepted, fetch: Callable[[Place], dict[str, Any]],
            days: int = 0) -> dict[str, Any]:
    """From memory when it is fresh, else from the provider. Never logs a place."""
    place = rounded(call.data["latitude"], call.data["longitude"])
    key = (kind, provider, *place, days)
    _m_incr(f"{kind}_total")
    remembered = _cache.get(key)
    if remembered is not None:
        data, age = remembered
        _m_incr(f"{kind}_cache_hit")
        logger.info("%s from memory (age=%ds)", kind, age)
        return {**data, "cached": True, "cache_age_s": age}

    start = time.monotonic()
    try:
        result = fetch(place)
    except WeatherProviderError as exc:
        _m_incr(f"{kind}_fail")
        _m_error(f"{kind}: {exc}")
        report_provider_failure(exc, kind)
        raise HTTPException(status_code=502, detail="Weather provider error") from None
    duration_ms = int((time.monotonic() - start) * 1000)
    _m_incr(f"{kind}_ok")
    _m_observe(kind, duration_ms)
    logger.info("%s from %s (%dms)", kind, provider, duration_ms)
    result = {**result, "duration_ms": duration_ms}
    _cache.set(key, result, CACHE_TTL_S[kind])
    return {**result, "cached": False}


def _chosen(call: Accepted) -> str:
    return call.data.get("provider") or DEFAULT_PROVIDER


@app.post("/current", responses=REFUSALS)
def current_endpoint(call: SignedCall) -> dict[str, Any]:
    """Normalized current weather, cross-checked for rain."""
    name = _chosen(call)
    return _answer("current", name, call,
                   lambda place: _cross_checked(get_provider(name).current(*place), name, place))


@app.post("/forecast", responses=REFUSALS)
def forecast_endpoint(call: SignedCall) -> dict[str, Any]:
    """Normalized daily forecast."""
    name, days = _chosen(call), call.data.get("days", 5)
    return _answer("forecast", name, call, lambda place: get_provider(name).forecast(*place, days), days)


@app.post("/pollen", responses=REFUSALS)
def pollen_endpoint(call: SignedCall) -> dict[str, Any]:
    """Normalized Google pollen forecast (GRASS/TREE/WEED + recommendations)."""
    days = call.data.get("days", 1)
    return _answer("pollen", "google", call, lambda place: google_pollen(*place, days), days)


@app.post("/air-quality", responses=REFUSALS)
def air_quality_endpoint(call: SignedCall) -> dict[str, Any]:
    """Normalized Google air quality (AQI + category + recommendation)."""
    return _answer("air_quality", "google", call, lambda place: google_air_quality(*place))


if __name__ == "__main__":
    import uvicorn

    from jcomm import check_bind

    host, port = option("HOST", "127.0.0.1"), int(option("PORT", "8095"))
    check_bind(ROOT, host, port)
    uvicorn.run(app, host=host, port=port, access_log=False)
