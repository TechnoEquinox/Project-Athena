# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Connor Bailey

"""What Athena's emails say: the built-in wording, the {placeholders}, and turning a template into a finished message."""

import html
import re
from datetime import datetime, timedelta
from html.parser import HTMLParser
from zoneinfo import ZoneInfo

import nh3

from .models import EMAIL_KINDS

LABELS = {
    "confirmation": ("Confirmation", "Sent right after an appointment is booked."),
    "reminder": ("Reminder", "Sent 24 hours before the appointment. Skipped if it was booked less than 24 hours ahead."),
    "followup": ("Follow-up", "Sent 24 hours after a navigator marks the appointment completed."),
    "rescheduled": ("Rescheduled", "Sent when an appointment is moved to a new time."),
    "cancelled": ("Cancelled", "Sent when an appointment is cancelled."),
}

PLACEHOLDERS = {
    "client_first_name": "The client's first name",
    "client_last_name": "The client's last name",
    "navigator_name": "The Digital Navigator's full name",
    "appointment_date": "The appointment date, like Tuesday, March 4, 2031",
    "appointment_time": "The appointment time, like 2:30 PM",
    "library_name": "Your library's name (Email settings)",
    "library_phone": "Your contact phone number (Email settings)",
    "appointment_location": "The location the appointment was booked at",
    "library_address": "Your library's address (Email settings)",
}
RESCHEDULED_ONLY = {
    "old_appointment_date": "The date the appointment was moved from",
    "old_appointment_time": "The time the appointment was moved from",
}


def placeholders_for(kind: str) -> dict[str, str]:
    return {**PLACEHOLDERS, **(RESCHEDULED_ONLY if kind == "rescheduled" else {})}

SIGNATURE = "<p>Thank you,<br>{library_name}<br>{library_address}</p>"

DEFAULTS = {
    "confirmation": {
        "subject": "Your appointment on {appointment_date} is confirmed",
        "body_html": (
            "<p>Hello {client_first_name},</p>"
            "<p>Your appointment with {navigator_name} is confirmed for "
            "<strong>{appointment_date} at {appointment_time}</strong>.</p>"
            "<p>Where: {appointment_location}</p>"
            "<p>If you need to change or cancel it, please call us at {library_phone}.</p>" + SIGNATURE
        ),
    },
    "reminder": {
        "subject": "Reminder: your appointment is on {appointment_date}",
        "body_html": (
            "<p>Hello {client_first_name},</p>"
            "<p>This is a reminder about your appointment with {navigator_name} on "
            "<strong>{appointment_date} at {appointment_time}</strong>.</p>"
            "<p>Where: {appointment_location}</p>"
            "<p>If you can no longer make it, please call us at {library_phone}.</p>" + SIGNATURE
        ),
    },
    "followup": {
        "subject": "Thank you for visiting {library_name}",
        "body_html": (
            "<p>Hello {client_first_name},</p>"
            "<p>Thank you for meeting with {navigator_name}. We hope your appointment was helpful.</p>"
            "<p>If you have more questions, please call us at {library_phone} to book another appointment.</p>"
            + SIGNATURE
        ),
    },
    "rescheduled": {
        "subject": "Your appointment has been moved to {appointment_date}",
        "body_html": (
            "<p>Hello {client_first_name},</p>"
            "<p>Your appointment with {navigator_name} has been moved from {old_appointment_date} at "
            "{old_appointment_time} to <strong>{appointment_date} at {appointment_time}</strong>.</p>"
            "<p>Where: {appointment_location}</p>"
            "<p>If this new time does not work for you, please call us at {library_phone}.</p>" + SIGNATURE
        ),
    },
    "cancelled": {
        "subject": "Your appointment on {appointment_date} has been cancelled",
        "body_html": (
            "<p>Hello {client_first_name},</p>"
            "<p>Your appointment with {navigator_name} on {appointment_date} at {appointment_time} "
            "has been cancelled.</p>"
            "<p>To book a new appointment, please call us at {library_phone}.</p>" + SIGNATURE
        ),
    },
}
assert set(DEFAULTS) == set(LABELS) == set(EMAIL_KINDS)

# ---------- cleaning what an admin types ----------

ALLOWED_TAGS = {"p", "br", "strong", "em", "u", "a"}
ALLOWED_SCHEMES = {"http", "https", "mailto"}
PLACEHOLDER = re.compile(r"\{([A-Za-z0-9_]*)\}")


