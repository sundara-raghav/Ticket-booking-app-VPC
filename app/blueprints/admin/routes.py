import re
import unicodedata
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from flask import current_app, jsonify, request
from sqlalchemy import DateTime, bindparam, text
from sqlalchemy.exc import IntegrityError

from ...auth import roles_required
from ...extensions import database_uuid, db, uuid_bind
from . import admin_bp


def _json_object():
    payload = request.get_json(silent=True)
    return payload if isinstance(payload, dict) else None


def _slugify(value):
    normalized = unicodedata.normalize("NFKD", value)
    ascii_value = normalized.encode("ascii", "ignore").decode("ascii").lower()
    return re.sub(r"[^a-z0-9]+", "-", ascii_value).strip("-")[:100]


def _parse_uuid(payload, key):
    value = payload.get(key)
    if not isinstance(value, str):
        return None
    try:
        return UUID(value)
    except ValueError:
        return None


def _uuid_statement(sql, *parameters):
    statement = text(sql)
    if parameters:
        statement = statement.bindparams(
            *(uuid_bind(name) for name in parameters)
        )
    return statement


@admin_bp.post("/theatres")
@roles_required("ADMIN")
def create_theatre():
    payload = _json_object()
    if payload is None:
        return jsonify(error="invalid_request"), 400

    name = payload.get("name")
    city = payload.get("city")
    address = payload.get("address")
    postal_code = payload.get("postal_code")
    timezone_name = payload.get("timezone", "Asia/Kolkata")
    if (
        not isinstance(name, str)
        or not name.strip()
        or len(name.strip()) > 120
        or not isinstance(city, str)
        or not city.strip()
        or len(city.strip()) > 100
        or not isinstance(address, str)
        or not address.strip()
        or len(address.strip()) > 300
        or (
            postal_code is not None
            and (not isinstance(postal_code, str) or len(postal_code) > 20)
        )
        or not isinstance(timezone_name, str)
        or len(timezone_name) > 64
    ):
        return jsonify(error="invalid_theatre"), 400
    try:
        ZoneInfo(timezone_name)
    except ZoneInfoNotFoundError:
        return jsonify(error="invalid_timezone"), 400

    theatre_id = uuid4()
    slug = _slugify(f"{name}-{city}")
    if not slug:
        return jsonify(error="invalid_theatre_name"), 400
    try:
        db.session.execute(
            _uuid_statement(
                """
                INSERT INTO theatres
                    (id, name, slug, city, address, postal_code, timezone)
                VALUES
                    (:id, :name, :slug, :city, :address, :postal_code, :timezone)
                """,
                "id",
            ),
            {
                "id": database_uuid(theatre_id),
                "name": name.strip(),
                "slug": slug,
                "city": city.strip(),
                "address": address.strip(),
                "postal_code": postal_code.strip() if postal_code else None,
                "timezone": timezone_name,
            },
        )
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        current_app.logger.exception("Failed to create theatre")
        return jsonify(error="theatre_already_exists"), 409

    return jsonify(id=str(theatre_id), slug=slug), 201


