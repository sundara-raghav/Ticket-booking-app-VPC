import hashlib
import hmac
import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

import httpx
from flask import current_app
from sqlalchemy import DateTime, bindparam, text

from ..extensions import database_uuid, db, uuid_bind, uuid_list_bind
from .booking_service import expire_pending_bookings, get_booking

RAZORPAY_API = "https://api.razorpay.com/v1"


class PaymentError(Exception):
    def __init__(self, code, status_code):
        self.code = code
        self.status_code = status_code
        super().__init__(code)


def _lock_clause(*tables):
    if db.engine.dialect.name == "postgresql":
        return " FOR UPDATE OF " + ", ".join(tables)
    return ""


def _provider_config():
    key_id = current_app.config.get("RAZORPAY_KEY_ID")
    key_secret = current_app.config.get("RAZORPAY_KEY_SECRET")
    if not key_id or not key_secret:
        raise PaymentError("payment_provider_not_configured", 503)
    return key_id, key_secret


def _amount_in_paise(amount):
    decimal_amount = Decimal(amount)
    paise = decimal_amount * 100
    if paise != paise.to_integral_value() or paise <= 0:
        raise PaymentError("invalid_booking_amount", 409)
    return int(paise)


def _as_datetime(value):
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def _provider_error(error):
    current_app.logger.exception("Razorpay API request failed")
    raise PaymentError("payment_provider_unavailable", 503) from error


