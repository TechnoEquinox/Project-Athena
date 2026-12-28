# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Connor Bailey

"""Booking future appointments with a Digital Navigator, and each navigator's availability.

A Booking is a future slot. An Appointment (appointments.py) is a completed session logged
afterwards; the two are deliberately separate.
"""

import re
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from flask import Blueprint, current_app, g, jsonify, request
from sqlalchemy import delete, exists, func, or_, select

from . import audit, email_queue
from .auth import clock
from .auth.middleware import roles_required
from .clients import _get_client, _int_arg
from .extensions import db
from .models import (
    AvailabilityWindow, Booking, Client, Location, Tech, TechAvailability, TimeOff, TimeOffTech, BOOKING_STATUSES,
)
from .scheduling_slots import Busy, Window, generate_slots, week_index, windows_problem
from .validation import ValidationError, _int, _timestamp, clean_name, clean_notes

bp = Blueprint("scheduling", __name__, url_prefix="/api/scheduling")

READERS = ("admin", "manager", "navigator")
WRITERS = ("admin", "navigator")
OWNER_ONLY_STATUSES = ("completed", "no_show") 
HEX_COLOR = re.compile(r"^#[0-9A-Fa-f]{6}$")
HHMM = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
MAX_RANGE = timedelta(days=100)
MAX_TIME_OFF_RANGE = timedelta(days=800)


@bp.after_request
def no_store(response):
    response.headers["Cache-Control"] = "no-store"
    return response


# ---------- helpers ----------

def _bad_request():
    return jsonify(error="bad_request"), 400


def _not_found():
    return jsonify(error="not_found"), 404


def _invalid(field: str, message: str):
    return jsonify(error="validation_failed", field=field, message=message), 400


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat()


def _tz() -> ZoneInfo:
    return ZoneInfo(current_app.config.get("LIBRARY_TIMEZONE", "America/New_York"))


def _hhmm(t: time) -> str:
    return t.strftime("%H:%M")


def _settings(tech_id: int):
    return db.session.get(TechAvailability, tech_id)


def _windows(tech_id: int) -> list[AvailabilityWindow]:
    return list(db.session.scalars(
        select(AvailabilityWindow)
        .where(AvailabilityWindow.tech_id == tech_id)
        .order_by(AvailabilityWindow.week, AvailabilityWindow.weekday, AvailabilityWindow.start_time)
    ))


def _availability_json(tech: Tech, s: TechAvailability | None) -> dict:
    return {
        "tech_id": tech.tech_id,
        "first_name": tech.first_name,
        "last_name": tech.last_name,
        "is_active": tech.is_active,
        "configured": s is not None,
        "appointment_minutes": s.appointment_minutes if s else None,
        "buffer_minutes": s.buffer_minutes if s else None,
        "color": s.color if s else None,
        "cycle_weeks": s.cycle_weeks if s else 1,
        "cycle_start": s.cycle_start.isoformat() if s and s.cycle_start else None,
        "windows": [
            {"week": w.week, "weekday": w.weekday, "start_time": _hhmm(w.start_time), "end_time": _hhmm(w.end_time)}
            for w in _windows(tech.tech_id)
        ] if s else [],
    }

def _location_json(b: Booking) -> dict | None:
    """Where the booked appointment is taking place. Older bookings before locations were added will have no location."""
    loc = db.session.get(Location, b.location_id) if b.location_id else None
    return {"location_id": loc.location_id, "name": loc.name} if loc else None

def _booking_json(b: Booking, client: Client | None, tech: Tech, *, contact: bool = False) -> dict:
    """client is None for someone booked who is not a client yet: client_id is then null and the name is the
    one saved on the booking (blank once it has been erased)."""
    person = (
        {"client_id": client.client_id, "first_name": client.first_name, "last_name": client.last_name}
        if client is not None
        else {"client_id": None, "first_name": b.guest_first_name or "", "last_name": b.guest_last_name or ""}
    )
    data = {
        "booking_id": b.booking_id,
        "starts_at": _iso(b.starts_at),
        "ends_at": _iso(b.ends_at),
        "status": b.status,
        "client": person,
        "tech": {"tech_id": tech.tech_id, "first_name": tech.first_name, "last_name": tech.last_name},
        "location": _location_json(b),
    }
    if contact:
        # Read live from the client so the booking never holds a stale copy.
        data["notes"] = b.notes
        data["created_at"] = _iso(b.created_at)
        if client is not None:
            data["client"].update(phone=client.phone, email=client.email, languages=client.languages or [])
        else:
            data["client"].update(phone=None, email=None, languages=[])
    return data


