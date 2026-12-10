# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Connor Bailey

"""Out-of-range IDs, numbers and dates get a 400 or 404, never a server error (audit finding L-4)."""

from datetime import date, datetime, timezone

import pytest

from app.auth.passwords import hash_password
from app.extensions import db
from app.models import AppUser, Tech
from app.validation import MAX_ID, ValidationError, _int, _timestamp, parse_timestamp

PASSWORD = "correct horse battery"
TOO_BIG = MAX_ID + 1
HUGE = 99999999999999999999
YEAR_1 = "0001-01-01T00:00:00+14:00"       # overflows when moved to UTC
YEAR_9999 = "9999-12-31T23:59:59-14:00"    # overflows when moved to UTC

@pytest.fixture
def csrf(app, client):
    with app.app_context():
        tech = Tech(first_name="Ada", last_name="Admin", start_date=date(2024, 1, 1))
        db.session.add(tech)
        db.session.flush()
        db.session.add(AppUser(username="boss", password_hash=hash_password(PASSWORD), role="admin", tech_id=tech.tech_id))
        db.session.commit()
    resp = client.post("/api/auth/login", json={"username": "boss", "password": PASSWORD})
    assert resp.status_code == 200
    return resp.get_json()["csrf_token"]

# ---------- the helpers ----------

@pytest.mark.parametrize("text, expected", [
    ("2026-11-02T14:30:00-05:00", datetime(2026, 11, 2, 19, 30, tzinfo=timezone.utc)),
    ("1900-01-01T12:00:00+00:00", datetime(1900, 1, 1, 12, 0, tzinfo=timezone.utc)),
    ("2200-12-31T12:00:00+00:00", datetime(2200, 12, 31, 12, 0, tzinfo=timezone.utc)),
    ("1899-12-31T12:00:00+00:00", None),
    ("2201-01-01T12:00:00+00:00", None),
    (YEAR_1, None),
    (YEAR_9999, None),
    ("2026-11-02T14:30:00", None),            # no time zone
    ("not a date", None),
])
def test_parse_timestamp(text, expected):
    assert parse_timestamp(text) == expected

def test_timestamp_still_explains_a_missing_time_zone():
    with pytest.raises(ValidationError, match="time zone"):
        _timestamp("2026-11-02T14:30:00")

def test_int_has_a_ceiling_even_without_a_high_limit():
    assert _int(MAX_ID, "tech_id") == MAX_ID
    with pytest.raises(ValidationError):
        _int(TOO_BIG, "tech_id")

# ---------- the endpoints the audit and a probe of every route found ----------

@pytest.mark.parametrize("path", [
    f"/api/clients/{TOO_BIG}", f"/api/clients/{HUGE}", f"/api/appointments/{HUGE}",
    f"/api/calls/{HUGE}", f"/api/scheduling/bookings/{HUGE}",
])
def test_ids_too_big_for_the_database_are_not_found(client, csrf, path):
    assert client.get(path).status_code == 404

@pytest.mark.parametrize("method", ["PATCH", "DELETE"])
def test_writes_to_ids_too_big_for_the_database_are_refused(client, csrf, method):
    resp = client.open(f"/api/clients/{HUGE}", method=method, json={}, headers={"X-CSRF-Token": csrf})
    assert 400 <= resp.status_code < 500

@pytest.mark.parametrize("query", [
    f"/api/clients?offset={HUGE}",
    f"/api/appointments?offset={HUGE}", f"/api/appointments?tech_id={TOO_BIG}",
    f"/api/appointments?client_id={HUGE}", f"/api/appointments?location_id={HUGE}",
    f"/api/calls?offset={HUGE}", f"/api/calls?tech_id={HUGE}", f"/api/calls?client_id={HUGE}",
    f"/api/admin/audit?before_id={HUGE}",
    f"/api/appointments?from={YEAR_1}", f"/api/appointments?to={YEAR_9999}",
    f"/api/calls?from={YEAR_1}", f"/api/calls?to={YEAR_9999}",
    f"/api/scheduling/bookings?from={YEAR_1}&to=2026-11-03T00:00:00%2B00:00",
    "/api/stats/appointments?from=9999-01-01&to=9999-12-31",
    "/api/stats/calls?from=9999-01-01&to=9999-12-31&interval=quarter",
    "/api/stats/zips?from=9999-01-01&to=9999-12-31&interval=year",
    "/api/stats/devices?from=0001-01-01&to=0001-12-31",
])
def test_out_of_range_query_values_are_bad_requests(client, csrf, query):
    assert client.get(query.replace("+", "%2B")).status_code == 400

@pytest.mark.parametrize("path, field", [
    ("/api/appointments", "appointment_at"),
    ("/api/calls", "called_at"),
    ("/api/scheduling/bookings", "starts_at"),
])
@pytest.mark.parametrize("value", [YEAR_1, YEAR_9999])
def test_out_of_range_dates_in_a_body_are_bad_requests(client, csrf, path, field, value):
    resp = client.post(path, json={field: value}, headers={"X-CSRF-Token": csrf})
    assert resp.status_code == 400