# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Connor Bailey

from datetime import timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app import email_queue
from app.email_content import clean_html, html_to_text, render, unknown_placeholders
from app.email_send import EmailError
from app.extensions import db
from app.models import AuditLog, Client, EmailQueue, EmailSettings, EmailTemplate
from tests.test_appointments import api, login_as
from tests.test_scheduling import BASE, MONDAY, admin, at, book, configured, guest, places, s  # noqa: F401 (fixtures)

EMAIL = "/api/admin/email"

@pytest.fixture
def smtp(app, monkeypatch):
    """Pretend the server has a mail server set up."""
    monkeypatch.setitem(app.config, "SMTP_HOST", "smtp.test")
    monkeypatch.setitem(app.config, "SMTP_FROM", "athena@library.test")


@pytest.fixture
def on(app, smtp):
    """Emails switched on, as an admin would on the Email tab."""
    with app.app_context():
        db.session.add(EmailSettings(settings_id=1, enabled=True, library_name="Test Library",
                                     library_phone="555-0100", library_address="Main desk"))
        db.session.commit()


@pytest.fixture
def sent(monkeypatch):
    """Capture what would have been sent instead of contacting a mail server."""
    out = []
    monkeypatch.setattr(email_queue, "send_email", lambda to, subject, html, text, **kw: out.append(
        {"to": to, "subject": subject, "html": html, "text": text, **kw}))
    return out


def rows(app):
    with app.app_context():
        return [(r.kind, r.status) for r in db.session.scalars(select(EmailQueue).order_by(EmailQueue.queue_id))]


def run_mailer(app):
    with app.app_context():
        return email_queue.process_due()


# ---------- the wording ----------

def test_clean_html_keeps_formatting_and_drops_everything_else():
    dirty = ('<p onclick="x()">Hi <strong>there</strong> <em>you</em> <u>all</u> '
             '<a href="https://example.org" target="_blank" onclick="x()">link</a>'
             '<script>alert(1)</script><img src=x onerror=y><a href="javascript:alert(1)">bad</a></p>')
    cleaned = clean_html(dirty)
    assert "<strong>there</strong>" in cleaned and "<em>you</em>" in cleaned and "<u>all</u>" in cleaned
    assert 'href="https://example.org"' in cleaned and 'rel="noopener noreferrer"' in cleaned
    for bad in ("script", "onclick", "onerror", "javascript:", "<img", "alert"):
        assert bad not in cleaned


def test_unknown_placeholders_are_found_per_kind():
    assert unknown_placeholders("Hi {client_first_name} {nope}", "confirmation") == ["nope"]
    assert unknown_placeholders("{old_appointment_date}", "rescheduled") == []
    assert unknown_placeholders("{old_appointment_date}", "confirmation") == ["old_appointment_date"]


def test_render_escapes_client_supplied_values():
    subject, body, text = render("Hi {client_first_name}", "<p>Dear {client_first_name}</p>",
                                 {"client_first_name": "<b>Bo</b>\r\nBcc: x@y.z"})
    assert "\n" not in subject and "\r" not in subject
    assert "&lt;b&gt;Bo&lt;/b&gt;" in body and "<b>Bo</b>" not in body
    assert "<b>Bo</b>" in text   # plain text is not HTML


def test_plain_text_version_shows_link_addresses():
    assert html_to_text('<p>Call <a href="https://x.org/a">us</a></p><p>Bye<br>Team</p>') == \
        "Call us (https://x.org/a)\n\nBye\nTeam\n"


def test_google_app_passwords_lose_their_spaces():
    from app.config import clean_smtp_password
    assert clean_smtp_password("smtp.gmail.com", "abcd efgh ijkl mnop") == "abcdefghijklmnop"
    assert clean_smtp_password("mail.example.org", "keep my spaces") == "keep my spaces"

