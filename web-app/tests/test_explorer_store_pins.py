"""Explorer application pins sit on the store, not the town centre.

Reported 2026-12-19: FAB Foundry and The Portland Game Store shared one pin in
downtown Portland, at neither shop, because pins only used the town.
"""

from unittest.mock import MagicMock, patch

import pytest

from repositories.explorer_applications import ExplorerApplicationRepository
from services import explorer_pins as pins
from services import geocoding

PORTLAND_CENTRE = (45.52, -122.67)
FAB_FOUNDRY = (45.534, -122.626)        # 1516 NE 37th Ave
PORTLAND_GAME_STORE = (45.562, -122.674)  # 922 N Killingsworth St


def _result(lat, lon, iso):
    return {"lat": str(lat), "lon": str(lon), "address": {"ISO3166-2-lvl4": iso}}


class TestAddressCleanup:
    @pytest.mark.parametrize("typed,clean", [
        ("922 North Killingsworth Street, Suite 1A, Portland, OR, 97217, US",
         "922 North Killingsworth Street, Portland, OR, 97217, US"),
        ("1516 NE 37th Ave Ste 205", "1516 NE 37th Ave"),
        ("12 Main St #4, Akron", "12 Main St, Akron"),
        ("55 Stewart Ave, Floor 2", "55 Stewart Ave"),
        ("100 Apple Rd", "100 Apple Rd"),
        ("", ""),
    ])
    def test_suite_numbers_are_dropped(self, typed, clean):
        assert geocoding.clean_street_address(typed) == clean


class TestGeocodeAddress:
    def test_full_address_is_searched_as_is_and_state_checked(self):
        response = MagicMock()
        response.json.return_value = [
            _result(45.0, -93.0, "US-MN"),
            _result(*PORTLAND_GAME_STORE, "US-OR"),
        ]
        with patch("services.geocoding.requests.get", return_value=response) as get, \
                patch("services.geocoding._throttle"):
            got = geocoding.geocode_address(
                "922 North Killingsworth Street, Suite 1A, Portland, OR, 97217, US",
                "Portland", "OR", "USA",
            )
        assert got == PORTLAND_GAME_STORE
        params = get.call_args.kwargs["params"]
        assert params["q"] == "922 North Killingsworth Street, Portland, OR, 97217"
        assert params["countrycodes"] == "us"

    def test_bare_street_gets_town_and_state(self):
        response = MagicMock()
        response.json.return_value = [_result(*FAB_FOUNDRY, "US-OR")]
        with patch("services.geocoding.requests.get", return_value=response) as get, \
                patch("services.geocoding._throttle"):
            got = geocoding.geocode_address("1516 NE 37th Ave Ste 205", "Portland", "OR", "")
        assert got == FAB_FOUNDRY
        assert get.call_args.kwargs["params"]["q"] == "1516 NE 37th Ave, Portland, Oregon"

    def test_out_of_state_address_is_no_pin(self):
        response = MagicMock()
        response.json.return_value = [_result(45.0, -93.0, "US-MN")]
        with patch("services.geocoding.requests.get", return_value=response), \
                patch("services.geocoding._throttle"):
            assert geocoding.geocode_address("1 Main St", "Portland", "OR", "USA") is None

    def test_blank_address_never_calls_out(self):
        with patch("services.geocoding.requests.get") as get:
            assert geocoding.geocode_address("  ", "Portland", "OR") is None
        get.assert_not_called()


class TestStorePayload:
    def test_address_shapes(self):
        assert pins.address_text("1 Main St, Akron, OH") == "1 Main St, Akron, OH"
        assert pins.address_text({
            "line1": "922 N Killingsworth St", "city": "Portland",
            "state": "OR", "postalCode": "97217", "country": "US",
        }) == "922 N Killingsworth St, Portland, OR, 97217, US"
        assert pins.address_text({"formatted": "1 Oak Rd"}) == "1 Oak Rd"
        assert pins.address_text(None) == ""

    def test_coordinates_found_at_top_or_nested(self):
        assert pins.store_coordinates({"latitude": 45.5, "longitude": -122.6}) == (45.5, -122.6)
        assert pins.store_coordinates({"location": {"lat": "45.5", "lng": "-122.6"}}) == (45.5, -122.6)
        assert pins.store_coordinates({"address": "1 Main St"}) is None
        assert pins.store_coordinates({"lat": 0, "lng": 0}) is None


def _town(city, state, country):
    return PORTLAND_CENTRE


def _addresses(address, city, state, country):
    return {
        "1516 NE 37th Ave": FAB_FOUNDRY,
        "922 North Killingsworth Street, Portland, OR, 97217, US": PORTLAND_GAME_STORE,
    }.get(address)


def _portland(repo, user, store, **extra):
    app_id = repo.create_application(user, {
        "first_name": "A", "city": "Portland", "state": "OR", "country": "USA",
        "lgs_name": store, **extra,
    })
    repo.set_coordinates(app_id, *PORTLAND_CENTRE)
    return app_id


