from tests.conftest import make_user, login, make_event, make_ride, grant_event_access


def test_leave_event_requires_login(client, db):
    event = make_event(db)
    assert client.delete(f"/api/me/events/{event.id}").status_code == 401


def test_leave_event_removes_access_but_keeps_event(client, db):
    user = make_user(db)
    event = make_event(db)
    grant_event_access(db, user, event.id)
    login(client, user)

    assert client.delete(f"/api/me/events/{event.id}").json() == {"ok": True}
    assert client.get("/api/me/events").json() == []
    assert client.get(f"/api/rides?event_id={event.id}").status_code == 403
    # The event itself belongs to the producer and must survive
    assert any(e["id"] == event.id for e in client.get("/api/events").json())


def test_leave_event_not_in_list_is_404(client, db):
    user = make_user(db)
    event = make_event(db)
    login(client, user)
    assert client.delete(f"/api/me/events/{event.id}").status_code == 404


def test_leave_event_blocked_while_driving(client, db):
    driver = make_user(db, email="driver@example.com")
    event = make_event(db)
    grant_event_access(db, driver, event.id)
    make_ride(db, event.id, driver_email=driver.email)
    login(client, driver)
    assert client.delete(f"/api/me/events/{event.id}").status_code == 400


def test_leave_event_blocked_with_join_request(client, db):
    passenger = make_user(db)
    event = make_event(db)
    grant_event_access(db, passenger, event.id)
    ride = make_ride(db, event.id)
    login(client, passenger)
    assert client.post(f"/api/rides/{ride.id}/join", json={"passenger_name": passenger.name}).status_code == 200
    assert client.delete(f"/api/me/events/{event.id}").status_code == 400
