"""
======================================================================
            Finja Photos – Service
======================================================================

  Project: Finja - Twitch Interactivity Suite
  Module:  finja-photos / photos_api
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 1.1.0

----------------------------------------------------------------------

  Copyright (c) 2026 J. Apps
  Licensed under the MIT License

----------------------------------------------------------------------
 Description:
----------------------------------------------------------------------
  The only way from Finja to the owner's photo library (Immich).

  Main Responsibilities:
  - POST /search finds photos and says only their number, day, place and kind.
  - GET /photos/{id}/{size} passes a small copy on, never an original.
  - /albums lists, makes, fills and renames albums. Nobody can delete one here.
  - /trips finds trips among the photos that are in no album yet.
  - Only declared services may ask (signed requests, jcomm).
  - Nothing is kept on a disk: no photo, no word of a search, no name of an
    album, not even in the log.

 New in v1.1.0:
  - Albums and trips.
======================================================================
"""

from __future__ import annotations

import logging
import os
import threading
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from typing import Annotated, Any

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response

from analytics_sender import AnalyticsConfig, AnalyticsSender
from core.exceptions import AnalyticsDeliveryError, AppError, PhotoLibraryError, PhotosApiUnexpectedError
from core.settings import option, settings
from immich import Library
from jcomm import Accepted, Receiver, Refusal, env_keys

SERVICE_NAME = "finja-photos"
ROOT = Path(__file__).resolve().parent
MOST_SEARCHES_AT_ONCE = 3
MAX_BODY_BYTES = 65536  # a thousand photos for an album. The contract says for every action how much it may be

logging.basicConfig(level=getattr(logging, option("LOG_LEVEL", "INFO").upper(), logging.INFO),
                    format="%(asctime)s %(levelname)s [%(name)s] %(message)s")
for talkative in ("urllib3", "requests"):  # they would write whole addresses, and so the names of people
    logging.getLogger(talkative).setLevel(logging.CRITICAL)
logger = logging.getLogger("finja.photos")


def _report_analytics_problem(problem: dict[str, Any]) -> None:
    error = AnalyticsDeliveryError(str(problem.get("message") or "analytics delivery failed"),
                                   reason=problem.get("reason"), retry=problem.get("retry"))
    logger.warning("%s %s context=%s", error.code, error, error.context)


_analytics_config, _analytics_problem = AnalyticsConfig.from_environment(ROOT, settings, version="1.1.0")
analytics = AnalyticsSender(_analytics_config, root=ROOT, on_failure=_report_analytics_problem)


def report_failure(error: AppError) -> None:
    """One structured log line and, unless the code is log-only, one error.occurrence event."""
    logger.error("%s %s context=%s", error.code, error, error.context)
    analytics.record_exception(error)  # skips FINJA-545 (to_inbox=False)


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    if _analytics_problem:
        _report_analytics_problem({"message": "analytics stays off", "reason": _analytics_problem})
    app.state.library = Library(option("IMMICH_URL"), option("IMMICH_KEY"))
    analytics.start()
    try:
        yield
    finally:
        analytics.stop()


# No public API description: only declared services call this one (communication_contract.json).
app = FastAPI(title="Finja Photos", lifespan=_lifespan, docs_url=None, redoc_url=None, openapi_url=None)
receiver = Receiver.from_contract(ROOT, env_keys(environ={**os.environ, **settings}),
                                  observer=analytics.enqueue if analytics.enabled else None,
                                  project_id=SERVICE_NAME)
_searches = threading.BoundedSemaphore(MOST_SEARCHES_AT_ONCE)
_started_at = time.time()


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
    404: {"description": "No such photo, album or trip"}, 429: {"description": "Too many searches at once"},
    502: {"description": "Immich did not answer"},
}


@app.exception_handler(Refusal)
async def _refused(_request: Request, exc: Refusal) -> JSONResponse:
    return JSONResponse(status_code=exc.status, content=exc.to_dict())


@app.exception_handler(AppError)
async def _structured_error(_request: Request, exc: AppError) -> JSONResponse:
    report_failure(exc)
    return JSONResponse(status_code=502 if isinstance(exc, PhotoLibraryError) else 500, content={"error": {"code": exc.code}})


