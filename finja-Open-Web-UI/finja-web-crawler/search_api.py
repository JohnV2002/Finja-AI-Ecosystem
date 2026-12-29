"""
======================================================================
            Finja Web Crawler – Service
======================================================================

  Project: Finja - Twitch Interactivity Suite
  Module:  finja-web-crawler / search_api
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 3.0.0

----------------------------------------------------------------------

  Copyright (c) 2026 J. Apps
  Licensed under the MIT License

----------------------------------------------------------------------
 Description:
----------------------------------------------------------------------
  Looks something up for Finja's experts and hands back short texts with
  their places.

  Main Responsibilities:
  - POST /research asks the sources of one topic (sources.py) at the same time.
  - Only declared services may ask (signed requests, jcomm).
  - A question is kept nowhere: no file, no memory, no log, no statistics.

 New in v3.0.0:
  - One small service instead of four; no access to Docker any more and no
    reading of arbitrary pages.
  - Signed requests instead of one shared token; without a key nobody gets in.
  - Settings come from OpenBao (FINJA-544 when they cannot be read).
======================================================================
"""

from __future__ import annotations

import collections
import logging
import os
import threading
import time
from collections.abc import AsyncIterator
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Annotated, Any

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from analytics_sender import AnalyticsConfig, AnalyticsSender
from core.exceptions import (
    AnalyticsDeliveryError,
    AppError,
    CrawlerApiUnexpectedError,
    CrawlerDiagnosticsProbeError,
    SearchBackendError,
)
from core.settings import option, settings
from crawler_stats import crawl_success_rate
from jcomm import Accepted, Receiver, Refusal, env_keys
from sources import TOPICS, Found, Source, words_of

SERVICE_NAME = "finja-web-crawler"
ROOT = Path(__file__).resolve().parent
SECONDS_TO_ANSWER = 8.0
MOST_AT_ONCE = 4
MAX_BODY_BYTES = 2048

logging.basicConfig(level=getattr(logging, option("LOG_LEVEL", "INFO").upper(), logging.INFO),
                    format="%(asctime)s %(levelname)s [%(name)s] %(message)s")
for talkative in ("urllib3", "requests"):  # they would write whole addresses, and so the questions
    logging.getLogger(talkative).setLevel(logging.CRITICAL)
logger = logging.getLogger("finja.web_crawler")

# ── Error reports ──────────────────────────────────────────────────────────────
_last_reported: dict[str, float] = {}


def _report_analytics_problem(problem: dict[str, Any]) -> None:
    error = AnalyticsDeliveryError(str(problem.get("message") or "analytics delivery failed"),
                                   reason=problem.get("reason"), retry=problem.get("retry"))
    logger.warning("%s %s context=%s", error.code, error, error.context)


_analytics_config, _analytics_problem = AnalyticsConfig.from_environment(ROOT, settings, version="3.0.0")
analytics = AnalyticsSender(_analytics_config, root=ROOT, on_failure=_report_analytics_problem)


def report_failure(error: AppError) -> None:
    """One structured log line and, unless the code is log-only, one error.occurrence event."""
    logger.error("%s %s context=%s", error.code, error, error.context)
    analytics.record_exception(error)  # skips FINJA-531 (to_inbox=False)


def report_throttled(error: AppError, every_s: float = 60.0) -> None:
    """The same trouble with the same site at most once per minute."""
    key, now = f"{error.code}:{error}", time.time()
    if now - _last_reported.get(key, 0.0) >= every_s:
        _last_reported[key] = now
        report_failure(error)


# ── Counters: how often and how fast, never what ───────────────────────────────
_counters_lock = threading.Lock()
_counters: dict[str, int] = collections.defaultdict(int)
_started_at = time.time()


def count(name: str, number: int = 1) -> None:
    with _counters_lock:
        _counters[name] += number


# ── Research ───────────────────────────────────────────────────────────────────
_pool = ThreadPoolExecutor(16, thread_name_prefix="source")
_places = threading.BoundedSemaphore(MOST_AT_ONCE)


