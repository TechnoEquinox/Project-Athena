# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Connor Bailey

"""Deciding which emails to send, and sending them.

Booking changes add rows to email_queue (the on_* functions below, called from scheduling.py).
A separate "mailer" container runs process_due() every few seconds and sends the rows that
are due. The web app never talks to the mail server for these, so a slow or broken mail
server can never hold up booking an appointment.
"""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from flask import current_app
from sqlalchemy import delete, select, update

from .auth import clock
from .email_content import DEFAULTS, booking_values, render
from .email_send import EmailError, send_email, smtp_configured, valid_address
from .extensions import db
from .models import Booking, Client, EmailQueue, EmailSettings, EmailTemplate, Location, Tech

REMINDER_LEAD = timedelta(hours=24)
FOLLOWUP_DELAY = timedelta(hours=24)
RETRY_DELAYS = (timedelta(minutes=5), timedelta(minutes=15), timedelta(hours=1))
MAX_ATTEMPTS = len(RETRY_DELAYS) + 1
KEEP_FINISHED_FOR = timedelta(days=90)
BATCH = 25

# The booking status each kind of email is still true for, checked again just before sending.
STATUS_FOR = {
    "confirmation": "scheduled", "reminder": "scheduled", "rescheduled": "scheduled",
    "cancelled": "cancelled", "followup": "completed",
}

# ---------- settings and templates ----------

def get_settings() -> EmailSettings:
    """The one settings row, created (not yet committed) if it does not exist."""
    row = db.session.get(EmailSettings, 1)
    if row is None:
        row = EmailSettings(settings_id=1, enabled=False, library_name="", library_phone="", library_address="")
        db.session.add(row)
        db.session.flush()
    return row


def get_template(kind: str) -> tuple[bool, str, str]:
    """(enabled, subject, body_html): the saved template, or the built-in wording."""
    row = db.session.get(EmailTemplate, kind)
    if row is not None:
        return row.enabled, row.subject, row.body_html
    return True, DEFAULTS[kind]["subject"], DEFAULTS[kind]["body_html"]


def _tz() -> ZoneInfo:
    return ZoneInfo(current_app.config.get("LIBRARY_TIMEZONE", "America/New_York"))


# ---------- adding to the queue ----------

def _wanted(kind: str) -> bool:
    """Is this kind of email switched on, with the server able to send it?"""
    return get_settings().enabled and smtp_configured() and get_template(kind)[0]


def _enqueue(booking: Booking, kind: str, send_at: datetime, old_starts_at: datetime | None = None) -> None:
    # Someone who is not a client yet has no email on record, so nothing is sent until the client record exists.
    if booking.client_id is not None and _wanted(kind):
        db.session.add(EmailQueue(
            booking_id=booking.booking_id, kind=kind, send_at=send_at, old_starts_at=old_starts_at,
        ))


def cancel_pending(booking_id: int, kinds: tuple[str, ...] | None = None) -> None:
    stmt = update(EmailQueue).where(EmailQueue.booking_id == booking_id, EmailQueue.status == "pending")
    if kinds:
        stmt = stmt.where(EmailQueue.kind.in_(kinds))
    db.session.execute(stmt.values(status="cancelled"))


def _schedule_reminder(booking: Booking) -> None:
    """Replace any waiting reminder with one 24 hours before the (new) start time."""
    cancel_pending(booking.booking_id, ("reminder",))
    send_at = booking.starts_at - REMINDER_LEAD
    if send_at > clock.now():
        _enqueue(booking, "reminder", send_at)


def on_booking_created(booking: Booking) -> None:
    _enqueue(booking, "confirmation", clock.now())
    _schedule_reminder(booking)


def on_client_linked(booking: Booking) -> None:
    """The client record now exists. A booking still ahead of us gets its 24-hour reminder (if that time has not
    passed). No late confirmation is sent, and a booking already under way gets nothing now: its follow-up is
    queued when it is marked completed, which needs the client record."""
    if booking.status == "scheduled":
        _schedule_reminder(booking)


