"""Events page "within X miles of" lookups use the bundled ZIP list only."""

from unittest.mock import patch

import pytest

from services.explorer_locate import locate


@pytest.mark.parametrize("query", ["50701", "123 Main St, Waterloo, IA 50701", "50701-1234"])
def test_zip_codes(query):
    found = locate(query)
    assert found["label"] == "Waterloo, IA 50701"
    assert 42 < found["latitude"] < 43 and -93 < found["longitude"] < -92


@pytest.mark.parametrize("query", ["Columbus, OH", "columbus, ohio", "Columbus, Ohio "])
def test_city_and_state(query):
    found = locate(query)
    assert found["label"] == "Columbus, OH"
    assert 39 < found["latitude"] < 41 and -84 < found["longitude"] < -82


@pytest.mark.parametrize("query", ["", None, "Narnia", "00000", "Springfield", "Paris, France"])
def test_unknown_places(query):
    assert locate(query) is None


def test_route_never_calls_out(client, app):
    with patch("requests.get", side_effect=AssertionError("no outside calls")):
        resp = client.get("/api/explorer/applications/locate?q=50701")
        assert resp.status_code == 200
        assert resp.get_json()["label"] == "Waterloo, IA 50701"
        assert client.get("/api/explorer/applications/locate?q=nowhere").status_code == 404
