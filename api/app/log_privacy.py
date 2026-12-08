# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Connor Bailey

"""Keeps patron details out of the logs when a database error is logged.

PostgreSQL's error messages can quote the data that caused them, for example
"Key (email)=(jane@example.org) already exists" or "Failing row contains (...)".
hide_parameters (config.py) removes the values SQLAlchemy adds, but not these.
This filter logs a database error by its type, error code, table and constraint
instead, and keeps the traceback, so the log still shows where it went wrong."""

import logging
import traceback

import psycopg
from sqlalchemy.exc import DBAPIError


def _chain(exc: BaseException | None):
    """The exception and everything that caused it."""
    seen = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        yield exc
        exc = exc.__cause__ or exc.__context__


def _database_error(exc: BaseException) -> BaseException | None:
    for e in _chain(exc):
        if isinstance(e, (DBAPIError, psycopg.Error)):
            return e
    return None


def describe(exc: BaseException) -> str:
    """One line about a database error that names no data. Only names the database itself chose."""
    db_exc = _database_error(exc)
    orig = getattr(db_exc, "orig", db_exc)
    parts = [type(orig).__name__]
    if isinstance(orig, psycopg.Error):
        if orig.sqlstate:
            parts.append(f"code {orig.sqlstate}")
        for label, name in (("table", orig.diag.table_name), ("column", orig.diag.column_name),
                            ("constraint", orig.diag.constraint_name)):
            if name:
                parts.append(f"{label} {name}")
    return f"Database error: {', '.join(parts)} (details hidden to keep patron data private)"


class HideDatabaseDetails(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        exc = record.exc_info[1] if record.exc_info else None
        if exc is not None and _database_error(exc) is not None:
            frames = "".join(traceback.format_tb(exc.__traceback__))
            record.exc_text = f"Traceback (most recent call last):\n{frames}{type(exc).__name__}: {describe(exc)}"
            record.exc_info = None   # so no formatter prints the full messages
        return True


def hide_database_details(logger: logging.Logger) -> None:
    if not any(isinstance(f, HideDatabaseDetails) for f in logger.filters):
        logger.addFilter(HideDatabaseDetails())