"""
======================================================================
            Finja Instagram Reels – Browser Service
======================================================================

  Project: Finja - Twitch Interactivity Suite
  Module:  finja-instagram / browser_api
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 2.0.0

----------------------------------------------------------------------

  Copyright (c) 2026 J. Apps
  Licensed under the MIT License

----------------------------------------------------------------------
 Description:
----------------------------------------------------------------------
  One browser tab that a declared service may wake, move on and send to
  sleep. The same file serves finja-youtube and finja-instagram; what is
  special about a site stands in its Site (instagram_api.py).

  - It only watches: there is no way to like, follow, write or open an address.
  - Everything that touches the tab happens one after the other.
  - Nobody used the tab for ten minutes: it goes to sleep by itself.

 New in v2.0.0: First version (one core for both services, signed requests).
======================================================================
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import urlparse

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from playwright.async_api import Browser, Page, Playwright, async_playwright
from playwright.async_api import Error as PlaywrightError

from analytics_sender import AnalyticsConfig, AnalyticsSender
from core.exceptions import AnalyticsDeliveryError, AppError
from jcomm import Accepted, Receiver, Refusal, env_keys

CHROME_PORT = 9222
CHROME_ATTEMPTS = 20
WAKE_S = 4.0
NEXT_S = 3.0
IDLE_S = 600.0
logger = logging.getLogger("finja.browser")


@dataclass(frozen=True)
class Site:
    """What is special about one site."""

    service: str
    version: str
    host: str
    address: str
    read: Callable[[Page], Awaitable[dict[str, str]]]
    clear_the_way: Callable[[Page], Awaitable[None]]
    cookies_invalid: type[AppError]
    chrome_unreachable: type[AppError]
    unexpected: type[AppError]
    probe_failed: type[AppError]
    probe: Callable[[int, int], float]
    focus: tuple[int, int] | None = None


def belongs_to(host: str, name: str | None) -> bool:
    name = (name or "").lower().lstrip(".")
    return name == host or name.endswith("." + host)


def cookies_from(exported: str, host: str) -> list[dict[str, Any]]:
    """A browser's cookie export (JSON list in base64) as Playwright wants it, only those of the site."""
    raw = json.loads(base64.b64decode(exported, validate=True))
    if not isinstance(raw, list):
        raise ValueError("the export is no list")
    cookies = []
    for one in raw:
        if "partitionKey" in one or not belongs_to(host, one["domain"]):
            continue
        secure = bool(one.get("secure", False))
        cookie = {"name": one["name"], "value": one["value"], "domain": one["domain"], "path": one.get("path", "/"),
                  "secure": secure, "httpOnly": bool(one.get("httpOnly", False)),
                  "sameSite": {"lax": "Lax", "strict": "Strict"}.get(str(one.get("sameSite")).lower(),
                                                                    "None" if secure else "Lax")}
        if (one.get("expirationDate") or 0) > 0:
            cookie["expires"] = int(one["expirationDate"])
        cookies.append(cookie)
    return cookies


