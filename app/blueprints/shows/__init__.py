from flask import Blueprint

shows_bp = Blueprint("shows", __name__, url_prefix="/shows")

from . import routes  # noqa: E402,F401
