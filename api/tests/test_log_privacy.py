# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Connor Bailey

"""Patron details must not reach the logs through database errors (audit finding L-3)."""

import io
import logging

import pytest
from sqlalchemy import text

from app.config import Config
from app.extensions import db
from app.log_privacy import HideDatabaseDetails

PATRON = ("jane.patron@example.org", "203-555-0142", "Jane Patron")


@pytest.fixture
def log_text(app):
    """Everything app.logger writes during the test, formatted as it would be in the container log."""
    out = io.StringIO()
    handler = logging.StreamHandler(out)
    handler.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
    app.logger.addHandler(handler)
    was_disabled, app.logger.disabled = app.logger.disabled, False   # conftest's migrations switch it off
    yield out.getvalue
    app.logger.disabled = was_disabled
    app.logger.removeHandler(handler)


def test_production_hides_query_values():
    assert Config.SQLALCHEMY_ENGINE_OPTIONS["hide_parameters"] is True


def test_app_logger_has_the_filter(app):
    assert any(isinstance(f, HideDatabaseDetails) for f in app.logger.filters)


@pytest.mark.parametrize("sql, params, names", [
    # PostgreSQL quotes the duplicate value
    ("INSERT INTO t (email) VALUES (:v)", {"v": PATRON[0]}, ["UniqueViolation", "23505", "t_email_key"]),
    # PostgreSQL quotes the whole failing row
    ("INSERT INTO t (email, phone) VALUES ('other@example.org', :v)", {"v": PATRON[1]}, ["CheckViolation", "t_phone_check"]),
    # PostgreSQL quotes the text it could not read as a number
    ("SELECT CAST(:v AS integer)", {"v": PATRON[2]}, ["InvalidTextRepresentation", "22P02"]),
])
def test_database_errors_are_logged_without_patron_data(app, log_text, sql, params, names):
    with app.app_context():
        db.session.execute(text("CREATE TEMP TABLE t (email text UNIQUE, phone text CHECK (length(phone) < 5))"))
        db.session.execute(text("INSERT INTO t (email) VALUES (:v)"), {"v": PATRON[0]})
        try:
            db.session.execute(text(sql), params)
        except Exception:
            app.logger.exception("Exception on /api/clients [POST]")
        finally:
            db.session.rollback()

    logged = log_text()
    assert "Exception on /api/clients [POST]" in logged
    assert "Traceback (most recent call last)" in logged      # still shows where it happened
    for name in names:
        assert name in logged                                  # and what went wrong
    for detail in PATRON:
        assert detail not in logged


def test_other_errors_are_logged_in_full(app, log_text):
    try:
        raise ValueError("an ordinary bug")
    except ValueError:
        app.logger.exception("Something broke")
    assert "ValueError: an ordinary bug" in log_text()