class Tab:
    """The one browser tab."""

    def __init__(self, site: Site) -> None:
        self.site = site
        self.lock = asyncio.Lock()
        self.used = time.monotonic()
        self._page: Page | None = None
        self._browser: Browser | None = None
        self._playwright: Playwright | None = None

    @property
    def connected(self) -> bool:
        return self._page is not None and self._browser is not None and self._browser.is_connected()

    @property
    def page(self) -> Page:
        if not self.connected or self._page is None:
            raise HTTPException(status_code=503, detail="Browser not connected")
        return self._page

    @property
    def awake(self) -> bool:
        return belongs_to(self.site.host, urlparse(self.page.url).hostname)

    async def connect(self) -> None:
        self._playwright = await async_playwright().start()
        for attempt in range(1, CHROME_ATTEMPTS + 1):
            try:
                self._browser = await self._playwright.chromium.connect_over_cdp(f"http://127.0.0.1:{CHROME_PORT}")
                break
            except (PlaywrightError, OSError):
                if attempt == CHROME_ATTEMPTS:
                    raise
                await asyncio.sleep(1)
        context = self._browser.contexts[0]
        self._page = context.pages[0] if context.pages else await context.new_page()

    async def log_in(self, cookies: list[dict[str, Any]]) -> None:
        await self.page.context.add_cookies(cookies)

    async def wake(self) -> None:
        self.used = time.monotonic()
        if self.awake:
            return
        await self.page.goto(self.site.address, wait_until="domcontentloaded")
        await asyncio.sleep(WAKE_S)
        await self.site.clear_the_way(self.page)
        if self.site.focus:
            await self.page.mouse.click(*self.site.focus)

    async def sleep(self) -> None:
        if self.page.url != "about:blank":
            await self.page.goto("about:blank")

    async def next(self) -> dict[str, Any]:
        """One video further, with a picture of it."""
        self.used = time.monotonic()
        await self.site.clear_the_way(self.page)
        before = self.page.url
        await self.page.keyboard.press("ArrowDown")
        await asyncio.sleep(NEXT_S)
        if not self.awake:  # wherever the site led to, the tab does not stay there
            await self.sleep()
            raise HTTPException(status_code=409, detail="The tab had left the site")
        picture = await self.page.screenshot(type="jpeg", quality=50)
        return {"url": self.page.url, "scrolled": self.page.url != before,
                "screenshot_b64": base64.b64encode(picture).decode("ascii")}

    async def sleep_when_idle(self) -> None:
        while True:
            await asyncio.sleep(30)
            async with self.lock:
                if self.connected and self.awake and time.monotonic() - self.used > IDLE_S:
                    logger.info("nobody watches any more, going to sleep")
                    await self.sleep()

    async def close(self) -> None:
        if self._browser is not None:
            await self._browser.close()
        if self._playwright is not None:
            await self._playwright.stop()


class Reports:
    """Errors: one line in the log and, when analytics is on, one event without any content."""

    def __init__(self, site: Site, root: Path) -> None:
        config, self._problem = AnalyticsConfig.from_environment(root, version=site.version)
        self.analytics = AnalyticsSender(config, root=root, on_failure=self._undelivered)

    def _undelivered(self, problem: dict[str, Any]) -> None:
        error = AnalyticsDeliveryError(str(problem.get("message") or "analytics delivery failed"),
                                       reason=problem.get("reason"), retry=problem.get("retry"))
        logger.warning("%s %s context=%s", error.code, error, error.context)

    def start(self) -> None:
        if self._problem:
            self._undelivered({"message": "analytics stays off", "reason": self._problem})
        self.analytics.start()

    def report(self, error: AppError) -> None:
        logger.error("%s %s context=%s", error.code, error, error.context)
        self.analytics.record_exception(error)


async def signed_call(request: Request) -> Accepted:
    """Who calls; anything unsigned is refused, and no action takes a body."""
    body = b""
    async for chunk in request.stream():
        body += chunk
        if body:
            raise Refusal("too-large")
    query = request.url.query
    return request.app.state.receiver.check(request.method, request.url.path + (f"?{query}" if query else ""),
                                            request.headers, body)


SignedCall = Annotated[Accepted, Depends(signed_call)]
REFUSALS: dict[int | str, dict[str, Any]] = {
    401: {"description": "Signature required"}, 403: {"description": "Caller refused"},
    409: {"description": "The browser sleeps"}, 503: {"description": "Browser not connected"},
}


async def _log_in(tab: Tab, reports: Reports, exported: str) -> None:
    """Without usable cookies the service runs on without a login: a person has to export them again."""
    if not exported:
        logger.info("no cookies, watching without a login")
        return
    try:
        await tab.log_in(cookies_from(exported, tab.site.host))
    except (ValueError, KeyError, TypeError, AttributeError, PlaywrightError) as exc:
        try:
            raise tab.site.cookies_invalid(
                "The login cookies are not configured correctly: the export could not be read", problem=type(exc).__name__) from None
        except AppError as error:
            reports.report(error)


