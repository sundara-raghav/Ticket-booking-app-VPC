import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from uuid import uuid4

from flask import current_app
from sqlalchemy import DateTime, bindparam, text
from sqlalchemy.exc import IntegrityError

from ..extensions import database_uuid, db, uuid_bind, uuid_list_bind

CENT = Decimal("0.01")


class BookingError(Exception):
    def __init__(self, code, status_code):
        self.code = code
        self.status_code = status_code
        super().__init__(code)


def _lock_clause(*tables):
    if db.engine.dialect.name == "postgresql":
        return " FOR UPDATE OF " + ", ".join(tables)
    return ""


def _get_booking(booking_id, profile_id):
    booking = db.session.execute(
        text(
            """
            SELECT bookings.id, bookings.booking_code, bookings.profile_id,
                   bookings.show_id, bookings.status, bookings.subtotal,
                   bookings.convenience_fee, bookings.tax, bookings.total,
                   bookings.currency, bookings.expires_at,
                   bookings.confirmed_at, bookings.cancelled_at,
                   bookings.created_at, movies.title AS movie_title,
                   theatres.name AS theatre_name, theatres.city,
                   screens.name AS screen_name, shows.starts_at, shows.ends_at
            FROM bookings
            JOIN shows ON shows.id = bookings.show_id
            JOIN movies ON movies.id = shows.movie_id
            JOIN theatres ON theatres.id = shows.theatre_id
            JOIN screens ON screens.id = shows.screen_id
            WHERE bookings.id = :booking_id
              AND bookings.profile_id = :profile_id
            """
        ).bindparams(uuid_bind("booking_id"), uuid_bind("profile_id")),
        {
            "booking_id": database_uuid(booking_id),
            "profile_id": database_uuid(profile_id),
        },
    ).mappings().one_or_none()
    if booking is None:
        return None

    seats = db.session.execute(
        text(
            """
            SELECT seats.id AS seat_id, seats.row_label, seats.seat_number,
                   seats.seat_label, seat_categories.name AS category,
                   booking_seats.price, booking_seats.status
            FROM booking_seats
            JOIN show_seats ON show_seats.id = booking_seats.show_seat_id
            JOIN seats ON seats.id = show_seats.seat_id
            JOIN seat_categories
              ON seat_categories.id = seats.category_id
            WHERE booking_seats.booking_id = :booking_id
            ORDER BY seats.row_label, seats.seat_number
            """
        ).bindparams(uuid_bind("booking_id")),
        {"booking_id": database_uuid(booking_id)},
    ).mappings().all()

    data = dict(booking)
    for key in ("id", "profile_id", "show_id"):
        data[key] = str(data[key])
    for key in (
        "expires_at",
        "confirmed_at",
        "cancelled_at",
        "created_at",
        "starts_at",
        "ends_at",
    ):
        if data[key] is not None:
            data[key] = (
                data[key].isoformat()
                if hasattr(data[key], "isoformat")
                else str(data[key])
            )
    for key in ("subtotal", "convenience_fee", "tax", "total"):
        data[key] = f"{Decimal(data[key]):.2f}"
    data["seats"] = [
        {
            **dict(seat),
            "seat_id": str(seat["seat_id"]),
            "price": f"{Decimal(seat['price']):.2f}",
        }
        for seat in seats
    ]
    return data


def get_booking(booking_id, profile_id):
    return _get_booking(booking_id, profile_id)


def list_bookings(profile_id, page=1, per_page=20):
    total = db.session.execute(
        text(
            "SELECT COUNT(*) FROM bookings WHERE profile_id = :profile_id"
        ).bindparams(uuid_bind("profile_id")),
        {"profile_id": database_uuid(profile_id)},
    ).scalar_one()
    booking_ids = db.session.execute(
        text(
            """
            SELECT id FROM bookings
            WHERE profile_id = :profile_id
            ORDER BY created_at DESC
            LIMIT :limit OFFSET :offset
            """
        ).bindparams(uuid_bind("profile_id")),
        {
            "profile_id": database_uuid(profile_id),
            "limit": per_page,
            "offset": (page - 1) * per_page,
        },
    ).scalars().all()
    return {
        "results": [
            _get_booking(booking_id, profile_id) for booking_id in booking_ids
        ],
        "page": page,
        "per_page": per_page,
        "total": total,
    }


