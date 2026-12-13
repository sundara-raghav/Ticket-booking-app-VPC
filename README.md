# CineBook

CineBook is a movie ticket booking platform. The current implementation
provides a responsive movie discovery and booking experience backed by Flask
and Supabase PostgreSQL, with row-level security policies.

## Local setup

### Requirements

- Python 3.10 or newer
- `venv` and `pip`
- A Supabase project for PostgreSQL and Supabase Auth

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env
```

Replace `SECRET_KEY` in `.env` with a long, random value before running the
application. For example, generate one with:

```bash
python -c "import secrets; print(secrets.token_hex(32))"
```

Set `DATABASE_URL` to the Supabase PostgreSQL connection URI. Use the direct
connection or session pooler with TLS enabled (`sslmode=require`); percent
encode special characters in the database password. Keep the URI private and
never use a Supabase `service_role` API key as a database password.

### Supabase schema and migrations

The schema targets Supabase because profiles reference `auth.users` and RLS
policies use `auth.uid()`/Supabase roles. Apply the initial migration to a new
or appropriately backed-up project:

```bash
flask --app wsgi db upgrade
```

The migration applies [schema.sql](./database/schema.sql) and
[policies.sql](./database/policies.sql).
The schema creates application tables, indexes, booking constraints, and the
profile creation trigger. Do not apply it repeatedly by hand; Alembic tracks
applied revisions. Review backups and the target project before migration.
The initial revision's downgrade drops CineBook tables and their data; run
`flask --app wsgi db downgrade base` only when that destructive rollback is
intended.

Supabase is an external managed PostgreSQL service, not part of the AWS VPC.
Use TLS, a dedicated database credential, and Supabase's available network
access controls. The app's direct SQLAlchemy connection is trusted server-side
access; PostgreSQL owner/service credentials can bypass RLS. Therefore, every
customer/admin operation must still enforce authorization in Flask services.
RLS policies protect requests made as Supabase `anon`/`authenticated` roles;
they are not a replacement for server-side access checks.

The database role trigger prevents users from changing their own role. Assign
the `ADMIN` role only through a trusted administrative process.

### Authentication

Configure `SUPABASE_URL` and `SUPABASE_ANON_KEY` from the Supabase project
settings. Enable the desired email confirmation policy in Supabase Auth. The
Flask application sends registration and password sign-in requests to Supabase;
it never stores passwords or keeps the returned Supabase access token.

On successful sign-in, CineBook issues a random, HTTP-only, SameSite=Lax
cookie. Only its SHA-256 hash is stored in `auth_sessions`; logout revokes that
server-side session. Sessions expire after 12 hours. `GET /csrf` provides a
CSRF token; include its value in the `X-CSRFToken` header for state-changing
requests. Auth endpoints are `/auth/register`, `/auth/login`,
`/auth/forgot-password`, `/auth/logout`, `/auth/me`, and
`PATCH /auth/profile`. Profile updates accept only `full_name` and `phone`;
role changes are rejected and are additionally guarded in PostgreSQL.
Admin authorization helpers check the profile role on the server.

Supabase Auth applies its configured authentication rate limits. Configure
appropriate project limits and email protections before production use.

### Movie discovery

Visit `/` for the responsive CineBook web experience. Browse and filter the
published catalog, inspect showtimes, choose available seats, and create a
booking. Sign in or register from the page to reserve seats and complete
checkout; use “My bookings” to view or cancel pending bookings. The interface
is served by Flask and uses the same JSON API as other clients.

`GET /movies` serves the local published catalog and supports `q`, `genre`,
`language`, `city`, `status`, `sort`, `page`, and `per_page` filters. Sort by
`popularity` (the stored `popularity_score`) or `release_date`. City filtering
returns movies with a future scheduled show at an active theatre in that city.
`GET /movies/<uuid>` returns details for a published movie.

The local catalog remains available without TMDB credentials. For admin
metadata lookup, set `TMDB_ACCESS_TOKEN` to the TMDB API Read Access Token and
use `GET /movies/tmdb/search?q=...`; the endpoint is role-protected and returns
metadata candidates without automatically publishing them. Responses include
the TMDB attribution statement. Display that statement and the official TMDB
logo in any UI that uses TMDB data, as required by TMDB's attribution
guidelines.

### Theatres and showtimes

Public endpoints:

- `GET /theatres?city=...` and `GET /theatres/<uuid>` list active theatres and
  their screens.
- `GET /theatres/seat-categories` lists the seeded Regular, Premium, Recliner,
  and VIP categories.
- `GET /shows` filters future scheduled shows by `movie_id`, `theatre_id`,
  `city`, and local theatre `date`; results include availability counts.
- `GET /shows/<uuid>` returns a scheduled show.

Admins can create theatres at `POST /admin/theatres`, configure a screen and
its row-wise seats at `POST /admin/theatres/<theatre-uuid>/screens`, and
schedule a show at `POST /admin/shows`. Show creation requires ISO-8601
timestamps with timezone offsets, a positive base ticket price, and a
configured screen. It creates show-seat inventory in the same transaction,
applying each category's price multiplier. Screen-time overlaps are rejected;
the screen row is locked while scheduling to serialize competing schedules.
All management endpoints require an authenticated `ADMIN` role and CSRF.

### Seat availability and temporary locks

`GET /shows/<show-uuid>/seats` returns the row-wise inventory, category, price,
and `AVAILABLE`, `LOCKED`, `BOOKED`, or `UNAVAILABLE` status. Authenticated
users can temporarily lock up to 10 seats atomically with
`POST /shows/<show-uuid>/locks` and release that lock group with
`DELETE /shows/<show-uuid>/locks`. Include the returned `lock_token` in the
release request body. Lock tokens are returned only once; the database stores
their SHA-256 hashes, and only the owning profile can release them. Locks
expire after five minutes by default.

PostgreSQL row locks serialize competing selections, and a unique constraint
on each show-seat lock prevents duplicate claims. The service validates the
entire requested group before saving any lock. Expired locks are cleaned during
seat-map reads and new lock attempts; run `flask --app wsgi cleanup-seat-locks`
periodically as an additional cleanup task after applying database migrations.
Seat availability never depends on browser-side checks.

### Pending bookings

Create a pending booking with `POST /bookings`, sending the selected
`show_id` and the lock group's `lock_token`. A successful first request returns
HTTP 201; a retry with the same still-valid token returns the existing booking.
Customers can list their own bookings with `GET /bookings`, read one with
`GET /bookings/<uuid>`, and cancel a pending booking with
`POST /bookings/<uuid>/cancel`. Booking history and cancellation are limited to
the authenticated profile; a booking's seats remain held until cancellation
or expiry. The cleanup command expires bookings before releasing their seats.

Pending bookings expire after 10 minutes by default, capped at the show start.
Set `PENDING_BOOKING_TTL_SECONDS` in deployment configuration to a value from 60
to 3600. `BOOKING_CONVENIENCE_FEE` is a fixed per-booking amount and
`BOOKING_TAX_RATE` is a decimal fraction from 0 to 1; both default to zero, so
pricing does not add fees or taxes until configured. The server calculates the
totals from show-seat prices and does not accept client-supplied prices.

### Payments

Configure Razorpay test credentials in development and live credentials only
in the production secret manager: `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`,
and `RAZORPAY_WEBHOOK_SECRET`. Without the key ID and key secret, payment order
creation returns HTTP 503; booking and seat selection remain available.

The server creates Razorpay orders using the stored booking total, verifies
the Checkout signature, and retrieves the payment from Razorpay before marking
a booking confirmed. Enable automatic capture in Razorpay. Configure a
`payment.captured` and `payment.failed` webhook pointing to
`https://<your-host>/payments/webhook`; webhook signatures are checked using
the webhook secret. Keep payment credentials server-side and never accept
client-supplied totals or payment status.