def clean_html(raw: str) -> str:
    """Keep only bold, italic, underline, links and line breaks. Everything else is removed,
    and links may only be http, https or mailto."""
    return nh3.clean(
        raw, tags=ALLOWED_TAGS, attributes={"a": {"href"}},
        url_schemes=ALLOWED_SCHEMES, link_rel="noopener noreferrer",
    ).strip()


def unknown_placeholders(text: str, kind: str) -> list[str]:
    allowed = placeholders_for(kind)
    return sorted({m for m in PLACEHOLDER.findall(text) if m not in allowed})


# ---------- turning a template into a message ----------

def _fill(text: str, values: dict[str, str], *, escape: bool) -> str:
    def swap(match):
        value = values.get(match.group(1))
        if value is None:
            return match.group(0)
        return html.escape(value) if escape else value
    return PLACEHOLDER.sub(swap, text)


class _ToText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._href: str | None = None
        self._link_start = 0

    def handle_starttag(self, tag, attrs):
        if tag == "br":
            self.parts.append("\n")
        elif tag == "a":
            self._href = dict(attrs).get("href")
            self._link_start = len(self.parts)

    def handle_endtag(self, tag):
        if tag == "p":
            self.parts.append("\n\n")
        elif tag == "a" and self._href:
            if "".join(self.parts[self._link_start:]).strip() != self._href:
                self.parts.append(f" ({self._href})")
            self._href = None

    def handle_data(self, data):
        self.parts.append(data)


def html_to_text(body: str) -> str:
    parser = _ToText()
    parser.feed(body)
    parser.close()
    return re.sub(r"\n{3,}", "\n\n", "".join(parser.parts)).strip() + "\n"


def render(subject: str, body_html: str, values: dict[str, str]) -> tuple[str, str, str]:
    """(subject, html, plain text) with the placeholders filled in. Client-supplied values are
    escaped, so a client named <b>Bob</b> cannot change how the email looks."""
    filled_subject = " ".join(_fill(subject, values, escape=False).split())
    filled_body = _fill(body_html, values, escape=True)
    shell = (
        '<html><body style="margin:0;padding:16px;font-family:Arial,Helvetica,sans-serif;'
        f'font-size:15px;line-height:1.5;color:#1f2937;">{filled_body}</body></html>'
    )
    return filled_subject, shell, html_to_text(filled_body)


# ---------- the values that go into the placeholders ----------

def _date(dt: datetime, tz: ZoneInfo) -> str:
    return dt.astimezone(tz).strftime("%A, %B %-d, %Y")


def _time(dt: datetime, tz: ZoneInfo) -> str:
    return dt.astimezone(tz).strftime("%-I:%M %p")


def booking_values(booking, client, tech, settings, tz: ZoneInfo, old_starts_at: datetime | None = None, location=None) -> dict[str, str]:
    values = {
        "client_first_name": client.first_name,
        "client_last_name": client.last_name,
        "navigator_name": f"{tech.first_name} {tech.last_name}",
        "appointment_date": _date(booking.starts_at, tz),
        "appointment_time": _time(booking.starts_at, tz),
        # Bookings made before locations existed (or by a library with none set up) fall back to the address.
        "appointment_location": location.name if location else settings.library_address,
        "library_name": settings.library_name,
        "library_phone": settings.library_phone,
        "library_address": settings.library_address,
    }
    if old_starts_at is not None:
        values["old_appointment_date"] = _date(old_starts_at, tz)
        values["old_appointment_time"] = _time(old_starts_at, tz)
    return values


def sample_values(settings, tz: ZoneInfo, now: datetime) -> dict[str, str]:
    """Made-up appointment details for test emails: next week at 2:30 PM, moved from two days earlier at 10:00 AM."""
    local = (now.astimezone(tz) + timedelta(days=7)).replace(hour=14, minute=30, second=0, microsecond=0)
    earlier = (local - timedelta(days=2)).replace(hour=10, minute=0)
    return {
        "client_first_name": "Alex",
        "client_last_name": "Sample",
        "navigator_name": "Pat Navigator",
        "appointment_date": _date(local, tz),
        "appointment_time": _time(local, tz),
        "old_appointment_date": _date(earlier, tz),
        "old_appointment_time": _time(earlier, tz),
        "appointment_location": "Main Library",
        "library_name": settings.library_name,
        "library_phone": settings.library_phone,
        "library_address": settings.library_address,
    }