def expire_pending_bookings(show_id=None):
    filters = [
        "status IN ('PENDING', 'PAYMENT_PENDING')",
        "expires_at IS NOT NULL",
        "expires_at <= CURRENT_TIMESTAMP",
    ]
    parameters = {}
    if show_id is not None:
        filters.append("show_id = :show_id")
        parameters["show_id"] = database_uuid(show_id)

    bookings = db.session.execute(
        text(
            """
            SELECT id
            FROM bookings
            WHERE """
            + " AND ".join(filters)
            + """
            ORDER BY id
            """
            + _lock_clause("bookings")
        ).bindparams(
            *(
                [uuid_bind("show_id")]
                if "show_id" in parameters
                else []
            )
        ),
        parameters,
    ).scalars().all()
    if not bookings:
        db.session.commit()
        return 0

    booking_ids = [database_uuid(booking_id) for booking_id in bookings]
    show_seat_ids = db.session.execute(
        text(
            """
            SELECT show_seat_id
            FROM booking_seats
            WHERE booking_id IN :booking_ids AND status = 'HELD'
            ORDER BY show_seat_id
            """
        ).bindparams(uuid_list_bind("booking_ids")),
        {"booking_ids": booking_ids},
    ).scalars().all()
    show_seat_ids = [database_uuid(seat_id) for seat_id in show_seat_ids]
    if show_seat_ids:
        db.session.execute(
            text(
                """
                SELECT id
                FROM show_seats
                WHERE id IN :show_seat_ids
                ORDER BY id
                """
                + _lock_clause("show_seats")
            ).bindparams(uuid_list_bind("show_seat_ids")),
            {"show_seat_ids": show_seat_ids},
        ).all()

    db.session.execute(
        text(
            """
            UPDATE bookings
            SET status = 'EXPIRED', updated_at = CURRENT_TIMESTAMP
            WHERE id IN :booking_ids
              AND status IN ('PENDING', 'PAYMENT_PENDING')
              AND expires_at <= CURRENT_TIMESTAMP
            """
        ).bindparams(uuid_list_bind("booking_ids")),
        {"booking_ids": booking_ids},
    )
    db.session.execute(
        text(
            """
            UPDATE booking_seats
            SET status = 'EXPIRED'
            WHERE booking_id IN :booking_ids AND status = 'HELD'
            """
        ).bindparams(uuid_list_bind("booking_ids")),
        {"booking_ids": booking_ids},
    )
    if show_seat_ids:
        db.session.execute(
            text(
                """
                DELETE FROM seat_locks
                WHERE show_seat_id IN :show_seat_ids
                """
            ).bindparams(uuid_list_bind("show_seat_ids")),
            {"show_seat_ids": show_seat_ids},
        )
        db.session.execute(
            text(
                """
                UPDATE show_seats
                SET status = 'AVAILABLE', updated_at = CURRENT_TIMESTAMP
                WHERE id IN :show_seat_ids AND status = 'LOCKED'
                """
            ).bindparams(uuid_list_bind("show_seat_ids")),
            {"show_seat_ids": show_seat_ids},
        )
    db.session.commit()
    return len(bookings)


def _calculate_totals(seat_prices):
    subtotal = sum((Decimal(price) for price in seat_prices), Decimal("0.00"))
    try:
        fee = Decimal(str(current_app.config["BOOKING_CONVENIENCE_FEE"]))
        tax_rate = Decimal(str(current_app.config["BOOKING_TAX_RATE"]))
        if (
            not fee.is_finite()
            or fee < 0
            or fee > Decimal("100000")
            or not tax_rate.is_finite()
            or not Decimal("0") <= tax_rate <= Decimal("1")
        ):
            raise InvalidOperation
        fee = fee.quantize(CENT, rounding=ROUND_HALF_UP)
        tax = ((subtotal + fee) * tax_rate).quantize(
            CENT, rounding=ROUND_HALF_UP
        )
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise BookingError("booking_pricing_not_configured", 503) from exc
    return subtotal.quantize(CENT), fee, tax, subtotal + fee + tax