def make_app(site: Site, root: Path) -> FastAPI:
    tab, reports = Tab(site), Reports(site, root)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        reports.start()
        try:
            await tab.connect()
        except (PlaywrightError, OSError) as exc:
            error = site.chrome_unreachable("Chrome did not answer", cause=exc, port=CHROME_PORT)
            reports.report(error)
            reports.analytics.flush_once()  # the service is about to stop: send now
            reports.analytics.stop()
            raise error from exc
        await _log_in(tab, reports, os.environ.get("COOKIES_B64", ""))
        watcher = asyncio.create_task(tab.sleep_when_idle())
        try:
            yield
        finally:
            watcher.cancel()
            await asyncio.gather(watcher, return_exceptions=True)
            await tab.close()
            reports.analytics.stop()

    app = FastAPI(title=site.service, lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.tab, app.state.reports = tab, reports
    app.state.receiver = Receiver.from_contract(
        root, env_keys(), observer=reports.analytics.enqueue if reports.analytics.enabled else None,
        project_id=site.service)

    @app.exception_handler(Refusal)
    async def refused(_request: Request, exc: Refusal) -> JSONResponse:
        return JSONResponse(status_code=exc.status, content=exc.to_dict())

    @app.exception_handler(AppError)
    async def structured_error(_request: Request, exc: AppError) -> JSONResponse:
        reports.report(exc)
        return JSONResponse(status_code=500, content={"error": {"code": exc.code}})

    @app.exception_handler(Exception)
    async def unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        error = site.unexpected(f"{request.method} {request.url.path} failed unexpectedly", cause=exc,
                                endpoint=request.url.path, problem=type(exc).__name__)
        reports.report(error)
        return JSONResponse(status_code=500, content={"error": {"code": error.code}})

    @app.get("/health")
    async def health() -> JSONResponse:
        """503 as soon as the browser is gone, so that Docker notices it."""
        return JSONResponse({"ok": tab.connected, "service": site.service}, status_code=200 if tab.connected else 503)

    @app.get("/status", responses=REFUSALS)
    async def status(_call: SignedCall) -> dict[str, Any]:
        return {"awake": tab.awake, "url": tab.page.url}

    @app.post("/wakeup", responses=REFUSALS)
    async def wakeup(_call: SignedCall) -> dict[str, Any]:
        """Opens the site. Only from now on it sees the account online."""
        async with tab.lock:
            await tab.wake()
            return {"awake": tab.awake, "url": tab.page.url}

    @app.post("/scroll", responses=REFUSALS)
    async def scroll(_call: SignedCall) -> dict[str, Any]:
        """The next video: address, title, channel and a picture. All of it comes from strangers."""
        async with tab.lock:
            if not tab.awake:
                raise HTTPException(status_code=409, detail="The browser sleeps, wake it first")
            seen = await tab.next()
            try:
                about = await site.read(tab.page)
            except (PlaywrightError, AttributeError, TypeError) as exc:  # the site looks different now: our work
                reports.report(site.unexpected("The page could not be read", cause=exc, problem=type(exc).__name__))
                about = {}
            return {**seen, "title": str(about.get("title") or "")[:300], "channel": str(about.get("channel") or "")[:100]}

    @app.post("/sleep", responses=REFUSALS)
    async def sleep(_call: SignedCall) -> dict[str, Any]:
        async with tab.lock:
            await tab.sleep()
            return {"awake": tab.awake}

    @app.get("/diagnostics/probe", responses=REFUSALS)
    async def diagnostics_probe(_call: SignedCall) -> dict[str, Any]:
        """Flare only: the share before anything was seen (the onboarding pilot's real bug)."""
        name = site.probe.__name__
        try:
            return {"probe": name, "value": site.probe(0, 0)}
        except ZeroDivisionError as exc:
            raise site.probe_failed("Diagnostics probe hit a real bug", cause=exc, probe=name) from exc

    return app
