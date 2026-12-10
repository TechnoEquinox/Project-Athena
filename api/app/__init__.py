# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Connor Bailey

from flask import Flask

from typing import Any

from .config import Config
from .extensions import db, migrate
from .log_privacy import hide_database_details
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.routing import IntegerConverter

from .validation import MAX_ID

class IdConverter(IntegerConverter):
    def __init__(self, map, *args, **kwargs):
        kwargs.setdefault("max", MAX_ID)
        super().__init__(map, *args, **kwargs)

def create_app(config_object: type[Any] | str = Config):
    app = Flask(__name__)
    app.url_map.converters["int"] = IdConverter
    app.config.from_object(config_object)
    hide_database_details(app.logger) # sanitize patron data from logged database errors
    hops = app.config.get("PROXY_HOPS", 0)
    if hops:
        # Trust exactly this many proxies' X-Forwarded-For and -Proto headers
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=hops, x_proto=hops)  # type: ignore[method-assign]

    db.init_app(app)
    migrate.init_app(app, db)

    from . import health
    from .auth.routes import bp as auth_bp
    from . import models # noqa: F401 (registers the tables with SQLAlchemy)
    from .admin_users import bp as admin_users_bp
    from .audit_routes import bp as audit_bp
    from .clients import bp as clients_bp
    from .locations import bp as locations_bp
    from .retention import bp as retention_bp
    from .appointments import bp as appointments_bp
    from .calls import bp as calls_bp
    from .scheduling import bp as scheduling_bp
    from .techs import bp as techs_bp
    from .stats import bp as stats_bp
    from .server import bp as server_bp
    from .email_routes import bp as email_bp
    app.register_blueprint(health.bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(admin_users_bp)
    app.register_blueprint(audit_bp)
    app.register_blueprint(clients_bp)
    app.register_blueprint(locations_bp)
    app.register_blueprint(retention_bp)
    app.register_blueprint(appointments_bp)
    app.register_blueprint(calls_bp)
    app.register_blueprint(scheduling_bp)
    app.register_blueprint(techs_bp)
    app.register_blueprint(stats_bp)
    app.register_blueprint(server_bp)
    app.register_blueprint(email_bp)

    from .cli import register_cli
    register_cli(app)

    return app