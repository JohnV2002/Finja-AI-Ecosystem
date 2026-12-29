"""
======================================================================
            Finja Web Crawler – Sources
======================================================================

  Project: Finja - Twitch Interactivity Suite
  Module:  finja-web-crawler / sources
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 3.0.0

----------------------------------------------------------------------

  Copyright (c) 2026 J. Apps
  Licensed under the MIT License

----------------------------------------------------------------------
 Description:
----------------------------------------------------------------------
  The places the crawler may ask, one function each. All of them offer an
  interface for programs and answer through Tor.

  - Only the addresses in here are asked, never one out of a question or an
    answer, and redirects are not followed.
  - ask() is the only way out, and it leads through Tor. Without Tor there is
    no answer, never a direct connection.
  - A question never reaches a log or the text of an error.
  - A site that says "too many requests" is left alone for a while.

 New in v3.0.0: First version (replaces the DuckDuckGo/Google scraper and
   the page reader: search engines answer Tor only with a captcha).
======================================================================
"""

from __future__ import annotations

import html
import json
import re
import time
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import requests
from bs4 import BeautifulSoup

from core.exceptions import SearchBackendError
from core.settings import option

TOR = "socks5h://tor:9050"  # the "h" lets Tor resolve the names, too
USER_AGENT = option("CRAWLER_USER_AGENT", "Mozilla/5.0 (compatible; ResearchBot/3.0)")
CONNECT_AND_READ_S = (4, 5)
LONGEST_REQUEST_S = 7.0
MAX_BYTES = 1024 * 1024
TEXT_CHARS = 1800
PER_SOURCE = 3
REST_S = 60.0

CC_BY_SA = "CC BY-SA"
OFFICIAL = "official text, no copyright (§ 5 UrhG)"
ODBL = "ODbL 1.0"


@dataclass(frozen=True)
class Found:
    """One piece of text with its place, so that a reader can check it."""

    title: str
    url: str
    site: str
    license: str
    text: str


_resting: dict[str, float] = {}  # site → until when it is left alone


def ask(url: str, params: dict[str, Any] | None = None) -> bytes:
    """One GET through Tor, empty when the page does not exist.

    Any trouble becomes FINJA-531 that names the site, never the question.
    """
    site = url.split("/")[2]
    if time.monotonic() < _resting.get(site, 0.0):
        raise SearchBackendError(f"{site} asked for a pause", backend=site)
    end = time.monotonic() + LONGEST_REQUEST_S
    try:
        with requests.Session() as session:
            session.trust_env = False
            with session.get(url, params=params, headers={"User-Agent": USER_AGENT, "Accept-Language": "de,en;q=0.7"},
                             proxies={"http": TOR, "https": TOR}, timeout=CONNECT_AND_READ_S, stream=True,
                             allow_redirects=False) as response:
                if response.status_code == 404:
                    return b""
                if response.status_code == 429:
                    _resting[site] = time.monotonic() + REST_S
                if response.status_code != 200:
                    raise SearchBackendError(f"{site} answered with {response.status_code}", backend=site,
                                             status_code=response.status_code)
                body = b""
                for chunk in response.iter_content(16_384):
                    body += chunk
                    if len(body) > MAX_BYTES or time.monotonic() > end:
                        raise SearchBackendError(f"{site} sent too much or too slowly", backend=site)
                return body
    except requests.RequestException as exc:  # its text holds the whole address with the question
        raise SearchBackendError(f"{site} did not answer", backend=site, problem=type(exc).__name__) from None


