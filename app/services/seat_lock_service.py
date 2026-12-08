import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from flask import current_app
from sqlalchemy import DateTime, bindparam, text
from sqlalchemy.exc import IntegrityError

from ..extensions import database_uuid, db, uuid_bind, uuid_list_bind
from .booking_service import expire_pending_bookings

MAX_SEATS_PER_LOCK = 10


class SeatSelectionError(Exception):
    def __init__(self, code, status_code):
        self.code = code
        self.status_code = status_code
        super().__init__(code)


def _lock_clause(table_alias):
    if db.engine.dialect.name == "postgresql":
        return f" FOR UPDATE OF {table_alias}"
    return ""


def _expire_locked_seats(show_id=None, show_seat_ids=None):
    filters = ["seat_locks.expires_at <= CURRENT_TIMESTAMP"]
    parameters = {}
    if show_id is not None:
        filters.append("show_seats.show_id = :show_id")
        parameters["show_id"] = database_uuid(show_id)
    if show_seat_ids is not None:
        filters.append("show_seats.id IN :show_seat_ids")
        parameters["show_seat_ids"] = [
            database_uuid(seat_id) for seat_id in show_seat_ids
        ]

    expired_rows = db.session.execute(
        text(
            """
            SELECT seat_locks.show_seat_id
            FROM seat_locks
            JOIN show_seats ON show_seats.id = seat_locks.show_seat_id
            WHERE """
            + " AND ".join(filters)
            + """
            ORDER BY show_seats.id
            """
            + _lock_clause("show_seats")
        ).bindparams(
            *(
                [uuid_bind("show_id")] if "show_id" in parameters else []
            ),
            *(
                [uuid_list_bind("show_seat_ids")]
                if "show_seat_ids" in parameters
                else []
            ),
        ),
        parameters,
    ).scalars().all()
    if not expired_rows:
        return 0

    expired_ids = [database_uuid(seat_id) for seat_id in expired_rows]
    deleted = db.session.execute(
        text(
            """
            DELETE FROM seat_locks
            WHERE show_seat_id IN :show_seat_ids
              AND expires_at <= CURRENT_TIMESTAMP
            """
        ).bindparams(uuid_list_bind("show_seat_ids")),
        {"show_seat_ids": expired_ids},
    ).rowcount
    db.session.execute(
        text(
            """
            UPDATE show_seats
            SET status = 'AVAILABLE', updated_at = CURRENT_TIMESTAMP
            WHERE id IN :show_seat_ids AND status = 'LOCKED'
              AND NOT EXISTS (
                  SELECT 1 FROM booking_seats
                  WHERE booking_seats.show_seat_id = show_seats.id
                    AND booking_seats.status IN ('HELD', 'CONFIRMED')
              )
            """
        ).bindparams(uuid_list_bind("show_seat_ids")),
        {"show_seat_ids": expired_ids},
    )
    return deleted


def cleanup_expired_seat_locks(show_id=None):
    expire_pending_bookings(show_id=show_id)
    cleaned = _expire_locked_seats(show_id=show_id)
    db.session.commit()
    return cleaned


