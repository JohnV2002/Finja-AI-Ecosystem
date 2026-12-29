"""
======================================================================
            Finja YouTube Shorts – Site
======================================================================

  Project: Finja - Twitch Interactivity Suite
  Module:  finja-youtube / youtube_api
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 2.0.0

----------------------------------------------------------------------

  Copyright (c) 2026 J. Apps
  Licensed under the MIT License

----------------------------------------------------------------------
 Description:
----------------------------------------------------------------------
  What is special about YouTube Shorts: its address and how to read title
  and channel. The service itself is browser_api.py.

 New in v2.0.0: Only watching (no /like, no autopilot), signed requests,
   sleeps until it is woken; /ip is gone.
======================================================================
"""

from __future__ import annotations

import logging
from pathlib import Path

from playwright.async_api import Page

from browser_api import Site, make_app
from core.exceptions import (
    YouTubeApiUnexpectedError,
    YouTubeChromeUnreachableError,
    YouTubeCookiesInvalidError,
    YouTubeDiagnosticsProbeError,
)
from shorts_stats import like_share

READ = """() => {
    const first = (names) => {
        for (const name of names) {
            const text = document.querySelector(name)?.textContent.trim();
            if (text) return text;
        }
        return '';
    };
    const title = first([
        'yt-formatted-string.ytShortsVideoTitleViewModelShortsVideoTitle',
        '.reel-video-in-sequence[is-active] .metadata-title',
        'h2.title yt-formatted-string',
        '#video-title',
        'span.ytShortsVideoTitleViewModelShortsVideoTitle',
    ]);
    const channel = first(['a[href*="/@"]', '#channel-name a', '.ytReelChannelBarViewModelChannelName a']);
    const handle = document.querySelector('a[href*="/@"]')?.href.match(/@([^/]+)/);
    return { title, channel: channel || (handle ? '@' + handle[1] : '') };
}"""


async def read(page: Page) -> dict[str, str]:
    return await page.evaluate(READ)


async def clear_the_way(_page: Page) -> None:
    """Shorts need no click before the arrow key works."""


logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s [%(name)s] %(message)s")
SITE = Site(service="finja-youtube", version="2.0.0", host="youtube.com", address="https://www.youtube.com/shorts",
            read=read, clear_the_way=clear_the_way, cookies_invalid=YouTubeCookiesInvalidError,
            chrome_unreachable=YouTubeChromeUnreachableError, unexpected=YouTubeApiUnexpectedError,
            probe_failed=YouTubeDiagnosticsProbeError, probe=like_share)
app = make_app(SITE, Path(__file__).resolve().parent)
