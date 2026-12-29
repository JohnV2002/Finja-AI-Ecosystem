"""
Project: Finja - Twitch Interactivity Suite
Module: finja-web-crawler / test_sources.py
Author: J. Apps (JohnV2002 / Sodakiller1)
Version: 3.0.0
Description: The sources without any network: only through Tor, only known sites, no question in an error.
New in v3.0.0: First version.
Copyright (c) 2026 J. Apps - Licensed under the MIT License.
"""
import json

import pytest
import requests

import sources
from core.exceptions import SearchBackendError

QUESTION = "Geheimnis von Tante Erna"


class Page:
    """What requests hands back for a streamed answer."""

    def __init__(self, body=b"{}", status=200):
        self.status_code = status
        self.body = body if isinstance(body, bytes) else json.dumps(body).encode()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return None

    def iter_content(self, size):
        yield from (self.body[start:start + size] for start in range(0, len(self.body), size))


@pytest.fixture(autouse=True)
def web(monkeypatch):
    """Every request ends up in `asked`; the answers come from `answers`, by a part of the address."""
    asked, answers = [], {}

    def get(session, url, **options):
        asked.append({"url": url, "trust_env": session.trust_env, **options})
        answer = next((found for part, found in answers.items() if part in url), Page())
        if isinstance(answer, list):
            answer = answer.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(requests.Session, "get", get)
    monkeypatch.setattr(sources, "_resting", {})
    return asked, answers


def article(title, text, index=1):
    return {"title": title, "extract": text, "index": index, "fullurl": f"https://de.wikipedia.org/wiki/{index}"}


# ── The way out ────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("topic", sources.TOPICS)
@pytest.mark.parametrize("question", ["§ 573c BGB Kündigung", "P0420 http://127.0.0.1/ @evil.example", "4008400401621"])
def test_every_request_goes_through_tor_to_a_known_site(web, topic, question):
    asked, answers = web
    answers["search/excerpts"] = Page({"items": [{"question_id": 7, "title": "x"}]})
    for source in sources.TOPICS[topic]:
        source(question)
    assert asked or topic in {"general", "history"}
    for request in asked:
        assert request["proxies"] == {"http": "socks5h://tor:9050", "https": "socks5h://tor:9050"}
        assert request["trust_env"] is False
        assert request["allow_redirects"] is False
        assert request["url"].split("/")[2] in {
            "de.wikipedia.org", "en.wikipedia.org", "www.gesetze-im-internet.de", "testphase.rechtsinformationen.bund.de",
            "api.stackexchange.com", "world.openfoodfacts.org", "search.openfoodfacts.org"}
        assert request["url"].startswith("https://")


def test_without_tor_there_is_no_second_way(web):
    asked, answers = web
    answers["wikipedia"] = requests.exceptions.ProxyError("tor is gone")
    with pytest.raises(SearchBackendError):
        sources.wikipedia(QUESTION)
    assert len(asked) == 1


@pytest.mark.parametrize("trouble", [
    requests.ConnectionError(f"GET /w/api.php?gsrsearch={QUESTION} failed"), Page(status=503), Page(b"<html>"),
    Page(b"x" * (sources.MAX_BYTES + 1))])
def test_an_error_names_the_site_but_never_the_question(web, trouble):
    web[1]["wikipedia"] = trouble
    with pytest.raises(SearchBackendError) as caught:
        sources.wikipedia(QUESTION)
    error = caught.value
    assert error.code == "FINJA-531"
    assert error.context["backend"] == "de.wikipedia.org"
    assert "Erna" not in f"{error} {error.context} {error.for_dashboard()}"
    assert error.__cause__ is None


def test_a_site_that_asks_for_a_pause_gets_one(web, monkeypatch):
    asked, answers = web
    answers["de.wikipedia"] = Page(status=429)
    for _ in range(3):
        with pytest.raises(SearchBackendError):
            sources.wikipedia(QUESTION)
    assert len(asked) == 1
    now = sources.time.monotonic()
    monkeypatch.setattr(sources.time, "monotonic", lambda: now + sources.REST_S + 1)
    with pytest.raises(SearchBackendError):
        sources.wikipedia(QUESTION)
    assert len(asked) == 2


# ── Words ──────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize(("topic", "question", "words"), [
    ("history", "Peace of Westphalia history sources timeline", "Peace of Westphalia"),
    ("history", "history of law history sources timeline", "history of law"),
    ("nutrition", "Nutella nutrition ingredients calories", "Nutella"),
    ("mechanic", "manual", "manual"),
    ("general", "history sources timeline", "history sources timeline"),
    ("general", "zwei\nZeilen \u200b und\x00 mehr", "zwei Zeilen und mehr")])
def test_the_experts_fixed_ending_is_left_out(topic, question, words):
    assert sources.words_of(question, topic) == words


def test_a_text_is_cut_at_a_word():
    assert sources.tidy("eins zwei drei", 9) == "eins …"


# ── Wikipedia ──────────────────────────────────────────────────────────────────
def test_wikipedia_answers_in_the_language_of_the_question(web):
    asked, answers = web
    answers["wikipedia"] = Page({"query": {"pages": [article("Dreißigjähriger Krieg", "Der Dreißigjährige Krieg")]}})
    found = sources.wikipedia("Dreißigjähriger Krieg")
    assert [(one.title, one.site, one.license) for one in found] == [
        ("Dreißigjähriger Krieg", "Wikipedia (de)", "CC BY-SA")]
    sources.wikipedia("Thirty Years War")
    assert [request["url"].split("/")[2] for request in asked[:2]] == ["de.wikipedia.org", "en.wikipedia.org"]


