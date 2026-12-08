from uuid import UUID

from flask import current_app, jsonify, request

from ...auth import roles_required
from ...services.movie_service import get_movie, search_movies
from ...services.tmdb_service import (
    ATTRIBUTION,
    MetadataProviderUnavailable,
    search_tmdb_movies,
)
from . import movies_bp


def _optional_text(name, maximum_length):
    value = request.args.get(name)
    if value is None:
        return None, None
    value = value.strip()
    if len(value) > maximum_length:
        return None, (jsonify(error=f"{name}_too_long"), 400)
    return value or None, None


@movies_bp.get("")
def list_movies():
    query, error = _optional_text("q", 100)
    if error:
        return error
    genre, error = _optional_text("genre", 80)
    if error:
        return error
    language, error = _optional_text("language", 40)
    if error:
        return error
    city, error = _optional_text("city", 100)
    if error:
        return error
    status, error = _optional_text("status", 20)
    if error:
        return error
    sort = request.args.get("sort", "popularity").strip().lower()
    if sort not in {"popularity", "release_date"}:
        return jsonify(error="invalid_sort"), 400
    if status:
        status = status.upper()
        if status not in {"NOW_SHOWING", "UPCOMING"}:
            return jsonify(error="invalid_status"), 400

    try:
        page = int(request.args.get("page", "1"))
        per_page = int(request.args.get("per_page", "20"))
    except ValueError:
        return jsonify(error="invalid_pagination"), 400
    if page < 1 or page > 10000 or per_page < 1 or per_page > 50:
        return jsonify(error="invalid_pagination"), 400

    return jsonify(
        search_movies(
            query=query,
            genre=genre,
            language=language,
            city=city,
            status=status,
            sort=sort,
            page=page,
            per_page=per_page,
        )
    )


@movies_bp.get("/<uuid:movie_id>")
def movie_details(movie_id: UUID):
    movie = get_movie(movie_id)
    if movie is None:
        return jsonify(error="movie_not_found"), 404
    return jsonify(movie)


@movies_bp.get("/tmdb/search")
@roles_required("ADMIN")
def search_tmdb():
    query = request.args.get("q", "").strip()
    if not 2 <= len(query) <= 100:
        return jsonify(error="invalid_query"), 400

    try:
        results = search_tmdb_movies(query)
    except MetadataProviderUnavailable:
        current_app.logger.exception("TMDB metadata search failed")
        return jsonify(error="metadata_provider_unavailable"), 503

    return jsonify(
        source="TMDB",
        attribution=ATTRIBUTION,
        results=results,
    )