def _get_booking(booking_id: int) -> Booking | None:
    return db.session.scalar(Booking.active().where(Booking.booking_id == booking_id))


def _audit(action: str, b: Booking, fields=None) -> None:
    """Field NAMES only. Notes never go in the append-only log."""
    detail = {"client_id": b.client_id, "tech_id": b.tech_id}
    if fields is not None:
        detail = {"fields": sorted(fields), **detail}
    audit.record(action, actor=g.user, target_type="booking", target_id=b.booking_id, detail=detail)


def _busy(tech_id: int, around: datetime, *, exclude_id: int | None = None) -> list[Busy]:
    """Scheduled bookings near `around`, for clients that still exist. Someone not yet a client still holds their slot:
    the outer join leaves Client.deleted_at null for them, which passes the check below."""
    lo, hi = around - timedelta(days=1), around + timedelta(days=2)
    stmt = (
        select(Booking)
        .outerjoin(Client, Client.client_id == Booking.client_id)
        .where(
            Booking.tech_id == tech_id, Booking.status == "scheduled",
            Booking.deleted_at.is_(None), Client.deleted_at.is_(None),
            Booking.starts_at < hi, Booking.ends_at > lo,
        )
    )
    if exclude_id is not None:
        stmt = stmt.where(Booking.booking_id != exclude_id)
    return [Busy(b.starts_at, b.ends_at) for b in db.session.scalars(stmt)]

def _covers(tech_id: int):
    """SQL condition: a time-off row that applies to this tech."""
    return or_(
        TimeOff.all_navigators.is_(True),
        exists().where(TimeOffTech.time_off_id == TimeOff.time_off_id, TimeOffTech.tech_id == tech_id),
    )


def _closure(tech_id: int, day: date) -> TimeOff | None:
    """The time-off block that closes this tech on this local date, if any."""
    return db.session.scalars(
        select(TimeOff)
        .where(TimeOff.start_date <= day, TimeOff.end_date >= day, _covers(tech_id))
        .order_by(TimeOff.time_off_id)
    ).first()


def _slots_for(tech_id: int, day: date, *, exclude_id: int | None = None) -> list[datetime]:
    s = _settings(tech_id)
    if s is None or _closure(tech_id, day) is not None:
        return []
    week = week_index(day, s.cycle_start, s.cycle_weeks)
    windows = [
        Window(w.start_time, w.end_time) for w in _windows(tech_id)
        if w.week == week and w.weekday == day.weekday()
    ]
    noon = datetime.combine(day, time(12), tzinfo=_tz())
    return generate_slots(
        day, windows, s.appointment_minutes, s.buffer_minutes,
        _busy(tech_id, noon, exclude_id=exclude_id), _tz(), clock.now(),
    )


def _slot_error(tech_id: int, starts_at: datetime, *, exclude_id: int | None = None):
    """None if starts_at is exactly a slot this tech currently offers."""
    if _settings(tech_id) is None:
        return jsonify(error="not_configured", message="This navigator has no availability set up."), 422
    day = starts_at.astimezone(_tz()).date()
    if starts_at not in _slots_for(tech_id, day, exclude_id=exclude_id):
        return jsonify(error="slot_unavailable", message="That time is no longer available."), 409
    return None