def test_address_check_accepts_normal_addresses_and_rejects_junk():
    from app.email_send import valid_address
    for good in ("a@b.co", "first.last+tag@mail.example.org", "x@sub.domain.example.com"):
        assert valid_address(good), good
    for bad in (None, "", "a", "a@b", "a@b.", "a@.b", "a@b..c", "@b.c", "a@@b.c", "a b@c.d",
                "a@b.c,d@e.f", "<a@b.c>", "a@b.c;", "a@b.c\n", "x" * 250 + "@b.co"):
        assert not valid_address(bad), bad


def test_address_check_stays_fast_on_hostile_input():
    import time
    from app.email_send import ADDRESS, valid_address
    hostile = "!@" + "!." * 20000 + " "
    start = time.perf_counter()
    assert not ADDRESS.match(hostile)       # the pattern itself, with no length cap in front of it
    assert not valid_address(hostile)
    assert time.perf_counter() - start < 0.5

# ---------- queueing ----------

def test_nothing_is_queued_while_email_is_off(app, client, admin, s, configured, smtp):
    assert book(client, admin.csrf, at(9), s.ada, s.pat).status_code == 201
    assert rows(app) == []


def test_booking_queues_a_confirmation_and_a_reminder(app, client, admin, s, configured, on):
    assert book(client, admin.csrf, at(9), s.ada, s.pat).status_code == 201
    assert rows(app) == [("confirmation", "pending"), ("reminder", "pending")]
    with app.app_context():
        reminder = db.session.scalar(select(EmailQueue).where(EmailQueue.kind == "reminder"))
        assert reminder.send_at == at(9) - timedelta(hours=24)


def test_a_booking_less_than_a_day_away_has_no_reminder(app, client, admin, s, configured, on, monkeypatch):
    # Only the email code sees this "now", so the login session stays valid.
    monkeypatch.setattr(email_queue, "clock", SimpleNamespace(now=lambda: at(9) - timedelta(hours=5)))
    assert book(client, admin.csrf, at(9), s.ada, s.pat).status_code == 201
    assert rows(app) == [("confirmation", "pending")]


def test_a_turned_off_email_is_not_queued(app, client, admin, s, configured, on):
    with app.app_context():
        db.session.add(EmailTemplate(kind="reminder", enabled=False, subject="x", body_html="<p>x</p>"))
        db.session.commit()
    book(client, admin.csrf, at(9), s.ada, s.pat)
    assert rows(app) == [("confirmation", "pending")]


def test_rescheduling_replaces_the_reminder_and_queues_a_notice(app, client, admin, s, configured, on, sent):
    booking = book(client, admin.csrf, at(9), s.ada, s.pat).get_json()["booking"]
    run_mailer(app)   # the confirmation goes out
    resp = api(client, admin.csrf, "PATCH", f"{BASE}/bookings/{booking['booking_id']}", {"starts_at": at(10).isoformat()})
    assert resp.status_code == 200
    assert rows(app) == [
        ("confirmation", "sent"), ("reminder", "cancelled"), ("rescheduled", "pending"), ("reminder", "pending"),
    ]
    run_mailer(app)
    last = sent[-1]
    assert "moved" in last["subject"] and "9:00 AM" in last["text"] and "10:00 AM" in last["text"]


def test_cancelling_stops_the_reminder_and_sends_a_cancellation(app, client, admin, s, configured, on, sent):
    booking = book(client, admin.csrf, at(9), s.ada, s.pat).get_json()["booking"]
    api(client, admin.csrf, "PATCH", f"{BASE}/bookings/{booking['booking_id']}", {"status": "cancelled"})
    assert rows(app) == [("confirmation", "cancelled"), ("reminder", "cancelled"), ("cancelled", "pending")]
    run_mailer(app)
    assert [m["to"] for m in sent] == ["ada@example.org"]
    assert "cancelled" in sent[0]["subject"]


