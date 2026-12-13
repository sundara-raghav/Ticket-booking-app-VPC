import os
from collections.abc import Mapping
from typing import Any

from dotenv import load_dotenv
from flask import Flask

from .extensions import csrf, db, migrate


def create_app(
    config: Mapping[str, Any] | object | None = None,
) -> Flask:
    load_dotenv()

    from .config import CONFIG_BY_ENV
    from .services.seat_lock_service import cleanup_expired_seat_locks

    app = Flask(__name__, instance_relative_config=True)
    environment = os.getenv("CINEBOOK_ENV", "development").lower()
    if environment not in CONFIG_BY_ENV:
        raise RuntimeError(
            "CINEBOOK_ENV must be development, testing, or production."
        )

    config_class = CONFIG_BY_ENV[environment]
    app.config.from_object(config_class)
    app.config["CINEBOOK_ENV"] = environment
    app.config["SUPABASE_URL"] = os.getenv("SUPABASE_URL")
    app.config["SUPABASE_ANON_KEY"] = os.getenv("SUPABASE_ANON_KEY")
    app.config["TMDB_ACCESS_TOKEN"] = os.getenv("TMDB_ACCESS_TOKEN")
    app.config["RAZORPAY_KEY_ID"] = os.getenv("RAZORPAY_KEY_ID")
    app.config["RAZORPAY_KEY_SECRET"] = os.getenv("RAZORPAY_KEY_SECRET")
    app.config["RAZORPAY_WEBHOOK_SECRET"] = os.getenv("RAZORPAY_WEBHOOK_SECRET")
    if environment != "testing":
        app.config["SECRET_KEY"] = os.getenv("SECRET_KEY")

    if config is not None:
        if isinstance(config, Mapping):
            app.config.update(config)
        else:
            app.config.from_object(config)

    if not app.config.get("SECRET_KEY"):
        raise RuntimeError(
            "SECRET_KEY is required. Set it in the environment or .env file."
        )

    database_url = app.config.get("SQLALCHEMY_DATABASE_URI") or os.getenv(
        "DATABASE_URL"
    )
    if database_url:
        if database_url.startswith("postgres://"):
            database_url = database_url.replace(
                "postgres://", "postgresql+psycopg://", 1
            )
        elif database_url.startswith("postgresql://"):
            database_url = database_url.replace(
                "postgresql://", "postgresql+psycopg://", 1
            )
        app.config["SQLALCHEMY_DATABASE_URI"] = database_url
    elif app.config.get("TESTING"):
        app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite://"
    else:
        raise RuntimeError(
            "DATABASE_URL is required. Set it in the environment or .env file."
        )

    csrf.init_app(app)
    db.init_app(app)
    migrate.init_app(app, db)

    from .blueprints.admin import admin_bp
    from .blueprints.api import api_bp
    from .blueprints.auth import auth_bp
    from .blueprints.bookings import bookings_bp
    from .blueprints.movies import movies_bp
    from .blueprints.payments import payments_bp
    from .blueprints.shows import shows_bp
    from .blueprints.theatres import theatres_bp
    from .blueprints.web import web_bp

    app.register_blueprint(admin_bp)
    app.register_blueprint(api_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(bookings_bp)
    app.register_blueprint(movies_bp)
    app.register_blueprint(payments_bp)
    app.register_blueprint(shows_bp)
    app.register_blueprint(theatres_bp)
    app.register_blueprint(web_bp)

    @app.cli.command("cleanup-seat-locks")
    def cleanup_seat_locks_command():
        cleaned = cleanup_expired_seat_locks()
        print(f"Expired seat locks cleaned: {cleaned}")

    return app
