"""
Project: Finja - Twitch Interactivity Suite
Module: finja-photos / test_immich.py
Author: J. Apps (JohnV2002 / Sodakiller1)
Version: 1.1.0
Description: What Immich is asked, what of its answers goes on, and that nothing else is possible.
New in v1.0.0: First version.
Copyright (c) 2026 J. Apps - Licensed under the MIT License.
"""
import inspect
import io
import re

import pytest
from PIL import Image

import immich as module
from conftest import JPEG, KEY, WEBP, photo
from core.exceptions import PhotoLibraryError, PhotosSettingsError
from immich import Library, closest

ONE = photo(1)["id"]


def asked(immich, path):
    return next(body for _method, at, _query, body, _key in immich.asked if at == path)


def test_without_words_the_newest_photos_come(library, immich):
    found = library.search({})
    assert [one["id"] for one in found["photos"]] == [photo(1)["id"], photo(2)["id"]]
    assert asked(immich, "/api/search/metadata") == {"visibility": "timeline", "withExif": True, "size": 48}
    assert {key for *_rest, key in immich.asked} == {KEY}


def test_only_number_day_place_and_kind_go_on(library):
    [one, _] = library.search({"words": "beach"})["photos"]
    assert one == {"id": ONE, "day": "2024-07-03", "place": "Split", "kind": "photo"}


def test_every_wish_becomes_a_filter(library, immich):
    found = library.search({"words": "beach", "people": ["lisa"], "places": ["Kroatien", "Croatia"], "text": "Menu", "kind": "video", "limit": 5})
    assert asked(immich, "/api/search/smart") == {"visibility": "timeline", "withExif": True, "size": 5, "personIds": ["p2"], "country": "Croatia",
                                                 "ocr": "Menu", "type": "VIDEO", "query": "beach"}
    assert (found["people"], found["place"], found["unknown"]) == (["Lisa"], "Croatia", [])


def test_somebody_unknown_never_becomes_photos_of_others(library, immich):
    for name in ("Tom", "Hidden"):
        assert library.search({"words": "beach", "people": ["Lisa", name]}) == {"photos": [], "people": [], "place": "", "unknown": ["person"]}
    assert not [one for one in immich.asked if one[0] == "POST"]


def test_an_unknown_place_is_looked_for_by_its_looks(library, immich):
    found = library.search({"words": "tower", "places": ["Paris"]})
    assert found["unknown"] == ["place"]
    assert asked(immich, "/api/search/smart")["query"] == "tower Paris"


def test_a_day_is_the_day_where_the_photo_was_taken(library, immich):
    immich.photos = [photo(1, "2024-07-02"), photo(2, "2024-07-03"), photo(3, "2024-07-04"), photo(4, "2024-07-05")]
    found = library.search({"since": "2024-07-03", "until": "2024-07-04"})
    assert [one["day"] for one in found["photos"]] == ["2024-07-03", "2024-07-04"]
    body = asked(immich, "/api/search/metadata")
    assert (body["takenAfter"], body["takenBefore"], body["size"]) == ("2024-07-02T00:00:00Z", "2024-07-06T00:00:00Z", 192)


def test_nothing_that_was_put_aside_comes_back(library, immich):
    immich.photos = [photo(1, visibility="archive"), photo(2, visibility="locked"), photo(3, visibility="hidden"), photo(4, isTrashed=True), photo(5, type="AUDIO"), photo(6, type="VIDEO", exifInfo=None)]
    assert library.search({"words": "x"})["photos"] == [{"id": photo(6)["id"], "day": "2024-07-03", "place": "", "kind": "video"}]


def test_never_more_than_wanted(library, immich):
    immich.photos = [photo(number) for number in range(30)]
    assert len(library.search({"since": "2024-01-01", "limit": 7})["photos"]) == 7


@pytest.mark.parametrize(("wanted", "known", "name"), [
    (["koln"], ["Köln"], "Köln"), (["Frankfurt"], ["Frankfurt (Oder) Mitte", "Frankfurt am Main"], "Frankfurt am Main"),
    (["Kroatien", "Croatia"], ["Croatia"], "Croatia"), (["Rom"], ["Romanshorn"], ""), ([""], ["Köln"], ""), (["..."], ["Köln"], ""), (["Köln"], [], "")])
def test_names_are_compared_as_people_mean_them(wanted, known, name):
    assert closest(wanted, known) == name


@pytest.mark.parametrize("rights", [["all"], ["asset.read", "asset.view", "person.read", "asset.delete"], ["asset.read", "asset.view", "person.read", "album.read"], ["asset.read", "asset.view"], []])
def test_a_key_that_may_do_more_or_less_is_not_used(library, immich, rights):
    immich.rights = rights
    for ask in (lambda: library.search({}), lambda: library.picture(ONE, "small")):
        with pytest.raises(PhotosSettingsError, match="not configured as agreed"):
            ask()
    assert immich.asked == []


def test_the_key_is_looked_at_again_after_a_while(library, immich, monkeypatch):
    library.search({})
    immich.rights = ["all"]
    library.search({})
    monkeypatch.setattr(module, "CHECK_AGAIN", -1)
    with pytest.raises(PhotosSettingsError):
        library.search({})


