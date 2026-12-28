# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Connor Bailey

import csv
import io
import re
from zoneinfo import ZoneInfo

from flask import Blueprint, Response, current_app, jsonify, request
from sqlalchemy import func, or_, select, update

from . import audit
from . import reporting as rp
from .auth import clock
from .auth.middleware import roles_required
from .extensions import db
from .models import Appointment, Booking, CallLog, Client, ClientDevice
from .validation import LAPTOP_QUESTIONS, MAX_ID, ValidationError, clean_client, clean_device

bp = Blueprint("clients", __name__, url_prefix="/api/clients")

READERS = ("admin", "manager", "navigator")
WRITERS = ("admin", "navigator")
PHONE_TOKEN = re.compile(r"[\d\-().+]+")

@bp.after_request
def no_store(response):
    response.headers["Cache-Control"] = "no-store"
    return response

# ---------- helpers ----------

def _bad_request():
    return jsonify(error="bad_request"), 400


def _not_found():
    return jsonify(error="not_found"), 404


def _invalid(exc: ValidationError):
    return jsonify(error="validation_failed", field=exc.field, message=exc.message), 400


def _client_json(c: Client, devices=None) -> dict:
    data = {
        "client_id": c.client_id,
        "first_name": c.first_name,
        "last_name": c.last_name,
        "phone": c.phone,
        "email": c.email,
        "zipcode": c.zipcode,
        "languages": list(c.languages or []),
        "laptop_connect": bool(c.laptop_connect),
        "created_at": c.created_at.isoformat(),
    }
    
    if devices is not None:   # the detail view: the serial number is not sent with every row of a list
        data["laptop_serial"] = c.laptop_serial
        data["laptop_intake_at"] = c.laptop_intake_at.isoformat() if c.laptop_intake_at else None
        data["laptop_eligibility"] = (
            {q: bool(getattr(c, "laptop_" + q)) for q in LAPTOP_QUESTIONS} if c.laptop_connect else None
        )
        data["devices"] = [_device_json(d) for d in devices]
    return data


def _device_json(d: ClientDevice) -> dict:
    return {"device_id": d.device_id, "device_type": d.device_type, "description": d.description}


def _serial_in_use(serial: str, *, except_client_id: int | None = None) -> bool:
    stmt = Client.active().where(func.upper(Client.laptop_serial) == serial)
    if except_client_id is not None:
        stmt = stmt.where(Client.client_id != except_client_id)
    return db.session.scalar(stmt.limit(1)) is not None


def _serial_taken():
    return _invalid(ValidationError("laptop_serial", "This serial number is already assigned to another client."))


def _get_client(client_id: int) -> Client | None:
    return db.session.scalar(Client.active().where(Client.client_id == client_id))


def _get_device(client_id: int, device_id: int) -> ClientDevice | None:
    return db.session.scalar(
        ClientDevice.active().where(
            ClientDevice.client_id == client_id, ClientDevice.device_id == device_id
        )
    )


def _devices_of(client_id: int):
    return db.session.scalars(
        ClientDevice.active().where(ClientDevice.client_id == client_id).order_by(ClientDevice.device_id)
    ).all()


def _body() -> dict | None:
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else None


def _int_arg(name: str, default: int, low: int, high: int | None = None) -> int:
    raw = request.args.get(name)
    if raw is None:
        return default
    value = int(raw)   # ValueError on junk
    if value < low or value > (MAX_ID if high is None else high):
        raise ValueError(name)
    return value


def _escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _audit_fields(action: str, client: Client, fields, **extra) -> None:
    """Field NAMES only. Values never go in the append-only log."""
    audit.record(
        action, actor=_actor(), target_type="client", target_id=client.client_id,
        detail={"fields": sorted(fields), **extra},
    )


def _actor():
    from flask import g
    return g.user


# ---------- clients ----------

