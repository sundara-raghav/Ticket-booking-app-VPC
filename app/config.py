import os


class BaseConfig:
    SECRET_KEY = None
    CINEBOOK_ENV = "development"
    SUPABASE_URL = None
    SUPABASE_ANON_KEY = None
    TMDB_ACCESS_TOKEN = None
    SQLALCHEMY_DATABASE_URI = None
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = {"pool_pre_ping": True}
    AUTH_SESSION_COOKIE_NAME = "cinebook_auth"
    AUTH_SESSION_TTL_SECONDS = 43200
    SEAT_LOCK_TTL_SECONDS = 300
    PENDING_BOOKING_TTL_SECONDS = int(
        os.getenv("PENDING_BOOKING_TTL_SECONDS", "600")
    )
    BOOKING_CONVENIENCE_FEE = os.getenv("BOOKING_CONVENIENCE_FEE", "0.00")
    BOOKING_TAX_RATE = os.getenv("BOOKING_TAX_RATE", "0.00")
    RAZORPAY_KEY_ID = os.getenv("RAZORPAY_KEY_ID")
    RAZORPAY_KEY_SECRET = os.getenv("RAZORPAY_KEY_SECRET")
    RAZORPAY_WEBHOOK_SECRET = os.getenv("RAZORPAY_WEBHOOK_SECRET")
    MAX_CONTENT_LENGTH = 16 * 1024
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = True
    WTF_CSRF_SSL_STRICT = True


class DevelopmentConfig(BaseConfig):
    DEBUG = True
    SESSION_COOKIE_SECURE = False


class TestingConfig(BaseConfig):
    TESTING = True
    SECRET_KEY = "test-only-secret-key"
    SQLALCHEMY_DATABASE_URI = "sqlite://"
    WTF_CSRF_ENABLED = False
    SESSION_COOKIE_SECURE = False


class ProductionConfig(BaseConfig):
    DEBUG = False


CONFIG_BY_ENV = {
    "development": DevelopmentConfig,
    "testing": TestingConfig,
    "production": ProductionConfig,
}