def _outside_availability(tech_id: int, starts_at: datetime, *, exclude_id: int | None = None):
    """(overlaps another appointment, reasons this start is outside the navigator's normal availability).
    No reasons means it is one of the usual open slots. The navigator must have availability set up."""
    day = starts_at.astimezone(_tz()).date()
    if starts_at in _slots_for(tech_id, day, exclude_id=exclude_id):
        return False, []
    s = _settings(tech_id)
    ends_at = starts_at + timedelta(minutes=s.appointment_minutes)
    busy = _busy(tech_id, starts_at, exclude_id=exclude_id)
    if any(b.start < ends_at and starts_at < b.end for b in busy):
        return True, []

    reasons = []
    closure = _closure(tech_id, day)
    if closure:
        reasons.append(f"The navigator has time off that day ({closure.description}).")
    week = week_index(day, s.cycle_start, s.cycle_weeks)
    inside = any(
        datetime.combine(day, w.start_time, tzinfo=_tz()) <= starts_at
        and ends_at <= datetime.combine(day, w.end_time, tzinfo=_tz())
        for w in _windows(tech_id) if w.week == week and w.weekday == day.weekday()
    )
    buffer = timedelta(minutes=s.buffer_minutes)
    if not inside:
        reasons.append("It is outside the navigator's working hours.")
    elif any(b.start < ends_at + buffer and starts_at < b.end + buffer for b in busy):
        reasons.append(f"It is less than {s.buffer_minutes} minutes from another appointment.")
    elif not closure:
        reasons.append("It is not one of the navigator's usual start times.")
    return False, reasons


def _time_problem(tech_id: int, starts_at: datetime, override: bool, *, exclude_id: int | None = None):
    """(error response or None, whether this is an override of the navigator's availability)."""
    if not override or _settings(tech_id) is None:
        return _slot_error(tech_id, starts_at, exclude_id=exclude_id), False
    if starts_at <= clock.now():
        return (jsonify(error="time_in_past", message="Pick a time in the future."), 422), False
    conflict, reasons = _outside_availability(tech_id, starts_at, exclude_id=exclude_id)
    if conflict:   # an override never double-books
        return (jsonify(error="time_conflict", message="That overlaps another appointment."), 409), False
    return None, bool(reasons)


def _tech_for_write(fields_tech_id):
    """Any navigator can book an appointment for any other navigator (including themselves)."""
    if fields_tech_id is not None:
        tech_id = fields_tech_id
    elif g.user.role == "navigator":
        tech_id = g.user.tech_id
    else:
        return None, _invalid("tech_id", "This field is required.")
    tech = db.session.get(Tech, tech_id) if tech_id else None
    if tech is None or not tech.is_active:
        return None, _invalid("tech_id", "No such active tech.")
    return tech, None


def _parse_day(raw: str | None) -> date | None:
    try:
        return date.fromisoformat(raw) if raw else None
    except ValueError:
        return None


# ---------- availability (admin) ----------

def _clean_availability(data: dict):
    allowed = {"appointment_minutes", "buffer_minutes", "color", "windows", "cycle_weeks", "cycle_start"}
    for key in data:
        if key not in allowed:
            raise ValidationError(str(key), "Unknown field.")
    for key in ("appointment_minutes", "color", "windows"):
        if key not in data:
            raise ValidationError(key, "This field is required.")
    minutes = _int(data["appointment_minutes"], "appointment_minutes", low=5, high=240)
    buffer = _int(data.get("buffer_minutes", 0), "buffer_minutes", low=0, high=120)
    color = data["color"]
    if not isinstance(color, str) or not HEX_COLOR.match(color):
        raise ValidationError("color", "Must be a hex color like #2563eb.")
    cycle_weeks = _int(data.get("cycle_weeks", 1), "cycle_weeks", low=1, high=2)
    cycle_start = None
    if cycle_weeks == 2:
        raw_start = data.get("cycle_start")
        try:
            cycle_start = date.fromisoformat(raw_start) if isinstance(raw_start, str) else None
        except ValueError:
            cycle_start = None
        if cycle_start is None:
            raise ValidationError("cycle_start", "Pick the date Week 1 starts on.")
        cycle_start -= timedelta(days=cycle_start.weekday())   # store the Monday of that week
    raw = data["windows"]
    if not isinstance(raw, list) or len(raw) > 80:
        raise ValidationError("windows", "Must be a list of at most 80 time blocks.")
    pairs: list[tuple[int, int, Window]] = []
    for item in raw:
        if not isinstance(item, dict) or not {"weekday", "start_time", "end_time"} <= set(item) <= {
            "week", "weekday", "start_time", "end_time"
        }:
            raise ValidationError("windows", "Each block needs weekday, start_time and end_time.")
        week = _int(item.get("week", 0), "windows", low=0, high=cycle_weeks - 1)
        weekday = _int(item["weekday"], "windows", low=0, high=6)
        times = []
        for key in ("start_time", "end_time"):
            m = HHMM.match(item[key]) if isinstance(item[key], str) else None
            if not m:
                raise ValidationError("windows", "Times must look like 09:00.")
            times.append(time(int(m.group(1)), int(m.group(2))))
        pairs.append((week, weekday, Window(*times)))
    for week in range(cycle_weeks):
        problem = windows_problem([(d, w) for wk, d, w in pairs if wk == week])
        if problem:
            raise ValidationError("windows", problem)
    return minutes, buffer, color.lower(), cycle_weeks, cycle_start, pairs

