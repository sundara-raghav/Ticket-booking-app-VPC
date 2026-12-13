import hashlib
import hmac
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import DateTime, bindparam, text

from app import create_app
from app.auth import roles_required
from app.extensions import db
from app.services.auth_service import AuthProviderRejected
from app.services.tmdb_service import search_tmdb_movies


@pytest.fixture
def app():
    application = create_app("app.config.TestingConfig")
    with application.app_context():
        db.session.execute(
            text(
                """
                CREATE TABLE profiles (
                    id TEXT PRIMARY KEY,
                    role_code TEXT NOT NULL,
                    full_name TEXT,
                    phone TEXT,
                    updated_at TIMESTAMP
                )
                """
            )
        )
        db.session.execute(
            text(
                """
                CREATE TABLE auth_sessions (
                    id INTEGER PRIMARY KEY,
                    profile_id TEXT NOT NULL,
                    token_hash TEXT NOT NULL UNIQUE,
                    expires_at TIMESTAMP NOT NULL,
                    revoked_at TIMESTAMP,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
        )
        db.session.execute(
            text(
                """
                CREATE TABLE movies (
                    id TEXT PRIMARY KEY,
                    tmdb_id INTEGER,
                    title TEXT NOT NULL,
                    slug TEXT NOT NULL UNIQUE,
                    description TEXT NOT NULL DEFAULT '',
                    poster_url TEXT,
                    banner_url TEXT,
                    trailer_url TEXT,
                    duration_minutes INTEGER NOT NULL,
                    release_date TEXT,
                    certification TEXT,
                    language TEXT NOT NULL,
                    cast_and_crew TEXT NOT NULL DEFAULT '[]',
                    metadata TEXT NOT NULL DEFAULT '{}',
                    popularity_score NUMERIC NOT NULL DEFAULT 0,
                    status TEXT NOT NULL
                )
                """
            )
        )
        db.session.execute(
            text(
                "CREATE TABLE genres (id TEXT PRIMARY KEY, name TEXT UNIQUE)"
            )
        )
        db.session.execute(
            text(
                """
                CREATE TABLE movie_genres (
                    movie_id TEXT NOT NULL,
                    genre_id TEXT NOT NULL,
                    PRIMARY KEY (movie_id, genre_id)
                )
                """
            )
        )
        db.session.execute(
            text(
                """
                CREATE TABLE theatres (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL DEFAULT 'Test Theatre',
                    slug TEXT NOT NULL DEFAULT 'test-theatre',
                    city TEXT NOT NULL,
                    address TEXT NOT NULL DEFAULT 'Test Address',
                    postal_code TEXT,
                    timezone TEXT NOT NULL DEFAULT 'Asia/Kolkata',
                    is_active BOOLEAN NOT NULL DEFAULT true
                )
                """
            )
        )
        db.session.execute(
            text(
                """
                CREATE TABLE screens (
                    id TEXT PRIMARY KEY,
                    theatre_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    screen_number INTEGER NOT NULL,
                    UNIQUE (theatre_id, screen_number)
                )
                """
            )
        )
        db.session.execute(
            text(
                """
                CREATE TABLE seat_categories (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL UNIQUE,
                    price_multiplier NUMERIC NOT NULL
                )
                """
            )
        )
        db.session.execute(
            text(
                """
                CREATE TABLE seats (
                    id TEXT PRIMARY KEY,
                    screen_id TEXT NOT NULL,
                    row_label TEXT NOT NULL,
                    seat_number INTEGER NOT NULL,
                    seat_label TEXT NOT NULL,
                    category_id TEXT NOT NULL,
                    is_accessible BOOLEAN NOT NULL DEFAULT false,
                    is_active BOOLEAN NOT NULL DEFAULT true,
                    UNIQUE (screen_id, row_label, seat_number)
                )
                """
            )
        )
        db.session.execute(
            text(
                """
                CREATE TABLE shows (
                    id TEXT PRIMARY KEY,
                    movie_id TEXT NOT NULL,
                    theatre_id TEXT NOT NULL,
                    screen_id TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'SCHEDULED',
                    starts_at TIMESTAMP NOT NULL,
                    ends_at TIMESTAMP NOT NULL
                )
                """
            )
        )
        db.session.execute(
            text(
                """
                CREATE TABLE show_seats (
                    id INTEGER PRIMARY KEY,
                    show_id TEXT NOT NULL,
                    screen_id TEXT NOT NULL,
                    seat_id TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'AVAILABLE',
                    price NUMERIC NOT NULL,
                    updated_at TIMESTAMP
                )
                """
            )
        )
        db.session.execute(
            text(
                """
                CREATE TABLE seat_locks (
                    id INTEGER PRIMARY KEY,
                    show_seat_id TEXT NOT NULL UNIQUE,
                    profile_id TEXT NOT NULL,
                    lock_token_hash TEXT NOT NULL,
                    locked_at TIMESTAMP NOT NULL,
                    expires_at TIMESTAMP NOT NULL
                )
                """
            )
        )
        db.session.execute(
            text(
                """
                CREATE TABLE bookings (
                    id TEXT PRIMARY KEY,
                    booking_code TEXT NOT NULL UNIQUE,
                    profile_id TEXT NOT NULL,
                    show_id TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'PENDING',
                    subtotal NUMERIC NOT NULL,
                    convenience_fee NUMERIC NOT NULL DEFAULT 0,
                    tax NUMERIC NOT NULL DEFAULT 0,
                    total NUMERIC NOT NULL,
                    currency TEXT NOT NULL DEFAULT 'INR',
                    expires_at TIMESTAMP,
                    confirmed_at TIMESTAMP,
                    cancelled_at TIMESTAMP,
                    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMP
                )
                """
            )
        )
        db.session.execute(
            text(
                """
                CREATE TABLE booking_seats (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    booking_id TEXT NOT NULL,
                    show_id TEXT NOT NULL,
                    show_seat_id INTEGER NOT NULL,
                    status TEXT NOT NULL DEFAULT 'HELD',
                    price NUMERIC NOT NULL
                )
                """
            )
        )
        db.session.execute(
            text(
                """
                CREATE TABLE payments (
                    id TEXT PRIMARY KEY,
                    booking_id TEXT NOT NULL,
                    provider TEXT NOT NULL DEFAULT 'razorpay',
                    provider_order_id TEXT UNIQUE,
                    provider_payment_id TEXT UNIQUE,
                    status TEXT NOT NULL DEFAULT 'CREATED',
                    amount NUMERIC NOT NULL,
                    currency TEXT NOT NULL DEFAULT 'INR',
                    captured_at TIMESTAMP,
                    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
        )
        db.session.execute(
            text(
                """
                CREATE TABLE refunds (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    payment_id TEXT NOT NULL,
                    provider_refund_id TEXT UNIQUE,
                    status TEXT NOT NULL DEFAULT 'PENDING',
                    amount NUMERIC NOT NULL,
                    reason TEXT,
                    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
        )
        db.session.execute(
            text(
                """
                INSERT INTO seat_categories (id, name, price_multiplier)
                VALUES
                    (:regular_id, 'Regular', 1.0),
                    (:premium_id, 'Premium', 1.25),
                    (:recliner_id, 'Recliner', 1.75),
                    (:vip_id, 'VIP', 2.0)
                """
            ),
            {
                "regular_id": str(uuid4()),
                "premium_id": str(uuid4()),
                "recliner_id": str(uuid4()),
                "vip_id": str(uuid4()),
            },
        )
        db.session.commit()
    return application


def test_health_endpoint(app):
    response = app.test_client().get("/health")

    assert response.status_code == 200
    assert response.get_json() == {"service": "cinebook", "status": "ok"}


def test_home_page_serves_cinebook_ui_assets(app):
    client = app.test_client()

    page = client.get("/")
    styles = client.get("/static/css/app.css")
    scripts = client.get("/static/js/app.js")

    assert page.status_code == 200
    assert b"Find your" in page.data
    assert b"/static/css/app.css" in page.data
    assert styles.status_code == 200
    assert b".movie-grid" in styles.data
    assert scripts.status_code == 200
    assert b"handleSeatAction" in scripts.data


def test_readiness_endpoint_checks_database(app):
    response = app.test_client().get("/ready")

    assert response.status_code == 200
    assert response.get_json() == {
        "dependency": "database",
        "status": "ready",
    }


def test_app_requires_secret_key(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", "")

    with pytest.raises(RuntimeError, match="SECRET_KEY is required"):
        create_app({"SECRET_KEY": None})


def test_production_cookies_are_secure(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", "test-secret")
    monkeypatch.setenv("CINEBOOK_ENV", "production")
    app = create_app({"SQLALCHEMY_DATABASE_URI": "sqlite://"})

    assert app.config["SESSION_COOKIE_SECURE"] is True
    assert app.config["SESSION_COOKIE_HTTPONLY"] is True
    assert app.config["SESSION_COOKIE_SAMESITE"] == "Lax"


def test_unknown_environment_is_rejected(monkeypatch):
    monkeypatch.setenv("CINEBOOK_ENV", "staging")

    with pytest.raises(RuntimeError, match="CINEBOOK_ENV"):
        create_app({"SECRET_KEY": "test-secret", "TESTING": True})


def test_legacy_postgres_url_is_normalized(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", "test-secret")
    monkeypatch.setenv(
        "DATABASE_URL", "postgres://cinebook:secret@db.example.test/cinebook"
    )
    app = create_app({"TESTING": True})

    assert app.config["SQLALCHEMY_DATABASE_URI"].startswith(
        "postgresql+psycopg://"
    )


def test_registration_uses_supabase_without_creating_browser_session(
    app, monkeypatch
):
    def fake_auth_request(endpoint, payload):
        assert endpoint == "signup"
        assert payload["email"] == "cinebook@example.com"
        return {"user": {"id": str(uuid4())}}

    monkeypatch.setattr(
        "app.blueprints.auth.routes.supabase_auth_request", fake_auth_request
    )
    response = app.test_client().post(
        "/auth/register",
        json={
            "email": "cinebook@example.com",
            "password": "a-very-long-password",
            "full_name": "CineBook Customer",
        },
    )

    assert response.status_code == 202
    assert response.get_json()["status"] == "registration_received"
    assert "cinebook_auth=" not in response.headers.get("Set-Cookie", "")


def test_login_creates_revocable_session_and_enforces_roles(app, monkeypatch):
    user_id = str(uuid4())

    def fake_auth_request(endpoint, payload):
        assert endpoint == "token?grant_type=password"
        return {
            "access_token": "provider-token-must-not-reach-browser",
            "user": {"id": user_id},
        }

    monkeypatch.setattr(
        "app.blueprints.auth.routes.supabase_auth_request", fake_auth_request
    )
    with app.app_context():
        db.session.execute(
            text(
                "INSERT INTO profiles (id, role_code, full_name) "
                "VALUES (:id, 'CUSTOMER', 'Movie Fan')"
            ),
            {"id": user_id},
        )
        db.session.commit()

    @app.get("/test/admin")
    @roles_required("ADMIN")
    def admin_only():
        return {"status": "allowed"}

    client = app.test_client()
    login_response = client.post(
        "/auth/login",
        json={
            "email": "cinebook@example.com",
            "password": "short",
        },
    )

    assert login_response.status_code == 200
    assert "provider-token-must-not-reach-browser" not in login_response.headers.get(
        "Set-Cookie", ""
    )
    assert "HttpOnly" in login_response.headers["Set-Cookie"]
    assert client.get("/auth/me").get_json() == {
        "full_name": "Movie Fan",
        "id": user_id,
        "role": "CUSTOMER",
    }
    assert client.get("/test/admin").status_code == 403
    forbidden_update = client.patch(
        "/auth/profile", json={"role_code": "ADMIN"}
    )
    assert forbidden_update.status_code == 400
    profile_update = client.patch(
        "/auth/profile",
        json={"full_name": "Updated Fan", "phone": "+1 555 123 4567"},
    )
    assert profile_update.status_code == 200
    assert profile_update.get_json()["role"] == "CUSTOMER"
    assert client.get("/auth/me").get_json()["full_name"] == "Updated Fan"
    assert client.post("/auth/logout").status_code == 200
    assert client.get("/auth/me").status_code == 401


def test_forgot_password_does_not_disclose_account_existence(app, monkeypatch):
    def fake_auth_request(endpoint, payload):
        assert endpoint == "recover"
        raise AuthProviderRejected

    monkeypatch.setattr(
        "app.blueprints.auth.routes.supabase_auth_request", fake_auth_request
    )
    response = app.test_client().post(
        "/auth/forgot-password",
        json={"email": "cinebook@example.com"},
    )

    assert response.status_code == 202
    assert response.get_json()["status"] == "recovery_requested"


def test_auth_post_requires_csrf_token(monkeypatch):
    monkeypatch.setenv("CINEBOOK_ENV", "development")
    monkeypatch.setenv("SECRET_KEY", "test-secret")
    app = create_app({"SQLALCHEMY_DATABASE_URI": "sqlite://"})
    client = app.test_client()

    assert client.post("/auth/logout").status_code == 400

    token_response = client.get("/csrf")
    response = client.post(
        "/auth/logout",
        headers={"X-CSRFToken": token_response.get_json()["csrf_token"]},
    )
    assert response.status_code == 200


def test_movie_search_filters_and_paginates(app):
    movie_ids = [str(uuid4()) for _ in range(4)]
    genre_ids = {name: str(uuid4()) for name in ("Sci-Fi", "Fantasy")}
    with app.app_context():
        db.session.execute(
            text(
                """
                INSERT INTO movies
                    (id, title, slug, duration_minutes, release_date,
                     language, popularity_score, status)
                VALUES
                    (:one, 'Star Wars', 'star-wars', 120, '2026-03-01',
                     'English', 9.0, 'NOW_SHOWING'),
                    (:two, 'Stardust', 'stardust', 110, '2026-02-01',
                     'English', 8.0, 'UPCOMING'),
                    (:three, 'Star Bharat', 'star-bharat', 100, '2026-01-01',
                     'Hindi', 7.0, 'UPCOMING'),
                    (:four, 'Hidden Star', 'hidden-star', 100, '2026-04-01',
                     'English', 10.0, 'DRAFT')
                """
            ),
            dict(zip(("one", "two", "three", "four"), movie_ids, strict=True)),
        )
        db.session.execute(
            text("INSERT INTO genres (id, name) VALUES (:id, :name)"),
            [{"id": genre_id, "name": name} for name, genre_id in genre_ids.items()],
        )
        db.session.execute(
            text(
                """
                INSERT INTO movie_genres (movie_id, genre_id)
                VALUES (:movie_id, :genre_id)
                """
            ),
            [
                {"movie_id": movie_ids[0], "genre_id": genre_ids["Sci-Fi"]},
                {"movie_id": movie_ids[1], "genre_id": genre_ids["Fantasy"]},
                {"movie_id": movie_ids[2], "genre_id": genre_ids["Sci-Fi"]},
                {"movie_id": movie_ids[3], "genre_id": genre_ids["Sci-Fi"]},
            ],
        )
        db.session.commit()

    client = app.test_client()
    filtered = client.get(
        "/movies?q=star&genre=sci-fi&language=english"
    ).get_json()
    assert filtered["total"] == 1
    assert filtered["results"][0]["id"] == movie_ids[0]
    assert filtered["results"][0]["genres"] == ["Sci-Fi"]

    page = client.get("/movies?sort=release_date&per_page=1&page=2").get_json()
    assert page["total"] == 3
    assert page["pages"] == 3
    assert len(page["results"]) == 1
    assert page["results"][0]["id"] == movie_ids[1]

    popular = client.get("/movies?sort=popularity").get_json()
    assert [movie["id"] for movie in popular["results"]] == movie_ids[:3]
    assert client.get(f"/movies/{movie_ids[0]}").status_code == 200
    assert client.get(f"/movies/{movie_ids[3]}").status_code == 404
    assert client.get("/movies?sort=unknown").status_code == 400


def test_movie_location_filter_requires_a_future_scheduled_show(app):
    movie_id, theatre_id, screen_id = (
        str(uuid4()),
        str(uuid4()),
        str(uuid4()),
    )
    with app.app_context():
        db.session.execute(
            text(
                """
                INSERT INTO movies
                    (id, title, slug, duration_minutes, language, status)
                VALUES (:id, 'City Movie', 'city-movie', 100, 'English',
                        'NOW_SHOWING')
                """
            ),
            {"id": movie_id},
        )
        db.session.execute(
            text(
                "INSERT INTO theatres (id, city, is_active) "
                "VALUES (:id, 'Mumbai', true)"
            ),
            {"id": theatre_id},
        )
        db.session.execute(
            text(
                """
                INSERT INTO screens (id, theatre_id, name, screen_number)
                VALUES (:id, :theatre_id, 'Screen 1', 1)
                """
            ),
            {"id": screen_id, "theatre_id": theatre_id},
        )
        db.session.execute(
            text(
                """
                INSERT INTO shows
                    (id, movie_id, theatre_id, screen_id, status,
                     starts_at, ends_at)
                VALUES
                    (:id, :movie_id, :theatre_id, :screen_id, 'SCHEDULED',
                     '2030-01-01 10:00:00', '2030-01-01 12:00:00')
                """
            ),
            {
                "id": str(uuid4()),
                "movie_id": movie_id,
                "theatre_id": theatre_id,
                "screen_id": screen_id,
            },
        )
        db.session.commit()

    result = app.test_client().get("/movies?city=mumbai").get_json()
    assert result["total"] == 1
    assert result["results"][0]["id"] == movie_id


def test_tmdb_search_requires_admin_and_includes_attribution(app, monkeypatch):
    profile_id = str(uuid4())
    raw_token = "server-generated-session-token"
    with app.app_context():
        db.session.execute(
            text(
                "INSERT INTO profiles (id, role_code, full_name) "
                "VALUES (:id, 'CUSTOMER', 'Movie Fan')"
            ),
            {"id": profile_id},
        )
        db.session.execute(
            text(
                """
                INSERT INTO auth_sessions (profile_id, token_hash, expires_at)
                VALUES (:profile_id, :token_hash, :expires_at)
                """
            ),
            {
                "profile_id": profile_id,
                "token_hash": hashlib.sha256(raw_token.encode()).hexdigest(),
                "expires_at": (
                    datetime.now(timezone.utc) + timedelta(minutes=5)
                ).isoformat(),
            },
        )
        db.session.commit()

    def fake_tmdb_search(query):
        assert query == "Interstellar"
        return [{"tmdb_id": 42, "title": "Interstellar"}]

    monkeypatch.setattr(
        "app.blueprints.movies.routes.search_tmdb_movies", fake_tmdb_search
    )
    client = app.test_client()
    client.set_cookie("cinebook_auth", raw_token)
    assert client.get("/movies/tmdb/search?q=Interstellar").status_code == 403

    with app.app_context():
        db.session.execute(
            text("UPDATE profiles SET role_code = 'ADMIN' WHERE id = :id"),
            {"id": profile_id},
        )
        db.session.commit()

    response = client.get("/movies/tmdb/search?q=Interstellar")
    assert response.status_code == 200
    assert response.get_json()["source"] == "TMDB"
    assert "not endorsed or certified by TMDB" in response.get_json()[
        "attribution"
    ]


def test_tmdb_service_keeps_token_in_header_and_normalizes_results(
    app, monkeypatch
):
    app.config["TMDB_ACCESS_TOKEN"] = "private-tmdb-token"
    captured = {}

    def fake_get(url, *, headers, params, timeout):
        captured.update(url=url, headers=headers, params=params, timeout=timeout)
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "id": 123,
                        "title": "CineBook Film",
                        "poster_path": "/poster.jpg",
                        "backdrop_path": "/backdrop.jpg",
                        "release_date": "2026-01-02",
                    }
                ]
            },
        )

    monkeypatch.setattr("app.services.tmdb_service.httpx.get", fake_get)
    with app.app_context():
        results = search_tmdb_movies("CineBook Film")

    assert captured["url"] == "https://api.themoviedb.org/3/search/movie"
    assert captured["headers"]["Authorization"] == "Bearer private-tmdb-token"
    assert "private-tmdb-token" not in captured["url"]
    assert results[0]["tmdb_id"] == 123
    assert results[0]["poster_url"].endswith("/w500/poster.jpg")


def _login_as_test_user(app, client, role):
    profile_id = str(uuid4())
    raw_token = f"session-{profile_id}"
    with app.app_context():
        db.session.execute(
            text(
                """
                INSERT INTO profiles (id, role_code, full_name)
                VALUES (:id, :role, 'Test User')
                """
            ),
            {"id": profile_id, "role": role},
        )
        db.session.execute(
            text(
                """
                INSERT INTO auth_sessions (profile_id, token_hash, expires_at)
                VALUES (:profile_id, :token_hash, :expires_at)
                """
            ),
            {
                "profile_id": profile_id,
                "token_hash": hashlib.sha256(raw_token.encode()).hexdigest(),
                "expires_at": (
                    datetime.now(timezone.utc) + timedelta(minutes=5)
                ).isoformat(),
            },
        )
        db.session.commit()
    client.set_cookie("cinebook_auth", raw_token)
    return profile_id


def test_admin_can_create_theatre_screen_and_priced_show_atomically(app):
    movie_id = str(uuid4())
    with app.app_context():
        db.session.execute(
            text(
                """
                INSERT INTO movies
                    (id, title, slug, duration_minutes, language, status)
                VALUES (:id, 'Scheduled Film', 'scheduled-film', 100,
                        'English', 'NOW_SHOWING')
                """
            ),
            {"id": movie_id},
        )
        db.session.commit()

    client = app.test_client()
    _login_as_test_user(app, client, "ADMIN")

    theatre_response = client.post(
        "/admin/theatres",
        json={
            "name": "Central Cinema",
            "city": "Mumbai",
            "address": "1 Film Street",
        },
    )
    assert theatre_response.status_code == 201
    theatre_id = theatre_response.get_json()["id"]

    screen_response = client.post(
        f"/admin/theatres/{theatre_id}/screens",
        json={
            "name": "Screen 1",
            "screen_number": 1,
            "seats": [
                {"row_label": "A", "seat_number": 1, "category": "Regular"},
                {"row_label": "A", "seat_number": 2, "category": "Premium"},
            ],
        },
    )
    assert screen_response.status_code == 201
    screen_id = screen_response.get_json()["id"]

    starts_at = (datetime.now(timezone.utc) + timedelta(days=5)).replace(
        microsecond=0
    )
    ends_at = starts_at + timedelta(hours=2)
    payload = {
        "movie_id": movie_id,
        "theatre_id": theatre_id,
        "screen_id": screen_id,
        "starts_at": starts_at.isoformat(),
        "ends_at": ends_at.isoformat(),
        "base_price": "200.00",
    }
    show_response = client.post("/admin/shows", json=payload)
    assert show_response.status_code == 201
    assert show_response.get_json()["seat_count"] == 2
    show_id = show_response.get_json()["id"]

    with app.app_context():
        prices = db.session.execute(
            text(
                "SELECT price FROM show_seats WHERE show_id = :show_id "
                "ORDER BY price"
            ),
            {"show_id": show_id},
        ).scalars().all()
    assert [float(price) for price in prices] == [200.0, 250.0]

    assert client.post("/admin/shows", json=payload).status_code == 409


def test_public_theatre_and_show_browsing_filters(app):
    movie_id, theatre_id, screen_id = (
        str(uuid4()),
        str(uuid4()),
        str(uuid4()),
    )
    show_id = str(uuid4())
    starts_at = (datetime.now(timezone.utc) + timedelta(days=3)).replace(
        microsecond=0
    )
    with app.app_context():
        db.session.execute(
            text(
                """
                INSERT INTO movies
                    (id, title, slug, duration_minutes, language, status)
                VALUES (:id, 'Screening Film', 'screening-film', 100,
                        'English', 'NOW_SHOWING')
                """
            ),
            {"id": movie_id},
        )
        db.session.execute(
            text(
                """
                INSERT INTO theatres (id, name, slug, city, address, is_active)
                VALUES (:id, 'Riverside Cinema', 'riverside-mumbai',
                        'Mumbai', '2 River Road', true)
                """
            ),
            {"id": theatre_id},
        )
        db.session.execute(
            text(
                """
                INSERT INTO screens (id, theatre_id, name, screen_number)
                VALUES (:id, :theatre_id, 'Hall 2', 2)
                """
            ),
            {"id": screen_id, "theatre_id": theatre_id},
        )
        db.session.execute(
            text(
                """
                INSERT INTO shows
                    (id, movie_id, theatre_id, screen_id, starts_at, ends_at,
                     status)
                VALUES (:id, :movie_id, :theatre_id, :screen_id,
                        :starts_at, :ends_at, 'SCHEDULED')
                """
            ),
            {
                "id": show_id,
                "movie_id": movie_id,
                "theatre_id": theatre_id,
                "screen_id": screen_id,
                "starts_at": starts_at.isoformat(),
                "ends_at": (starts_at + timedelta(hours=2)).isoformat(),
            },
        )
        db.session.commit()

    client = app.test_client()
    theatres = client.get("/theatres?city=mumbai").get_json()["results"]
    assert len(theatres) == 1
    assert theatres[0]["id"] == theatre_id

    theatre = client.get(f"/theatres/{theatre_id}").get_json()
    assert theatre["screens"][0]["screen_number"] == 2

    showtimes = client.get(
        f"/shows?movie_id={movie_id}&city=Mumbai&date={starts_at.date().isoformat()}"
    ).get_json()
    assert showtimes["total"] == 1
    assert showtimes["results"][0]["id"] == show_id
    assert client.get(f"/shows/{show_id}").status_code == 200
    assert client.get("/shows?date=not-a-date").status_code == 400


def test_customer_cannot_manage_theatres_or_schedule_shows(app):
    client = app.test_client()
    _login_as_test_user(app, client, "CUSTOMER")

    response = client.post(
        "/admin/theatres",
        json={
            "name": "Unauthorized Cinema",
            "city": "Mumbai",
            "address": "Address",
        },
    )
    assert response.status_code == 403


def _seed_show_with_seats(app, seat_count=3):
    movie_id, theatre_id, screen_id, show_id = (
        str(uuid4()),
        str(uuid4()),
        str(uuid4()),
        str(uuid4()),
    )
    with app.app_context():
        db.session.execute(
            text(
                """
                INSERT INTO movies
                    (id, title, slug, duration_minutes, language, status)
                VALUES (:id, 'Seat Lock Film', :slug, 100,
                        'English', 'NOW_SHOWING')
                """
            ),
            {"id": movie_id, "slug": f"seat-lock-{uuid4().hex}"},
        )
        db.session.execute(
            text(
                """
                INSERT INTO theatres (id, city, is_active)
                VALUES (:id, 'Mumbai', true)
                """
            ),
            {"id": theatre_id},
        )
        db.session.execute(
            text(
                """
                INSERT INTO screens (id, theatre_id, name, screen_number)
                VALUES (:id, :theatre_id, 'Seat Lock Screen', 1)
                """
            ),
            {"id": screen_id, "theatre_id": theatre_id},
        )
        regular_category = db.session.execute(
            text(
                "SELECT id FROM seat_categories WHERE name = 'Regular'"
            )
        ).scalar_one()
        seat_ids = [str(uuid4()) for _ in range(seat_count)]
        for seat_number, seat_id in enumerate(seat_ids, start=1):
            db.session.execute(
                text(
                    """
                    INSERT INTO seats
                        (id, screen_id, row_label, seat_number, seat_label,
                         category_id)
                    VALUES (:id, :screen_id, 'A', :number, :label, :category_id)
                    """
                ),
                {
                    "id": seat_id,
                    "screen_id": screen_id,
                    "number": seat_number,
                    "label": f"A{seat_number}",
                    "category_id": regular_category,
                },
            )
        starts_at = datetime.now(timezone.utc) + timedelta(days=4)
        db.session.execute(
            text(
                """
                INSERT INTO shows
                    (id, movie_id, theatre_id, screen_id, starts_at, ends_at,
                     status)
                VALUES (:id, :movie_id, :theatre_id, :screen_id,
                        :starts_at, :ends_at, 'SCHEDULED')
                """
            ),
            {
                "id": show_id,
                "movie_id": movie_id,
                "theatre_id": theatre_id,
                "screen_id": screen_id,
                "starts_at": starts_at.isoformat(),
                "ends_at": (starts_at + timedelta(hours=2)).isoformat(),
            },
        )
        show_seat_ids = []
        for seat_id in seat_ids:
            result = db.session.execute(
                text(
                    """
                    INSERT INTO show_seats
                        (show_id, screen_id, seat_id, status, price)
                    VALUES (:show_id, :screen_id, :seat_id, 'AVAILABLE', 200)
                    """
                ),
                {
                    "show_id": show_id,
                    "screen_id": screen_id,
                    "seat_id": seat_id,
                },
            )
            show_seat_ids.append(result.lastrowid)
        db.session.commit()
    return show_id, seat_ids, show_seat_ids


def test_seat_map_locking_ownership_atomicity_and_release(app):
    show_id, seat_ids, show_seat_ids = _seed_show_with_seats(app)
    first_client = app.test_client()
    second_client = app.test_client()
    first_profile_id = _login_as_test_user(app, first_client, "CUSTOMER")
    second_profile_id = _login_as_test_user(app, second_client, "CUSTOMER")

    anonymous_map = app.test_client().get(f"/shows/{show_id}/seats")
    assert anonymous_map.status_code == 200
    assert anonymous_map.headers["Cache-Control"] == "no-store"
    assert len(anonymous_map.get_json()["seats"]) == 3
    assert (
        app.test_client().post(
            f"/shows/{show_id}/locks", json={"seat_ids": [seat_ids[0]]}
        ).status_code
        == 401
    )

    first_lock = first_client.post(
        f"/shows/{show_id}/locks",
        json={"seat_ids": [seat_ids[0]]},
    )
    assert first_lock.status_code == 201
    token = first_lock.get_json()["lock_token"]
    assert first_lock.get_json()["seats"][0]["seat_id"] == seat_ids[0]

    with app.app_context():
        stored_hash = db.session.execute(
            text(
                "SELECT lock_token_hash FROM seat_locks "
                "WHERE show_seat_id = :id"
            ),
            {"id": show_seat_ids[0]},
        ).scalar_one()
        assert stored_hash == hashlib.sha256(token.encode()).hexdigest()
        assert stored_hash != token

    visible_map = first_client.get(f"/shows/{show_id}/seats").get_json()
    first_seat = visible_map["seats"][0]
    assert first_seat["status"] == "LOCKED"
    assert first_seat["locked_by_current_user"] is True
    assert first_seat["lock_expires_at"] is not None

    overlapping_lock = second_client.post(
        f"/shows/{show_id}/locks",
        json={"seat_ids": seat_ids[:2]},
    )
    assert overlapping_lock.status_code == 409
    after_conflict = second_client.get(f"/shows/{show_id}/seats").get_json()
    assert [seat["status"] for seat in after_conflict["seats"]] == [
        "LOCKED",
        "AVAILABLE",
        "AVAILABLE",
    ]

    wrong_owner_release = second_client.delete(
        f"/shows/{show_id}/locks",
        json={"lock_token": token},
    )
    assert wrong_owner_release.status_code == 404

    release = first_client.delete(
        f"/shows/{show_id}/locks",
        json={"lock_token": token},
    )
    assert release.status_code == 200
    assert release.get_json()["seat_ids"] == [seat_ids[0]]
    assert first_client.get(f"/shows/{show_id}/seats").get_json()["seats"][
        0
    ]["status"] == "AVAILABLE"

    second_lock = second_client.post(
        f"/shows/{show_id}/locks",
        json={"seat_ids": seat_ids[:2]},
    )
    assert second_lock.status_code == 201
    released = second_client.delete(
        f"/shows/{show_id}/locks",
        json={"lock_token": second_lock.get_json()["lock_token"]},
    )
    assert released.status_code == 200

    assert first_profile_id != second_profile_id


def test_expired_seat_locks_are_cleaned_during_seat_map_read(app):
    show_id, seat_ids, show_seat_ids = _seed_show_with_seats(app, seat_count=1)
    profile_id = str(uuid4())
    old_token_hash = hashlib.sha256(b"expired-token").hexdigest()
    expired_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    expired_at_db = expired_at.strftime("%Y-%m-%d %H:%M:%S")
    with app.app_context():
        db.session.execute(
            text(
                """
                INSERT INTO profiles (id, role_code, full_name)
                VALUES (:id, 'CUSTOMER', 'Expired Lock User')
                """
            ),
            {"id": profile_id},
        )
        db.session.execute(
            text(
                """
                INSERT INTO seat_locks
                    (show_seat_id, profile_id, lock_token_hash,
                     locked_at, expires_at)
                VALUES (:show_seat_id, :profile_id, :token_hash,
                        :locked_at, :expires_at)
                """
            ).bindparams(
                bindparam("locked_at", type_=DateTime(timezone=True)),
                bindparam("expires_at", type_=DateTime(timezone=True)),
            ),
            {
                "show_seat_id": show_seat_ids[0],
                "profile_id": profile_id,
                "token_hash": old_token_hash,
                "locked_at": expired_at - timedelta(minutes=5),
                "expires_at": expired_at,
            },
        )
        db.session.execute(
            text("UPDATE show_seats SET status = 'LOCKED' WHERE id = :id"),
            {"id": show_seat_ids[0]},
        )
        db.session.commit()

    seat = app.test_client().get(f"/shows/{show_id}/seats").get_json()[
        "seats"
    ][0]
    assert seat["seat_id"] == seat_ids[0]
    assert seat["status"] == "AVAILABLE"
    cleanup_result = app.test_cli_runner().invoke(args=["cleanup-seat-locks"])
    assert cleanup_result.exit_code == 0
    assert "Expired seat locks cleaned: 0" in cleanup_result.output

    with app.app_context():
        remaining_locks = db.session.execute(
            text("SELECT COUNT(*) FROM seat_locks")
        ).scalar_one()
    assert remaining_locks == 0


def test_seat_lock_rejects_duplicate_and_unknown_seat_ids(app):
    show_id, seat_ids, _ = _seed_show_with_seats(app, seat_count=1)
    client = app.test_client()
    _login_as_test_user(app, client, "CUSTOMER")

    duplicate = client.post(
        f"/shows/{show_id}/locks",
        json={"seat_ids": [seat_ids[0], seat_ids[0]]},
    )
    assert duplicate.status_code == 400
    assert duplicate.get_json()["error"] == "duplicate_seat_selection"

    unknown = client.post(
        f"/shows/{show_id}/locks",
        json={"seat_ids": [str(uuid4())]},
    )
    assert unknown.status_code == 400
    assert unknown.get_json()["error"] == "seat_not_found_for_show"


def test_booking_creation_is_idempotent_owned_and_cancellable(app):
    show_id, seat_ids, show_seat_ids = _seed_show_with_seats(app, seat_count=2)
    owner_client = app.test_client()
    other_client = app.test_client()
    _login_as_test_user(app, owner_client, "CUSTOMER")
    _login_as_test_user(app, other_client, "CUSTOMER")

    lock_response = owner_client.post(
        f"/shows/{show_id}/locks",
        json={"seat_ids": seat_ids},
    )
    assert lock_response.status_code == 201
    lock_token = lock_response.get_json()["lock_token"]
    wrong_owner_booking = other_client.post(
        "/bookings",
        json={"show_id": show_id, "lock_token": lock_token},
    )
    assert wrong_owner_booking.status_code == 409
    assert wrong_owner_booking.get_json()["error"] == (
        "seat_lock_invalid_or_expired"
    )

    created = owner_client.post(
        "/bookings",
        json={"show_id": show_id, "lock_token": lock_token},
    )
    assert created.status_code == 201
    booking = created.get_json()
    assert booking["status"] == "PENDING"
    assert booking["subtotal"] == "400.00"
    assert booking["convenience_fee"] == "0.00"
    assert booking["tax"] == "0.00"
    assert booking["total"] == "400.00"
    assert len(booking["seats"]) == 2
    assert {seat["status"] for seat in booking["seats"]} == {"HELD"}

    retry = owner_client.post(
        "/bookings",
        json={"show_id": show_id, "lock_token": lock_token},
    )
    assert retry.status_code == 200
    assert retry.get_json()["id"] == booking["id"]

    assert owner_client.get("/bookings").status_code == 200
    assert (
        other_client.get(f"/bookings/{booking['id']}").status_code == 404
    )
    assert (
        other_client.post(f"/bookings/{booking['id']}/cancel").status_code
        == 404
    )
    assert (
        other_client.post(
            f"/shows/{show_id}/locks",
            json={"seat_ids": [seat_ids[0]]},
        ).status_code
        == 409
    )
    assert (
        owner_client.delete(
            f"/shows/{show_id}/locks",
            json={"lock_token": lock_token},
        ).status_code
        == 404
    )

    cancelled = owner_client.post(f"/bookings/{booking['id']}/cancel")
    assert cancelled.status_code == 200
    assert cancelled.get_json()["status"] == "CANCELLED"
    with app.app_context():
        statuses = db.session.execute(
            text(
                "SELECT status FROM show_seats "
                "WHERE id IN :ids ORDER BY id"
            ).bindparams(bindparam("ids", expanding=True)),
            {"ids": show_seat_ids},
        ).scalars().all()
        locks = db.session.execute(
            text("SELECT COUNT(*) FROM seat_locks")
        ).scalar_one()
    assert statuses == ["AVAILABLE", "AVAILABLE"]
    assert locks == 0


def test_expired_pending_booking_releases_held_seats(app):
    show_id, seat_ids, show_seat_ids = _seed_show_with_seats(app, seat_count=1)
    client = app.test_client()
    _login_as_test_user(app, client, "CUSTOMER")
    lock = client.post(
        f"/shows/{show_id}/locks",
        json={"seat_ids": seat_ids},
    ).get_json()
    booking_response = client.post(
        "/bookings",
        json={"show_id": show_id, "lock_token": lock["lock_token"]},
    )
    assert booking_response.status_code == 201
    booking_id = booking_response.get_json()["id"]
    expired_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    expired_at_db = expired_at.strftime("%Y-%m-%d %H:%M:%S")
    with app.app_context():
        db.session.execute(
            text(
                "UPDATE bookings SET expires_at = :expires_at "
                "WHERE id = :booking_id"
            ),
            {"expires_at": expired_at_db, "booking_id": booking_id},
        )
        db.session.execute(
            text(
                "UPDATE seat_locks SET expires_at = :expires_at "
                "WHERE show_seat_id = :show_seat_id"
            ),
            {
                "expires_at": expired_at_db,
                "show_seat_id": show_seat_ids[0],
            },
        )
        db.session.commit()

    details = client.get(f"/bookings/{booking_id}")
    assert details.status_code == 200
    assert details.get_json()["status"] == "EXPIRED"
    assert client.get(f"/shows/{show_id}/seats").get_json()["seats"][0][
        "status"
    ] == "AVAILABLE"
    with app.app_context():
        booking_seat_status = db.session.execute(
            text("SELECT status FROM booking_seats WHERE booking_id = :id"),
            {"id": booking_id},
        ).scalar_one()
        lock_count = db.session.execute(
            text("SELECT COUNT(*) FROM seat_locks")
        ).scalar_one()
    assert booking_seat_status == "EXPIRED"
    assert lock_count == 0


def test_booking_uses_server_configured_fee_and_tax(app):
    app.config["BOOKING_CONVENIENCE_FEE"] = "5.00"
    app.config["BOOKING_TAX_RATE"] = "0.10"
    show_id, seat_ids, _ = _seed_show_with_seats(app, seat_count=1)
    client = app.test_client()
    _login_as_test_user(app, client, "CUSTOMER")
    lock = client.post(
        f"/shows/{show_id}/locks",
        json={"seat_ids": seat_ids},
    ).get_json()

    booking = client.post(
        "/bookings",
        json={"show_id": show_id, "lock_token": lock["lock_token"]},
    )

    assert booking.status_code == 201
    assert booking.get_json()["subtotal"] == "200.00"
    assert booking.get_json()["convenience_fee"] == "5.00"
    assert booking.get_json()["tax"] == "20.50"
    assert booking.get_json()["total"] == "225.50"


def test_razorpay_checkout_verification_confirms_booking(
    app, monkeypatch
):
    app.config["RAZORPAY_KEY_ID"] = "rzp_test_public"
    app.config["RAZORPAY_KEY_SECRET"] = "test-key-secret"
    show_id, seat_ids, show_seat_ids = _seed_show_with_seats(app, seat_count=1)
    client = app.test_client()
    other_client = app.test_client()
    _login_as_test_user(app, client, "CUSTOMER")
    _login_as_test_user(app, other_client, "CUSTOMER")
    lock = client.post(
        f"/shows/{show_id}/locks",
        json={"seat_ids": seat_ids},
    ).get_json()
    booking = client.post(
        "/bookings",
        json={"show_id": show_id, "lock_token": lock["lock_token"]},
    ).get_json()
    provider_calls = {}

    def fake_create_order(url, *, auth, json, timeout):
        provider_calls["order"] = (url, auth, json, timeout)
        return httpx.Response(
            200,
            json={"id": "order_cinebook_test"},
            request=httpx.Request("POST", url),
        )

    def fake_get_payment(url, *, auth, timeout):
        provider_calls["payment"] = (url, auth, timeout)
        return httpx.Response(
            200,
            json={
                "id": "pay_cinebook_test",
                "order_id": "order_cinebook_test",
                "amount": 20000,
                "currency": "INR",
                "status": "captured",
            },
            request=httpx.Request("GET", url),
        )

    monkeypatch.setattr(
        "app.services.payment_service.httpx.post", fake_create_order
    )
    monkeypatch.setattr(
        "app.services.payment_service.httpx.get", fake_get_payment
    )
    unauthorized = other_client.post(
        f"/payments/bookings/{booking['id']}/order",
        json={},
    )
    assert unauthorized.status_code == 409
    order_response = client.post(
        f"/payments/bookings/{booking['id']}/order",
        json={},
    )

    assert order_response.status_code == 201
    order = order_response.get_json()
    assert order == {
        "key_id": "rzp_test_public",
        "order_id": "order_cinebook_test",
        "amount": 20000,
        "currency": "INR",
        "booking_id": booking["id"],
    }
    assert provider_calls["order"][1] == (
        "rzp_test_public",
        "test-key-secret",
    )
    assert provider_calls["order"][2]["amount"] == 20000
    order_retry = client.post(
        f"/payments/bookings/{booking['id']}/order",
        json={},
    )
    assert order_retry.status_code == 201
    assert order_retry.get_json()["order_id"] == order["order_id"]
    assert provider_calls["order"][2]["receipt"]

    signature = hmac.new(
        b"test-key-secret",
        b"order_cinebook_test|pay_cinebook_test",
        hashlib.sha256,
    ).hexdigest()
    invalid_signature = client.post(
        f"/payments/bookings/{booking['id']}/verify",
        json={
            "order_id": "order_cinebook_test",
            "payment_id": "pay_cinebook_test",
            "signature": "invalid",
        },
    )
    assert invalid_signature.status_code == 400
    assert invalid_signature.get_json()["error"] == "invalid_payment_signature"
    verified = client.post(
        f"/payments/bookings/{booking['id']}/verify",
        json={
            "order_id": "order_cinebook_test",
            "payment_id": "pay_cinebook_test",
            "signature": signature,
        },
    )
    assert verified.status_code == 200
    assert verified.get_json()["booking"]["status"] == "CONFIRMED"
    assert provider_calls["payment"][1] == (
        "rzp_test_public",
        "test-key-secret",
    )
    with app.app_context():
        show_status = db.session.execute(
            text("SELECT status FROM show_seats WHERE id = :id"),
            {"id": show_seat_ids[0]},
        ).scalar_one()
        booking_seat_status = db.session.execute(
            text("SELECT status FROM booking_seats WHERE booking_id = :id"),
            {"id": booking["id"]},
        ).scalar_one()
        payment_status = db.session.execute(
            text("SELECT status FROM payments WHERE provider_order_id = :id"),
            {"id": "order_cinebook_test"},
        ).scalar_one()
    assert show_status == "BOOKED"
    assert booking_seat_status == "CONFIRMED"
    assert payment_status == "CAPTURED"


def test_razorpay_webhook_signature_and_capture_are_idempotent(
    app, monkeypatch
):
    app.config["RAZORPAY_KEY_ID"] = "rzp_test_public"
    app.config["RAZORPAY_KEY_SECRET"] = "test-key-secret"
    app.config["RAZORPAY_WEBHOOK_SECRET"] = "test-webhook-secret"
    show_id, seat_ids, _ = _seed_show_with_seats(app, seat_count=1)
    client = app.test_client()
    _login_as_test_user(app, client, "CUSTOMER")
    lock = client.post(
        f"/shows/{show_id}/locks",
        json={"seat_ids": seat_ids},
    ).get_json()
    booking = client.post(
        "/bookings",
        json={"show_id": show_id, "lock_token": lock["lock_token"]},
    ).get_json()
    monkeypatch.setattr(
        "app.services.payment_service.httpx.post",
        lambda url, *args, **kwargs: httpx.Response(
            200,
            json={"id": "order_webhook_test"},
            request=httpx.Request("POST", url),
        ),
    )
    assert (
        client.post(
            f"/payments/bookings/{booking['id']}/order",
            json={},
        ).status_code
        == 201
    )
    body = (
        b'{"event":"payment.captured","payload":{"payment":{"entity":'
        b'{"id":"pay_webhook_test","order_id":"order_webhook_test",'
        b'"amount":20000,"currency":"INR"}}}}'
    )
    invalid = client.post(
        "/payments/webhook",
        data=body,
        headers={"X-Razorpay-Signature": "invalid"},
    )
    assert invalid.status_code == 400
    assert invalid.get_json()["error"] == "invalid_webhook_signature"

    signature = hmac.new(
        b"test-webhook-secret", body, hashlib.sha256
    ).hexdigest()
    for _ in range(2):
        captured = client.post(
            "/payments/webhook",
            data=body,
            headers={"X-Razorpay-Signature": signature},
        )
        assert captured.status_code == 200
    with app.app_context():
        status = db.session.execute(
            text("SELECT status FROM bookings WHERE id = :id"),
            {"id": booking["id"]},
        ).scalar_one()
        refunds = db.session.execute(
            text("SELECT COUNT(*) FROM refunds")
        ).scalar_one()
    assert status == "CONFIRMED"
    assert refunds == 0


def test_payment_order_requires_provider_configuration(app):
    show_id, seat_ids, _ = _seed_show_with_seats(app, seat_count=1)
    client = app.test_client()
    _login_as_test_user(app, client, "CUSTOMER")
    lock = client.post(
        f"/shows/{show_id}/locks",
        json={"seat_ids": seat_ids},
    ).get_json()
    booking = client.post(
        "/bookings",
        json={"show_id": show_id, "lock_token": lock["lock_token"]},
    ).get_json()

    response = client.post(
        f"/payments/bookings/{booking['id']}/order",
        json={},
    )

    assert response.status_code == 503
    assert response.get_json()["error"] == "payment_provider_not_configured"


def test_late_payment_capture_creates_one_pending_refund(app, monkeypatch):
    app.config["RAZORPAY_KEY_ID"] = "rzp_test_public"
    app.config["RAZORPAY_KEY_SECRET"] = "test-key-secret"
    app.config["RAZORPAY_WEBHOOK_SECRET"] = "test-webhook-secret"
    show_id, seat_ids, show_seat_ids = _seed_show_with_seats(app, seat_count=1)
    client = app.test_client()
    _login_as_test_user(app, client, "CUSTOMER")
    lock = client.post(
        f"/shows/{show_id}/locks",
        json={"seat_ids": seat_ids},
    ).get_json()
    booking = client.post(
        "/bookings",
        json={"show_id": show_id, "lock_token": lock["lock_token"]},
    ).get_json()
    monkeypatch.setattr(
        "app.services.payment_service.httpx.post",
        lambda url, **kwargs: httpx.Response(
            200,
            json={"id": "order_late_capture"},
            request=httpx.Request("POST", url),
        ),
    )
    order = client.post(
        f"/payments/bookings/{booking['id']}/order",
        json={},
    )
    assert order.status_code == 201
    with app.app_context():
        db.session.execute(
            text(
                """
                UPDATE bookings
                SET status = 'EXPIRED', expires_at = :expires_at
                WHERE id = :id
                """
            ),
            {
                "id": booking["id"],
                "expires_at": (
                    datetime.now(timezone.utc) - timedelta(minutes=1)
                ).strftime("%Y-%m-%d %H:%M:%S"),
            },
        )
        db.session.execute(
            text(
                """
                UPDATE booking_seats SET status = 'EXPIRED'
                WHERE booking_id = :id
                """
            ),
            {"id": booking["id"]},
        )
        db.session.execute(
            text(
                "UPDATE show_seats SET status = 'AVAILABLE' WHERE id = :id"
            ),
            {"id": show_seat_ids[0]},
        )
        db.session.execute(
            text("DELETE FROM seat_locks WHERE show_seat_id = :id"),
            {"id": show_seat_ids[0]},
        )
        db.session.commit()

    body = (
        b'{"event":"payment.captured","payload":{"payment":{"entity":'
        b'{"id":"pay_late_capture","order_id":"order_late_capture",'
        b'"amount":20000,"currency":"INR"}}}}'
    )
    signature = hmac.new(
        b"test-webhook-secret", body, hashlib.sha256
    ).hexdigest()
    for _ in range(2):
        response = client.post(
            "/payments/webhook",
            data=body,
            headers={"X-Razorpay-Signature": signature},
        )
        assert response.status_code == 200
    with app.app_context():
        payment_status = db.session.execute(
            text("SELECT status FROM payments WHERE provider_order_id = :id"),
            {"id": "order_late_capture"},
        ).scalar_one()
        refund = db.session.execute(
            text("SELECT status, amount FROM refunds")
        ).one()
    assert payment_status == "CAPTURED"
    assert refund.status == "PENDING"
    assert str(refund.amount) == "200"
