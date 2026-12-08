import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from uuid import UUID

from email_validator import EmailNotValidError, validate_email
from flask import current_app, jsonify, request
from sqlalchemy import DateTime, bindparam, text

from ...auth import current_user, login_required
from ...extensions import database_uuid, db, uuid_bind
from ...services.auth_service import (
    AuthProviderRejected,
    AuthProviderUnavailable,
    supabase_auth_request,
    user_id_from_auth_response,
)
from . import auth_bp


def _json_payload():
    payload = request.get_json(silent=True)
    return payload if isinstance(payload, dict) else None


def _validate_credentials(payload, require_strong_password=False):
    if payload is None:
        return None, None, None, (jsonify(error="invalid_request"), 400)

    email = payload.get("email")
    password = payload.get("password")
    full_name = payload.get("full_name", "")
    if not isinstance(email, str) or not isinstance(password, str):
        return None, None, None, (jsonify(error="invalid_request"), 400)
    if not isinstance(full_name, str) or len(full_name) > 100:
        return None, None, None, (jsonify(error="invalid_request"), 400)
    if not password or len(password) > 128:
        return None, None, None, (jsonify(error="invalid_request"), 400)
    if require_strong_password and len(password) < 12:
        return None, None, None, (
            jsonify(error="password_must_be_12_to_128_characters"),
            400,
        )

    try:
        normalized_email = validate_email(
            email.strip(), check_deliverability=False
        ).normalized
    except EmailNotValidError:
        return None, None, None, (jsonify(error="invalid_email"), 400)

    return normalized_email, password, full_name.strip(), None


def _create_local_session(profile_id):
    raw_token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    expires_at = datetime.now(timezone.utc) + timedelta(
        seconds=current_app.config["AUTH_SESSION_TTL_SECONDS"]
    )
    statement = text(
        """
        INSERT INTO auth_sessions (profile_id, token_hash, expires_at)
        VALUES (:profile_id, :token_hash, :expires_at)
        """
    ).bindparams(
        uuid_bind("profile_id"),
        bindparam("expires_at", type_=DateTime(timezone=True)),
    )
    db.session.execute(
        statement,
        {
            "profile_id": database_uuid(profile_id),
            "token_hash": token_hash,
            "expires_at": expires_at,
        },
    )
    db.session.commit()
    return raw_token


def _revoke_local_session(raw_token):
    if not raw_token:
        return
    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    db.session.execute(
        text(
            """
            UPDATE auth_sessions
            SET revoked_at = CURRENT_TIMESTAMP
            WHERE token_hash = :token_hash AND revoked_at IS NULL
            """
        ),
        {"token_hash": token_hash},
    )
    db.session.commit()


def _set_auth_cookie(response, raw_token):
    response.set_cookie(
        current_app.config["AUTH_SESSION_COOKIE_NAME"],
        raw_token,
        max_age=current_app.config["AUTH_SESSION_TTL_SECONDS"],
        httponly=True,
        secure=current_app.config["SESSION_COOKIE_SECURE"],
        samesite=current_app.config["SESSION_COOKIE_SAMESITE"],
        path="/",
    )
    response.headers["Cache-Control"] = "no-store"
    return response


def _clear_auth_cookie(response):
    response.delete_cookie(
        current_app.config["AUTH_SESSION_COOKIE_NAME"],
        httponly=True,
        secure=current_app.config["SESSION_COOKIE_SECURE"],
        samesite=current_app.config["SESSION_COOKIE_SAMESITE"],
        path="/",
    )
    response.headers["Cache-Control"] = "no-store"
    return response


@auth_bp.after_request
def prevent_auth_response_caching(response):
    response.headers["Cache-Control"] = "no-store"
    return response


@auth_bp.post("/register")
def register():
    email, password, full_name, error = _validate_credentials(
        _json_payload(), require_strong_password=True
    )
    if error:
        return error

    try:
        supabase_auth_request(
            "signup",
            {
                "email": email,
                "password": password,
                "data": {"full_name": full_name},
            },
        )
    except AuthProviderRejected:
        return (
            jsonify(
                status="registration_received",
                message="If registration is accepted, check your email for next steps.",
            ),
            202,
        )
    except AuthProviderUnavailable:
        current_app.logger.exception("Supabase registration request failed")
        return jsonify(error="authentication_service_unavailable"), 503

    return (
        jsonify(
            status="registration_received",
            message="If registration is accepted, check your email for next steps.",
        ),
        202,
    )