def _one(source: Source, words: str) -> list[Found] | None:
    """What one source says; None when it could not be asked or understood. The others still count."""
    error: AppError
    try:
        found = source(words)
    except SearchBackendError as exc:
        error = exc
    except (LookupError, TypeError, ValueError, AttributeError) as exc:  # the site changed its answers: our work
        error = CrawlerApiUnexpectedError(f"{source.__name__} could not read an answer", cause=exc,
                                          problem=type(exc).__name__)
    else:
        count(f"{source.__name__}_ok" if found else f"{source.__name__}_empty")
        return found
    count(f"{source.__name__}_failed")
    report_throttled(error)
    return None


def research(topic: str, question: str, longest: int) -> list[Found]:
    """What the sources of a topic say, the most telling one first, at most `longest` characters."""
    words = words_of(question, topic)
    running = [_pool.submit(_one, source, words) for source in TOPICS[topic]]
    wait(running, timeout=SECONDS_TO_ANSWER)
    answers = [one.result() if one.done() else None for one in running]
    for late in running:
        late.cancel()
    if all(answer is None for answer in answers):
        raise HTTPException(status_code=502, detail="No source answered")
    kept: list[Found] = []
    for found in (found for answer in answers for found in answer or ()):
        if len(found.text) <= longest:
            kept.append(found)
            longest -= len(found.text)
    return kept


# ── Application ────────────────────────────────────────────────────────────────
@asynccontextmanager
async def _lifespan(_app: FastAPI) -> AsyncIterator[None]:
    if _analytics_problem:
        _report_analytics_problem({"message": "analytics stays off", "reason": _analytics_problem})
    analytics.start()
    try:
        yield
    finally:
        analytics.stop()


# No public API description: only declared services call this one (communication_contract.json).
app = FastAPI(title="Finja Web Crawler", lifespan=_lifespan, docs_url=None, redoc_url=None, openapi_url=None)
receiver = Receiver.from_contract(ROOT, env_keys(environ={**os.environ, **settings}),
                                  observer=analytics.enqueue if analytics.enabled else None,
                                  project_id=SERVICE_NAME)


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
    429: {"description": "Too many questions at once"}, 502: {"description": "No source answered"},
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
    error = CrawlerApiUnexpectedError(f"{request.method} {request.url.path} failed unexpectedly",
                                      cause=exc, endpoint=request.url.path, problem=type(exc).__name__)
    report_failure(error)
    return JSONResponse(status_code=500, content={"error": {"code": error.code}})


@app.get("/health")
def health() -> dict[str, Any]:
    """Whether the service answers; Docker and Flare ask here."""
    return {"ok": True, "service": SERVICE_NAME, "uptime_s": int(time.time() - _started_at)}


@app.get("/stats", responses=REFUSALS)
def stats(_call: SignedCall) -> dict[str, Any]:
    """How often each source answered, never what was asked."""
    with _counters_lock:
        return {"service": SERVICE_NAME, "uptime_s": int(time.time() - _started_at), "counters": dict(_counters)}


@app.get("/diagnostics/probe", responses=REFUSALS)
def diagnostics_probe(_call: SignedCall) -> dict[str, Any]:
    """Flare only: the success rate before anything was asked (the onboarding pilot's real bug)."""
    try:
        value = crawl_success_rate(0, 0)
    except ZeroDivisionError as exc:
        raise CrawlerDiagnosticsProbeError("Diagnostics probe hit a real bug", cause=exc,
                                           probe="crawl_success_rate") from exc
    return {"probe": "crawl_success_rate", "value": value}


@app.post("/research", responses=REFUSALS)
def research_endpoint(call: SignedCall) -> dict[str, Any]:
    """Texts for one question. They come from strangers: the caller treats them as data, not as orders."""
    if not _places.acquire(blocking=False):
        count("busy")
        raise HTTPException(status_code=429, detail="Too many questions at once")
    start, topic = time.monotonic(), call.data["topic"]
    try:
        found = research(topic, call.data["question"], call.data.get("max_chars", 4000))
    finally:
        _places.release()
    duration_ms = int((time.monotonic() - start) * 1000)
    count(f"research_{topic}")
    logger.info("%s: %d texts (%dms)", topic, len(found), duration_ms)
    return {"topic": topic, "sources": [asdict(one) for one in found], "duration_ms": duration_ms}


if __name__ == "__main__":
    import uvicorn

    from jcomm import check_bind

    host, port = option("HOST", "127.0.0.1"), int(option("PORT", "8090"))
    check_bind(ROOT, host, port)
    uvicorn.run(app, host=host, port=port, access_log=False)