@admin_bp.post("/theatres/<uuid:theatre_id>/screens")
@roles_required("ADMIN")
def create_screen(theatre_id: UUID):
    payload = _json_object()
    if payload is None:
        return jsonify(error="invalid_request"), 400
    name = payload.get("name")
    screen_number = payload.get("screen_number")
    seat_layout = payload.get("seats")
    if (
        not isinstance(name, str)
        or not name.strip()
        or len(name.strip()) > 80
        or not isinstance(screen_number, int)
        or isinstance(screen_number, bool)
        or not 1 <= screen_number <= 100
        or not isinstance(seat_layout, list)
        or not 1 <= len(seat_layout) <= 1000
    ):
        return jsonify(error="invalid_screen"), 400

    theatre = db.session.execute(
        _uuid_statement(
            "SELECT id FROM theatres WHERE id = :id AND is_active", "id"
        ),
        {"id": database_uuid(theatre_id)},
    ).scalar_one_or_none()
    if theatre is None:
        return jsonify(error="theatre_not_found"), 404

    categories = db.session.execute(
        text("SELECT id, name FROM seat_categories")
    ).all()
    category_ids = {name.casefold(): str(category_id) for category_id, name in categories}
    screen_id = uuid4()
    seats = []
    seen_seats = set()
    for seat in seat_layout:
        if not isinstance(seat, dict):
            return jsonify(error="invalid_seat_layout"), 400
        row_label = seat.get("row_label")
        seat_number = seat.get("seat_number")
        category = seat.get("category")
        accessible = seat.get("is_accessible", False)
        if (
            not isinstance(row_label, str)
            or not re.fullmatch(r"[A-Za-z]{1,3}", row_label.strip())
            or not isinstance(seat_number, int)
            or isinstance(seat_number, bool)
            or not 1 <= seat_number <= 200
            or not isinstance(category, str)
            or category.casefold() not in category_ids
            or not isinstance(accessible, bool)
        ):
            return jsonify(error="invalid_seat_layout"), 400

        row_label = row_label.strip().upper()
        seat_key = (row_label, seat_number)
        if seat_key in seen_seats:
            return jsonify(error="duplicate_seat"), 400
        seen_seats.add(seat_key)
        seats.append(
            {
                "id": database_uuid(uuid4()),
                "screen_id": database_uuid(screen_id),
                "row_label": row_label,
                "seat_number": seat_number,
                "seat_label": f"{row_label}{seat_number}",
                "category_id": database_uuid(category_ids[category.casefold()]),
                "is_accessible": accessible,
            }
        )

    try:
        db.session.execute(
            _uuid_statement(
                """
                INSERT INTO screens (id, theatre_id, name, screen_number)
                VALUES (:id, :theatre_id, :name, :screen_number)
                """,
                "id",
                "theatre_id",
            ),
            {
                "id": database_uuid(screen_id),
                "theatre_id": database_uuid(theatre_id),
                "name": name.strip(),
                "screen_number": screen_number,
            },
        )
        db.session.execute(
            _uuid_statement(
                """
                INSERT INTO seats
                    (id, screen_id, row_label, seat_number, seat_label,
                     category_id, is_accessible)
                VALUES
                    (:id, :screen_id, :row_label, :seat_number, :seat_label,
                     :category_id, :is_accessible)
                """,
                "id",
                "screen_id",
                "category_id",
            ),
            seats,
        )
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        current_app.logger.exception("Failed to create screen and seat layout")
        return jsonify(error="screen_or_seat_conflict"), 409

    return jsonify(id=str(screen_id), seats_created=len(seats)), 201


def _parse_instant(value):
    if not isinstance(value, str):
        return None
    if value.endswith("Z"):
        value = f"{value[:-1]}+00:00"
    try:
        instant = datetime.fromisoformat(value)
    except ValueError:
        return None
    if instant.tzinfo is None or instant.utcoffset() is None:
        return None
    return instant.astimezone(timezone.utc)