def create_payment_order(booking_id, profile_id):
    key_id, key_secret = _provider_config()
    expire_pending_bookings()

    booking = db.session.execute(
        text(
            """
            SELECT bookings.id, bookings.status, bookings.total,
                   bookings.expires_at, bookings.show_id, shows.starts_at
            FROM bookings
            JOIN shows ON shows.id = bookings.show_id
            WHERE bookings.id = :booking_id
              AND bookings.profile_id = :profile_id
              AND bookings.status IN ('PENDING', 'PAYMENT_PENDING')
              AND bookings.expires_at > CURRENT_TIMESTAMP
            """
            + _lock_clause("bookings")
        ).bindparams(uuid_bind("booking_id"), uuid_bind("profile_id")),
        {
            "booking_id": database_uuid(booking_id),
            "profile_id": database_uuid(profile_id),
        },
    ).mappings().one_or_none()
    if booking is None:
        db.session.rollback()
        raise PaymentError("booking_not_payable", 409)

    stale_creation = (
        "created_at < CURRENT_TIMESTAMP - INTERVAL '2 minutes'"
        if db.engine.dialect.name == "postgresql"
        else "created_at < datetime('now', '-2 minutes')"
    )
    existing = db.session.execute(
        text(
            """
            SELECT id, provider_order_id, amount, currency
            FROM payments
            WHERE booking_id = :booking_id
              AND status = 'CREATED'
              AND provider_order_id IS NOT NULL
            ORDER BY created_at DESC
            LIMIT 1
            """
        ).bindparams(uuid_bind("booking_id")),
        {"booking_id": database_uuid(booking_id)},
    ).mappings().one_or_none()
    if existing is not None:
        db.session.commit()
        return {
            "key_id": key_id,
            "order_id": existing["provider_order_id"],
            "amount": _amount_in_paise(existing["amount"]),
            "currency": existing["currency"].strip(),
            "booking_id": str(booking_id),
        }

    pending_initialization = db.session.execute(
        text(
            """
            SELECT id FROM payments
            WHERE booking_id = :booking_id
              AND status = 'CREATED'
              AND provider_order_id IS NULL
            ORDER BY created_at DESC
            LIMIT 1
            """
        ).bindparams(uuid_bind("booking_id")),
        {"booking_id": database_uuid(booking_id)},
    ).scalar_one_or_none()
    if pending_initialization is not None:
        db.session.execute(
            text(
                f"""
                UPDATE payments
                SET status = 'FAILED', updated_at = CURRENT_TIMESTAMP
                WHERE id = :id AND {stale_creation}
                """
            ).bindparams(uuid_bind("id")),
            {"id": database_uuid(pending_initialization)},
        )
        still_initializing = db.session.execute(
            text(
                """
                SELECT id FROM payments
                WHERE id = :id AND status = 'CREATED'
                """
            ).bindparams(uuid_bind("id")),
            {"id": database_uuid(pending_initialization)},
        ).scalar_one_or_none()
        if still_initializing is not None:
            db.session.rollback()
            raise PaymentError("payment_initialization_in_progress", 409)

    db.session.execute(
        text(
            """
            UPDATE payments
            SET status = 'FAILED', updated_at = CURRENT_TIMESTAMP
            WHERE booking_id = :booking_id
              AND status = 'CREATED'
              AND provider_order_id IS NULL
            """
        ).bindparams(uuid_bind("booking_id")),
        {"booking_id": database_uuid(booking_id)},
    )

    amount = _amount_in_paise(booking["total"])
    payment_id = uuid4()
    ttl = current_app.config["PENDING_BOOKING_TTL_SECONDS"]
    if not isinstance(ttl, int) or ttl < 60 or ttl > 3600:
        db.session.rollback()
        raise PaymentError("booking_expiry_not_configured", 503)
    now = datetime.now(timezone.utc)
    expires_at = min(
        now + timedelta(seconds=ttl),
        _as_datetime(booking["starts_at"]),
    )
    if expires_at <= now:
        db.session.rollback()
        raise PaymentError("booking_not_payable", 409)

    try:
        db.session.execute(
            text(
                """
                INSERT INTO payments
                    (id, booking_id, provider, status, amount, currency)
                VALUES
                    (:id, :booking_id, 'razorpay', 'CREATED', :amount,
                     'INR')
                """
            ).bindparams(uuid_bind("id"), uuid_bind("booking_id")),
            {
                "id": database_uuid(payment_id),
                "booking_id": database_uuid(booking_id),
                "amount": format(Decimal(booking["total"]), ".2f"),
            },
        )
        db.session.execute(
            text(
                """
                UPDATE bookings
                SET status = 'PAYMENT_PENDING', expires_at = :expires_at,
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = :booking_id
                """
            ).bindparams(
                bindparam("expires_at", type_=DateTime(timezone=True)),
                uuid_bind("booking_id"),
            ),
            {
                "expires_at": expires_at,
                "booking_id": database_uuid(booking_id),
            },
        )
        db.session.execute(
            text(
                """
                UPDATE seat_locks
                SET expires_at = :expires_at
                WHERE show_seat_id IN (
                    SELECT show_seat_id FROM booking_seats
                    WHERE booking_id = :booking_id AND status = 'HELD'
                )
                """
            ).bindparams(
                bindparam("expires_at", type_=DateTime(timezone=True)),
                uuid_bind("booking_id"),
            ),
            {
                "expires_at": expires_at,
                "booking_id": database_uuid(booking_id),
            },
        )
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise

    try:
        response = httpx.post(
            f"{RAZORPAY_API}/orders",
            auth=(key_id, key_secret),
            json={
                "amount": amount,
                "currency": "INR",
                "receipt": str(payment_id),
                "notes": {"booking_id": str(booking_id)},
            },
            timeout=10.0,
        )
        response.raise_for_status()
        provider_order_id = response.json().get("id")
        if not isinstance(provider_order_id, str) or not provider_order_id:
            raise ValueError("Razorpay returned an invalid order.")
    except (httpx.HTTPError, ValueError) as exc:
        db.session.execute(
            text(
                "UPDATE payments SET status = 'FAILED' WHERE id = :id"
            ).bindparams(uuid_bind("id")),
            {"id": database_uuid(payment_id)},
        )
        db.session.execute(
            text(
                """
                UPDATE bookings
                SET status = 'PENDING', updated_at = CURRENT_TIMESTAMP
                WHERE id = :booking_id AND status = 'PAYMENT_PENDING'
                """
            ).bindparams(uuid_bind("booking_id")),
            {"booking_id": database_uuid(booking_id)},
        )
        db.session.commit()
        _provider_error(exc)

    db.session.execute(
        text(
            """
            UPDATE payments
            SET provider_order_id = :provider_order_id,
                updated_at = CURRENT_TIMESTAMP
            WHERE id = :id AND status = 'CREATED'
            """
        ).bindparams(uuid_bind("id")),
        {
            "provider_order_id": provider_order_id,
            "id": database_uuid(payment_id),
        },
    )
    db.session.commit()
    return {
        "key_id": key_id,
        "order_id": provider_order_id,
        "amount": amount,
        "currency": "INR",
        "booking_id": str(booking_id),
    }