def test_an_article_about_something_else_is_dropped(web):
    web[1]["en.wikipedia"] = Page({"query": {"pages": [
        article("Harry Geraerts", "A Dutch singer.", 1), article("Peace of Westphalia", "Two treaties of 1648.", 2)]}})
    assert [one.title for one in sources.wikipedia("Peace of Westphalia 1648")] == ["Peace of Westphalia"]


def test_wikipedia_is_asked_three_times_at_most(web):
    assert sources.wikipedia("Thirty Years War causes") == []
    assert [request["params"]["gsrsearch"] for request in web[0]] == [
        "Thirty Years War causes", "Thirty Years War causes", "Thirty Years"]


# ── Law ────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize(("question", "page"), [
    ("BGB § 573c", "bgb/__573c"), ("§ 1 StGB", "stgb/__1"), ("GG Art. 5", "gg/art_5"), ("Artikel 1 GG", "gg/art_1"),
    ("StVO § 3", "stvo_2013/__3"), ("SGB V § 27", "sgb_5/__27"), ("SGB 2 § 7", "sgb_2/__7")])
def test_a_named_section_is_read_in_the_law_itself(web, question, page):
    web[1]["gesetze"] = Page("""<div class="jnheader"><span class="jnenbez">§ 1</span> <span class="jnentitel">Titel</span>
        </div><div class="jurAbsatz">(1) Der Satz.</div>""".encode())
    found = sources.law_section(question)[0]
    assert web[0][0]["url"] == f"https://www.gesetze-im-internet.de/{page}.html"
    assert found.text == "(1) Der Satz."
    assert found.title.endswith("§ 1 Titel")


@pytest.mark.parametrize("question", ["Mietrecht Kündigung", "§ 5", "BGB Kündigung", "§ ../../x BGB"])
def test_without_section_and_law_nothing_is_guessed(web, question):
    assert sources.law_section(question) == []
    assert web[0] == []


def test_a_section_that_does_not_exist_is_no_error(web):
    web[1]["gesetze"] = Page(status=404)
    assert sources.law_section("BGB § 9999") == []


def test_decisions_come_with_the_matching_sentences(web):
    member = {"item": {"headline": "BGH, Urteil", "encoding": [
        {"encodingFormat": "text/html", "contentUrl": "/v1/rechtsprechung/K1/K1.html"}]},
        "textMatches": [{"text": "Die <mark>Kaution</mark> &amp; mehr"}, {"text": "Rückzahlung der Kaution"}]}
    foreign = {"item": {"headline": "BGH", "encoding": [{"encodingFormat": "text/html", "contentUrl": "//evil.example"}]},
               "textMatches": [{"text": "Kaution Rückzahlung"}]}
    web[1]["rechtsinformationen"] = Page({"member": [member, foreign]})
    found = sources.law_search("Germany Kaution Rückzahlung")
    assert web[0][0]["params"]["searchTerm"] == "Kaution Rückzahlung"
    assert [(one.url, one.text) for one in found] == [
        ("https://testphase.rechtsinformationen.bund.de/v1/rechtsprechung/K1/K1.html",
         "Die Kaution & mehr … Rückzahlung der Kaution")]


# ── Cars and food ──────────────────────────────────────────────────────────────
def test_a_fault_code_is_searched_alone_and_the_best_answer_counts(web):
    web[1]["search/excerpts"] = Page({"items": [{"question_id": 7, "title": "P0420 &amp; Golf"}]})
    web[1]["questions/7/answers"] = Page({"items": [
        {"question_id": 7, "answer_id": 70, "body": "<p>Check the <b>catalyst</b>.</p><script>x</script>"},
        {"question_id": 7, "answer_id": 71, "body": "worse"}]})
    found = sources.car_questions("VW Golf 7 p0420")
    assert web[0][0]["params"]["q"] == "P0420"
    assert [(one.title, one.url) for one in found] == [("P0420 & Golf", "https://mechanics.stackexchange.com/a/70")]
    assert found[0].text.startswith("Check the catalyst .")


def test_a_barcode_leads_to_one_product(web):
    web[1]["product/3017620422003"] = Page({"product": {
        "code": "3017620422003", "product_name": "Nutella", "quantity": "400 g", "ingredients_text_de": "Zucker, Palmöl",
        "nutriments": {"energy-kcal_100g": 539, "fat_100g": 30.9, "salt_100g": "?"}}})
    found = sources.food("3017620422003")
    assert [(one.title, one.text) for one in found] == [
        ("Nutella 400 g", "per 100 g/ml: 539 kcal, 30.9 g fat. Ingredients: Zucker, Palmöl")]
    assert sources.wikipedia("3017620422003") == []


def test_a_product_without_any_facts_is_left_out(web):
    web[1]["search.openfoodfacts"] = Page({"hits": [{"code": "123", "product_name": "Leer"}, {"nutriments": {"fat_100g": 1}}]})
    assert sources.food("Leer") == []
    web[1]["product/12345678"] = Page(status=404)
    assert sources.food("12345678") == []
