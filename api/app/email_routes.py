# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Connor Bailey

"""Admin-only: email settings, the wording of each email, and test emails."""
from datetime import timedelta

from flask import Blueprint, current_app, g, jsonify, request
from sqlalchemy import and_, func, or_, select

from . import audit
from .auth import clock
from .auth.middleware import roles_required
from .email_content import (
    DEFAULTS, LABELS, clean_html, html_to_text, placeholders_for, render, sample_values, unknown_placeholders,
)
from .email_queue import _tz, get_settings, get_template
from .email_send import EmailError, send_email, smtp_configured, valid_address
from .extensions import db
from .models import EMAIL_KINDS, Booking, Client, EmailQueue, EmailTemplate

bp = Blueprint("email", __name__, url_prefix="/api/admin/email")

MAX_SUBJECT = 200
MAX_BODY = 20000
MAX_FIELD = 200
QUEUE_AHEAD = timedelta(days=31)    # how far ahead the queue table looks
QUEUE_BEHIND = timedelta(days=7)    # how far back it keeps sent and unsent emails
 

@bp.after_request
def no_store(response):
    response.headers["Cache-Control"] = "no-store"
    return response


def _bad_request():
    return jsonify(error="bad_request"), 400


def _invalid(field: str, message: str):
    return jsonify(error="validation_failed", field=field, message=message), 400


def _text(data: dict, key: str) -> str:
    """A trimmed single-line string up to MAX_FIELD long. Raises ValueError with a message."""
    value = data.get(key, "")
    if not isinstance(value, str):
        raise ValueError("Must be text.")
    value = " ".join(value.split())
    if len(value) > MAX_FIELD:
        raise ValueError(f"Must be {MAX_FIELD} characters or fewer.")
    return value


def _settings_json(row) -> dict:
    return {
        "enabled": row.enabled, "library_name": row.library_name, "library_phone": row.library_phone,
        "library_address": row.library_address, "reply_to": row.reply_to or "",
    }


def _template_json(kind: str) -> dict:
    row = db.session.get(EmailTemplate, kind)
    enabled, subject, body = get_template(kind)
    label, when = LABELS[kind]
    return {
        "kind": kind, "label": label, "when": when,
        "enabled": enabled, "subject": subject, "body_html": body,
        "is_default": row is None,
        "placeholders": [{"token": k, "description": v} for k, v in placeholders_for(kind).items()],
    }


def _queue_summary() -> dict:
    counts = dict(db.session.execute(select(EmailQueue.status, func.count()).group_by(EmailQueue.status)).all())
    last_error = db.session.scalar(
        select(EmailQueue.last_error).where(EmailQueue.status == "failed").order_by(EmailQueue.queue_id.desc()).limit(1)
    )
    return {
        "pending": counts.get("pending", 0), "sent": counts.get("sent", 0), "failed": counts.get("failed", 0),
        "last_failure": last_error,
    }


def _smtp_json() -> dict:
    cfg = current_app.config
    return {
        "configured": smtp_configured(), "host": cfg.get("SMTP_HOST", ""), "port": cfg.get("SMTP_PORT"),
        "security": cfg.get("SMTP_SECURITY"), "from_address": cfg.get("SMTP_FROM", ""),
        "uses_login": bool(cfg.get("SMTP_USERNAME")),
    }


@bp.get("/settings")
@roles_required("admin")
def get_email_settings():
    row = get_settings()
    db.session.commit()   # keeps the settings row if this was the first look
    return jsonify(settings=_settings_json(row), smtp=_smtp_json(), queue=_queue_summary())


