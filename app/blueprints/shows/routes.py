from datetime import date
from uuid import UUID

from flask import jsonify, request

from ...auth import current_user, roles_required
from ...services.seat_lock_service import (
    SeatSelectionError,
    acquire_seat_locks,
    get_seat_map,
    release_seat_locks,
)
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


@shows_bp.get("/<uuid:show_id>/seats")
def seat_map(show_id: UUID):
    user = current_user()
    try:
        seats = get_seat_map(
            show_id,
            profile_id=user["id"] if user is not None else None,
        )
    except SeatSelectionError as exc:
        response = jsonify(error=exc.code)
        response.status_code = exc.status_code
    else:
        response = jsonify(show_id=str(show_id), seats=seats)
    response.headers["Cache-Control"] = "no-store"
    return response


@shows_bp.post("/<uuid:show_id>/locks")
@roles_required("CUSTOMER", "ADMIN")
def lock_seats(show_id: UUID):
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or set(payload) != {"seat_ids"}:
        return jsonify(error="invalid_request"), 400
    seat_ids = payload["seat_ids"]
    if not isinstance(seat_ids, list):
        return jsonify(error="invalid_seat_selection"), 400
    try:
        parsed_seat_ids = [UUID(seat_id) for seat_id in seat_ids]
    except (ValueError, TypeError, AttributeError):
        return jsonify(error="invalid_seat_selection"), 400

    try:
        result = acquire_seat_locks(
            show_id,
            current_user()["id"],
            parsed_seat_ids,
        )
    except SeatSelectionError as exc:
        return jsonify(error=exc.code), exc.status_code
    response = jsonify(result)
    response.headers["Cache-Control"] = "no-store"
    return response, 201


@shows_bp.delete("/<uuid:show_id>/locks")
@roles_required("CUSTOMER", "ADMIN")
def unlock_seats(show_id: UUID):
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or set(payload) != {"lock_token"}:
        return jsonify(error="invalid_request"), 400
    try:
        released_seats = release_seat_locks(
            show_id,
            current_user()["id"],
            payload["lock_token"],
        )
    except SeatSelectionError as exc:
        return jsonify(error=exc.code), exc.status_code
    return jsonify(status="released", seat_ids=released_seats)