@bp.get("/availability")
@roles_required("admin")
def list_availability():
    techs = db.session.scalars(select(Tech).where(Tech.is_active.is_(True)).order_by(Tech.last_name, Tech.first_name))
    return jsonify(availability=[_availability_json(t, _settings(t.tech_id)) for t in techs])


@bp.put("/availability/<int:tech_id>")
@roles_required("admin")
def put_availability(tech_id):
    tech = db.session.get(Tech, tech_id)
    if tech is None:
        return _not_found()
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return _bad_request()
    try:
        minutes, buffer, color, cycle_weeks, cycle_start, pairs = _clean_availability(data)
    except ValidationError as exc:
        return _invalid(exc.field, exc.message)

    created = _settings(tech_id) is None
    s = _settings(tech_id)
    if s is None:
        s = TechAvailability(
            tech_id=tech_id, appointment_minutes=minutes, buffer_minutes=buffer, color=color, cycle_weeks=cycle_weeks, cycle_start=cycle_start
        )
        db.session.add(s)
        db.session.flush()
    else:
        s.appointment_minutes, s.buffer_minutes, s.color = minutes, buffer, color
        s.cycle_weeks, s.cycle_start = cycle_weeks, cycle_start
    db.session.execute(delete(AvailabilityWindow).where(AvailabilityWindow.tech_id == tech_id))
    db.session.add_all(
        AvailabilityWindow(tech_id=tech_id, week=wk, weekday=d, start_time=w.start, end_time=w.end)
        for wk, d, w in pairs
    )
    audit.record(
        "navigator_availability_updated", actor=g.user, target_type="tech", target_id=tech_id,
        detail={
            "fields": ["appointment_minutes", "buffer_minutes", "color", "cycle_weeks", "cycle_start", "windows"],
            "created": created,
        },
    )
    db.session.commit()
    return jsonify(availability=_availability_json(tech, s))


# ---------- navigators and slots ----------

@bp.get("/navigators")
@roles_required(*READERS)
def list_navigators():
    """Active techs with their calendar color and visit length. For the filter and the legend."""
    rows = db.session.execute(
        select(Tech, TechAvailability)
        .join(TechAvailability, TechAvailability.tech_id == Tech.tech_id)
        .where(Tech.is_active.is_(True))
        .order_by(Tech.last_name, Tech.first_name)
    ).all()
    return jsonify(navigators=[
        {"tech_id": t.tech_id, "first_name": t.first_name, "last_name": t.last_name,
         "color": s.color, "appointment_minutes": s.appointment_minutes}
        for t, s in rows
    ])


@bp.get("/slots")
@roles_required(*WRITERS)
def list_slots():
    day = _parse_day(request.args.get("date"))
    try:
        tech_id = _int_arg("tech_id", 0, 1)
        exclude = _int_arg("exclude_booking_id", 0, 0) or None
    except ValueError:
        return _bad_request()
    if day is None or not tech_id:
        return _bad_request()
    tech = db.session.get(Tech, tech_id)
    if tech is None or not tech.is_active:
        return _not_found()
    closure = _closure(tech_id, day)
    return jsonify(
        date=day.isoformat(),
        slots=[_iso(s) for s in _slots_for(tech_id, day, exclude_id=exclude)],
        blocked={"description": closure.description} if closure else None,
    )

@bp.get("/slots/check")
@roles_required(*WRITERS)
def check_time():
    """What would be unusual about a custom start time, so the person can be warned before booking it."""
    try:
        tech_id = _int_arg("tech_id", 0, 1)
        exclude = _int_arg("exclude_booking_id", 0, 0) or None
        starts_at = _timestamp(request.args.get("starts_at"), "starts_at")
    except (ValidationError, ValueError):
        return _bad_request()
    tech = db.session.get(Tech, tech_id) if tech_id else None
    if tech is None or not tech.is_active or _settings(tech_id) is None:
        return _not_found()
    conflict, reasons = _outside_availability(tech_id, starts_at, exclude_id=exclude)
    return jsonify(conflict=conflict, reasons=reasons)

