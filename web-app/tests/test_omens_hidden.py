"""Omens (card points) is hidden everywhere (Bruce, 2026-12-28)."""

import pytest


@pytest.mark.parametrize(
    "method,path",
    [
        ("get", "/api/card-points/public"),
        ("get", "/api/card-points/history"),
        ("post", "/api/card-points/check-deck"),
        ("get", "/api/card-points"),
        ("get", "/api/admin/omens-matches"),
    ],
)
def test_omens_endpoints_answer_404(admin_session, method, path):
    resp = getattr(admin_session, method)(path, json={} if method == "post" else None)
    assert resp.status_code == 404


def test_points_queue_pilot_not_listed():
    from services.pilots import KNOWN_PILOTS, RETIRED_PILOTS

    assert "PointsQueue" not in KNOWN_PILOTS
    assert "PointsQueue" in RETIRED_PILOTS
