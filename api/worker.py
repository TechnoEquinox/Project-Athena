# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Connor Bailey

"""The mailer: sends the emails that booking changes have queued. Run by the "mailer"
service in docker-compose.yml. It only sends; Athena never receives email."""

import logging
import signal
import time

from app import create_app
from app.email_queue import process_due, purge_finished
from app.extensions import db
from app.log_privacy import hide_database_details

POLL_SECONDS = 15
PURGE_EVERY_SECONDS = 6 * 60 * 60

log = logging.getLogger("athena.mailer")
hide_database_details(log) # sanitize patron data from database logs
stopping = False


def _stop(signum, frame):
    global stopping
    stopping = True


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    app = create_app()
    log.info("Mailer started.")
    last_purge = float("-inf")
    while not stopping:
        try:
            with app.app_context():
                sent = process_due()
                if sent:
                    log.info("Handled %d queued email(s).", sent)
                if time.monotonic() - last_purge > PURGE_EVERY_SECONDS:
                    purge_finished()
                    last_purge = time.monotonic()
        except Exception:
            log.exception("Mailer pass failed; trying again shortly.")
            with app.app_context():
                db.session.remove()
        for _ in range(POLL_SECONDS):
            if stopping:
                break
            time.sleep(1)
    log.info("Mailer stopped.")


if __name__ == "__main__":
    main()