# ---------- bookings ----------

@bp.get("/bookings")
@roles_required(*READERS)
def list_bookings():
    """Calendar feed. No phone or email here; the detail endpoint carries those."""
    try:
        start = _timestamp(request.args.get("from"), "from")
        end = _timestamp(request.args.get("to"), "to")
        tech_id = _int_arg("tech_id", 0, 1) or None
    except (ValidationError, ValueError):
        return _bad_request()
    if start >= end or end - start > MAX_RANGE:
        return _bad_request()
    stmt = (
        select(Booking, Client, Tech)
        .outerjoin(Client, Client.client_id == Booking.client_id)   # no client yet: Client is None, deleted_at passes
        .join(Tech, Tech.tech_id == Booking.tech_id)
        .where(Booking.deleted_at.is_(None), Client.deleted_at.is_(None),
               Booking.starts_at >= start, Booking.starts_at < end)
        .order_by(Booking.starts_at, Booking.booking_id)
    )
    if tech_id:
        stmt = stmt.where(Booking.tech_id == tech_id)
    return jsonify(bookings=[_booking_json(b, c, t) for b, c, t in db.session.execute(stmt)])

@bp.get("/clients/<int:client_id>/bookings")
@roles_required(*READERS)
def list_client_bookings(client_id):
    """One client's upcoming appointments, soonest first, for the client page. Only booked
    (scheduled) appointments that have not ended yet; deleted and cancelled ones never appear.
    It reads the same rows as the calendar, so the two always agree."""
    client = _get_client(client_id)
    if client is None:
        return _not_found()
    stmt = (
        select(Booking, Tech)
        .join(Tech, Tech.tech_id == Booking.tech_id)
        .where(Booking.client_id == client_id, Booking.deleted_at.is_(None),
               Booking.status == "scheduled", Booking.ends_at > clock.now())
        .order_by(Booking.starts_at, Booking.booking_id)
    )
    return jsonify(bookings=[_booking_json(b, client, t, contact=True) for b, t in db.session.execute(stmt)])

@bp.get("/bookings/<int:booking_id>")
@roles_required(*READERS)
def get_booking(booking_id):
    row = db.session.execute(
        select(Booking, Client, Tech)
        .outerjoin(Client, Client.client_id == Booking.client_id)
        .join(Tech, Tech.tech_id == Booking.tech_id)
        .where(Booking.booking_id == booking_id, Booking.deleted_at.is_(None), Client.deleted_at.is_(None))
    ).first()
    if row is None:
        return _not_found()
    return jsonify(booking=_booking_json(*row, contact=True))


def _status(value):
    if value not in BOOKING_STATUSES:
        raise ValidationError("status", "Not a valid status.")
    return value

def _flag(value):
    if not isinstance(value, bool):
        raise ValidationError("override", "Must be true or false.")
    return value


def _clean_booking(data: dict, *, partial: bool) -> dict:
    cleaners = {
        "client_id": lambda v: _int(v, "client_id"),
        "guest_first_name": clean_name("guest_first_name"),
        "guest_last_name": clean_name("guest_last_name"),
        "tech_id": lambda v: _int(v, "tech_id"),
        "location_id": lambda v: _int(v, "location_id"),
        "starts_at": _timestamp,
        "notes": clean_notes,
        "status": _status,
        "override": _flag,      # book outside the navigator's normal availability
    }
    for key in data:
        if key not in cleaners or (partial and key in ("client_id", "tech_id", "location_id", "guest_first_name", "guest_last_name")):
            raise ValidationError(str(key), "Unknown field.")
    out = {k: cleaners[k](v) for k, v in data.items()}
    if not partial:
        if "starts_at" not in out:
            raise ValidationError("starts_at", "This field is required.")
        # An existing client, or just a name for someone who is not a client yet. Not both.
        named = [k for k in ("guest_first_name", "guest_last_name") if k in out]
        if "client_id" in out and named:
            raise ValidationError(named[0], "Choose an existing client or give a name, not both.")
        if "client_id" not in out:
            if not named:
                raise ValidationError("client_id", "This field is required.")
            for key in ("guest_first_name", "guest_last_name"):
                if key not in out:
                    raise ValidationError(key, "This field is required.")
    return out