def _complete_captured_payment(order_id, payment_id, amount, currency):
    payment = db.session.execute(
        text(
            """
            SELECT id, booking_id, amount, currency, status
            FROM payments
            WHERE provider_order_id = :order_id
            """
            + _lock_clause("payments")
        ),
        {"order_id": order_id},
    ).mappings().one_or_none()
    if payment is None:
        db.session.rollback()
        raise PaymentError("payment_order_not_found", 404)

    if (
        _amount_in_paise(payment["amount"]) != amount
        or payment["currency"].strip() != currency
    ):
        db.session.rollback()
        raise PaymentError("payment_amount_mismatch", 400)
    if payment["status"] == "CAPTURED":
        db.session.commit()
        return get_booking(payment["booking_id"], _booking_owner(payment["booking_id"]))

    booking = db.session.execute(
        text(
            """
            SELECT id, profile_id, status
            FROM bookings
            WHERE id = :booking_id
            """
            + _lock_clause("bookings")
        ).bindparams(uuid_bind("booking_id")),
        {"booking_id": database_uuid(payment["booking_id"])},
    ).mappings().one_or_none()
    if booking is None:
        db.session.rollback()
        raise PaymentError("booking_not_found", 404)

    db.session.execute(
        text(
            """
            UPDATE payments
            SET status = 'CAPTURED', provider_payment_id = :payment_id,
                captured_at = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP
            WHERE id = :id AND status != 'CAPTURED'
            """
        ).bindparams(uuid_bind("id")),
        {"payment_id": payment_id, "id": database_uuid(payment["id"])},
    )
    if booking["status"] in ("PENDING", "PAYMENT_PENDING"):
        active = db.session.execute(
            text(
                """
                SELECT id FROM bookings
                WHERE id = :booking_id
                  AND expires_at > CURRENT_TIMESTAMP
                """
            ).bindparams(uuid_bind("booking_id")),
            {"booking_id": database_uuid(booking["id"])},
        ).scalar_one_or_none()
    else:
        active = None

    if active is not None:
        show_seat_ids = db.session.execute(
            text(
                """
                SELECT show_seat_id FROM booking_seats
                WHERE booking_id = :booking_id AND status = 'HELD'
                ORDER BY show_seat_id
                """
            ).bindparams(uuid_bind("booking_id")),
            {"booking_id": database_uuid(booking["id"])},
        ).scalars().all()
        db.session.execute(
            text(
                """
                UPDATE bookings
                SET status = 'CONFIRMED', confirmed_at = CURRENT_TIMESTAMP,
                    expires_at = NULL, updated_at = CURRENT_TIMESTAMP
                WHERE id = :booking_id
                """
            ).bindparams(uuid_bind("booking_id")),
            {"booking_id": database_uuid(booking["id"])},
        )
        db.session.execute(
            text(
                """
                UPDATE booking_seats SET status = 'CONFIRMED'
                WHERE booking_id = :booking_id AND status = 'HELD'
                """
            ).bindparams(uuid_bind("booking_id")),
            {"booking_id": database_uuid(booking["id"])},
        )
        if show_seat_ids:
            show_seat_ids = [database_uuid(seat_id) for seat_id in show_seat_ids]
            db.session.execute(
                text(
                    """
                    UPDATE show_seats
                    SET status = 'BOOKED', updated_at = CURRENT_TIMESTAMP
                    WHERE id IN :show_seat_ids AND status = 'LOCKED'
                    """
                ).bindparams(uuid_list_bind("show_seat_ids")),
                {"show_seat_ids": show_seat_ids},
            )
            db.session.execute(
                text(
                    "DELETE FROM seat_locks WHERE show_seat_id IN :show_seat_ids"
                ).bindparams(uuid_list_bind("show_seat_ids")),
                {"show_seat_ids": show_seat_ids},
            )
    else:
        db.session.execute(
            text(
                """
                INSERT INTO refunds (payment_id, status, amount, reason)
                VALUES (:payment_id, 'PENDING', :amount,
                        'Booking was no longer active when payment was captured')
                """
            ).bindparams(uuid_bind("payment_id")),
            {
                "payment_id": database_uuid(payment["id"]),
                "amount": format(Decimal(payment["amount"]), ".2f"),
            },
        )
    db.session.commit()
    return get_booking(payment["booking_id"], booking["profile_id"])


def _booking_owner(booking_id):
    owner = db.session.execute(
        text(
            "SELECT profile_id FROM bookings WHERE id = :booking_id"
        ).bindparams(uuid_bind("booking_id")),
        {"booking_id": database_uuid(booking_id)},
    ).scalar_one()
    return owner