@bp.put("/settings")
@roles_required("admin")
def put_email_settings():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return _bad_request()
    unknown = set(data) - {"enabled", "library_name", "library_phone", "library_address", "reply_to"}
    if unknown:
        return _invalid(sorted(unknown)[0], "Unknown field.")
    values = {}
    for key in ("library_name", "library_phone", "library_address", "reply_to"):
        try:
            values[key] = _text(data, key)
        except ValueError:
            return _invalid(key, "Invalid value.")
    name, phone, location, reply_to = (values[k] for k in ("library_name", "library_phone", "library_address", "reply_to"))
    enabled = data.get("enabled", False)
    if not isinstance(enabled, bool):
        return _invalid("enabled", "Must be true or false.")
    if reply_to and not valid_address(reply_to):
        return _invalid("reply_to", "That is not a valid email address.")
    if enabled and not smtp_configured():
        return jsonify(error="smtp_not_configured",
                       message="This server has no mail server set up yet. See the README, then restart Athena."), 409
    if enabled and not name:
        return _invalid("library_name", "Enter your library's name before turning emails on.")

    row = get_settings()
    changed = [k for k, v in (("enabled", enabled), ("library_name", name), ("library_phone", phone),
                              ("library_address", location), ("reply_to", reply_to or None))
               if getattr(row, k) != v]
    row.enabled, row.library_name, row.library_phone = enabled, name, phone
    row.library_address, row.reply_to = location, reply_to or None
    row.updated_at = clock.now()
    if changed:
        audit.record("email_settings_updated", actor=g.user, target_type="email_settings", target_id=1,
                     detail={"fields": changed})
    db.session.commit()
    return jsonify(settings=_settings_json(row), smtp=_smtp_json(), queue=_queue_summary())

def _queue_row(row: EmailQueue, booking: Booking, client: Client | None) -> dict:
    if client is not None and (booking.deleted_at is not None or client.deleted_at is not None):
        client = None   # removed records stay hidden here, as they do everywhere else
    when = row.sent_at if row.status == "sent" else row.send_at
    return {
        "queue_id": row.queue_id, "kind": row.kind, "label": LABELS[row.kind][0], "status": row.status,
        "when": when.isoformat(), "appointment_at": booking.starts_at.isoformat(),
        "attempts": row.attempts, "error": row.last_error,
        "client": None if client is None else {
            "client_id": client.client_id, "first_name": client.first_name, "last_name": client.last_name,
            "email": client.email,
        },
    }

@bp.get("/queue")
@roles_required("admin")
def get_email_queue():
    """Emails due in the next month, plus the ones sent or not sent in the past week.

    Withdrawn emails (status "cancelled") are left out. A row that failed or was skipped has no
    time of its own for that, so send_at (when it was last tried) stands in for it.
    """
    now = clock.now()
    since = now - QUEUE_BEHIND
    found = db.session.execute(
        select(EmailQueue, Booking, Client)
        .join(Booking, Booking.booking_id == EmailQueue.booking_id)
        .outerjoin(Client, Client.client_id == Booking.client_id)
        .where(or_(
            # A removed appointment or client is never emailed, so it is not "waiting".
            and_(EmailQueue.status == "pending", EmailQueue.send_at <= now + QUEUE_AHEAD,
                 Booking.deleted_at.is_(None), Client.client_id.is_not(None), Client.deleted_at.is_(None)),
            and_(EmailQueue.status == "sent", EmailQueue.sent_at >= since),
            and_(EmailQueue.status.in_(("failed", "skipped")), EmailQueue.send_at >= since),
        ))
        .order_by(EmailQueue.send_at, EmailQueue.queue_id)
    ).all()
    rows = [_queue_row(*r) for r in found]
    # Problems first (newest first), then what is waiting (soonest first), then what went out (newest first).
    problems = [r for r in rows if r["status"] in ("failed", "skipped")]
    waiting = [r for r in rows if r["status"] == "pending"]
    sent = sorted((r for r in rows if r["status"] == "sent"), key=lambda r: r["when"])
    return jsonify(emails=problems[::-1] + waiting + sent[::-1])

@bp.get("/templates")
@roles_required("admin")
def list_templates():
    return jsonify(templates=[_template_json(kind) for kind in EMAIL_KINDS])