@bp.post("/bookings")
@roles_required(*WRITERS)
def create_booking():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return _bad_request()
    try:
        fields = _clean_booking(data, partial=False)
    except ValidationError as exc:
        return _invalid(exc.field, exc.message)
    if "status" in fields:
        return _invalid("status", "Unknown field.")
    client = None
    if "client_id" in fields:
        client = _get_client(fields["client_id"])
        if client is None:
            return _invalid("client_id", "No such client.")
    if "location_id" in fields:
        loc = db.session.get(Location, fields["location_id"])
        if loc is None or not loc.is_active:
            return _invalid("location_id", "No such active location.")
    tech, error = _tech_for_write(fields.get("tech_id"))
    if error:
        return error
    problem, overridden = _time_problem(tech.tech_id, fields["starts_at"], fields.get("override", False))
    if problem:
        return problem
    s = _settings(tech.tech_id)
    booking = Booking(
        client_id=client.client_id if client else None, tech_id=tech.tech_id, starts_at=fields["starts_at"],
        ends_at=fields["starts_at"] + timedelta(minutes=s.appointment_minutes), notes=fields.get("notes"),
        location_id=fields.get("location_id"),
        guest_first_name=fields.get("guest_first_name"), guest_last_name=fields.get("guest_last_name"),
    )
    db.session.add(booking)
    try:
        db.session.flush()
    except Exception:   # the partial unique index: someone booked this slot a moment ago
        db.session.rollback()
        return jsonify(error="slot_unavailable", message="That time is no longer available."), 409
    names = ["client_id" if client else "guest_name", "starts_at", "tech_id"] + (["location_id"] if booking.location_id else []) + (
        ["notes"] if booking.notes else []
    ) + (["outside_availability"] if overridden else [])
    _audit("booking_created", booking, names)
    email_queue.on_booking_created(booking)
    db.session.commit()
    return jsonify(booking=_booking_json(booking, client, tech, contact=True)), 201


@bp.patch("/bookings/<int:booking_id>")
@roles_required(*WRITERS)
def update_booking(booking_id):
    booking = _get_booking(booking_id)
    client = _get_client(booking.client_id) if booking and booking.client_id is not None else None
    if booking is None or (booking.client_id is not None and client is None):
        return _not_found()
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or not data:
        return _bad_request()
    try:
        fields = _clean_booking(data, partial=True)
    except ValidationError as exc:
        return _invalid(exc.field, exc.message)

    # Any navigator may reschedule, cancel, or delete a colleague's booking, but only the navigator booked, or an admin, records what happened at the appointment.
    if g.user.role == "navigator" and booking.tech_id != g.user.tech_id and "status" in fields and (
        fields["status"] in OWNER_ONLY_STATUSES or booking.status in OWNER_ONLY_STATUSES
    ):
        return jsonify(error="forbidden_field", field="status"), 403
    if fields.get("status") == "completed" and booking.client_id is None:
        return jsonify(
            error="client_required", message="Create the client record before marking this appointment completed.",
        ), 409

    changed = []
    old_start, old_status = booking.starts_at, booking.status
    new_start = fields.get("starts_at")
    if new_start is not None and new_start != booking.starts_at:
        problem, overridden = _time_problem(
            booking.tech_id, new_start, fields.get("override", False), exclude_id=booking.booking_id,
        )
        if problem:
            return problem
        s = _settings(booking.tech_id)
        booking.starts_at = new_start
        booking.ends_at = new_start + timedelta(minutes=s.appointment_minutes)
        changed.append("starts_at")
        if overridden:
            changed.append("outside_availability")
    for key in ("notes", "status"):
        if key in fields and getattr(booking, key) != fields[key]:
            setattr(booking, key, fields[key])
            changed.append(key)
    try:
        db.session.flush()
    except Exception:
        db.session.rollback()
        return jsonify(error="slot_unavailable", message="That time is no longer available."), 409
    if changed:
        _audit("booking_updated", booking, changed)
    if "status" in changed:
        email_queue.on_status_changed(booking, old_status)
    elif "starts_at" in changed and booking.status == "scheduled":
        email_queue.on_rescheduled(booking, old_start)
    db.session.commit()
    tech = db.session.get(Tech, booking.tech_id)
    return jsonify(booking=_booking_json(booking, client, tech, contact=True))


