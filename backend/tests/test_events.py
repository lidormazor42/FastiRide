from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from tests.conftest import make_user, login, make_event, make_ride


def _iso(d):
    return d.strftime("%Y-%m-%d")


def _israel_today():
    # Must match backend.main._validate_event_date's notion of "today" —
    # the CI runner is on UTC, which can already be tomorrow in Israel.
    return datetime.now(ZoneInfo("Asia/Jerusalem")).date()


def _future_date():
    # Never hardcode a date here: a literal that was safely in the future when
    # written eventually becomes the past, and every create-event test starts
    # failing on the server's own past-date rule instead of what it tests.
    return _iso(_israel_today() + timedelta(days=30))


def test_create_event_requires_login(client):
    res = client.post("/api/events", json={"name": "Fest", "date": _future_date(), "owner_phone": "0501234567"})
    assert res.status_code == 401


def test_create_event_rejects_bad_phone(client, db):
    user = make_user(db)
    login(client, user)
    res = client.post("/api/events", json={"name": "Fest", "date": _future_date(), "owner_phone": "123"})
    assert res.status_code == 400


def test_create_event_success(client, db):
    user = make_user(db)
    login(client, user)
    res = client.post("/api/events", json={"name": "Fest", "date": _future_date(), "owner_phone": "050-123-4567"})
    assert res.status_code == 200
    body = res.json()
    assert body["owner_email"] == user.email
    assert body["owner_phone"] == "0501234567"


def test_create_event_grants_creator_immediate_access(client, db):
    """A producer shouldn't have to validate a ticket for the event they
    just created themselves — creating it should count as access already."""
    user = make_user(db)
    login(client, user)
    res = client.post("/api/events", json={"name": "Fest", "date": _future_date(), "owner_phone": "0501234567"})
    assert res.status_code == 200
    event_id = res.json()["id"]

    my_events = client.get("/api/me/events").json()
    assert [e["event_id"] for e in my_events] == [event_id]


def test_create_event_duplicate_name_date_conflicts(client, db):
    user = make_user(db)
    login(client, user)
    payload = {"name": "Fest", "date": _future_date(), "owner_phone": "0501234567"}
    assert client.post("/api/events", json=payload).status_code == 200
    res = client.post("/api/events", json=payload)
    assert res.status_code == 409


def test_only_owner_can_update_event(client, db):
    owner = make_user(db, email="owner@example.com")
    other = make_user(db, email="other@example.com")
    event = make_event(db, owner_email=owner.email)

    login(client, other)
    res = client.patch(f"/api/events/{event.id}", json={"name": "Hijacked"})
    assert res.status_code == 403

    login(client, owner)
    res = client.patch(f"/api/events/{event.id}", json={"name": "Renamed"})
    assert res.status_code == 200
    assert res.json()["name"] == "Renamed"


def test_create_event_rejects_past_date(client, db):
    user = make_user(db)
    login(client, user)
    res = client.post("/api/events", json={
        "name": "Fest", "date": _iso(_israel_today() - timedelta(days=1)),
        "owner_phone": "0501234567",
    })
    assert res.status_code == 400


def test_create_event_allows_today_and_rejects_garbage_date(client, db):
    user = make_user(db)
    login(client, user)
    res = client.post("/api/events", json={
        "name": "Fest", "date": _iso(_israel_today()), "owner_phone": "0501234567",
    })
    assert res.status_code == 200
    res = client.post("/api/events", json={
        "name": "Fest2", "date": "13-07-2026", "owner_phone": "0501234567",
    })
    assert res.status_code == 400


def test_update_rejects_changing_date_to_past_but_legacy_event_stays_editable(client, db):
    owner = make_user(db, email="owner@example.com")
    past = _iso(_israel_today() - timedelta(days=30))
    event = make_event(db, owner_email=owner.email, date=past)
    login(client, owner)

    # The edit form re-sends the stored (past) date untouched — must still work
    res = client.patch(f"/api/events/{event.id}", json={"name": "Renamed", "date": past})
    assert res.status_code == 200

    # Actively moving the date to a different past date is blocked
    res = client.patch(
        f"/api/events/{event.id}",
        json={"date": _iso(_israel_today() - timedelta(days=2))},
    )
    assert res.status_code == 400

    # Moving it to the future is fine
    res = client.patch(
        f"/api/events/{event.id}",
        json={"date": _iso(_israel_today() + timedelta(days=2))},
    )
    assert res.status_code == 200


def test_public_events_hide_owner_contact_and_reference_tickets(client, db):
    """GET /api/events is unauthenticated — it must never expose the
    producer's phone/email or the reference-ticket images (the forgery
    baseline). It's also the page-load hot path, so keeping the base64
    blobs out is what keeps the board fast."""
    make_event(db)
    res = client.get("/api/events")
    assert res.status_code == 200
    ev = res.json()[0]
    assert "owner_phone" not in ev
    assert "owner_email" not in ev
    assert "reference_tickets" not in ev
    assert set(ev) == {"id", "name", "location", "date", "logo_url"}


def test_ownerless_event_is_locked_not_open(client, db):
    user = make_user(db)
    event = make_event(db, owner_email=None)
    login(client, user)
    res = client.patch(f"/api/events/{event.id}", json={"name": "Hijacked"})
    assert res.status_code == 403


def test_cannot_delete_event_with_active_rides(client, db):
    owner = make_user(db, email="owner@example.com")
    event = make_event(db, owner_email=owner.email)
    make_ride(db, event.id)

    login(client, owner)
    res = client.delete(f"/api/events/{event.id}")
    assert res.status_code == 400


def test_owner_can_delete_event_they_have_access_to(client, db):
    """Regression: creating an event grants the creator a user_events row,
    and that row used to block the delete with an FK violation (500)."""
    owner = make_user(db)
    login(client, owner)
    event_id = client.post("/api/events", json={"name": "Fest", "date": _future_date(), "owner_phone": "0501234567"}).json()["id"]

    assert client.delete(f"/api/events/{event_id}").status_code == 200
    assert client.get("/api/me/events").json() == []
