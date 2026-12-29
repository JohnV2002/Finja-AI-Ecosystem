"""
======================================================================
            Finja Instagram Reels – Site
======================================================================

  Project: Finja - Twitch Interactivity Suite
  Module:  finja-instagram / instagram_api
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 2.0.0

----------------------------------------------------------------------

  Copyright (c) 2026 J. Apps
  Licensed under the MIT License

----------------------------------------------------------------------
 Description:
----------------------------------------------------------------------
  What is special about Instagram Reels: its address, the windows that
  stand in the way and how to read the channel. The service itself is
  browser_api.py.

 New in v2.0.0: Only watching (no /like, no autopilot), signed requests,
   goes back to sleep by itself.
======================================================================
"""

from __future__ import annotations

import logging
from pathlib import Path

from playwright.async_api import Page

from browser_api import Site, make_app
from core.exceptions import (
    InstagramApiUnexpectedError,
    InstagramChromeUnreachableError,
    InstagramCookiesInvalidError,
    InstagramDiagnosticsProbeError,
)
from reel_stats import like_rate

# Login reminders, the cookie banner (only the necessary ones) and "get the app".
NO_THANKS = ("Nicht jetzt", "Not Now", "Not now", "Alle ablehnen", "Decline optional cookies", "Decline", "Jetzt nicht",
             "Cancel")
# The lowest visible one belongs to the current Reel, those above to the ones before.
READ = """() => {
    let best = null;
    let lowest = -9999;
    for (const link of document.querySelectorAll('a[aria-label^="Reels von"], a[aria-label^="Reels by"]')) {
        const place = link.getBoundingClientRect();
        if (place.top >= -50 && place.top <= window.innerHeight && place.width > 0 && place.top > lowest) {
            lowest = place.top;
            best = link;
        }
    }
    const label = best?.getAttribute('aria-label')?.match(/Reels (?:von|by) (.+)/);
    return { title: '', channel: best?.querySelector('span')?.textContent.trim() || (label ? label[1] : '') };
}"""


async def read(page: Page) -> dict[str, str]:
    return await page.evaluate(READ)


async def clear_the_way(page: Page) -> None:
    """Says no to whatever covers the page; then the arrow key reaches the Reels."""
    for words in NO_THANKS:
        button = page.get_by_role("button", name=words, exact=True).first
        if await button.is_visible():
            await button.click()


logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s [%(name)s] %(message)s")
SITE = Site(service="finja-instagram", version="2.0.0", host="instagram.com", address="https://www.instagram.com/reels/",
            read=read, clear_the_way=clear_the_way, cookies_invalid=InstagramCookiesInvalidError,
            chrome_unreachable=InstagramChromeUnreachableError, unexpected=InstagramApiUnexpectedError,
            probe_failed=InstagramDiagnosticsProbeError, probe=like_rate, focus=(500, 400))
app = make_app(SITE, Path(__file__).resolve().parent)