def create_pending_booking(show_id, profile_id, raw_lock_token):
    if not isinstance(raw_lock_token, str) or not 20 <= len(raw_lock_token) <= 128:
        raise BookingError("invalid_lock_token", 400)
    expire_pending_bookings(show_id)

    show = db.session.execute(
        text(
            """
            SELECT starts_at
            FROM shows
            WHERE id = :show_id
              AND status = 'SCHEDULED'
              AND starts_at > CURRENT_TIMESTAMP
            """
        ).bindparams(uuid_bind("show_id")),
        {"show_id": database_uuid(show_id)},
    ).scalar_one_or_none()
    if show is None:
        raise BookingError("show_not_available", 404)

    token_hash = hashlib.sha256(raw_lock_token.encode("utf-8")).hexdigest()
    lock_rows = db.session.execute(
        text(
            """
            SELECT seat_locks.show_seat_id, show_seats.seat_id,
                   show_seats.status, show_seats.price, seat_locks.expires_at
            FROM seat_locks
            JOIN show_seats ON show_seats.id = seat_locks.show_seat_id
            WHERE show_seats.show_id = :show_id
              AND seat_locks.profile_id = :profile_id
              AND seat_locks.lock_token_hash = :token_hash
              AND seat_locks.expires_at > CURRENT_TIMESTAMP
            ORDER BY show_seats.id
            """
            + _lock_clause("show_seats", "seat_locks")
        ).bindparams(
            uuid_bind("show_id"),
            uuid_bind("profile_id"),
        ),
        {
            "show_id": database_uuid(show_id),
            "profile_id": database_uuid(profile_id),
            "token_hash": token_hash,
        },
    ).mappings().all()
    if not lock_rows:
        db.session.rollback()
        raise BookingError("seat_lock_invalid_or_expired", 409)

    existing_booking_id = db.session.execute(
        text(
            """
            SELECT bookings.id
            FROM bookings
            JOIN booking_seats ON booking_seats.booking_id = bookings.id
            JOIN seat_locks
              ON seat_locks.show_seat_id = booking_seats.show_seat_id
            WHERE bookings.profile_id = :profile_id
              AND bookings.show_id = :show_id
              AND bookings.status IN ('PENDING', 'PAYMENT_PENDING')
              AND bookings.expires_at > CURRENT_TIMESTAMP
              AND seat_locks.profile_id = :profile_id
              AND seat_locks.lock_token_hash = :token_hash
            GROUP BY bookings.id
            ORDER BY bookings.created_at DESC
            LIMIT 1
            """
        ).bindparams(
            uuid_bind("profile_id"),
            uuid_bind("show_id"),
        ),
        {
            "profile_id": database_uuid(profile_id),
            "show_id": database_uuid(show_id),
            "token_hash": token_hash,
        },
    ).scalar_one_or_none()
    if existing_booking_id is not None:
        db.session.commit()
        return _get_booking(existing_booking_id, profile_id), False

    if any(row["status"] != "LOCKED" for row in lock_rows):
        db.session.rollback()
        raise BookingError("seats_unavailable", 409)

    subtotal, fee, tax, total = _calculate_totals(
        [row["price"] for row in lock_rows]
    )
    now = datetime.now(timezone.utc)
    ttl = current_app.config["PENDING_BOOKING_TTL_SECONDS"]
    if not isinstance(ttl, int) or ttl < 60 or ttl > 3600:
        db.session.rollback()
        raise BookingError("booking_expiry_not_configured", 503)
    if isinstance(show, str):
        show = datetime.fromisoformat(show.replace("Z", "+00:00"))
    if show.tzinfo is None or show.utcoffset() is None:
        show = show.replace(tzinfo=timezone.utc)
    expires_at = min(now + timedelta(seconds=ttl), show)
    if expires_at <= now:
        db.session.rollback()
        raise BookingError("show_not_available", 409)

    booking_id = uuid4()
    booking_code = f"CB-{secrets.token_hex(5).upper()}"
    show_seat_ids = [
        database_uuid(row["show_seat_id"]) for row in lock_rows
    ]
    try:
        db.session.execute(
            text(
                """
                INSERT INTO bookings
                    (id, booking_code, profile_id, show_id, status, subtotal,
                     convenience_fee, tax, total, expires_at)
                VALUES
                    (:id, :booking_code, :profile_id, :show_id, 'PENDING',
                     :subtotal, :fee, :tax, :total, :expires_at)
                """
            ).bindparams(
                uuid_bind("id"),
                uuid_bind("profile_id"),
                uuid_bind("show_id"),
                bindparam("expires_at", type_=DateTime(timezone=True)),
            ),
            {
                "id": database_uuid(booking_id),
                "booking_code": booking_code,
                "profile_id": database_uuid(profile_id),
                "show_id": database_uuid(show_id),
                "subtotal": format(subtotal, ".2f"),
                "fee": format(fee, ".2f"),
                "tax": format(tax, ".2f"),
                "total": format(total, ".2f"),
                "expires_at": expires_at,
            },
        )
        inserted_seats = db.session.execute(
            text(
                """
                INSERT INTO booking_seats
                    (booking_id, show_id, show_seat_id, status, price)
                SELECT :booking_id, :show_id, show_seats.id, 'HELD',
                       show_seats.price
                FROM show_seats
                WHERE show_seats.id IN :show_seat_ids
                ORDER BY show_seats.id
                """
            ).bindparams(
                uuid_bind("booking_id"),
                uuid_bind("show_id"),
                uuid_list_bind("show_seat_ids"),
            ),
            {
                "booking_id": database_uuid(booking_id),
                "show_id": database_uuid(show_id),
                "show_seat_ids": show_seat_ids,
            },
        ).rowcount
        if inserted_seats != len(show_seat_ids):
            db.session.rollback()
            raise BookingError("seats_unavailable", 409)
        updated_locks = db.session.execute(
            text(
                """
                UPDATE seat_locks
                SET expires_at = :expires_at
                WHERE show_seat_id IN :show_seat_ids
                  AND profile_id = :profile_id
                  AND lock_token_hash = :token_hash
                  AND expires_at > CURRENT_TIMESTAMP
                """
            ).bindparams(
                bindparam("expires_at", type_=DateTime(timezone=True)),
                uuid_list_bind("show_seat_ids"),
                uuid_bind("profile_id"),
            ),
            {
                "expires_at": expires_at,
                "show_seat_ids": show_seat_ids,
                "profile_id": database_uuid(profile_id),
                "token_hash": token_hash,
            },
        ).rowcount
        if updated_locks != len(show_seat_ids):
            db.session.rollback()
            raise BookingError("seat_lock_invalid_or_expired", 409)
        db.session.commit()
    except BookingError:
        raise
    except IntegrityError as exc:
        db.session.rollback()
        raise BookingError("seats_unavailable", 409) from exc

    booking = _get_booking(booking_id, profile_id)
    return booking, True


