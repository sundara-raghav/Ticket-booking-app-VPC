from uuid import UUID

from flask import jsonify, request

from ...services.theatre_service import (
    get_theatre,
    list_seat_categories,
    list_theatres,
)
from . import theatres_bp


@theatres_bp.get("")
def theatres():
    city = request.args.get("city", "").strip()
    if len(city) > 100:
        return jsonify(error="city_too_long"), 400
    return jsonify(results=list_theatres(city or None))


@theatres_bp.get("/seat-categories")
def seat_categories():
    return jsonify(results=list_seat_categories())


@theatres_bp.get("/<uuid:theatre_id>")
def theatre_details(theatre_id: UUID):
    theatre = get_theatre(theatre_id)
    if theatre is None:
        return jsonify(error="theatre_not_found"), 404
    return jsonify(theatre)