@auth_bp.post("/forgot-password")
def forgot_password():
    payload = _json_payload()
    email = payload.get("email") if payload is not None else None
    if not isinstance(email, str):
        return jsonify(error="invalid_request"), 400

    try:
        normalized_email = validate_email(
            email.strip(), check_deliverability=False
        ).normalized
    except EmailNotValidError:
        return jsonify(error="invalid_email"), 400

    try:
        supabase_auth_request("recover", {"email": normalized_email})
    except AuthProviderRejected:
        pass
    except AuthProviderUnavailable:
        current_app.logger.exception("Supabase password recovery request failed")
        return jsonify(error="authentication_service_unavailable"), 503

    return (
        jsonify(
            status="recovery_requested",
            message="If the account exists, password reset instructions will be sent.",
        ),
        202,
    )


@auth_bp.post("/login")
def login():
    email, password, _, error = _validate_credentials(_json_payload())
    if error:
        return error

    try:
        result = supabase_auth_request(
            "token?grant_type=password",
            {"email": email, "password": password},
        )
        if not isinstance(result.get("access_token"), str):
            raise AuthProviderUnavailable(
                "Supabase Auth returned an invalid session."
            )
        profile_id = user_id_from_auth_response(result)
    except AuthProviderRejected:
        return jsonify(error="invalid_email_or_password"), 401
    except AuthProviderUnavailable:
        current_app.logger.exception("Supabase login request failed")
        return jsonify(error="authentication_service_unavailable"), 503

    cookie_name = current_app.config["AUTH_SESSION_COOKIE_NAME"]
    _revoke_local_session(request.cookies.get(cookie_name))
    raw_token = _create_local_session(profile_id)
    response = jsonify(status="authenticated")
    return _set_auth_cookie(response, raw_token)


@auth_bp.post("/logout")
def logout():
    cookie_name = current_app.config["AUTH_SESSION_COOKIE_NAME"]
    _revoke_local_session(request.cookies.get(cookie_name))
    return _clear_auth_cookie(jsonify(status="signed_out"))


@auth_bp.get("/me")
@login_required
def me():
    user = current_user()
    return jsonify(
        id=str(user["id"]),
        role=user["role_code"],
        full_name=user["full_name"],
    )


@auth_bp.patch("/profile")
@login_required
def update_profile():
    payload = _json_payload()
    if not payload or set(payload) - {"full_name", "phone"}:
        return jsonify(error="invalid_request"), 400

    assignments = []
    parameters = {"profile_id": database_uuid(current_user()["id"])}

    if "full_name" in payload:
        full_name = payload["full_name"]
        if not isinstance(full_name, str) or len(full_name) > 100:
            return jsonify(error="invalid_full_name"), 400
        assignments.append("full_name = :full_name")
        parameters["full_name"] = full_name.strip() or None

    if "phone" in payload:
        phone = payload["phone"]
        if phone is not None and not isinstance(phone, str):
            return jsonify(error="invalid_phone"), 400
        normalized_phone = phone.strip() if phone else None
        digit_count = (
            sum(char in "0123456789" for char in normalized_phone)
            if normalized_phone
            else 0
        )
        if normalized_phone and (
            len(normalized_phone) > 32
            or any(char not in "+0123456789 ()-" for char in normalized_phone)
            or not 7 <= digit_count <= 15
            or normalized_phone.count("+") > 1
            or ("+" in normalized_phone and not normalized_phone.startswith("+"))
        ):
            return jsonify(error="invalid_phone"), 400
        assignments.append("phone = :phone")
        parameters["phone"] = normalized_phone

    if not assignments:
        return jsonify(error="invalid_request"), 400

    db.session.execute(
        text(
            "UPDATE profiles SET "
            + ", ".join(assignments)
            + ", updated_at = CURRENT_TIMESTAMP WHERE id = :profile_id"
        ).bindparams(uuid_bind("profile_id")),
        parameters,
    )
    db.session.commit()
    profile = db.session.execute(
        text(
            "SELECT id, role_code, full_name, phone FROM profiles WHERE id = :id"
        ).bindparams(uuid_bind("id")),
        {"id": parameters["profile_id"]},
    ).mappings().one()
    response = jsonify(
        id=str(profile["id"]),
        role=profile["role_code"],
        full_name=profile["full_name"],
        phone=profile["phone"],
    )
    response.headers["Cache-Control"] = "no-store"
    return response