def test_completing_queues_a_follow_up_for_24_hours_later(app, client, admin, s, configured, on, fake_clock, sent):
    booking = book(client, admin.csrf, at(9), s.ada, s.pat).get_json()["booking"]
    api(client, admin.csrf, "PATCH", f"{BASE}/bookings/{booking['booking_id']}", {"status": "completed"})
    with app.app_context():
        followup = db.session.scalar(select(EmailQueue).where(EmailQueue.kind == "followup"))
        assert followup.send_at == fake_clock.t + timedelta(hours=24)
        assert followup.status == "pending"
    assert run_mailer(app) == 0   # the follow-up is not due yet, and the old confirmation was withdrawn
    fake_clock.advance(hours=25)
    assert run_mailer(app) == 1
    assert "Thank you" in sent[0]["subject"] or "Thank you" in sent[0]["text"]


def test_a_no_show_sends_nothing(app, client, admin, s, configured, on):
    booking = book(client, admin.csrf, at(9), s.ada, s.pat).get_json()["booking"]
    api(client, admin.csrf, "PATCH", f"{BASE}/bookings/{booking['booking_id']}", {"status": "no_show"})
    assert [r for r in rows(app) if r[1] == "pending"] == []


# ---------- someone who is not a client yet ----------

def test_someone_who_is_not_a_client_yet_gets_no_emails(app, client, admin, s, configured, on, sent):
    bid = guest(client, admin.csrf, at(9), s.pat).get_json()["booking"]["booking_id"]
    api(client, admin.csrf, "PATCH", f"{BASE}/bookings/{bid}", {"starts_at": at(10).isoformat()})
    api(client, admin.csrf, "PATCH", f"{BASE}/bookings/{bid}", {"status": "cancelled"})
    api(client, admin.csrf, "PATCH", f"{BASE}/bookings/{bid}", {"status": "scheduled"})
    assert rows(app) == []
    assert run_mailer(app) == 0 and sent == []


def test_a_client_record_made_ahead_of_time_brings_the_reminder_but_no_late_confirmation(app, client, admin, s, configured, on):
    bid = guest(client, admin.csrf, at(9), s.pat).get_json()["booking"]["booking_id"]
    api(client, admin.csrf, "PUT", f"{BASE}/bookings/{bid}/client", {"client_id": s.ada})
    assert rows(app) == [("reminder", "pending")]
    with app.app_context():
        reminder = db.session.scalar(select(EmailQueue))
        assert reminder.send_at == at(9) - timedelta(hours=24)


def test_a_client_record_made_less_than_a_day_before_gets_no_reminder(app, client, admin, s, configured, on, monkeypatch):
    from app.auth import clock
    bid = guest(client, admin.csrf, at(9), s.pat).get_json()["booking"]["booking_id"]
    monkeypatch.setattr(clock, "now", lambda: at(9) - timedelta(hours=3))
    api(client, admin.csrf, "PUT", f"{BASE}/bookings/{bid}/client", {"client_id": s.ada})
    assert rows(app) == []


def test_a_client_record_made_during_the_appointment_still_gets_the_follow_up(app, client, admin, s, configured, on, fake_clock, sent):
    bid = guest(client, admin.csrf, at(9), s.pat).get_json()["booking"]["booking_id"]
    api(client, admin.csrf, "PUT", f"{BASE}/bookings/{bid}/client", {"client_id": s.ada})
    api(client, admin.csrf, "PATCH", f"{BASE}/bookings/{bid}", {"status": "completed"})
    with app.app_context():
        followup = db.session.scalar(select(EmailQueue).where(EmailQueue.kind == "followup"))
        assert followup.status == "pending" and followup.send_at == fake_clock.t + timedelta(hours=24)
    fake_clock.advance(hours=25)
    assert run_mailer(app) == 1 and sent[0]["to"] == "ada@example.org"


# ---------- sending ----------

