import math
from datetime import date

from sqlalchemy import Date, bindparam, text

from ..extensions import database_uuid, db, uuid_bind


def _iso(value):
    return value.isoformat() if hasattr(value, "isoformat") else value


def _bind_show_filters(statement, parameters):
    binds = [
        uuid_bind(name)
        for name in ("movie_id", "theatre_id")
        if name in parameters
    ]
    if "show_date" in parameters:
        binds.append(bindparam("show_date", type_=Date()))
    return statement.bindparams(*binds) if binds else statement


def list_theatres(city=None):
    filters = ["theatres.is_active"]
    parameters = {}
    if city:
        filters.append("LOWER(theatres.city) = LOWER(:city)")
        parameters["city"] = city

    rows = db.session.execute(
        text(
            f"""
            SELECT theatres.id, theatres.name, theatres.slug, theatres.city,
                   theatres.address, theatres.postal_code, theatres.timezone,
                   (SELECT COUNT(*) FROM screens
                    WHERE screens.theatre_id = theatres.id) AS screen_count
            FROM theatres
            WHERE {" AND ".join(filters)}
            ORDER BY theatres.city, theatres.name
            LIMIT 100
            """
        ),
        parameters,
    ).mappings().all()
    return [
        {
            **dict(row),
            "id": str(row["id"]),
        }
        for row in rows
    ]


def get_theatre(theatre_id):
    theatre = db.session.execute(
        text(
            """
            SELECT id, name, slug, city, address, postal_code, timezone
            FROM theatres
            WHERE id = :theatre_id AND is_active
            """
        ).        bindparams(uuid_bind("theatre_id")),
        {"theatre_id": database_uuid(theatre_id)},
    ).mappings().one_or_none()
    if theatre is None:
        return None

    screens = db.session.execute(
        text(
            """
            SELECT screens.id, screens.name, screens.screen_number,
                   COUNT(seats.id) AS seat_count
            FROM screens
            LEFT JOIN seats
              ON seats.screen_id = screens.id AND seats.is_active
            WHERE screens.theatre_id = :theatre_id
            GROUP BY screens.id
            ORDER BY screens.screen_number
            """
        ).bindparams(uuid_bind("theatre_id")),
        {"theatre_id": database_uuid(theatre_id)},
    ).mappings().all()
    return {
        **dict(theatre),
        "id": str(theatre["id"]),
        "screens": [
            {**dict(screen), "id": str(screen["id"])} for screen in screens
        ],
    }


def list_seat_categories():
    rows = db.session.execute(
        text(
            """
            SELECT id, name, price_multiplier
            FROM seat_categories
            ORDER BY price_multiplier, name
            """
        )
    ).mappings().all()
    return [
        {
            "id": str(row["id"]),
            "name": row["name"],
            "price_multiplier": float(row["price_multiplier"]),
        }
        for row in rows
    ]


def list_shows(
    *,
    movie_id=None,
    theatre_id=None,
    city=None,
    show_date: date | None = None,
    page=1,
    per_page=50,
):
    filters = [
        "shows.status = 'SCHEDULED'",
        "shows.starts_at >= CURRENT_TIMESTAMP",
        "theatres.is_active",
        "movies.status IN ('NOW_SHOWING', 'UPCOMING')",
    ]
    parameters = {}
    if movie_id:
        filters.append("shows.movie_id = :movie_id")
        parameters["movie_id"] = database_uuid(movie_id)
    if theatre_id:
        filters.append("shows.theatre_id = :theatre_id")
        parameters["theatre_id"] = database_uuid(theatre_id)
    if city:
        filters.append("LOWER(theatres.city) = LOWER(:city)")
        parameters["city"] = city
    if show_date:
        date_expression = (
            "DATE(shows.starts_at AT TIME ZONE theatres.timezone)"
            if db.engine.dialect.name == "postgresql"
            else "DATE(shows.starts_at)"
        )
        filters.append(f"{date_expression} = :show_date")
        parameters["show_date"] = show_date

    where_clause = " AND ".join(filters)
    total = db.session.execute(
        _bind_show_filters(
            text(
                """
                SELECT COUNT(*)
                FROM shows
                JOIN theatres ON theatres.id = shows.theatre_id
                JOIN movies ON movies.id = shows.movie_id
                WHERE """
                + where_clause
            ),
            parameters,
        ),
        parameters,
    ).scalar_one()
    rows = db.session.execute(
        _bind_show_filters(
            text(
                """
                SELECT shows.id, shows.movie_id, movies.title AS movie_title,
                       shows.theatre_id, theatres.name AS theatre_name,
                       theatres.city, theatres.address, shows.screen_id,
                       screens.name AS screen_name, screens.screen_number,
                       shows.starts_at, shows.ends_at, shows.status,
                       COUNT(show_seats.id) FILTER (
                           WHERE show_seats.status = 'AVAILABLE'
                       ) AS available_seats
                FROM shows
                JOIN movies ON movies.id = shows.movie_id
                JOIN theatres ON theatres.id = shows.theatre_id
                JOIN screens ON screens.id = shows.screen_id
                LEFT JOIN show_seats ON show_seats.show_id = shows.id
                WHERE """
                + where_clause
                + """
                GROUP BY shows.id, movies.title, theatres.name, theatres.city,
                         theatres.address, screens.name, screens.screen_number
                ORDER BY shows.starts_at, theatres.name
                LIMIT :limit OFFSET :offset
                """
            ),
            parameters,
        ),
        {
            **parameters,
            "limit": per_page,
            "offset": (page - 1) * per_page,
        },
    ).mappings().all()

    return {
        "results": [_serialize_show(row) for row in rows],
        "page": page,
        "per_page": per_page,
        "total": total,
        "pages": math.ceil(total / per_page) if total else 0,
    }


def _serialize_show(row):
    return {
        **dict(row),
        "id": str(row["id"]),
        "movie_id": str(row["movie_id"]),
        "theatre_id": str(row["theatre_id"]),
        "screen_id": str(row["screen_id"]),
        "starts_at": _iso(row["starts_at"]),
        "ends_at": _iso(row["ends_at"]),
    }


def get_show(show_id):
    row = db.session.execute(
        text(
            """
            SELECT shows.id, shows.movie_id, movies.title AS movie_title,
                   shows.theatre_id, theatres.name AS theatre_name,
                   theatres.city, theatres.address, shows.screen_id,
                   screens.name AS screen_name, screens.screen_number,
                   shows.starts_at, shows.ends_at, shows.status,
                   COUNT(show_seats.id) FILTER (
                       WHERE show_seats.status = 'AVAILABLE'
                   ) AS available_seats
            FROM shows
            JOIN movies ON movies.id = shows.movie_id
            JOIN theatres ON theatres.id = shows.theatre_id
            JOIN screens ON screens.id = shows.screen_id
            LEFT JOIN show_seats ON show_seats.show_id = shows.id
            WHERE shows.id = :show_id
              AND shows.status = 'SCHEDULED'
              AND shows.starts_at >= CURRENT_TIMESTAMP
              AND theatres.is_active
              AND movies.status IN ('NOW_SHOWING', 'UPCOMING')
            GROUP BY shows.id, movies.title, theatres.name, theatres.city,
                     theatres.address, screens.name, screens.screen_number
            """
        ).bindparams(uuid_bind("show_id")),
        {"show_id": database_uuid(show_id)},
    ).mappings().one_or_none()
    return _serialize_show(row) if row is not None else None