@bp.delete("/bookings/<int:booking_id>")
@roles_required(*WRITERS)
def delete_booking(booking_id):
    booking = _get_booking(booking_id)
    if booking is None:
        return _not_found()
    booking.deleted_at = clock.now()
    booking.guest_first_name = booking.guest_last_name = None   # a deleted booking cannot be restored
    _audit("booking_deleted", booking)
    email_queue.on_booking_deleted(booking.booking_id)
    db.session.commit()
    return jsonify(status="ok")

@bp.put("/bookings/<int:booking_id>/client")
@roles_required(*WRITERS)
def link_booking_client(booking_id):
    """Attach a client record to a booking made for someone who was not a client yet (any navigator may, since
    whoever is with the client creates the record). The name saved on the booking is dropped: the record holds it."""
    booking = _get_booking(booking_id)
    if booking is None:
        return _not_found()
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or set(data) != {"client_id"}:
        return _bad_request()
    try:
        client_id = _int(data["client_id"], "client_id")
    except ValidationError as exc:
        return _invalid(exc.field, exc.message)
    if booking.client_id is not None:
        return jsonify(error="already_linked", message="This appointment already has a client record."), 409
    client = _get_client(client_id)
    if client is None:
        return _invalid("client_id", "No such client.")
    booking.client_id = client.client_id
    booking.guest_first_name = booking.guest_last_name = None
    _audit("booking_client_linked", booking, ["client_id"])
    email_queue.on_client_linked(booking)
    db.session.commit()
    tech = db.session.get(Tech, booking.tech_id)
    return jsonify(booking=_booking_json(booking, client, tech, contact=True))

# ---------- time off (blocked days) ----------

MAX_BLOCK_DAYS = 366


def _time_off_json(block: TimeOff, tech_ids: list[int]) -> dict:
    return {
        "time_off_id": block.time_off_id,
        "start_date": block.start_date.isoformat(),
        "end_date": block.end_date.isoformat(),
        "description": block.description,
        "all_navigators": block.all_navigators,
        "tech_ids": sorted(tech_ids),
    }


def _tech_ids_by_block(block_ids: list[int]) -> dict[int, list[int]]:
    found: dict[int, list[int]] = {b: [] for b in block_ids}
    if block_ids:
        for row in db.session.scalars(select(TimeOffTech).where(TimeOffTech.time_off_id.in_(block_ids))):
            found[row.time_off_id].append(row.tech_id)
    return found


def _clean_time_off(data: dict):
    allowed = {"start_date", "end_date", "description", "all_navigators", "tech_ids"}
    for key in data:
        if key not in allowed:
            raise ValidationError(str(key), "Unknown field.")

    def day(key, required):
        raw = data.get(key)
        if raw is None and not required:
            return None
        try:
            return date.fromisoformat(raw) if isinstance(raw, str) else None
        except ValueError:
            pass
        raise ValidationError(key, "Must be a date like 2030-12-25.")

    start = day("start_date", True)
    if start is None:
        raise ValidationError("start_date", "This field is required.")
    end = day("end_date", False) or start
    if end < start:
        raise ValidationError("end_date", "The last day can't be before the first day.")
    if (end - start).days + 1 > MAX_BLOCK_DAYS:
        raise ValidationError("end_date", "A block can cover at most one year.")

    description = data.get("description")
    if not isinstance(description, str) or not description.strip():
        raise ValidationError("description", "Add a short description, like Christmas.")
    description = description.strip()
    if len(description) > 200:
        raise ValidationError("description", "Must be at most 200 characters.")
    if not all(ch.isprintable() for ch in description):
        raise ValidationError("description", "Contains invalid characters.")

    everyone = data.get("all_navigators", False)
    if not isinstance(everyone, bool):
        raise ValidationError("all_navigators", "Must be true or false.")
    raw_ids = data.get("tech_ids", [])
    if not isinstance(raw_ids, list) or len(raw_ids) > 200:
        raise ValidationError("tech_ids", "Must be a list of navigators.")
    tech_ids = sorted({_int(i, "tech_ids") for i in raw_ids})
    if everyone and tech_ids:
        raise ValidationError("tech_ids", "Leave navigators empty when the block applies to everyone.")
    if not everyone and not tech_ids:
        raise ValidationError("tech_ids", "Pick at least one navigator, or choose all navigators.")
    if tech_ids:
        found = set(db.session.scalars(select(Tech.tech_id).where(Tech.tech_id.in_(tech_ids))))
        if found != set(tech_ids):
            raise ValidationError("tech_ids", "No such navigator.")
    return start, end, description, everyone, tech_ids