def test_the_address_is_read_from_the_client_when_sending(app, client, admin, s, configured, on, sent):
    book(client, admin.csrf, at(9), s.ada, s.pat)
    with app.app_context():
        db.session.get(Client, s.ada).email = "new@example.org"
        db.session.commit()
    run_mailer(app)
    assert sent[0]["to"] == "new@example.org"
    assert "Ada" in sent[0]["text"] and "Pat Lee" in sent[0]["text"] and "Main desk" in sent[0]["text"]
    assert sent[0]["from_name"] == "Test Library"

def test_the_email_names_the_location_the_appointment_was_booked_at(app, client, admin, s, configured, on, sent, places):
    book(client, admin.csrf, at(9), s.ada, s.pat, location_id=places.main)
    run_mailer(app)
    assert "Where: Main Library" in sent[0]["text"]
    assert sent[0]["text"].rstrip().endswith("Main desk")  # the library address closes the email


def test_a_booking_without_a_location_falls_back_to_the_library_address(app, client, admin, s, configured, on, sent):
    book(client, admin.csrf, at(9), s.ada, s.pat)
    run_mailer(app)
    assert "Where: Main desk" in sent[0]["text"]


def test_a_client_without_an_email_is_skipped(app, client, admin, s, configured, on, sent):
    book(client, admin.csrf, at(9), s.bare, s.pat)
    run_mailer(app)
    assert sent == [] and rows(app) == [("confirmation", "skipped"), ("reminder", "pending")]


def test_a_temporary_failure_is_retried_then_given_up_on(app, client, admin, s, configured, on, fake_clock, monkeypatch):
    def broken(*a, **k):
        raise EmailError("Could not reach the mail server")
    monkeypatch.setattr(email_queue, "send_email", broken)
    book(client, admin.csrf, at(9), s.ada, s.pat)
    for _ in range(email_queue.MAX_ATTEMPTS):
        run_mailer(app)
        fake_clock.advance(hours=2)
    assert ("confirmation", "failed") in rows(app)


def test_a_permanent_failure_is_not_retried(app, client, admin, s, configured, on, monkeypatch):
    def refused(*a, **k):
        raise EmailError("rejected", permanent=True)
    monkeypatch.setattr(email_queue, "send_email", refused)
    book(client, admin.csrf, at(9), s.ada, s.pat)
    run_mailer(app)
    assert ("confirmation", "failed") in rows(app)


def test_nothing_is_sent_when_the_booking_changed_meanwhile(app, client, admin, s, configured, on, sent):
    booking = book(client, admin.csrf, at(9), s.ada, s.pat).get_json()["booking"]
    with app.app_context():   # changed behind the queue's back
        from app.models import Booking
        db.session.get(Booking, booking["booking_id"]).status = "cancelled"
        db.session.commit()
    run_mailer(app)
    assert sent == []


# ---------- the admin page's API ----------

@pytest.mark.parametrize("role", ["manager", "navigator"])
def test_only_admins_use_the_email_api(app, client, s, role):
    who = login_as(app, client, role)
    for method, path in (("GET", "/settings"), ("PUT", "/settings"), ("GET", "/templates"),
                         ("PUT", "/templates/reminder"), ("DELETE", "/templates/reminder"), ("POST", "/test")):
        assert api(client, who.csrf, method, EMAIL + path, {}).status_code == 403


def test_signed_out_is_refused(client):
    assert client.get(EMAIL + "/settings").status_code in (401, 403)


def test_settings_cannot_be_enabled_without_a_mail_server(client, admin):
    resp = api(client, admin.csrf, "PUT", EMAIL + "/settings", {"enabled": True, "library_name": "X"})
    assert resp.status_code == 409 and resp.get_json()["error"] == "smtp_not_configured"