@app.exception_handler(Exception)
async def _unexpected_error(request: Request, exc: Exception) -> JSONResponse:
    """Anything an endpoint did not expect is reported once with its cause, then answered with 500."""
    path = getattr(request.scope.get("route"), "path", "")  # without the number of a photo
    error = PhotosApiUnexpectedError(f"{request.method} {path} failed unexpectedly", cause=exc, endpoint=path, problem=type(exc).__name__)
    report_failure(error)
    return JSONResponse(status_code=500, content={"error": {"code": error.code}})


@app.get("/health")
def health() -> dict[str, Any]:
    """Whether the service answers; Docker asks here."""
    return {"ok": True, "service": SERVICE_NAME, "uptime_s": int(time.time() - _started_at)}


def check_days(wish: dict[str, Any]) -> None:
    """The schema knows how a day is written, but not that there is no 31st of February."""
    for name in ("since", "until"):
        try:
            date.fromisoformat(wish.get(name, "2000-01-01"))
        except ValueError:
            raise Refusal("schema", f"$.{name}: no such day") from None


def one_of_few(work: Callable[..., Any], *asked: Any) -> Any:
    """What keeps Immich busy for a while."""
    if not _searches.acquire(blocking=False):
        raise HTTPException(status_code=429, detail="Too many searches at once")
    try:
        return work(*asked)
    finally:
        _searches.release()


@app.post("/search", responses=REFUSALS)
def search(call: SignedCall, request: Request) -> dict[str, Any]:
    check_days(call.data)
    start = time.monotonic()
    found = one_of_few(request.app.state.library.search, call.data)
    logger.info("search: %d photos (%dms)", len(found["photos"]), int((time.monotonic() - start) * 1000))
    return found


def there(found: Any) -> Any:
    if found is None:
        raise HTTPException(status_code=404, detail="No such thing")
    return found


@app.get("/albums", responses=REFUSALS)
def albums(_call: SignedCall, request: Request) -> dict[str, Any]:
    return {"albums": request.app.state.library.albums()}


@app.get("/albums/{album}", responses=REFUSALS)
def album(call: SignedCall, request: Request) -> dict[str, Any]:
    return there(request.app.state.library.album(call.params["id"]))


@app.post("/albums", responses=REFUSALS)
def new_album(call: SignedCall, request: Request) -> dict[str, Any]:
    made = request.app.state.library.new_album(call.data["name"], call.data["photos"])
    logger.info("new album: %d photos", len(made["added"]))
    return made


@app.post("/albums/{album}", responses=REFUSALS)
def change_album(call: SignedCall, request: Request) -> dict[str, Any]:
    done = there(request.app.state.library.change_album(call.params["id"], call.data))
    logger.info("album changed: %d photos in, %d out", len(done["added"]), len(done["removed"]))
    return done


@app.get("/trips", responses=REFUSALS)
def trips(_call: SignedCall, request: Request) -> dict[str, Any]:
    start = time.monotonic()
    found = one_of_few(request.app.state.library.trips)
    logger.info("trips: %d (%dms)", len(found["trips"]) + found["more"], int((time.monotonic() - start) * 1000))
    return found


@app.get("/trips/{since}/{until}", responses=REFUSALS)
def trip(call: SignedCall, request: Request) -> dict[str, Any]:
    return {"photos": there(one_of_few(request.app.state.library.trip, call.params["since"], call.params["until"]))}


@app.get("/photos/{photo}/{size}", responses=REFUSALS)
def picture(call: SignedCall, request: Request) -> Response:
    found = request.app.state.library.picture(call.params["id"], call.params["size"])
    there(found)
    return Response(found[0], media_type=found[1], headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})


if __name__ == "__main__":
    import uvicorn

    from jcomm import check_bind

    host, port = option("HOST", "127.0.0.1"), int(option("PORT", "8092"))
    check_bind(ROOT, host, port)
    uvicorn.run(app, host=host, port=port, access_log=False)
