from uuid import UUID

from flask_migrate import Migrate
from flask_sqlalchemy import SQLAlchemy
from flask_wtf.csrf import CSRFProtect
from sqlalchemy import String, Uuid, bindparam

csrf = CSRFProtect()
db = SQLAlchemy()
migrate = Migrate(directory="database/migrations", compare_type=True)


def uuid_bind(name):
    database_type = Uuid() if db.engine.dialect.name == "postgresql" else String()
    return bindparam(name, type_=database_type)


def uuid_list_bind(name):
    return bindparam(
        name,
        expanding=True,
        type_=uuid_bind(name).type,
    )


def database_uuid(value):
    if db.engine.dialect.name == "postgresql":
        return value if isinstance(value, UUID) else UUID(str(value))
    return str(value)
