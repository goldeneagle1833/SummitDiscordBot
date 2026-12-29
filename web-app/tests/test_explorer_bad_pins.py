"""Pins that can't be right (0, 0 off Africa, a US store outside the US) are
never shown, and are moved using the bundled ZIP list."""

from repositories.explorer_applications import ExplorerApplicationRepository
from services.explorer_pins import best_pin, plausible, repair_bad_pins
from tests.test_explorer_event_links import make_application


def test_plausible():
    assert plausible((44.3, -88.4), "USA")
    assert not plausible((0.0, 0.0), "USA")
    assert not plausible((0.4, 0.7), None)
    assert not plausible((48.85, 2.35), "USA")      # Paris is not in Wisconsin
    assert plausible((48.85, 2.35), "France")
    assert not plausible(None, "USA")
    assert not plausible((None, None), "USA")


def test_public_events_fall_back_to_the_zip_code(client, app):
    application_id = make_application(city="Appleton", state="WI",
                                      store_address="792 W Northland Ave, Appleton, WI, 54914, US")
    ExplorerApplicationRepository().set_coordinates(application_id, 0.0, 0.0)
    events = client.get("/api/explorer/applications/upcoming-events").get_json()["events"]
    event = next(e for e in events if e["id"] == application_id)
    assert 44 < event["latitude"] < 45
    assert -89 < event["longitude"] < -88


def test_no_fallback_leaves_it_off_the_map(client, app):
    application_id = make_application(city="Nowhereville", state="ZZ")
    ExplorerApplicationRepository().set_coordinates(application_id, 0.0, 0.0)
    events = client.get("/api/explorer/applications/upcoming-events").get_json()["events"]
    event = next(e for e in events if e["id"] == application_id)
    assert event["latitude"] is None and event["longitude"] is None


def test_best_pin_skips_zero_results():
    row = {"city": "Appleton", "state": "WI", "country": "USA",
           "store_address": "792 W Northland Ave", "lgs_latitude": 0.0, "lgs_longitude": 0.0}
    assert best_pin(row, geocode_address=lambda *a: (0.0, 0.0),
                    geocode_city=lambda *a: (0.0, 0.0)) == (None, None)


def test_place_pin_replaces_a_zero_pin_from_the_zip_list(app):
    from services.explorer_pins import place_pin
    application_id = make_application(city="Appleton", state="WI")
    ExplorerApplicationRepository().set_coordinates(application_id, 0.0, 0.0)
    coords, source = place_pin(application_id, geocode_address=lambda *a: None,
                               geocode_city=lambda *a: (0.0, 0.0))
    assert source == "zip_list" and 44 < coords[0] < 45


def test_repair_moves_saved_pins(app):
    application_id = make_application(city="Appleton", state="WI")
    ExplorerApplicationRepository().set_coordinates(application_id, 0.0, 0.0)
    fixed = repair_bad_pins()
    assert [f["id"] for f in fixed] == [application_id]
    saved = ExplorerApplicationRepository().get_application(application_id)
    assert 44 < saved["latitude"] < 45
    # Good pins are left alone
    assert repair_bad_pins() == []