def test_settings_round_trip_and_audit(app, client, admin, smtp):
    body = {"enabled": True, "library_name": " Test  Library ", "library_phone": "555", "library_address": "Desk",
            "reply_to": "help@library.test"}
    got = api(client, admin.csrf, "PUT", EMAIL + "/settings", body).get_json()
    assert got["settings"]["library_name"] == "Test Library" and got["smtp"]["configured"] is True
    assert api(client, admin.csrf, "GET", EMAIL + "/settings").get_json()["settings"]["enabled"] is True
    with app.app_context():
        entry = db.session.scalar(select(AuditLog).where(AuditLog.action == "email_settings_updated"))
        assert "reply_to" in entry.detail["fields"] and "help@library.test" not in str(entry.detail)


@pytest.mark.parametrize("patch", [{"reply_to": "nope"}, {"library_name": "x" * 201}, {"enabled": "yes"}, {"surprise": 1}])
def test_bad_settings_are_refused(client, admin, smtp, patch):
    resp = api(client, admin.csrf, "PUT", EMAIL + "/settings", {"library_name": "X", **patch})
    assert resp.status_code == 400


def test_templates_start_with_the_built_in_wording(client, admin):
    templates = api(client, admin.csrf, "GET", EMAIL + "/templates").get_json()["templates"]
    assert [t["kind"] for t in templates] == ["confirmation", "reminder", "followup", "rescheduled", "cancelled"]
    assert all(t["is_default"] and t["subject"] and t["body_html"] for t in templates)


def test_saving_a_template_cleans_it_and_reset_restores_the_default(client, admin):
    body = {"enabled": True, "subject": "Hello {client_first_name}",
            "body_html": '<p>Hi <strong>{client_first_name}</strong><script>x()</script></p>'}
    saved = api(client, admin.csrf, "PUT", EMAIL + "/templates/reminder", body).get_json()["template"]
    assert saved["is_default"] is False and "script" not in saved["body_html"] and "<strong>" in saved["body_html"]
    reset = api(client, admin.csrf, "DELETE", EMAIL + "/templates/reminder").get_json()["template"]
    assert reset["is_default"] is True and reset["subject"] != "Hello {client_first_name}"


@pytest.mark.parametrize("patch", [
    {"subject": ""}, {"subject": "two\nlines"}, {"subject": "x" * 201}, {"body_html": "<p> </p>"},
    {"body_html": "<p>Hi {typo}</p>"}, {"subject": "Hi {old_appointment_date}"}, {"enabled": "yes"},
])
def test_bad_templates_are_refused(client, admin, patch):
    body = {"enabled": True, "subject": "Hi", "body_html": "<p>Hi</p>", **patch}
    assert api(client, admin.csrf, "PUT", EMAIL + "/templates/confirmation", body).status_code == 400


def test_unknown_template_kind_is_not_found(client, admin):
    assert api(client, admin.csrf, "PUT", EMAIL + "/templates/nope", {}).status_code == 404


def test_test_email_uses_sample_details(app, client, admin, smtp, monkeypatch):
    from app import email_routes
    out = []
    monkeypatch.setattr(email_routes, "send_email", lambda to, subject, html, text, **kw: out.append((to, subject, text)))
    resp = api(client, admin.csrf, "POST", EMAIL + "/test",
               {"kind": "confirmation", "to": "admin@library.test", "subject": "Hi {client_first_name}",
                "body_html": "<p>See you {appointment_date}</p>"})
    assert resp.status_code == 200
    to, subject, text = out[0]
    assert to == "admin@library.test" and subject == "[TEST] Hi Alex" and "See you" in text and "{" not in text
    with app.app_context():
        entry = db.session.scalar(select(AuditLog).where(AuditLog.action == "email_test_sent"))
        assert "admin@library.test" not in str(entry.detail)


def test_test_email_reports_a_mail_server_problem(client, admin, smtp, monkeypatch):
    from app import email_routes

    def broken(*a, **k):
        raise EmailError("Could not reach the mail server: timed out")
    monkeypatch.setattr(email_routes, "send_email", broken)
    resp = api(client, admin.csrf, "POST", EMAIL + "/test", {"kind": "reminder", "to": "a@b.co"})
    assert resp.status_code == 502 and "timed out" in resp.get_json()["message"]