def verify_checkout_payment(
    booking_id, profile_id, order_id, payment_id, signature
):
    key_id, key_secret = _provider_config()
    if not all(
        isinstance(value, str) and value
        for value in (order_id, payment_id, signature)
    ):
        raise PaymentError("invalid_payment_signature", 400)
    expected = hmac.new(
        key_secret.encode("utf-8"),
        f"{order_id}|{payment_id}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    if not hmac.compare_digest(expected, signature):
        raise PaymentError("invalid_payment_signature", 400)

    payment = db.session.execute(
        text(
            """
            SELECT payments.provider_order_id, payments.amount,
                   payments.currency
            FROM payments
            JOIN bookings ON bookings.id = payments.booking_id
            WHERE payments.provider_order_id = :order_id
              AND payments.booking_id = :booking_id
              AND bookings.profile_id = :profile_id
            """
        ).bindparams(uuid_bind("booking_id"), uuid_bind("profile_id")),
        {
            "order_id": order_id,
            "booking_id": database_uuid(booking_id),
            "profile_id": database_uuid(profile_id),
        },
    ).mappings().one_or_none()
    if payment is None:
        db.session.rollback()
        raise PaymentError("payment_order_not_found", 404)

    try:
        response = httpx.get(
            f"{RAZORPAY_API}/payments/{payment_id}",
            auth=(key_id, key_secret),
            timeout=10.0,
        )
        response.raise_for_status()
        provider_payment = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        _provider_error(exc)

    if not isinstance(provider_payment, dict) or (
        provider_payment.get("order_id") != order_id
        or provider_payment.get("amount") != _amount_in_paise(payment["amount"])
        or provider_payment.get("currency") != payment["currency"].strip()
    ):
        raise PaymentError("payment_details_mismatch", 400)
    if provider_payment.get("status") != "captured":
        raise PaymentError("payment_not_captured", 409)
    booking = _complete_captured_payment(
        order_id,
        payment_id,
        provider_payment["amount"],
        provider_payment["currency"],
    )
    if booking is None or booking["status"] != "CONFIRMED":
        raise PaymentError("booking_expired_refund_pending", 409)
    return booking


def process_payment_webhook(raw_body, signature):
    webhook_secret = current_app.config.get("RAZORPAY_WEBHOOK_SECRET")
    if not webhook_secret:
        raise PaymentError("payment_webhook_not_configured", 503)
    if not isinstance(signature, str) or not signature:
        raise PaymentError("invalid_webhook_signature", 400)
    expected = hmac.new(
        webhook_secret.encode("utf-8"), raw_body, hashlib.sha256
    ).hexdigest()
    if not hmac.compare_digest(expected, signature):
        raise PaymentError("invalid_webhook_signature", 400)
    try:
        event_data = json.loads(raw_body)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise PaymentError("invalid_webhook_payload", 400) from exc

    if not isinstance(event_data, dict):
        raise PaymentError("invalid_webhook_payload", 400)
    event = event_data.get("event")
    payload = event_data.get("payload", {})
    payment_payload = payload.get("payment", {}) if isinstance(payload, dict) else {}
    entity = (
        payment_payload.get("entity", {})
        if isinstance(payment_payload, dict)
        else {}
    )
    if not isinstance(entity, dict):
        raise PaymentError("invalid_webhook_payload", 400)
    order_id = entity.get("order_id")
    payment_id = entity.get("id")
    if event == "payment.captured":
        amount = entity.get("amount")
        currency = entity.get("currency")
        if (
            not isinstance(order_id, str)
            or not isinstance(payment_id, str)
            or not isinstance(amount, int)
            or not isinstance(currency, str)
        ):
            raise PaymentError("invalid_webhook_payload", 400)
        _complete_captured_payment(order_id, payment_id, amount, currency)
    elif event == "payment.failed":
        if not isinstance(order_id, str) or not isinstance(payment_id, str):
            raise PaymentError("invalid_webhook_payload", 400)
        payment = db.session.execute(
            text(
                """
                SELECT id, booking_id, status
                FROM payments
                WHERE provider_order_id = :order_id
                """
                + _lock_clause("payments")
            ),
            {"order_id": order_id},
        ).mappings().one_or_none()
        if payment is None:
            raise PaymentError("payment_order_not_found", 404)
        if payment["status"] != "CAPTURED":
            db.session.execute(
                text(
                    """
                    UPDATE payments
                        SET status = 'FAILED', updated_at = CURRENT_TIMESTAMP
                    WHERE id = :id AND status != 'CAPTURED'
                    """
                    ).bindparams(uuid_bind("id")),
                    {"id": database_uuid(payment["id"])},
            )
            db.session.execute(
                text(
                    """
                    UPDATE bookings
                    SET status = 'PENDING', updated_at = CURRENT_TIMESTAMP
                    WHERE id = :booking_id AND status = 'PAYMENT_PENDING'
                      AND expires_at > CURRENT_TIMESTAMP
                      AND NOT EXISTS (
                          SELECT 1 FROM payments AS active_payment
                          WHERE active_payment.booking_id = bookings.id
                            AND active_payment.status = 'CREATED'
                      )
                    """
                ).bindparams(
                    uuid_bind("booking_id"),
                ),
                {
                    "booking_id": database_uuid(payment["booking_id"]),
                },
            )
            db.session.commit()
    else:
        db.session.rollback()
    return {"received": True}
