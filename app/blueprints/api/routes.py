from flask import current_app, jsonify
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from flask_wtf.csrf import generate_csrf

from . import api_bp
from ...extensions import db


@api_bp.get("/health")
def health():
    return jsonify(status="ok", service="cinebook")


@api_bp.get("/ready")
def readiness():
    try:
        db.session.execute(text("SELECT 1"))
    except SQLAlchemyError:
        current_app.logger.exception("Database readiness check failed")
        db.session.rollback()
        return jsonify(status="unavailable", dependency="database"), 503

    return jsonify(status="ready", dependency="database")


@api_bp.get("/csrf")
def csrf_token():
    response = jsonify(csrf_token=generate_csrf())
    response.headers["Cache-Control"] = "no-store"
    return response
