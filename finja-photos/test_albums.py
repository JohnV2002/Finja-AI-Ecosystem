"""
Project: Finja - Twitch Interactivity Suite
Module: finja-photos / test_albums.py
Author: J. Apps (JohnV2002 / Sodakiller1)
Version: 1.1.0
Description: Tests for albums and trips against an invented Immich.
New in v1.1.0: First version.
Copyright (c) 2026 J. Apps - Licensed under the MIT License.
"""
from datetime import date, timedelta

import pytest

from conftest import ALBUM, NEW_ALBUM, photo
from core.exceptions import PhotoLibraryError, PhotosSettingsError
from immich import Library
from trips import find, kilometres

ONE, TWO = photo(1)["id"], photo(2)["id"]
HOME, SPLIT, HAMBURG = {"city": "Köln", "state": "North Rhine-Westphalia", "country": "Germany", "latitude": 50.94, "longitude": 6.96}, {"city": "Split", "state": "Split-Dalmatia", "country": "Croatia", "latitude": 43.5, "longitude": 16.4}, {"city": "Hamburg", "state": "Hamburg", "country": "Germany", "latitude": 53.55, "longitude": 9.99}


def taken(first, many, where=None, start="2024-07-03", a_day=5, **more):
    """`many` photos, some of them on every day, at the same place."""
    begin = date.fromisoformat(start)
    return [photo(first + number, f"{begin + timedelta(days=number // a_day)}", exifInfo=where, **more) for number in range(many)]


def at_home():
    return taken(1000, 60, HOME, "2024-01-01", 1) + taken(2000, 60, HOME, "2024-09-01", 1)


def found(immich, *photos):
    immich.photos = [one for some in photos for one in some]
    return Library(immich.address, "invented-key").trips()


def test_her_owners_albums_and_what_is_in_one(library, immich):
    immich.albums["other"] = {"id": "other", "albumName": "Familie", "assets": [], "shared": True, "hasSharedLink": False, "endDate": "2025-01-01T00:00:00Z"}
    first, second = library.albums()
    assert (first["name"], first["shared"]) == ("Familie", True)
    assert second == {"id": ALBUM, "name": "Kroatien 2024", "count": 1, "since": "2024-07-03", "until": "2024-07-09", "shared": False}
    assert library.album(ALBUM)["photos"] == [{"id": ONE, "day": "2024-07-03", "place": "Split", "kind": "photo"}]
    assert library.album(NEW_ALBUM) is None


def test_a_new_album_is_filled(library, immich):
    assert library.new_album("Strand", [ONE, TWO]) == {"id": NEW_ALBUM, "name": "Strand", "added": [ONE, TWO]}
    assert immich.albums[NEW_ALBUM]["assets"] == [ONE, TWO]


def test_only_what_was_really_new_can_be_taken_back(library, immich):
    done = library.change_album(ALBUM, {"add": [ONE, TWO]})
    assert done == {"id": ALBUM, "name": "Kroatien 2024", "added": [TWO], "removed": []}
    assert library.change_album(ALBUM, {"remove": done["added"]})["removed"] == [TWO]
    assert immich.albums[ALBUM]["assets"] == [ONE]


def test_another_name(library, immich):
    assert library.change_album(ALBUM, {"name": "Split 2024"})["name"] == "Split 2024"
    assert immich.albums[ALBUM]["albumName"] == "Split 2024"


def test_nobody_elses_album_is_touched(library, immich):
    assert library.change_album(NEW_ALBUM, {"name": "x", "add": [ONE]}) is None
    assert {method for method, *_ in immich.asked} == {"GET"}


def test_an_album_that_goes_at_this_very_moment(library, immich, monkeypatch):
    monkeypatch.setattr(library, "_own_albums", lambda: [{"id": NEW_ALBUM, "name": "gone"}])
    for wish in ({"name": "x"}, {"add": [ONE]}, {"remove": [ONE]}):
        assert library.change_album(NEW_ALBUM, wish) is None


def test_photos_of_an_album_are_found_by_its_name(library, immich):
    assert [one["id"] for one in library.search({"album": "kroatien"})["photos"]] == [ONE]
    assert library.search({"album": "Norwegen"}) == {"photos": [], "people": [], "place": "", "unknown": ["album"]}


def test_a_key_without_albums_still_searches(immich):
    immich.rights = ["asset.read", "asset.view", "person.read"]
    library = Library(immich.address, "invented-key")
    assert len(library.search({})["photos"]) == 2
    for ask in (library.albums, library.trips, lambda: library.album(ALBUM), lambda: library.new_album("x", [ONE]), lambda: library.change_album(ALBUM, {"name": "x"}), lambda: library.search({"album": "x"})):
        with pytest.raises(PhotosSettingsError, match="not configured for albums"):
            ask()


