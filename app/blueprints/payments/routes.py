from uuid import UUID

from flask import current_app, jsonify, request

from ...auth import current_user, roles_required
from ...extensions import csrf, db
from ...services.payment_service import (
    PaymentError,
    create_payment_order,
    process_payment_webhook,
    verify_checkout_payment,
)
from . import payments_bp


@payments_bp.post("/bookings/<uuid:booking_id>/order")
@roles_required("CUSTOMER", "ADMIN")
def create_order(booking_id: UUID):
    try:
        order = create_payment_order(booking_id, current_user()["id"])
    except PaymentError as exc:
        return jsonify(error=exc.code), exc.status_code
    response = jsonify(order)
    response.headers["Cache-Control"] = "no-store"
    return response, 201


@payments_bp.post("/bookings/<uuid:booking_id>/verify")
@roles_required("CUSTOMER", "ADMIN")
def verify_payment(booking_id: UUID):
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or set(payload) != {
        "order_id",
        "payment_id",
        "signature",
    }:
        return jsonify(error="invalid_request"), 400
    try:
        booking = verify_checkout_payment(
            booking_id,
            current_user()["id"],
            payload["order_id"],
            payload["payment_id"],
            payload["signature"],
        )
    except PaymentError as exc:
        return jsonify(error=exc.code), exc.status_code
    response = jsonify(booking=booking)
    response.headers["Cache-Control"] = "no-store"
    return response


@payments_bp.post("/webhook")
@csrf.exempt
def payment_webhook():
    signature = request.headers.get("X-Razorpay-Signature")
    try:
        result = process_payment_webhook(request.get_data(), signature)
    except PaymentError as exc:
        if exc.status_code >= 500:
            current_app.logger.error("Razorpay webhook rejected: %s", exc.code)
            db.session.rollback()
        return jsonify(error=exc.code), exc.status_code
    return jsonify(result)