def get_seat_map(show_id, profile_id=None):
    show = db.session.execute(
        text(
            """
            SELECT id FROM shows
            WHERE id = :show_id
              AND status = 'SCHEDULED'
              AND starts_at >= CURRENT_TIMESTAMP
            """
        ).bindparams(uuid_bind("show_id")),
        {"show_id": database_uuid(show_id)},
    ).scalar_one_or_none()
    if show is None:
        raise SeatSelectionError("show_not_found", 404)

    expire_pending_bookings(show_id=show_id)
    _expire_locked_seats(show_id=show_id)
    db.session.commit()

    rows = db.session.execute(
        text(
            """
            SELECT seats.id AS seat_id, show_seats.id AS show_seat_id,
                   seats.row_label, seats.seat_number, seats.seat_label,
                   seat_categories.name AS category, show_seats.price,
                   show_seats.status,
                   CASE
                     WHEN seat_locks.profile_id = :profile_id
                      AND seat_locks.expires_at > CURRENT_TIMESTAMP
                     THEN true ELSE false
                   END AS locked_by_current_user,
                   CASE
                     WHEN seat_locks.profile_id = :profile_id
                      AND seat_locks.expires_at > CURRENT_TIMESTAMP
                     THEN seat_locks.expires_at ELSE NULL
                   END AS lock_expires_at
            FROM show_seats
            JOIN seats ON seats.id = show_seats.seat_id
            JOIN seat_categories
              ON seat_categories.id = seats.category_id
            LEFT JOIN seat_locks
              ON seat_locks.show_seat_id = show_seats.id
             AND seat_locks.expires_at > CURRENT_TIMESTAMP
            WHERE show_seats.show_id = :show_id
            ORDER BY seats.row_label, seats.seat_number
            """
        ).bindparams(
            uuid_bind("show_id"),
            uuid_bind("profile_id"),
        ),
        {
            "show_id": database_uuid(show_id),
            "profile_id": (
                database_uuid(profile_id) if profile_id is not None else None
            ),
        },
    ).mappings().all()

    return [
        {
            "seat_id": str(row["seat_id"]),
            "show_seat_id": str(row["show_seat_id"]),
            "row_label": row["row_label"],
            "seat_number": row["seat_number"],
            "seat_label": row["seat_label"],
            "category": row["category"],
            "price": str(row["price"]),
            "status": row["status"],
            "locked_by_current_user": bool(row["locked_by_current_user"]),
            "lock_expires_at": (
                (
                    row["lock_expires_at"].isoformat()
                    if hasattr(row["lock_expires_at"], "isoformat")
                    else str(row["lock_expires_at"])
                )
                if row["lock_expires_at"] is not None
                else None
            ),
        }
        for row in rows
    ]


def acquire_seat_locks(show_id, profile_id, seat_ids):
    if not 1 <= len(seat_ids) <= MAX_SEATS_PER_LOCK:
        raise SeatSelectionError("invalid_seat_selection", 400)
    if len(set(seat_ids)) != len(seat_ids):
        raise SeatSelectionError("duplicate_seat_selection", 400)

    expire_pending_bookings(show_id=show_id)
    show = db.session.execute(
        text(
            """
            SELECT id FROM shows
            WHERE id = :show_id
              AND status = 'SCHEDULED'
              AND starts_at > CURRENT_TIMESTAMP
            """
        ).bindparams(uuid_bind("show_id")),
        {"show_id": database_uuid(show_id)},
    ).scalar_one_or_none()
    if show is None:
        raise SeatSelectionError("show_not_available", 404)

    inventory_query = text(
        """
        SELECT show_seats.id AS show_seat_id, show_seats.seat_id,
               show_seats.status, show_seats.price
        FROM show_seats
        WHERE show_seats.show_id = :show_id
          AND show_seats.seat_id IN :seat_ids
        ORDER BY show_seats.seat_id
        """
        + _lock_clause("show_seats")
    ).bindparams(
        uuid_bind("show_id"),
        uuid_list_bind("seat_ids"),
    )
    rows = db.session.execute(
        inventory_query,
        {
            "show_id": database_uuid(show_id),
            "seat_ids": [database_uuid(seat_id) for seat_id in seat_ids],
        },
    ).mappings().all()
    if len(rows) != len(seat_ids):
        db.session.rollback()
        raise SeatSelectionError("seat_not_found_for_show", 400)

    show_seat_ids = [database_uuid(row["show_seat_id"]) for row in rows]
    _expire_locked_seats(show_seat_ids=show_seat_ids)

    current_rows = db.session.execute(
        text(
            """
            SELECT id, status,
                   EXISTS (
                       SELECT 1 FROM booking_seats
                       WHERE booking_seats.show_seat_id = show_seats.id
                         AND booking_seats.status IN ('HELD', 'CONFIRMED')
                   ) AS actively_booked
            FROM show_seats
            WHERE id IN :show_seat_ids
            ORDER BY id
            """
        ).bindparams(uuid_list_bind("show_seat_ids")),
        {"show_seat_ids": show_seat_ids},
    ).all()
    if len(current_rows) != len(show_seat_ids) or any(
        row.status != "AVAILABLE" or row.actively_booked
        for row in current_rows
    ):
        db.session.rollback()
        raise SeatSelectionError("seats_unavailable", 409)

    raw_token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    expires_at = datetime.now(timezone.utc) + timedelta(
        seconds=current_app.config["SEAT_LOCK_TTL_SECONDS"]
    )

    try:
        db.session.execute(
            text(
                """
                INSERT INTO seat_locks
                    (show_seat_id, profile_id, lock_token_hash,
                     locked_at, expires_at)
                VALUES
                    (:show_seat_id, :profile_id, :lock_token_hash,
                     :locked_at, :expires_at)
                """
            ).bindparams(
                uuid_bind("show_seat_id"),
                uuid_bind("profile_id"),
                bindparam("locked_at", type_=DateTime(timezone=True)),
                bindparam("expires_at", type_=DateTime(timezone=True)),
            ),
            [
                {
                    "show_seat_id": show_seat_id,
                    "profile_id": database_uuid(profile_id),
                    "lock_token_hash": token_hash,
                    "locked_at": datetime.now(timezone.utc),
                    "expires_at": expires_at,
                }
                for show_seat_id in show_seat_ids
            ],
        )
        updated_count = db.session.execute(
            text(
                """
                UPDATE show_seats
                SET status = 'LOCKED', updated_at = CURRENT_TIMESTAMP
                WHERE id IN :show_seat_ids AND status = 'AVAILABLE'
                """
            ).bindparams(uuid_list_bind("show_seat_ids")),
            {"show_seat_ids": show_seat_ids},
        ).rowcount
        if updated_count != len(show_seat_ids):
            db.session.rollback()
            raise SeatSelectionError("seats_unavailable", 409)
        db.session.commit()
    except IntegrityError as exc:
        db.session.rollback()
        raise SeatSelectionError("seats_unavailable", 409) from exc

    return {
        "lock_token": raw_token,
        "expires_at": expires_at.isoformat(),
        "seats": [
            {
                "seat_id": str(row["seat_id"]),
                "show_seat_id": str(row["show_seat_id"]),
                "price": str(row["price"]),
            }
            for row in rows
        ],
    }