def on_rescheduled(booking: Booking, old_starts_at: datetime) -> None:
    cancel_pending(booking.booking_id, ("confirmation", "rescheduled"))
    _enqueue(booking, "rescheduled", clock.now(), old_starts_at)
    _schedule_reminder(booking)


def on_status_changed(booking: Booking, old_status: str) -> None:
    """Called after booking.status changed from old_status."""
    new = booking.status
    # Anything still waiting was written for the old situation.
    cancel_pending(booking.booking_id, ("confirmation", "reminder", "rescheduled", "followup"))
    if new == "cancelled":
        _enqueue(booking, "cancelled", clock.now())
    elif new == "completed":
        _enqueue(booking, "followup", clock.now() + FOLLOWUP_DELAY)
    elif new == "scheduled":   # reopened
        if old_status == "cancelled":
            _enqueue(booking, "confirmation", clock.now())
        _schedule_reminder(booking)
    # no_show: nothing is sent


def on_booking_deleted(booking_id: int) -> None:
    cancel_pending(booking_id)


# ---------- sending ----------

def _finish(row: EmailQueue, status: str, note: str | None = None) -> None:
    row.status = status
    row.last_error = note
    if status == "sent":
        row.sent_at = clock.now()


def _deliver(row: EmailQueue, now: datetime) -> None:
    """Send one row, or mark why it was not sent. Never raises."""
    booking = db.session.get(Booking, row.booking_id)
    client = db.session.get(Client, booking.client_id) if booking and booking.client_id is not None else None
    if booking is None or booking.deleted_at is not None or client is None or client.deleted_at is not None:
        return _finish(row, "skipped", "The appointment or client was removed.")
    if booking.status != STATUS_FOR[row.kind]:
        return _finish(row, "skipped", "The appointment changed before this was sent.")
    if row.kind == "reminder" and booking.starts_at <= now:
        return _finish(row, "skipped", "The appointment had already started.")
    if not valid_address(client.email):
        return _finish(row, "skipped", "The client has no valid email address.")
    settings = get_settings()
    enabled, subject, body = get_template(row.kind)
    if not (settings.enabled and enabled):
        return _finish(row, "skipped", "This email was switched off.")

    tech = db.session.get(Tech, booking.tech_id)
    location = db.session.get(Location, booking.location_id) if booking.location_id else None
    values = booking_values(booking, client, tech, settings, _tz(), row.old_starts_at, location)
    subject_text, html_body, text_body = render(subject, body, values)
    try:
        send_email(
            client.email, subject_text, html_body, text_body,
            from_name=settings.library_name, reply_to=settings.reply_to,
        )
    except EmailError as exc:
        row.attempts += 1
        if exc.permanent or row.attempts >= MAX_ATTEMPTS:
            return _finish(row, "failed", str(exc)[:300])
        row.last_error = str(exc)[:300]
        row.send_at = now + RETRY_DELAYS[row.attempts - 1]
        return
    row.attempts += 1
    _finish(row, "sent")


def process_due(limit: int = BATCH) -> int:
    """Send the emails that are due. Returns how many rows were handled."""
    if not smtp_configured():
        return 0
    handled = 0
    while handled < limit:
        now = clock.now()
        row = db.session.scalar(
            select(EmailQueue)
            .where(EmailQueue.status == "pending", EmailQueue.send_at <= now)
            .order_by(EmailQueue.send_at, EmailQueue.queue_id)
            .limit(1).with_for_update(skip_locked=True)
        )
        if row is None:
            break
        _deliver(row, now)
        db.session.commit()   # one row at a time, so a crash cannot resend a batch
        handled += 1
    return handled


def purge_finished() -> int:
    """Drop old finished rows so the table does not grow forever."""
    cutoff = clock.now() - KEEP_FINISHED_FOR
    result = db.session.execute(
        delete(EmailQueue).where(EmailQueue.status != "pending", EmailQueue.created_at < cutoff)
    )
    db.session.commit()
    return result.rowcount or 0