If capture arrives after a booking has expired or otherwise become inactive,
the payment is recorded and a pending refund record is created for reconciliation.
Refund processing is not automated yet and requires operator follow-up.

### Run the application

With `.env` configured, start the development server:

```bash
flask --app wsgi run --debug
```

`/health` reports Flask liveness. `/ready` checks PostgreSQL connectivity and
returns HTTP 503 when the database is unavailable.

## Tests

Tests use an in-memory SQLite database and do not require Supabase:

```bash
pytest
```

## Configuration

| Variable | Purpose |
| --- | --- |
| `CINEBOOK_ENV` | Selects `development`, `testing`, or `production` configuration. |
| `SECRET_KEY` | Required Flask signing key; keep private and rotate if exposed. |
| `DATABASE_URL` | Required PostgreSQL connection URI outside test configuration. |
| `SUPABASE_URL` | Supabase project URL used by the server-side Auth client. |
| `SUPABASE_ANON_KEY` | Supabase public/anon API key used only server-side here; never use the service-role key. |
| `TMDB_ACCESS_TOKEN` | Optional TMDB API Read Access Token for administrator metadata search. |
| `BOOKING_CONVENIENCE_FEE` | Fixed fee per booking, defaults to `0.00`. |
| `BOOKING_TAX_RATE` | Tax fraction applied to subtotal plus fee, from `0` to `1`; defaults to `0.00`. |
| `PENDING_BOOKING_TTL_SECONDS` | Pending booking lifetime (60–3600 seconds), defaults to 600. |
| `RAZORPAY_KEY_ID` | Razorpay Checkout public key ID; required to start payments. |
| `RAZORPAY_KEY_SECRET` | Server-side Razorpay API and checkout signature secret. |
| `RAZORPAY_WEBHOOK_SECRET` | Server-side secret configured for Razorpay webhooks. |

Production configuration keeps session cookies secure, HTTP-only, and
SameSite=Lax. Do not use the development configuration behind a public
production endpoint.