@admin_bp.post("/shows")
@roles_required("ADMIN")
def create_show():
    payload = _json_object()
    if payload is None:
        return jsonify(error="invalid_request"), 400

    movie_id = _parse_uuid(payload, "movie_id")
    theatre_id = _parse_uuid(payload, "theatre_id")
    screen_id = _parse_uuid(payload, "screen_id")
    starts_at = _parse_instant(payload.get("starts_at"))
    ends_at = _parse_instant(payload.get("ends_at"))
    try:
        base_price = Decimal(str(payload.get("base_price")))
    except (InvalidOperation, ValueError):
        base_price = Decimal("NaN")

    try:
        has_cent_precision = (
            base_price.is_finite()
            and base_price == base_price.quantize(Decimal("0.01"))
        )
    except InvalidOperation:
        has_cent_precision = False

    if (
        movie_id is None
        or theatre_id is None
        or screen_id is None
        or starts_at is None
        or ends_at is None
        or starts_at <= datetime.now(timezone.utc)
        or ends_at <= starts_at
        or not base_price.is_finite()
        or base_price <= 0
        or base_price > Decimal("100000")
        or not has_cent_precision
    ):
        return jsonify(error="invalid_show"), 400

    lock_clause = (
        " FOR UPDATE OF screens" if db.engine.dialect.name == "postgresql" else ""
    )
    screen = db.session.execute(
        _uuid_statement(
            """
            SELECT screens.id
            FROM screens
            JOIN theatres ON theatres.id = screens.theatre_id
            WHERE screens.id = :screen_id
              AND theatres.id = :theatre_id
              AND theatres.is_active
            """
            + lock_clause,
            "screen_id",
            "theatre_id",
        ),
        {
            "screen_id": database_uuid(screen_id),
            "theatre_id": database_uuid(theatre_id),
        },
    ).scalar_one_or_none()
    if screen is None:
        return jsonify(error="screen_not_found"), 404

    movie_status = db.session.execute(
        _uuid_statement(
            "SELECT status FROM movies WHERE id = :id "
            "AND status IN ('NOW_SHOWING', 'UPCOMING')",
            "id",
        ),
        {"id": database_uuid(movie_id)},
    ).scalar_one_or_none()
    if movie_status is None:
        return jsonify(error="movie_not_available"), 400

    conflict = db.session.execute(
        _uuid_statement(
            """
            SELECT 1 FROM shows
            WHERE screen_id = :screen_id
              AND status = 'SCHEDULED'
              AND starts_at < :ends_at
              AND ends_at > :starts_at
            LIMIT 1
            """,
            "screen_id",
        ).bindparams(
            bindparam("starts_at", type_=DateTime(timezone=True)),
            bindparam("ends_at", type_=DateTime(timezone=True)),
        ),
        {
            "screen_id": database_uuid(screen_id),
            "starts_at": starts_at,
            "ends_at": ends_at,
        },
    ).first()
    if conflict is not None:
        return jsonify(error="screen_time_conflict"), 409

    seat_count = db.session.execute(
        _uuid_statement(
            "SELECT COUNT(*) FROM seats WHERE screen_id = :id AND is_active",
            "id",
        ),
        {"id": database_uuid(screen_id)},
    ).scalar_one()
    if seat_count == 0:
        return jsonify(error="screen_has_no_active_seats"), 400

    show_id = uuid4()
    try:
        db.session.execute(
            _uuid_statement(
                """
                INSERT INTO shows
                    (id, movie_id, theatre_id, screen_id, starts_at, ends_at)
                VALUES
                    (:id, :movie_id, :theatre_id, :screen_id, :starts_at, :ends_at)
                """,
                "id",
                "movie_id",
                "theatre_id",
                "screen_id",
            ).bindparams(
                bindparam("starts_at", type_=DateTime(timezone=True)),
                bindparam("ends_at", type_=DateTime(timezone=True)),
            ),
            {
                "id": database_uuid(show_id),
                "movie_id": database_uuid(movie_id),
                "theatre_id": database_uuid(theatre_id),
                "screen_id": database_uuid(screen_id),
                "starts_at": starts_at,
                "ends_at": ends_at,
            },
        )
        db.session.execute(
            _uuid_statement(
                """
                INSERT INTO show_seats (show_id, screen_id, seat_id, price)
                SELECT :show_id, seats.screen_id, seats.id,
                       ROUND(
                           CAST(:base_price AS numeric) *
                               seat_categories.price_multiplier,
                           2
                       )
                FROM seats
                JOIN seat_categories ON seat_categories.id = seats.category_id
                WHERE seats.screen_id = :screen_id AND seats.is_active
                """,
                "show_id",
                "screen_id",
            ),
            {
                "show_id": database_uuid(show_id),
                "base_price": str(base_price),
                "screen_id": database_uuid(screen_id),
            },
        )
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        current_app.logger.exception("Failed to create show and seat inventory")
        return jsonify(error="show_conflict"), 409

    return jsonify(id=str(show_id), seat_count=seat_count), 201
