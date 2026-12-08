from datetime import date
from uuid import UUID

from flask import jsonify, request

from ...services.theatre_service import get_show, list_shows
from . import shows_bp


def _optional_uuid(name):
    value = request.args.get(name)
    if value is None:
        return None, None
    try:
        return UUID(value), None
    except ValueError:
        return None, (jsonify(error=f"invalid_{name}"), 400)


def _parse_show_date(value):
    if value is None:
        return None, None
    try:
        return date.fromisoformat(value), None
    except ValueError:
        return None, (jsonify(error="invalid_date"), 400)


@shows_bp.get("")
def showtimes():
    movie_id, error = _optional_uuid("movie_id")
    if error:
        return error
    theatre_id, error = _optional_uuid("theatre_id")
    if error:
        return error

    city = request.args.get("city", "").strip()
    if len(city) > 100:
        return jsonify(error="city_too_long"), 400
    show_date, error = _parse_show_date(request.args.get("date"))
    if error:
        return error
    try:
        page = int(request.args.get("page", "1"))
        per_page = int(request.args.get("per_page", "50"))
    except ValueError:
        return jsonify(error="invalid_pagination"), 400
    if page < 1 or page > 10000 or per_page < 1 or per_page > 100:
        return jsonify(error="invalid_pagination"), 400

    return jsonify(
        list_shows(
            movie_id=movie_id,
            theatre_id=theatre_id,
            city=city or None,
            show_date=show_date,
            page=page,
            per_page=per_page,
        )
    )


@shows_bp.get("/<uuid:show_id>")
def show_details(show_id: UUID):
    show = get_show(show_id)
    if show is None:
        return jsonify(error="show_not_found"), 404
    return jsonify(show)
