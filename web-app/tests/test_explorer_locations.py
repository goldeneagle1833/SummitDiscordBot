"""State tidy-up and state-checked geocoding for Explorer applications."""

from unittest.mock import MagicMock, patch

import pytest

from repositories.explorer_applications import ExplorerApplicationRepository
from services import explorer_location_cleanup as cleanup
from services import geocoding
from services.us_states import normalize_us_state, us_state_code


class TestStateCodes:
    @pytest.mark.parametrize("typed,code", [
        ("Michigan", "MI"), ("MI", "MI"), ("mi", "MI"), ("Mich.", "MI"),
        ("  iowa ", "IA"), ("N.Y.", "NY"), ("new york", "NY"),
        ("Washington DC", "DC"), ("D.C.", "DC"), ("Massachusetts", "MA"),
        ("North Carolina", "NC"), ("Mass", "MA"),
    ])
    def test_every_form_becomes_the_code(self, typed, code):
        assert us_state_code(typed) == code
        assert normalize_us_state(typed, "USA") == code
        assert normalize_us_state(typed, "") == code

    @pytest.mark.parametrize("typed,code", [
        ("Pennslyvania", "PA"), ("Pensylvania", "PA"), ("Tennesee", "TN"),
        ("Conneticut", "CT"), ("Massachusets", "MA"), ("Virgina", "VA"),
        ("West Virgina", "WV"), ("Misissippi", "MS"), ("Arizonia", "AZ"),
    ])
    def test_misspelt_state_names_are_recognised(self, typed, code):
        assert us_state_code(typed) == code
        assert normalize_us_state(typed, "USA") == code

    @pytest.mark.parametrize("typed", ["Oregan", "Ohoi", "Dakota", "Carolina", "Springfield"])
    def test_unclear_answers_stay_as_typed(self, typed):
        assert us_state_code(typed) is None

    def test_unknown_and_foreign_states_are_left_alone(self):
        assert normalize_us_state("Ontario", "Canada") == "Ontario"
        assert normalize_us_state("WA", "Australia") == "WA"
        assert normalize_us_state("Somewhere", "USA") == "Somewhere"
        assert normalize_us_state(None, "USA") is None


class TestSavedStates:
    def test_create_and_update_store_the_code(self, app):
        repo = ExplorerApplicationRepository()
        app_id = repo.create_application("1", {"first_name": "A", "city": "Ames", "state": "Iowa", "country": "USA"})
        assert repo.get_application(app_id)["state"] == "IA"
        repo.update_application(app_id, {"state": "michigan"})
        assert repo.get_application(app_id)["state"] == "MI"

    def test_startup_cleanup_merges_old_rows(self, app):
        repo = ExplorerApplicationRepository()
        ids = [repo.create_application(str(i), {"first_name": "A", "city": "X", "state": "AZ"}) for i in range(3)]
        foreign = repo.create_application("9", {"first_name": "B", "city": "Perth", "state": "WA", "country": "Australia"})
        # Write the messy values straight in, as older code did.
        with repo._conn() as conn:
            conn.execute("UPDATE explorer_applications SET state = 'Arizona' WHERE id = ?", (ids[0],))
            conn.execute("UPDATE explorer_applications SET state = 'arizona ' WHERE id = ?", (ids[1],))
            conn.commit()
        changes = cleanup.normalize_states()
        assert {c[0] for c in changes} == {ids[0], ids[1]}
        assert {repo.get_application(i)["state"] for i in ids} == {"AZ"}
        assert repo.get_application(foreign)["state"] == "WA"
        assert cleanup.normalize_states() == []


def _result(lat, lon, iso):
    return {"lat": str(lat), "lon": str(lon), "address": {"ISO3166-2-lvl4": iso}}


class TestStateCheckedGeocoding:
    def test_result_in_another_state_is_skipped(self):
        response = MagicMock()
        response.json.return_value = [
            _result(32.6, -90.0, "US-MS"),   # Canton, Mississippi
            _result(42.3, -83.5, "US-MI"),   # Canton, Michigan
        ]
        with patch("services.geocoding.requests.get", return_value=response) as get, \
                patch("services.geocoding._throttle"):
            assert geocoding.geocode_location("Canton", "MI", "") == (42.3, -83.5)
        params = get.call_args.kwargs["params"]
        assert params["state"] == "Michigan"
        assert params["countrycodes"] == "us"

    def test_nothing_in_state_gives_no_pin(self):
        response = MagicMock()
        response.json.return_value = [_result(32.6, -90.0, "US-MS")]
        with patch("services.geocoding.requests.get", return_value=response), \
                patch("services.geocoding._throttle"):
            assert geocoding.geocode_location("Canton", "MI", "USA") is None

    def test_non_us_keeps_free_text_search(self):
        response = MagicMock()
        response.json.return_value = [{"lat": "43.6", "lon": "-79.4"}]
        with patch("services.geocoding.requests.get", return_value=response) as get, \
                patch("services.geocoding._throttle"):
            assert geocoding.geocode_location("Toronto", "Ontario", "Canada") == (43.6, -79.4)
        assert get.call_args.kwargs["params"]["q"] == "Toronto, Ontario, Canada"


class TestPinRecheck:
    def test_moves_only_wrong_pins_and_runs_once(self, app):
        repo = ExplorerApplicationRepository()
        wrong = repo.create_application("1", {"first_name": "K", "city": "Canton", "state": "MI"})
        right = repo.create_application("2", {"first_name": "R", "city": "Ames", "state": "IA"})
        unfound = repo.create_application("3", {"first_name": "U", "city": "Nowhere", "state": "OH"})
        repo.set_coordinates(wrong, 32.6, -90.0)
        repo.set_coordinates(right, 42.03, -93.62)
        repo.set_coordinates(unfound, 40.0, -82.0)

        found = {"Canton": (42.3, -83.5), "Ames": (42.03, -93.62)}
        moved = cleanup.recheck_pins(geocode=lambda city, state, country: found.get(city))
        assert [m["id"] for m in moved] == [wrong]
        got = repo.get_application(wrong)
        assert (got["latitude"], got["longitude"]) == (42.3, -83.5)
        assert repo.get_application(unfound)["latitude"] == 40.0

        with patch("services.explorer_location_cleanup.threading.Thread") as thread:
            assert cleanup.recheck_pins_once() is True
            assert cleanup.recheck_pins_once() is False
        assert thread.call_count == 1


class TestLooseCountry:
    @pytest.mark.parametrize("country", ["U.S", "Usa.", "United States of America", "Untied States", " usa "])
    def test_odd_spellings_of_the_us_still_get_the_code(self, country):
        assert normalize_us_state("Pennsylvania", country) == "PA"

    @pytest.mark.parametrize("country", ["Canada", "Australia", "United Kingdom"])
    def test_other_countries_are_left_alone(self, country):
        assert normalize_us_state("Pennsylvania", country) == "Pennsylvania"