def ask_json(url: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    try:
        answer = json.loads(ask(url, params) or b"{}")
    except ValueError:
        raise SearchBackendError(f"{url.split('/')[2]} sent no JSON", backend=url.split("/")[2]) from None
    return answer if isinstance(answer, dict) else {}


def tidy(text: Any, longest: int = TEXT_CHARS) -> str:
    """Plain words in single lines: no control or hidden characters, cut at a word."""
    plain = "".join(char if unicodedata.category(char)[0] != "C" else " " if char.isspace() else ""
                    for char in str(text or ""))
    plain = " ".join(plain.split())
    return plain if len(plain) <= longest else plain[:longest].rsplit(" ", 1)[0] + " …"


def without_tags(markup: str) -> str:
    return BeautifulSoup(markup, "html.parser").get_text(" ")


def shorter(words: str) -> list[str]:
    """The words, then only the first two: every source wants all words to match."""
    parts = words.split()
    return [words, " ".join(parts[:2])] if len(parts) > 2 else [words]


def fits(words: str, found: Found) -> bool:
    """Whether at least half of the words really stand in a text. A search also finds strange things."""
    wanted = [word[:5] for word in re.findall(r"\w{3,}", words.casefold())]
    text = f"{found.title} {found.text}".casefold()
    return 2 * sum(word in text for word in wanted) >= len(wanted)


# ── Wikipedia ──────────────────────────────────────────────────────────────────
GERMAN = re.compile(r"[äöüß]|\b(?:der|die|das|den|dem|des|ein|eine|und|oder|von|im|am|für|mit|was|ist|wie|wer|wann|"
                    r"warum|krieg|gesetz)\b", re.IGNORECASE)


def _wikipedia(language: str, words: str) -> list[Found]:
    answer = ask_json(f"https://{language}.wikipedia.org/w/api.php", {
        "action": "query", "format": "json", "formatversion": 2, "generator": "search", "gsrsearch": words,
        "gsrlimit": PER_SOURCE, "prop": "extracts|info", "inprop": "url", "exintro": 1, "explaintext": 1,
        "exlimit": PER_SOURCE})
    pages = sorted(answer.get("query", {}).get("pages", []), key=lambda page: page.get("index", 99))
    found = [Found(tidy(page["title"], 200), page["fullurl"], f"Wikipedia ({language})", CC_BY_SA,
                   tidy(page["extract"])) for page in pages if page.get("extract") and page.get("fullurl")]
    return [one for one in found if fits(words, one)]


def wikipedia(words: str) -> list[Found]:
    """In the language of the question first, one request after the other, because Wikipedia counts them."""
    if BARCODE.search(words):  # no article is called like that
        return []
    first, second = ("de", "en") if GERMAN.search(words) else ("en", "de")
    for language, attempt in ((first, words), (second, words), (first, shorter(words)[-1])):
        found = _wikipedia(language, attempt)
        if found:
            return found
    return []


# ── German law ─────────────────────────────────────────────────────────────────
SECTION = re.compile(r"(?:§+|\bArt(?:ikel|\.)?|\bParagraph)\s*(\d{1,4}[a-z]?)\b", re.IGNORECASE)
LAW = re.compile(r"\b(?:SGB\s+(?:[IVX]{1,4}|\d{1,2})|[A-Z][A-Za-z]{0,8}[A-Z])\b")
ROMAN = {"I": 1, "II": 2, "III": 3, "IV": 4, "V": 5, "VI": 6, "VII": 7, "VIII": 8, "IX": 9, "X": 10, "XI": 11,
         "XII": 12, "XIV": 14}
# Laws whose address carries the year of their last new version.
DATED = {"stvo": "stvo_2013", "stvzo": "stvzo_2012", "ao": "ao_1977", "owig": "owig_1968", "tkg": "tkg_2021",
         "bdsg": "bdsg_2018", "waffg": "waffg_2002", "btmg": "btmg_1981", "ustg": "ustg_1980",
         "muschg": "muschg_2018", "pangv": "pangv_2022"}
COUNTRY = {"germany", "german", "deutschland", "deutsches", "deutsche"}
LAWS = "https://www.gesetze-im-internet.de"
COURTS = "https://testphase.rechtsinformationen.bund.de"


def _law_folder(name: str) -> str:
    book, _, number = name.partition(" ")
    if number:
        return f"sgb_{ROMAN.get(number.strip(), number.strip())}"
    return DATED.get(book.lower(), book.lower())


def law_section(words: str) -> list[Found]:
    """The words of the law itself, when a section and a law are named ("§ 573c BGB")."""
    section, law = SECTION.search(words), LAW.search(words)
    if not section or not law:
        return []
    folder = _law_folder(law.group())
    page = f"{LAWS}/{folder}/{'art_' if folder == 'gg' else '__'}{section.group(1).lower()}.html"
    soup = BeautifulSoup(ask(page), "html.parser")
    text = " ".join(part.get_text(" ") for part in soup.select("div.jurAbsatz"))
    heading = " ".join(part.get_text(" ") for part in soup.select(".jnheader .jnenbez, .jnheader .jnentitel"))
    title = f"{law.group()} {heading or section.group()}"
    return [Found(tidy(title, 200), page, "Gesetze im Internet", OFFICIAL, tidy(text))] if text.strip() else []


def law_search(words: str) -> list[Found]:
    """Laws and decisions of the federal courts that hold the words."""
    words = " ".join(word for word in words.split() if word.lower() not in COUNTRY) or words
    for attempt in shorter(words):
        found = []
        for member in ask_json(f"{COURTS}/v1/document", {"searchTerm": attempt, "size": PER_SOURCE}).get("member", []):
            item = member.get("item") or {}
            pages = [part.get("contentUrl", "") for part in item.get("encoding") or []
                     if part.get("encodingFormat") == "text/html"]
            text = " … ".join(html.unescape(re.sub(r"</?mark>", "", match.get("text") or ""))
                              for match in member.get("textMatches") or [])
            if text.strip() and pages and pages[0].startswith("/v1/"):
                name = item.get("headline") or item.get("name")
                found.append(Found(tidy(name, 200), COURTS + pages[0], "Rechtsinformationen des Bundes", OFFICIAL,
                                   tidy(text)))
        found = [one for one in found if fits(attempt, one)]
        if found:
            return found
    return []


# ── Cars ───────────────────────────────────────────────────────────────────────
FAULT_CODE = re.compile(r"\b[PBCU][0-3][0-9A-F]{3}\b", re.IGNORECASE)
STACK = "https://api.stackexchange.com/2.3"


def car_questions(words: str) -> list[Found]:
    """Answered questions about cars; a fault code is searched alone, because it says the most."""
    code = FAULT_CODE.search(words)
    for attempt in [code.group().upper()] if code else shorter(words):
        hits = ask_json(f"{STACK}/search/excerpts", {"site": "mechanics", "q": attempt, "pagesize": 10,
                                                     "order": "desc", "sort": "relevance"}).get("items", [])
        titles = {int(hit["question_id"]): hit["title"] for hit in hits}
        if titles:
            break
    else:
        return []
    numbers = ";".join(str(number) for number in list(titles)[:5])
    answers = ask_json(f"{STACK}/questions/{numbers}/answers", {"site": "mechanics", "order": "desc", "sort": "votes",
                                                               "pagesize": 20, "filter": "withbody"}).get("items", [])
    best: dict[int, dict[str, Any]] = {}
    for answer in answers:
        best.setdefault(int(answer["question_id"]), answer)
    return [Found(tidy(html.unescape(titles[number]), 200), f"https://mechanics.stackexchange.com/a/{answer['answer_id']}",
                  "Motor Vehicle Maintenance & Repair", CC_BY_SA, tidy(without_tags(answer["body"])))
            for number, answer in best.items() if number in titles][:PER_SOURCE]


# ── Food ───────────────────────────────────────────────────────────────────────
BARCODE = re.compile(r"\b\d{8,14}\b")
FOOD_FIELDS = "code,product_name,brands,quantity,nutriments,ingredients_text,ingredients_text_de"
PER_100_G = {"energy-kcal": "kcal", "fat": "g fat", "saturated-fat": "g saturated fat", "carbohydrates": "g carbohydrates",
             "sugars": "g sugars", "fiber": "g fiber", "proteins": "g protein", "salt": "g salt"}


def _food(product: dict[str, Any]) -> Found | None:
    values = product.get("nutriments") or {}
    table = [f"{values[f'{name}_100g']:g} {unit}" for name, unit in PER_100_G.items()
             if isinstance(values.get(f"{name}_100g"), (int, float))]
    ingredients = product.get("ingredients_text_de") or product.get("ingredients_text")
    parts = [f"per 100 g/ml: {', '.join(table)}." if table else "", f"Ingredients: {ingredients}" if ingredients else ""]
    code = str(product.get("code") or "")
    if not any(parts) or not code.isdigit():
        return None
    title = f"{product.get('product_name') or 'Product'} {product.get('quantity') or ''}"
    return Found(tidy(title, 200), f"https://world.openfoodfacts.org/product/{code}", "Open Food Facts", ODBL,
                 tidy(" ".join(parts)))


def food(words: str) -> list[Found]:
    """What is in a product, by its barcode or its name."""
    barcode = BARCODE.search(words)
    if barcode:
        answer = ask_json(f"https://world.openfoodfacts.org/api/v2/product/{barcode.group()}.json",
                          {"fields": FOOD_FIELDS})
        products = [answer.get("product") or {}]
    else:
        products = ask_json("https://search.openfoodfacts.org/search",
                            {"q": words, "page_size": PER_SOURCE, "fields": FOOD_FIELDS}).get("hits", [])
    return [found for found in map(_food, products) if found]


Source = Callable[[str], list[Found]]
# The names are those of Finja's experts. The first source says the most, so its text comes first.
TOPICS: dict[str, tuple[Source, ...]] = {
    "general": (wikipedia,),
    "history": (wikipedia,),
    "law_research": (law_section, law_search, wikipedia),
    "mechanic": (car_questions, wikipedia),
    "nutrition": (food, wikipedia),
}
# The experts end their question with these words. No source knows them, and every word has to match.
ENDINGS = {
    "history": {"history", "sources", "timeline"},
    "law_research": {"official", "law", "source"},
    "mechanic": {"mechanic", "symptoms", "repair", "manual"},
    "nutrition": {"nutrition", "ingredients", "calories"},
}


def words_of(question: str, topic: str) -> str:
    """The question in one line, without the experts' fixed ending."""
    parts = tidy(question, 200).split()
    while len(parts) > 1 and parts[-1].lower() in ENDINGS.get(topic, ()):
        parts.pop()
    return " ".join(parts)
