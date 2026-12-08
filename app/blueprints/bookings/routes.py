from uuid import UUID

from flask import jsonify, request

from ...auth import current_user, login_required, roles_required
from ...services.booking_service import (
    BookingError,
    cancel_pending_booking,
    create_pending_booking,
    expire_pending_bookings,
    get_booking,
    list_bookings,
)
from . import bookings_bp


@bookings_bp.post("")
@roles_required("CUSTOMER", "ADMIN")
def create_booking():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or set(payload) != {"show_id", "lock_token"}:
        return jsonify(error="invalid_request"), 400
    try:
        show_id = UUID(payload["show_id"])
    except (ValueError, TypeError, AttributeError):
        return jsonify(error="invalid_show_id"), 400

    try:
        booking, created = create_pending_booking(
            show_id,
            current_user()["id"],
            payload["lock_token"],
        )
    except BookingError as exc:
        return jsonify(error=exc.code), exc.status_code
    response = jsonify(booking)
    response.headers["Cache-Control"] = "no-store"
    return response, 201 if created else 200


@bookings_bp.get("")
@login_required
def booking_history():
    expire_pending_bookings()
    try:
        page = int(request.args.get("page", "1"))
        per_page = int(request.args.get("per_page", "20"))
    except ValueError:
        return jsonify(error="invalid_pagination"), 400
    if page < 1 or page > 10000 or per_page < 1 or per_page > 50:
        return jsonify(error="invalid_pagination"), 400
    response = jsonify(
        list_bookings(current_user()["id"], page=page, per_page=per_page)
    )
    response.headers["Cache-Control"] = "no-store"
    return response


@bookings_bp.get("/<uuid:booking_id>")
@login_required
def booking_details(booking_id: UUID):
    expire_pending_bookings()
    booking = get_booking(booking_id, current_user()["id"])
    if booking is None:
        return jsonify(error="booking_not_found"), 404
    response = jsonify(booking)
    response.headers["Cache-Control"] = "no-store"
    return response


@bookings_bp.post("/<uuid:booking_id>/cancel")
@roles_required("CUSTOMER", "ADMIN")
def cancel_booking(booking_id: UUID):
    try:
        booking = cancel_pending_booking(booking_id, current_user()["id"])
    except BookingError as exc:
        return jsonify(error=exc.code), exc.status_code
    response = jsonify(booking)
    response.headers["Cache-Control"] = "no-store"
    return response