def test_a_small_copy_and_what_it_really_is(library, immich):
    assert library.picture(ONE, "small") == (WEBP, "image/webp")
    assert library.picture(ONE, "large") == (JPEG, "image/jpeg")
    assert [query for _m, _p, query, _b, _k in immich.asked] == [{"size": "thumbnail"}, {"size": "preview"}]


def painted(kind="JPEG", size=(1080, 1440)):
    packed = io.BytesIO()
    Image.effect_noise(size, 60).convert("RGB").save(packed, kind, quality=95)
    return packed.getvalue()


@pytest.mark.parametrize("kind", ["JPEG", "WEBP"])
def test_a_small_copy_is_small_whatever_immich_is_set_to(library, immich, kind):
    immich.pictures = {"thumbnail": painted(kind), "preview": painted(kind)}
    data, what = library.picture(ONE, "small")
    with Image.open(io.BytesIO(data)) as small:
        assert (small.size, small.format, what) == ((300, 400), "WEBP", "image/webp")
    assert len(data) < 60_000 < len(immich.pictures["thumbnail"])
    assert library.picture(ONE, "large")[0] == immich.pictures["preview"]  # this one goes on as it is


def test_broken_and_huge_pictures_are_refused(library, immich, monkeypatch):
    immich.pictures["thumbnail"] = painted()[:50_000]
    with pytest.raises(PhotoLibraryError, match="broken"):
        library.picture(ONE, "small")
    immich.pictures["thumbnail"] = painted()
    monkeypatch.setattr(module, "MOST_PIXELS", 1000)
    with pytest.raises(PhotoLibraryError, match="far too large"):
        library.picture(ONE, "small")


def test_only_the_search_by_looks_may_take_long(library, monkeypatch):
    waited = {}
    asks = library._session.request
    monkeypatch.setattr(library._session, "request", lambda method, url, **more: (waited.update({url.rsplit("/", 1)[1]: more["timeout"][1]}), asks(method, url, **more))[1])
    library.search({"words": "beach"})
    library.search({})
    assert (waited["smart"], waited["metadata"]) == (50, 20)


def test_a_picture_that_this_key_must_not_see_is_simply_not_there(library, immich):
    immich.pictures = {}
    assert library.picture(ONE, "small") is None


def test_only_pictures_go_on(library, immich):
    immich.pictures["thumbnail"] = b"<svg onload=alert(1)>"
    with pytest.raises(PhotoLibraryError):
        library.picture(ONE, "small")


def test_too_much_is_not_read_to_the_end(library, immich, monkeypatch):
    monkeypatch.setattr(module, "MOST_PICTURE_BYTES", 10)
    with pytest.raises(PhotoLibraryError):
        library.picture(ONE, "small")


@pytest.mark.parametrize("status", [401, 403])
def test_a_refused_key_is_work_for_a_person(library, immich, status):
    immich.status = status
    with pytest.raises(PhotosSettingsError) as caught:
        library.search({})
    assert KEY not in f"{caught.value}{caught.value.context}"


@pytest.mark.parametrize("status", [302, 500, 503])
def test_a_troubled_immich_and_a_signpost_to_the_original_are_no_answer(library, immich, status):
    immich.status = status
    with pytest.raises(PhotoLibraryError):
        library.picture(ONE, "large")


@pytest.mark.parametrize("raw", [b"no json", b"{}", b"[]", b"", b'{"assets": {"items": [{}]}}'])
def test_a_strange_answer_is_reported(library, immich, raw):
    immich.raw = raw
    with pytest.raises(PhotoLibraryError):
        library.search({})


def test_an_immich_that_is_off_says_nothing_about_its_address():
    with pytest.raises(PhotoLibraryError) as caught:
        Library("http://localhost:9", KEY).search({"words": "Lisa"})
    assert "localhost" not in f"{caught.value}{caught.value.context}"
    assert caught.value.__cause__ is None


@pytest.mark.parametrize(("address", "key"), [("", KEY), ("http://immich-server:30041", ""), ("http://photos.example.invalid", KEY), ("http://127.0.0.1:30041", KEY),
                                              ("https://user:pw@photos.example.invalid", KEY), ("https://photos.example.invalid/path", KEY), ("ftp://immich", KEY)])
def test_the_key_never_goes_over_an_open_line(address, key):
    with pytest.raises(PhotosSettingsError):
        Library(address, key)


def test_there_is_no_way_to_change_or_delete_a_photo_or_an_album(library, immich):
    source = inspect.getsource(module)
    assert set(re.findall(r'f?"(/(?:search|assets|albums|people|tags|users|api-keys)[^"]*)"', source)) == {
        "/assets/{photo}/thumbnail", "/api-keys/me", "/search/person", "/search/suggestions", "/search/smart", "/search/metadata", "/albums", "/albums/{album}", "/albums/{album}/assets"}
    made = library.new_album("Neu", [ONE])
    library.change_album(made["id"], {"name": "Anders", "add": [photo(2)["id"]], "remove": [ONE]})
    library.trips()
    library.album(made["id"])
    changing = {(method, path.replace(made["id"], "{album}")) for method, path, *_ in immich.asked if method != "GET" and "/search/" not in path}
    assert changing == {("POST", "/api/albums"), ("PUT", "/api/albums/{album}/assets"), ("PATCH", "/api/albums/{album}"), ("DELETE", "/api/albums/{album}/assets")}
    assert "fullsize" not in module.SIZES.values()
    assert "original" not in module.SIZES.values()