class TestPlacePin:
    def test_typed_store_address_wins(self, app):
        repo = ExplorerApplicationRepository()
        app_id = _portland(repo, "1", "FAB Foundry", store_address="1516 NE 37th Ave")
        coords, source = pins.place_pin(app_id, geocode_address=_addresses, geocode_city=_town)
        assert (coords, source) == (FAB_FOUNDRY, "store_address")
        got = repo.get_application(app_id)
        assert (got["latitude"], got["longitude"]) == FAB_FOUNDRY

    def test_sorcerytcg_coordinates_then_address_then_town(self, app):
        repo = ExplorerApplicationRepository()
        app_id = _portland(repo, "1", "Somewhere")

        pins.save_store_location(app_id, "nowhere known", (45.6, -122.7))
        assert pins.place_pin(app_id, geocode_address=_addresses, geocode_city=_town) == (
            (45.6, -122.7), "sorcerytcg")

        pins.save_store_location(
            app_id, "922 North Killingsworth Street, Portland, OR, 97217, US", None)
        assert pins.place_pin(app_id, geocode_address=_addresses, geocode_city=_town) == (
            PORTLAND_GAME_STORE, "sorcerytcg_address")

        pins.save_store_location(app_id, "nowhere known", None)
        assert pins.place_pin(app_id, geocode_address=_addresses, geocode_city=_town) == (
            PORTLAND_CENTRE, "town")

    def test_a_miss_keeps_the_old_pin(self, app):
        repo = ExplorerApplicationRepository()
        app_id = _portland(repo, "1", "X")
        coords, _ = pins.place_pin(app_id, geocode_address=lambda *a: None,
                                   geocode_city=lambda *a: None)
        assert coords is None
        got = repo.get_application(app_id)
        assert (got["latitude"], got["longitude"]) == PORTLAND_CENTRE


class TestBackfill:
    def test_two_portland_stores_get_their_own_pins_once(self, app):
        repo = ExplorerApplicationRepository()
        fab = _portland(repo, "1", "FAB Foundry", lgs_url="not registered",
                        store_address="1516 NE 37th Ave")
        pgs = _portland(repo, "2", "The Portland Game Store",
                        lgs_url="https://sorcerytcg.com/stores/cmt87130000s62wcydf0hnj7k")
        town_only = _portland(repo, "3", "No page", lgs_url="not registered")

        fetched = []

        def fetch(url):
            fetched.append(url)
            return {"name": "The Portland Game Store",
                    "address": "922 North Killingsworth Street, Suite 1A, Portland, OR, 97217, US"}

        def addresses(address, city, state, country):
            return _addresses(geocoding.clean_street_address(address), city, state, country)

        moved = pins.backfill_store_pins(fetch_store=fetch, geocode_address=addresses,
                                         geocode_city=_town)
        assert {m["id"] for m in moved} == {fab, pgs}
        assert fetched == ["https://sorcerytcg.com/stores/cmt87130000s62wcydf0hnj7k"]

        spots = {i: (repo.get_application(i)["latitude"], repo.get_application(i)["longitude"])
                 for i in (fab, pgs, town_only)}
        assert spots == {fab: FAB_FOUNDRY, pgs: PORTLAND_GAME_STORE, town_only: PORTLAND_CENTRE}
        assert repo.get_application(pgs)["lgs_address"].startswith("922 North Killingsworth")

        with patch("services.explorer_pins.threading.Thread") as thread:
            assert pins.backfill_store_pins_once() is True
            assert pins.backfill_store_pins_once() is False
        assert thread.call_count == 1


class TestApplicantEdits:
    @pytest.fixture()
    def applicant(self, client, app):
        with client.session_transaction() as sess:
            sess["user_id"] = "555000111222333444"
            sess["username"] = "Rubonic"
            sess["auth_provider"] = "discord"
        return client

    def test_store_address_is_saved_and_re_pins(self, applicant):
        repo = ExplorerApplicationRepository()
        app_id = repo.create_application("555000111222333444", {
            "first_name": "A", "last_name": "B", "email": "a@b.c", "city": "Portland",
            "state": "OR", "lgs_name": "FAB Foundry", "lgs_url": "not registered",
        })
        with patch("routes.api.explorer_applications._geocode_in_background") as geocode, \
                patch("routes.api.explorer_applications.lookup_attendance_in_background") as lookup:
            res = applicant.put("/api/explorer/applications/mine",
                                json={"store_address": "1516 NE 37th Ave Ste 205"})
        assert res.status_code == 200
        assert repo.get_application(app_id)["store_address"] == "1516 NE 37th Ave Ste 205"
        geocode.assert_called_once_with(app_id)
        lookup.assert_not_called()

    def test_new_store_link_re_reads_the_store(self, applicant):
        repo = ExplorerApplicationRepository()
        repo.create_application("555000111222333444", {
            "first_name": "A", "last_name": "B", "email": "a@b.c", "city": "Portland",
            "state": "OR", "lgs_name": "PGS", "lgs_url": "not registered",
        })
        with patch("routes.api.explorer_applications._geocode_in_background"), \
                patch("routes.api.explorer_applications.lookup_attendance_in_background") as lookup:
            applicant.put("/api/explorer/applications/mine",
                          json={"lgs_url": "https://sorcerytcg.com/stores/abc123"})
        lookup.assert_called_once()