@bp.get("")
@roles_required(*READERS)
def list_clients():
    try:
        limit = _int_arg("limit", 25, 1, 100)
        offset = _int_arg("offset", 0, 0)
    except ValueError:
        return _bad_request()
    q = (request.args.get("q") or "").strip()
    if len(q) > 100:
        return _bad_request()

    stmt = Client.active()
    for token in q.split():
        pattern = f"%{_escape_like(token)}%"
        conditions = [
            Client.first_name.ilike(pattern, escape="\\"),
            Client.last_name.ilike(pattern, escape="\\"),
            Client.email.ilike(pattern, escape="\\"),
        ]
        digits = re.sub(r"\D", "", token)
        if PHONE_TOKEN.fullmatch(token) and len(digits) >= 3:
            conditions.append(Client.phone.like(f"%{digits}%"))
        stmt = stmt.where(or_(*conditions))

    total = db.session.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.session.scalars(
        stmt.order_by(Client.last_name, Client.first_name, Client.client_id).limit(limit).offset(offset)
    ).all()
    return jsonify(clients=[_client_json(c) for c in rows], total=total, limit=limit, offset=offset)


LAPTOP_REPORT_HEADER = [
    "First name", "Last name", "Email", "Phone", "Intake date", "Serial number",
    "Question 1: Be at least 18 years old",
    "Question 2: Have a valid library card from the same municipality as the distributing library",
    "Question 3: Participate in a qualifying state or federal assistance program",
    "Question 4: Not have access to a comparable device at home already",
]


def _yes_no(value) -> str:
    return "Yes" if value else "No"


@bp.get("/laptop-report")
@roles_required(*READERS)
def laptop_report():
    """Every current Laptop ConneCT participant as a CSV, oldest intake first. It holds names and contact details, so
    each download is logged (who and how many rows, nothing else)."""
    tz = ZoneInfo(current_app.config.get("LIBRARY_TIMEZONE", "America/New_York"))
    rows = db.session.scalars(
        Client.active().where(Client.laptop_connect.is_(True))
        .order_by(Client.laptop_intake_at, Client.last_name, Client.first_name, Client.client_id)
    ).all()

    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(LAPTOP_REPORT_HEADER)
    for c in rows:
        writer.writerow([rp.csv_cell(value) for value in (
            c.first_name, c.last_name, c.email, _format_phone(c.phone),
            c.laptop_intake_at.astimezone(tz).date().isoformat(), c.laptop_serial,
            _yes_no(c.laptop_age_18), _yes_no(c.laptop_library_card),
            _yes_no(c.laptop_assistance_program), _yes_no(c.laptop_no_home_device),
        )])

    audit.record("laptop_report_exported", actor=_actor(), target_type="client", detail={"rows": len(rows)})
    db.session.commit()
    response = Response("\ufeff" + buffer.getvalue(), mimetype="text/csv")   # BOM: Excel reads accents correctly
    today = clock.now().astimezone(tz).date().isoformat()
    response.headers["Content-Disposition"] = f'attachment; filename="athena-laptop-connect-{today}.csv"'
    return response


def _format_phone(value: str | None) -> str:
    match = re.fullmatch(r"(\d{3})(\d{3})(\d{4})", value or "")
    return f"({match[1]}) {match[2]}-{match[3]}" if match else (value or "")


@bp.get("/<int:client_id>")
@roles_required(*READERS)
def get_client(client_id):
    client = _get_client(client_id)
    if client is None:
        return _not_found()
    return jsonify(client=_client_json(client, _devices_of(client_id)))


