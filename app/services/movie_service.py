import json
import math
from datetime import date

from sqlalchemy import text

from ..extensions import database_uuid, db, uuid_bind, uuid_list_bind


PUBLIC_STATUSES = ("NOW_SHOWING", "UPCOMING")
MAX_PAGE_SIZE = 50


def _json_value(value):
    return json.loads(value) if isinstance(value, str) else value


def _serialize_movie(movie, genres):
    item = dict(movie)
    if isinstance(item["release_date"], date):
        item["release_date"] = item["release_date"].isoformat()
    elif item["release_date"] is not None:
        item["release_date"] = str(item["release_date"])
    item["cast_and_crew"] = _json_value(item["cast_and_crew"])
    item["metadata"] = _json_value(item["metadata"])
    item["genres"] = genres
    return item


def search_movies(
    *,
    query=None,
    genre=None,
    language=None,
    city=None,
    status=None,
    sort="popularity",
    page=1,
    per_page=20,
):
    filters = ["movies.status IN ('NOW_SHOWING', 'UPCOMING')"]
    parameters = {}

    if query:
        escaped_query = (
            query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        )
        filters.append(
            "LOWER(movies.title) LIKE LOWER(:query) ESCAPE '\\'"
        )
        parameters["query"] = f"%{escaped_query}%"

    if genre:
        filters.append(
            """
            EXISTS (
                SELECT 1
                FROM movie_genres
                JOIN genres ON genres.id = movie_genres.genre_id
                WHERE movie_genres.movie_id = movies.id
                  AND LOWER(genres.name) = LOWER(:genre)
            )
            """
        )
        parameters["genre"] = genre

    if language:
        filters.append("LOWER(movies.language) = LOWER(:language)")
        parameters["language"] = language

    if city:
        filters.append(
            """
            EXISTS (
                SELECT 1
                FROM shows
                JOIN theatres ON theatres.id = shows.theatre_id
                WHERE shows.movie_id = movies.id
                  AND shows.status = 'SCHEDULED'
                  AND shows.starts_at >= CURRENT_TIMESTAMP
                  AND theatres.is_active
                  AND LOWER(theatres.city) = LOWER(:city)
            )
            """
        )
        parameters["city"] = city

    if status:
        filters.append("movies.status = :status")
        parameters["status"] = status

    order_by = {
        "popularity": "movies.popularity_score DESC, movies.title ASC",
        "release_date": (
            "CASE WHEN movies.release_date IS NULL THEN 1 ELSE 0 END, "
            "movies.release_date DESC, movies.title ASC"
        ),
    }[sort]
    where_clause = " AND ".join(filters)

    total = db.session.execute(
        text(f"SELECT COUNT(*) FROM movies WHERE {where_clause}"),
        parameters,
    ).scalar_one()

    movie_rows = db.session.execute(
        text(
            f"""
            SELECT movies.id, movies.tmdb_id, movies.title, movies.slug,
                   movies.description, movies.poster_url, movies.banner_url,
                   movies.trailer_url, movies.duration_minutes,
                   movies.release_date, movies.certification, movies.language,
                   movies.cast_and_crew, movies.metadata,
                   movies.popularity_score, movies.status
            FROM movies
            WHERE {where_clause}
            ORDER BY {order_by}
            LIMIT :limit OFFSET :offset
            """
        ),
        {
            **parameters,
            "limit": per_page,
            "offset": (page - 1) * per_page,
        },
    ).mappings().all()

    movie_ids = [database_uuid(movie["id"]) for movie in movie_rows]
    genres_by_movie = {movie_id: [] for movie_id in movie_ids}
    if movie_ids:
        genre_rows = db.session.execute(
            text(
                """
                SELECT movie_genres.movie_id, genres.name
                FROM movie_genres
                JOIN genres ON genres.id = movie_genres.genre_id
                WHERE movie_genres.movie_id IN :movie_ids
                ORDER BY genres.name
                """
            ).bindparams(uuid_list_bind("movie_ids")),
            {"movie_ids": movie_ids},
        ).all()
        for movie_id, genre_name in genre_rows:
            genres_by_movie[str(movie_id)].append(genre_name)

    results = [
        _serialize_movie(movie, genres_by_movie[str(movie["id"])])
        for movie in movie_rows
    ]
    return {
        "results": results,
        "page": page,
        "per_page": per_page,
        "total": total,
        "pages": math.ceil(total / per_page) if total else 0,
    }


def get_movie(movie_id):
    movie = db.session.execute(
        text(
            """
            SELECT movies.id, movies.tmdb_id, movies.title, movies.slug,
                   movies.description, movies.poster_url, movies.banner_url,
                   movies.trailer_url, movies.duration_minutes,
                   movies.release_date, movies.certification, movies.language,
                   movies.cast_and_crew, movies.metadata,
                   movies.popularity_score, movies.status
            FROM movies
            WHERE movies.id = :movie_id
              AND movies.status IN ('NOW_SHOWING', 'UPCOMING')
            """
        ).bindparams(uuid_bind("movie_id")),
        {"movie_id": database_uuid(movie_id)},
    ).mappings().one_or_none()
    if movie is None:
        return None

    genre_rows = db.session.execute(
        text(
            """
            SELECT genres.name
            FROM movie_genres
            JOIN genres ON genres.id = movie_genres.genre_id
            WHERE movie_genres.movie_id = :movie_id
            ORDER BY genres.name
            """
        ).bindparams(uuid_bind("movie_id")),
        {"movie_id": database_uuid(movie_id)},
    ).scalars().all()
    return _serialize_movie(movie, genre_rows)