def cancel_pending_booking(booking_id, profile_id):
    expire_pending_bookings()
    booking = db.session.execute(
        text(
            """
            SELECT id, status
            FROM bookings
            WHERE id = :booking_id AND profile_id = :profile_id
            """
            + _lock_clause("bookings")
        ).bindparams(uuid_bind("booking_id"), uuid_bind("profile_id")),
        {
            "booking_id": database_uuid(booking_id),
            "profile_id": database_uuid(profile_id),
        },
    ).mappings().one_or_none()
    if booking is None:
        raise BookingError("booking_not_found", 404)
    if booking["status"] != "PENDING":
        db.session.rollback()
        raise BookingError("booking_not_cancellable", 409)

    booking_id_db = database_uuid(booking_id)
    show_seat_ids = db.session.execute(
        text(
            """
            SELECT show_seat_id
            FROM booking_seats
            WHERE booking_id = :booking_id AND status = 'HELD'
            ORDER BY show_seat_id
            """
        ).bindparams(uuid_bind("booking_id")),
        {"booking_id": booking_id_db},
    ).scalars().all()
    show_seat_ids = [database_uuid(seat_id) for seat_id in show_seat_ids]

    db.session.execute(
        text(
            """
            UPDATE bookings
            SET status = 'CANCELLED', cancelled_at = CURRENT_TIMESTAMP,
                updated_at = CURRENT_TIMESTAMP
            WHERE id = :booking_id AND status = 'PENDING'
            """
        ).bindparams(uuid_bind("booking_id")),
        {"booking_id": booking_id_db},
    )
    db.session.execute(
        text(
            """
            UPDATE booking_seats SET status = 'CANCELLED'
            WHERE booking_id = :booking_id AND status = 'HELD'
            """
        ).bindparams(uuid_bind("booking_id")),
        {"booking_id": booking_id_db},
    )
    if show_seat_ids:
        db.session.execute(
            text(
                "DELETE FROM seat_locks WHERE show_seat_id IN :show_seat_ids"
            ).bindparams(uuid_list_bind("show_seat_ids")),
            {"show_seat_ids": show_seat_ids},
        )
        db.session.execute(
            text(
                """
                UPDATE show_seats
                SET status = 'AVAILABLE', updated_at = CURRENT_TIMESTAMP
                WHERE id IN :show_seat_ids AND status = 'LOCKED'
                """
            ).bindparams(uuid_list_bind("show_seat_ids")),
            {"show_seat_ids": show_seat_ids},
        )
    db.session.commit()
    return _get_booking(booking_id, profile_id)