@bp.post("")
@roles_required(*WRITERS)
def create_client():
    data = _body()
    if data is None:
        return _bad_request()
    data = dict(data)
    force = data.pop("force", False)
    if not isinstance(force, bool):
        return _bad_request()
    devices = data.pop("devices", [])
    if not isinstance(devices, list) or len(devices) > 10 or not all(isinstance(d, dict) for d in devices):
        return _invalid(ValidationError("devices", "Add at most 10 devices."))
    try:
        fields = clean_client(data, partial=False)
        devices = [clean_device(d, partial=False) for d in devices]
    except ValidationError as exc:
        return _invalid(exc)
    if fields.get("laptop_serial") and _serial_in_use(fields["laptop_serial"]):
        return _serial_taken()
    fields.update(_laptop_columns(fields.pop("laptop_eligibility", None), fields.get("laptop_serial"), None))

    duplicates = Client.active().where(
        func.lower(Client.first_name) == fields["first_name"].lower(),
        func.lower(Client.last_name) == fields["last_name"].lower(),
    )
    if fields.get("phone"):
        duplicates = duplicates.where(Client.phone == fields["phone"])
    matches = db.session.scalars(duplicates.order_by(Client.client_id).limit(10)).all()
    if matches and not force:
        return jsonify(
            error="possible_duplicate",
            message="A client with this name and phone already exists.",
            matches=[_client_json(m) for m in matches],
        ), 409

    client = Client(**fields)
    db.session.add(client)
    db.session.flush()
    extra = {"forced_duplicate": True} if matches else {}
    names = [k for k, v in fields.items() if v not in (None, [], False) and k not in LAPTOP_DERIVED]
    _audit_fields("client_created", client, names, **extra)
    for device_fields in devices:   # saved in the same transaction: the client and devices, or neither
        device = ClientDevice(client_id=client.client_id, **device_fields)
        db.session.add(device)
        db.session.flush()
        _audit_fields("device_added", client, [k for k, v in device_fields.items() if v is not None], device_id=device.device_id)
    if client.laptop_connect:
        _add_laptop_connect_device(client)
    db.session.commit()
    return jsonify(client=_client_json(client, _devices_of(client.client_id))), 201


@bp.patch("/<int:client_id>")
@roles_required(*WRITERS)
def update_client(client_id):
    client = _get_client(client_id)
    if client is None:
        return _not_found()
    data = _body()
    if not data:
        return _bad_request()
    try:
        fields = clean_client(data, partial=True)
    except ValidationError as exc:
        return _invalid(exc)

    if "laptop_eligibility" in fields or "laptop_serial" in fields:
        try:
            fields.update(_laptop_changes(client, fields))
            fields.pop("laptop_eligibility", None)
        except ValidationError as exc:
            return _invalid(exc)

    was_participant = client.laptop_connect
    changed = [k for k, v in fields.items() if getattr(client, k) != v and k not in LAPTOP_DERIVED]
    for key in changed:
        setattr(client, key, fields[key])
    for key in LAPTOP_DERIVED:   # the intake answers and date move together with the flag
        if key in fields:
                        setattr(client, key, fields[key])
    if changed:
        _audit_fields("client_updated", client, changed)
    if client.laptop_connect and not was_participant:
        _add_laptop_connect_device(client)
    db.session.commit()
    return jsonify(client=_client_json(client, _devices_of(client_id)))

# Every Laptop ConneCT laptop is the same model, so a participant has it added to their device list 
LAPTOP_CONNECT_DEVICE = {"device_type": "Laptop", "description": "Dell Pro 16 (Laptop ConneCT)"}

def _add_laptop_connect_device(client: Client) -> None:
    """Record the program's laptop in the client's devices, unless it is already there (for example, they left the
    program and joined again)."""
    already = db.session.scalar(
        select(ClientDevice.device_id).where(
            ClientDevice.client_id == client.client_id, ClientDevice.deleted_at.is_(None),
            ClientDevice.device_type == LAPTOP_CONNECT_DEVICE["device_type"],
            ClientDevice.description == LAPTOP_CONNECT_DEVICE["description"],
        ).limit(1)
    )
    if already is not None:
        return
    device = ClientDevice(client_id=client.client_id, **LAPTOP_CONNECT_DEVICE)
    db.session.add(device)
    db.session.flush()
    _audit_fields("device_added", client, list(LAPTOP_CONNECT_DEVICE), device_id=device.device_id, laptop_connect=True)

LAPTOP_DERIVED = (
    "laptop_intake_at", "laptop_age_18", "laptop_library_card", "laptop_assistance_program", "laptop_no_home_device",
)


def _laptop_columns(eligibility: dict | None, serial: str | None, existing_intake) -> dict:
    """The Laptop ConneCT columns for a client. They always move together: a participant has a serial number, an
    intake date (kept if they were already enrolled) and all four eligibility answers. Anyone else has none."""
    if not eligibility:
        return {
            "laptop_connect": False, "laptop_serial": None, "laptop_intake_at": None,
            **{"laptop_" + q: None for q in LAPTOP_QUESTIONS},
        }
    return {
        "laptop_connect": True, "laptop_serial": serial, "laptop_intake_at": existing_intake or clock.now(),
        **{"laptop_" + q: True for q in LAPTOP_QUESTIONS},
    }