def release_seat_locks(show_id, profile_id, raw_token):
    if not isinstance(raw_token, str) or not 20 <= len(raw_token) <= 128:
        raise SeatSelectionError("invalid_lock_token", 400)
    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    lock_rows = db.session.execute(
        text(
            """
            SELECT seat_locks.show_seat_id, show_seats.seat_id
            FROM seat_locks
            JOIN show_seats ON show_seats.id = seat_locks.show_seat_id
            JOIN seats ON seats.id = show_seats.seat_id
            WHERE show_seats.show_id = :show_id
              AND seat_locks.profile_id = :profile_id
              AND seat_locks.lock_token_hash = :token_hash
              AND seat_locks.expires_at > CURRENT_TIMESTAMP
              AND NOT EXISTS (
                  SELECT 1 FROM booking_seats
                  WHERE booking_seats.show_seat_id = show_seats.id
                    AND booking_seats.status IN ('HELD', 'CONFIRMED')
              )
            ORDER BY show_seats.id
            """
            + _lock_clause("show_seats")
        ).bindparams(
            uuid_bind("show_id"),
            uuid_bind("profile_id"),
        ),
        {
            "show_id": database_uuid(show_id),
            "profile_id": database_uuid(profile_id),
            "token_hash": token_hash,
        },
    ).all()
    if not lock_rows:
        db.session.rollback()
        raise SeatSelectionError("lock_not_found", 404)

    show_seat_ids = [database_uuid(row.show_seat_id) for row in lock_rows]
    db.session.execute(
        text(
            """
            DELETE FROM seat_locks
            WHERE show_seat_id IN :show_seat_ids
              AND profile_id = :profile_id
              AND lock_token_hash = :token_hash
            """
        ).bindparams(
            uuid_list_bind("show_seat_ids"),
            uuid_bind("profile_id"),
        ),
        {
            "show_seat_ids": show_seat_ids,
            "profile_id": database_uuid(profile_id),
            "token_hash": token_hash,
        },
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
    return [str(row.seat_id) for row in lock_rows]