def _clean_template(kind: str, data: dict):
    """(enabled, subject, body_html) from a request body, or a ready-made error response."""
    subject, body, enabled = data.get("subject"), data.get("body_html"), data.get("enabled", True)
    if not isinstance(enabled, bool):
        return None, _invalid("enabled", "Must be true or false.")
    if not isinstance(subject, str) or not subject.strip():
        return None, _invalid("subject", "Enter a subject.")
    if "\n" in subject or "\r" in subject or len(subject) > MAX_SUBJECT:
        return None, _invalid("subject", f"The subject must be one line of {MAX_SUBJECT} characters or fewer.")
    if not isinstance(body, str) or len(body) > MAX_BODY:
        return None, _invalid("body_html", "The message is missing or too long.")
    body = clean_html(body)
    if not html_to_text(body).strip():
        return None, _invalid("body_html", "The message cannot be empty.")
    bad = unknown_placeholders(subject, kind) + unknown_placeholders(body, kind)
    if bad:
        shown = ", ".join("{" + b + "}" for b in sorted(set(bad)))
        return None, _invalid("body_html", f"Unknown placeholder: {shown}. Use only the ones listed below the editor.")
    return (enabled, subject.strip(), body), None


@bp.put("/templates/<kind>")
@roles_required("admin")
def put_template(kind):
    if kind not in EMAIL_KINDS:
        return jsonify(error="not_found"), 404
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return _bad_request()
    cleaned, error = _clean_template(kind, data)
    if error:
        return error
    enabled, subject, body = cleaned
    row = db.session.get(EmailTemplate, kind)
    if row is None:
        row = EmailTemplate(kind=kind, enabled=enabled, subject=subject, body_html=body)
        db.session.add(row)
    else:
        row.enabled, row.subject, row.body_html, row.updated_at = enabled, subject, body, clock.now()
    audit.record("email_template_updated", actor=g.user, target_type="email_template", target_id=kind,
                 detail={"enabled": enabled})
    db.session.commit()
    return jsonify(template=_template_json(kind))


@bp.delete("/templates/<kind>")
@roles_required("admin")
def reset_template(kind):
    """Go back to the built-in wording."""
    if kind not in EMAIL_KINDS:
        return jsonify(error="not_found"), 404
    row = db.session.get(EmailTemplate, kind)
    if row is not None:
        db.session.delete(row)
        audit.record("email_template_reset", actor=g.user, target_type="email_template", target_id=kind, detail={})
    db.session.commit()
    return jsonify(template=_template_json(kind))


@bp.post("/test")
@roles_required("admin")
def send_test():
    """Send a sample of one email, with made-up appointment details, to any address."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return _bad_request()
    kind, to = data.get("kind"), data.get("to")
    if kind not in EMAIL_KINDS:
        return _invalid("kind", "Choose which email to test.")
    if not isinstance(to, str) or not valid_address(to.strip()):
        return _invalid("to", "Enter a valid email address.")
    if not smtp_configured():
        return jsonify(error="smtp_not_configured",
                       message="This server has no mail server set up yet. See the README, then restart Athena."), 409
    if "subject" in data or "body_html" in data:   # the editor's unsaved text
        cleaned, error = _clean_template(kind, data)
        if error:
            return error
        _, subject, body = cleaned
    else:
        _, subject, body = get_template(kind)

    settings = get_settings()
    subject_text, html_body, text_body = render(subject, body, sample_values(settings, _tz(), clock.now()))
    try:
        send_email(
            to.strip(), "[TEST] " + subject_text, html_body, text_body,
            from_name=settings.library_name, reply_to=settings.reply_to,
        )
    except EmailError as exc:
        audit.record("email_test_failed", actor=g.user, target_type="email_template", target_id=kind, detail={})
        db.session.commit()
        # EmailError messages are Athena's own plain-language text (plus the mail server's reply),
        # shown only to admins so they can fix their mail settings. Not a stack trace.
        return jsonify(error="send_failed", message=str(exc)), 502
    audit.record("email_test_sent", actor=g.user, target_type="email_template", target_id=kind, detail={})
    db.session.commit()
    return jsonify(status="ok")