def _affected_bookings(block: TimeOff, tech_ids: list[int]) -> int:
    """Scheduled bookings already inside the block. Counted so the admin can be warned; never changed."""
    lo = datetime.combine(block.start_date, time.min, tzinfo=_tz())
    hi = datetime.combine(block.end_date + timedelta(days=1), time.min, tzinfo=_tz())
    stmt = (
        select(func.count())
        .select_from(Booking)
        .outerjoin(Client, Client.client_id == Booking.client_id)
        .where(
            Booking.status == "scheduled", Booking.deleted_at.is_(None), Client.deleted_at.is_(None),
            Booking.starts_at >= lo, Booking.starts_at < hi,
        )
    )
    if not block.all_navigators:
        stmt = stmt.where(Booking.tech_id.in_(tech_ids))
    return db.session.scalar(stmt)

@bp.get("/time-off")
@roles_required(*READERS)
def list_time_off():
    """Blocks that touch [from, to). Every role may read them: they shade the shared calendar."""
    start, end = _parse_day(request.args.get("from")), _parse_day(request.args.get("to"))
    try:
        tech_id = _int_arg("tech_id", 0, 1) or None
    except ValueError:
        return _bad_request()
    if start is None or end is None or start >= end or (end - start) > MAX_TIME_OFF_RANGE:
        return _bad_request()
    stmt = (
        select(TimeOff)
        .where(TimeOff.start_date < end, TimeOff.end_date >= start)
        .order_by(TimeOff.start_date, TimeOff.time_off_id)
    )
    if tech_id:
        stmt = stmt.where(_covers(tech_id))
    blocks = list(db.session.scalars(stmt))
    techs = _tech_ids_by_block([b.time_off_id for b in blocks])
    return jsonify(time_off=[_time_off_json(b, techs[b.time_off_id]) for b in blocks])


def _save_time_off(block: TimeOff, fields, *, created: bool):
    start, end, description, everyone, tech_ids = fields
    block.start_date, block.end_date, block.description, block.all_navigators = start, end, description, everyone
    db.session.add(block)
    db.session.flush()
    db.session.execute(delete(TimeOffTech).where(TimeOffTech.time_off_id == block.time_off_id))
    db.session.add_all(TimeOffTech(time_off_id=block.time_off_id, tech_id=t) for t in tech_ids)
    audit.record(
        "time_off_created" if created else "time_off_updated", actor=g.user,
        target_type="time_off", target_id=block.time_off_id,
        detail={"fields": ["start_date", "end_date", "description", "all_navigators", "tech_ids"]},
    )
    db.session.flush()
    affected = _affected_bookings(block, tech_ids)
    db.session.commit()
    return jsonify(time_off=_time_off_json(block, tech_ids), affected_bookings=affected), 201 if created else 200


@bp.post("/time-off")
@roles_required("admin")
def create_time_off():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return _bad_request()
    try:
        fields = _clean_time_off(data)
    except ValidationError as exc:
        return _invalid(exc.field, exc.message)
    return _save_time_off(TimeOff(), fields, created=True)


@bp.put("/time-off/<int:time_off_id>")
@roles_required("admin")
def update_time_off(time_off_id):
    block = db.session.get(TimeOff, time_off_id)
    if block is None:
        return _not_found()
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return _bad_request()
    try:
        fields = _clean_time_off(data)
    except ValidationError as exc:
        return _invalid(exc.field, exc.message)
    return _save_time_off(block, fields, created=False)


@bp.delete("/time-off/<int:time_off_id>")
@roles_required("admin")
def delete_time_off(time_off_id):
    block = db.session.get(TimeOff, time_off_id)
    if block is None:
        return _not_found()
    audit.record("time_off_deleted", actor=g.user, target_type="time_off", target_id=time_off_id, detail={})
    db.session.delete(block)
    db.session.commit()
    return jsonify(status="ok")