@pytest.mark.parametrize("body,status", [({"kind": "nope", "to": "a@b.co"}, 400), ({"kind": "reminder", "to": "nope"}, 400)])
def test_test_email_checks_its_input(client, admin, smtp, body, status):
    assert api(client, admin.csrf, "POST", EMAIL + "/test", body).status_code == status


def test_test_email_needs_a_mail_server(client, admin):
    resp = api(client, admin.csrf, "POST", EMAIL + "/test", {"kind": "reminder", "to": "a@b.co"})
    assert resp.status_code == 409

# ---------- the queue table ----------

def test_queue_table_shows_waiting_sent_and_problem_emails(app, client, admin, s, configured, on, sent, fake_clock):
    assert book(client, admin.csrf, at(9), s.ada, s.pat).status_code == 201
    with app.app_context():   # the test booking is years away, so bring its reminder inside the month
        db.session.scalar(select(EmailQueue).where(EmailQueue.kind == "reminder")).send_at = (
            fake_clock.t + timedelta(days=1))
        db.session.commit()
    emails = client.get(f"{EMAIL}/queue").get_json()["emails"]
    assert [(e["kind"], e["status"]) for e in emails] == [("confirmation", "pending"), ("reminder", "pending")]
    assert emails[0]["client"]["client_id"] == s.ada
    assert emails[0]["client"]["email"]

    run_mailer(app)   # the confirmation is due now
    emails = client.get(f"{EMAIL}/queue").get_json()["emails"]
    assert [(e["kind"], e["status"]) for e in emails] == [("reminder", "pending"), ("confirmation", "sent")]

    with app.app_context():
        row = db.session.scalar(select(EmailQueue).where(EmailQueue.kind == "reminder"))
        row.status, row.last_error, row.send_at = "failed", "Mailbox full", fake_clock.t
        db.session.commit()
    first = client.get(f"{EMAIL}/queue").get_json()["emails"][0]
    assert (first["status"], first["error"]) == ("failed", "Mailbox full")


def test_queue_table_looks_a_month_ahead_and_a_week_back(app, client, admin, s, configured, on, fake_clock):
    assert book(client, admin.csrf, at(9), s.ada, s.pat).status_code == 201
    now = fake_clock.t
    with app.app_context():
        booking_id = db.session.scalar(select(EmailQueue.booking_id).limit(1))
        db.session.query(EmailQueue).delete()

        def add(status, send_at, sent_at=None):
            row = EmailQueue(booking_id=booking_id, kind="reminder", status=status, send_at=send_at, sent_at=sent_at)
            db.session.add(row)
            db.session.flush()
            return row.queue_id

        shown = {
            add("pending", now - timedelta(days=40)),   # overdue: always shown
            add("pending", now + timedelta(days=30)),
            add("sent", now - timedelta(days=20), now - timedelta(days=6)),
            add("failed", now - timedelta(days=6)),
            add("skipped", now - timedelta(days=6)),
        }
        add("pending", now + timedelta(days=32))
        add("sent", now - timedelta(days=8), now - timedelta(days=8))
        add("failed", now - timedelta(days=8))
        add("cancelled", now)
        db.session.commit()
    emails = client.get(f"{EMAIL}/queue").get_json()["emails"]
    assert {e["queue_id"] for e in emails} == shown


def test_queue_table_hides_removed_clients(app, client, admin, s, configured, on, sent, fake_clock):
    assert book(client, admin.csrf, at(9), s.ada, s.pat).status_code == 201
    run_mailer(app)
    with app.app_context():
        db.session.get(Client, s.ada).deleted_at = fake_clock.t
        db.session.commit()
    emails = client.get(f"{EMAIL}/queue").get_json()["emails"]
    assert [(e["status"], e["client"]) for e in emails] == [("sent", None)]


def test_queue_table_is_admin_only(app, client):
    assert client.get(f"{EMAIL}/queue").status_code == 401