@pytest.mark.parametrize("raw", [b"no json", b"[{}]", b'{"id": 1}', b"[1]"])
def test_a_strange_answer_is_reported(library, immich, raw):
    immich.raw = raw
    for ask in (library.albums, lambda: library.new_album("x", [ONE]), library.trips):
        with pytest.raises(PhotoLibraryError):
            ask()


def test_a_trip_is_found_and_has_its_photos(immich):
    answer = found(immich, at_home(), taken(1, 40, SPLIT))
    assert answer["without_album"] == 159  # one of them is in an album
    [trip] = answer["trips"]
    assert {name: trip[name] for name in ("since", "until", "place", "kind", "count")} == {"since": "2024-07-03", "until": "2024-07-10", "place": "Split", "kind": "city", "count": 39}
    assert len(trip["photos"]) == 4
    assert "43.5" not in str(answer)


def test_looking_at_a_trip_does_not_count_everything_again(library, immich):
    immich.photos = at_home() + taken(2, 30, SPLIT)
    library.trips()
    before = len(immich.asked)
    assert len(library.trip("2024-07-03", "2024-07-08")) == 30
    assert len(immich.asked) == before
    assert library.trip("2024-01-01", "2024-01-02") is None
    assert len(Library(immich.address, "invented-key").trip("2024-07-03", "2024-07-08")) == 30  # after a restart


def test_what_already_has_an_album_is_no_suggestion(immich):
    immich.albums[ALBUM]["assets"] = [one["id"] for one in taken(1, 30, SPLIT)]
    assert found(immich, at_home(), taken(1, 40, SPLIT))["trips"] == []


def test_everything_sorted_at_home_does_not_move_the_home(immich):
    immich.albums[ALBUM]["assets"] = [one["id"] for one in at_home()]
    assert [one["place"] for one in found(immich, at_home(), taken(1, 30, SPLIT))["trips"]] == ["Split"]


def test_two_trips_with_home_in_between_and_the_newest_first(immich):
    answer = found(immich, at_home(), taken(1, 15, SPLIT), taken(50, 2, HOME, "2024-07-06"), taken(100, 15, HAMBURG, "2024-07-07"))
    assert [(one["place"], one["since"]) for one in answer["trips"]] == [("Hamburg", "2024-07-07"), ("Split", "2024-07-03")]


def test_a_round_trip_is_named_after_the_country(immich):
    zagreb = {"city": "Zagreb", "state": "Zagreb", "country": "Croatia", "latitude": 45.8, "longitude": 15.98}
    [trip] = found(immich, at_home(), taken(1, 15, SPLIT), taken(50, 15, zagreb, "2024-07-07"))["trips"]
    assert (trip["place"], trip["kind"], trip["count"]) == ("Croatia", "country", 30 - 1)


def test_too_few_photos_and_a_life_somewhere_else_are_no_trip(immich):
    assert found(immich, at_home(), taken(2, 11, SPLIT))["trips"] == []
    assert found(immich, at_home(), taken(2, 55, SPLIT, "2024-03-15", 1))["trips"] == []


def test_photos_without_a_place(immich):
    camera, messenger = {"model": "Camera"}, {}
    [trip] = found(immich, at_home(), taken(2, 15, SPLIT), taken(100, 5, camera, "2024-07-04"), taken(200, 5, messenger, "2024-07-04"))["trips"]
    assert trip["count"] == 20
    assert found(immich, taken(1, 50, messenger))["trips"] == []
    assert found(immich)["trips"] == []


def test_many_photos_come_page_by_page(immich):
    answer = found(immich, at_home(), taken(3000, 1500, SPLIT, a_day=200))
    assert answer["trips"][0]["count"] == 1500
    assert {body["page"] for _m, path, _q, body, _k in immich.asked if path.endswith("metadata")} == {1, 2}


def test_never_more_trips_than_anybody_can_look_at(immich):
    some = [one for month in range(1, 15) for one in taken(5000 + month * 100, 12, SPLIT, f"{2010 + month}-07-01")]
    answer = found(immich, at_home(), some)
    assert (len(answer["trips"]), answer["more"]) == (12, 2)


def test_somebody_who_has_moved(immich):
    before, after = taken(1000, 30, HAMBURG, "2023-02-01", 1), at_home()
    answer = found(immich, before, after, taken(2, 15, HOME, "2023-06-01"), taken(50, 15, HAMBURG, "2024-07-03"))
    assert [(one["place"], one["since"][:4]) for one in answer["trips"]] == [("Hamburg", "2024"), ("Köln", "2023")]


def test_how_far_it_is():
    assert 355 < kilometres((50.94, 6.96), (53.55, 9.99)) < 370
    assert kilometres((50.94, 6.96), (50.94, 6.96)) == 0
    assert find([]) == []
