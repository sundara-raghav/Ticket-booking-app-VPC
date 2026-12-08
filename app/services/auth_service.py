from urllib.parse import urlparse
from uuid import UUID

import httpx
from flask import current_app


class AuthProviderRejected(Exception):
    pass


class AuthProviderUnavailable(Exception):
    pass


def supabase_auth_request(endpoint, payload):
    project_url = current_app.config.get("SUPABASE_URL")
    anon_key = current_app.config.get("SUPABASE_ANON_KEY")
    if not project_url or not anon_key:
        raise AuthProviderUnavailable("Supabase Auth is not configured.")
    if (
        current_app.config["CINEBOOK_ENV"] == "production"
        and urlparse(project_url).scheme != "https"
    ):
        raise AuthProviderUnavailable("Supabase Auth must use HTTPS in production.")

    try:
        response = httpx.post(
            f"{project_url.rstrip('/')}/auth/v1/{endpoint}",
            headers={"apikey": anon_key},
            json=payload,
            timeout=10.0,
        )
    except httpx.RequestError as exc:
        raise AuthProviderUnavailable("Supabase Auth request failed.") from exc

    if response.status_code in {400, 401, 422}:
        raise AuthProviderRejected
    if response.status_code == 429 or response.is_server_error:
        raise AuthProviderUnavailable("Supabase Auth is temporarily unavailable.")
    if not response.is_success:
        raise AuthProviderUnavailable("Supabase Auth request failed.")

    try:
        result = response.json()
    except ValueError as exc:
        raise AuthProviderUnavailable(
            "Supabase Auth returned an invalid response."
        ) from exc
    if not isinstance(result, dict):
        raise AuthProviderUnavailable("Supabase Auth returned an invalid response.")
    return result


def user_id_from_auth_response(result):
    user = result.get("user")
    if not isinstance(user, dict) or not isinstance(user.get("id"), str):
        raise AuthProviderUnavailable("Supabase Auth returned an invalid user.")

    try:
        return str(UUID(user["id"]))
    except ValueError as exc:
        raise AuthProviderUnavailable(
            "Supabase Auth returned an invalid user ID."
        ) from exc