def _laptop_changes(client: Client, fields: dict) -> dict:
    """What an edit does to the Laptop ConneCT fields. Sending laptop_eligibility null un-marks the client. Sending
    the answers (all yes) marks them, which needs a serial number. A serial alone changes the laptop of someone who
    is already a participant."""
    if "laptop_eligibility" in fields:
        eligibility = fields["laptop_eligibility"]
    else:
        eligibility = {q: True for q in LAPTOP_QUESTIONS} if client.laptop_connect else None
    if not eligibility:
        if fields.get("laptop_serial"):
            raise ValidationError("laptop_serial", "Check the client's Laptop ConneCT eligibility first.")
        return _laptop_columns(None, None, None)
    serial = fields.get("laptop_serial") or client.laptop_serial
    if not serial:
        raise ValidationError("laptop_serial", "Enter the laptop's serial number.")
    if serial != client.laptop_serial and _serial_in_use(serial, except_client_id=client.client_id):
        raise ValidationError("laptop_serial", "This serial number is already assigned to another client.")
    return _laptop_columns(eligibility, serial, client.laptop_intake_at)


@bp.delete("/<int:client_id>")
@roles_required(*WRITERS)
def delete_client(client_id):
    client = _get_client(client_id)
    if client is None:
        return _not_found()
    now = clock.now()
    client.deleted_at = now
    counts = {}
    for name, model in (("devices", ClientDevice), ("appointments", Appointment), ("call_logs", CallLog)):
        result = db.session.execute(
            update(model)
            .where(model.client_id == client_id, model.deleted_at.is_(None))
            .values(deleted_at=now)
        )
        counts[name] = result.rowcount

    # Free the slots of a deleted client. Kept out of the counts below on purpose
    db.session.execute(
        update(Booking).where(Booking.client_id == client_id, Booking.deleted_at.is_(None)).values(deleted_at=now)
    )

    audit.record(
        "client_deleted", actor=_actor(), target_type="client", target_id=client_id, detail=counts
    )
    db.session.commit()
    return jsonify(status="ok", deleted=counts)


# ---------- devices ----------

@bp.post("/<int:client_id>/devices")
@roles_required(*WRITERS)
def add_device(client_id):
    client = _get_client(client_id)
    if client is None:
        return _not_found()
    data = _body()
    if data is None:
        return _bad_request()
    try:
        fields = clean_device(data, partial=False)
    except ValidationError as exc:
        return _invalid(exc)

    device = ClientDevice(client_id=client_id, **fields)
    db.session.add(device)
    db.session.flush()
    _audit_fields("device_added", client, [k for k, v in fields.items() if v is not None],
                  device_id=device.device_id)
    db.session.commit()
    return jsonify(device=_device_json(device)), 201


@bp.patch("/<int:client_id>/devices/<int:device_id>")
@roles_required(*WRITERS)
def update_device(client_id, device_id):
    client = _get_client(client_id)
    device = _get_device(client_id, device_id) if client else None
    if client is None or device is None:
        return _not_found()
    data = _body()
    if not data:
        return _bad_request()
    try:
        fields = clean_device(data, partial=True)
    except ValidationError as exc:
        return _invalid(exc)

    changed = [k for k, v in fields.items() if getattr(device, k) != v]
    for key in changed:
        setattr(device, key, fields[key])
    if changed:
        _audit_fields("device_updated", client, changed, device_id=device_id)
    db.session.commit()
    return jsonify(device=_device_json(device))


@bp.delete("/<int:client_id>/devices/<int:device_id>")
@roles_required(*WRITERS)
def remove_device(client_id, device_id):
    client = _get_client(client_id)
    device = _get_device(client_id, device_id) if client else None
    if client is None or device is None:
        return _not_found()
    device.deleted_at = clock.now()
    _audit_fields("device_removed", client, [], device_id=device_id)
    db.session.commit()
    return jsonify(status="ok")