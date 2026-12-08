import hashlib
from functools import wraps

from flask import current_app, g, jsonify, make_response, request
from sqlalchemy import text

from .extensions import db


def current_user():
    if hasattr(g, "cinebook_user"):
        return g.cinebook_user

    raw_token = request.cookies.get(
        current_app.config["AUTH_SESSION_COOKIE_NAME"]
    )
    if not raw_token:
        g.cinebook_user = None
        return None

    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    user = db.session.execute(
        text(
            """
            SELECT profiles.id, profiles.role_code, profiles.full_name
            FROM auth_sessions
            JOIN profiles ON profiles.id = auth_sessions.profile_id
            WHERE auth_sessions.token_hash = :token_hash
              AND auth_sessions.revoked_at IS NULL
              AND auth_sessions.expires_at > CURRENT_TIMESTAMP
            """
        ),
        {"token_hash": token_hash},
    ).mappings().one_or_none()
    g.cinebook_user = user
    return user


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if current_user() is None:
            response = make_response(
                jsonify(error="authentication_required"), 401
            )
        else:
            response = make_response(view(*args, **kwargs))
        response.headers["Cache-Control"] = "no-store"
        return response

    return wrapped


def roles_required(*allowed_roles):
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            user = current_user()
            if user is None:
                response = make_response(
                    jsonify(error="authentication_required"), 401
                )
            elif user["role_code"] not in allowed_roles:
                response = make_response(jsonify(error="forbidden"), 403)
            else:
                response = make_response(view(*args, **kwargs))
            response.headers["Cache-Control"] = "no-store"
            return response

        return wrapped

    return decorator
