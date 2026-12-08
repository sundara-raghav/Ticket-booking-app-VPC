CREATE TYPE public.movie_status AS ENUM (
    'DRAFT',
    'NOW_SHOWING',
    'UPCOMING',
    'ARCHIVED'
);

CREATE TYPE public.show_status AS ENUM (
    'SCHEDULED',
    'CANCELLED',
    'COMPLETED'
);

CREATE TYPE public.show_seat_status AS ENUM (
    'AVAILABLE',
    'LOCKED',
    'BOOKED',
    'UNAVAILABLE'
);

CREATE TYPE public.booking_status AS ENUM (
    'PENDING',
    'PAYMENT_PENDING',
    'CONFIRMED',
    'FAILED',
    'CANCELLED',
    'EXPIRED'
);

CREATE TYPE public.booking_seat_status AS ENUM (
    'HELD',
    'CONFIRMED',
    'FAILED',
    'CANCELLED',
    'EXPIRED'
);

CREATE TYPE public.payment_status AS ENUM (
    'CREATED',
    'AUTHORIZED',
    'CAPTURED',
    'FAILED',
    'REFUNDED',
    'PARTIALLY_REFUNDED'
);

CREATE TYPE public.refund_status AS ENUM (
    'PENDING',
    'PROCESSING',
    'SUCCEEDED',
    'FAILED'
);

CREATE TYPE public.notification_status AS ENUM (
    'PENDING',
    'SENT',
    'FAILED'
);

CREATE TABLE public.roles (
    code text PRIMARY KEY CHECK (code IN ('CUSTOMER', 'ADMIN')),
    description text NOT NULL
);

INSERT INTO public.roles (code, description)
VALUES ('CUSTOMER', 'Standard customer'), ('ADMIN', 'CineBook administrator');

CREATE TABLE public.profiles (
    id uuid PRIMARY KEY REFERENCES auth.users (id) ON DELETE CASCADE,
    role_code text NOT NULL DEFAULT 'CUSTOMER'
        REFERENCES public.roles (code) ON DELETE RESTRICT,
    full_name text,
    phone text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE public.auth_sessions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    profile_id uuid NOT NULL REFERENCES public.profiles (id) ON DELETE CASCADE,
    token_hash char(64) NOT NULL UNIQUE,
    expires_at timestamptz NOT NULL,
    revoked_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE public.movies (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tmdb_id bigint UNIQUE,
    title text NOT NULL,
    slug text NOT NULL UNIQUE,
    description text NOT NULL DEFAULT '',
    poster_url text,
    banner_url text,
    trailer_url text,
    duration_minutes integer NOT NULL CHECK (duration_minutes > 0),
    release_date date,
    certification text,
    language text NOT NULL,
    cast_and_crew jsonb NOT NULL DEFAULT '[]'::jsonb,
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    popularity_score numeric(12, 4) NOT NULL DEFAULT 0
        CHECK (popularity_score >= 0),
    status public.movie_status NOT NULL DEFAULT 'DRAFT',
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE public.genres (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name text NOT NULL UNIQUE
);

CREATE TABLE public.movie_genres (
    movie_id uuid NOT NULL REFERENCES public.movies (id) ON DELETE CASCADE,
    genre_id uuid NOT NULL REFERENCES public.genres (id) ON DELETE RESTRICT,
    PRIMARY KEY (movie_id, genre_id)
);

CREATE TABLE public.theatres (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name text NOT NULL,
    slug text NOT NULL UNIQUE,
    city text NOT NULL,
    address text NOT NULL,
    postal_code text,
    timezone text NOT NULL DEFAULT 'Asia/Kolkata',
    is_active boolean NOT NULL DEFAULT true,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE public.screens (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    theatre_id uuid NOT NULL REFERENCES public.theatres (id) ON DELETE RESTRICT,
    name text NOT NULL,
    screen_number integer NOT NULL CHECK (screen_number > 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (theatre_id, screen_number),
    UNIQUE (id, theatre_id)
);

CREATE TABLE public.seat_categories (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name text NOT NULL UNIQUE,
    price_multiplier numeric(6, 3) NOT NULL DEFAULT 1
        CHECK (price_multiplier > 0),
    created_at timestamptz NOT NULL DEFAULT now()
);

INSERT INTO public.seat_categories (name, price_multiplier)
VALUES
    ('Regular', 1.000),
    ('Premium', 1.250),
    ('Recliner', 1.750),
    ('VIP', 2.000);

CREATE TABLE public.seats (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    screen_id uuid NOT NULL REFERENCES public.screens (id) ON DELETE RESTRICT,
    row_label text NOT NULL,
    seat_number integer NOT NULL CHECK (seat_number > 0),
    seat_label text NOT NULL,
    category_id uuid NOT NULL REFERENCES public.seat_categories (id)
        ON DELETE RESTRICT,
    is_accessible boolean NOT NULL DEFAULT false,
    is_active boolean NOT NULL DEFAULT true,
    UNIQUE (screen_id, row_label, seat_number),
    UNIQUE (id, screen_id)
);

CREATE TABLE public.shows (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    movie_id uuid NOT NULL REFERENCES public.movies (id) ON DELETE RESTRICT,
    theatre_id uuid NOT NULL REFERENCES public.theatres (id) ON DELETE RESTRICT,
    screen_id uuid NOT NULL,
    starts_at timestamptz NOT NULL,
    ends_at timestamptz NOT NULL,
    status public.show_status NOT NULL DEFAULT 'SCHEDULED',
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CHECK (ends_at > starts_at),
    FOREIGN KEY (screen_id, theatre_id)
        REFERENCES public.screens (id, theatre_id) ON DELETE RESTRICT,
    UNIQUE (id, screen_id)
);

CREATE TABLE public.show_seats (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    show_id uuid NOT NULL,
    screen_id uuid NOT NULL,
    seat_id uuid NOT NULL,
    status public.show_seat_status NOT NULL DEFAULT 'AVAILABLE',
    price numeric(10, 2) NOT NULL CHECK (price >= 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (show_id, screen_id)
        REFERENCES public.shows (id, screen_id) ON DELETE RESTRICT,
    FOREIGN KEY (seat_id, screen_id)
        REFERENCES public.seats (id, screen_id) ON DELETE RESTRICT,
    UNIQUE (show_id, seat_id),
    UNIQUE (id, show_id)
);

CREATE TABLE public.seat_locks (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    show_seat_id uuid NOT NULL UNIQUE
        REFERENCES public.show_seats (id) ON DELETE CASCADE,
    profile_id uuid NOT NULL REFERENCES public.profiles (id) ON DELETE CASCADE,
    lock_token_hash text NOT NULL,
    locked_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL,
    CHECK (expires_at > locked_at)
);

CREATE TABLE public.bookings (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    booking_code text NOT NULL UNIQUE,
    profile_id uuid NOT NULL REFERENCES public.profiles (id) ON DELETE RESTRICT,
    show_id uuid NOT NULL REFERENCES public.shows (id) ON DELETE RESTRICT,
    status public.booking_status NOT NULL DEFAULT 'PENDING',
    subtotal numeric(10, 2) NOT NULL CHECK (subtotal >= 0),
    convenience_fee numeric(10, 2) NOT NULL DEFAULT 0
        CHECK (convenience_fee >= 0),
    tax numeric(10, 2) NOT NULL DEFAULT 0 CHECK (tax >= 0),
    total numeric(10, 2) NOT NULL CHECK (total >= 0),
    currency char(3) NOT NULL DEFAULT 'INR',
    expires_at timestamptz,
    confirmed_at timestamptz,
    cancelled_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (id, show_id)
);

CREATE TABLE public.booking_seats (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    booking_id uuid NOT NULL,
    show_id uuid NOT NULL,
    show_seat_id uuid NOT NULL,
    status public.booking_seat_status NOT NULL DEFAULT 'HELD',
    price numeric(10, 2) NOT NULL CHECK (price >= 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (booking_id, show_id)
        REFERENCES public.bookings (id, show_id) ON DELETE RESTRICT,
    FOREIGN KEY (show_seat_id, show_id)
        REFERENCES public.show_seats (id, show_id) ON DELETE RESTRICT,
    UNIQUE (booking_id, show_seat_id)
);

CREATE UNIQUE INDEX uq_booking_seats_active_show_seat
    ON public.booking_seats (show_seat_id)
    WHERE status IN ('HELD', 'CONFIRMED');

CREATE TABLE public.payments (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    booking_id uuid NOT NULL REFERENCES public.bookings (id) ON DELETE RESTRICT,
    provider text NOT NULL DEFAULT 'razorpay',
    provider_order_id text UNIQUE,
    provider_payment_id text UNIQUE,
    status public.payment_status NOT NULL DEFAULT 'CREATED',
    amount numeric(10, 2) NOT NULL CHECK (amount >= 0),
    currency char(3) NOT NULL DEFAULT 'INR',
    captured_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE public.refunds (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    payment_id uuid NOT NULL REFERENCES public.payments (id) ON DELETE RESTRICT,
    provider_refund_id text UNIQUE,
    status public.refund_status NOT NULL DEFAULT 'PENDING',
    amount numeric(10, 2) NOT NULL CHECK (amount > 0),
    reason text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE public.favorites (
    profile_id uuid NOT NULL REFERENCES public.profiles (id) ON DELETE CASCADE,
    movie_id uuid NOT NULL REFERENCES public.movies (id) ON DELETE CASCADE,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (profile_id, movie_id)
);

CREATE TABLE public.notifications (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    profile_id uuid NOT NULL REFERENCES public.profiles (id) ON DELETE CASCADE,
    channel text NOT NULL CHECK (channel IN ('EMAIL', 'SMS', 'IN_APP')),
    status public.notification_status NOT NULL DEFAULT 'PENDING',
    subject text,
    body text NOT NULL,
    sent_at timestamptz,
    read_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX ix_movies_status_release_date
    ON public.movies (status, release_date);
CREATE INDEX ix_movies_public_popularity
    ON public.movies (popularity_score DESC, title)
    WHERE status IN ('NOW_SHOWING', 'UPCOMING');
CREATE INDEX ix_movies_language_lower
    ON public.movies (LOWER(language));
CREATE UNIQUE INDEX uq_genres_name_lower
    ON public.genres (LOWER(name));
CREATE INDEX ix_movie_genres_genre_movie
    ON public.movie_genres (genre_id, movie_id);
CREATE INDEX ix_auth_sessions_profile_expires
    ON public.auth_sessions (profile_id, expires_at);
CREATE INDEX ix_theatres_city_active
    ON public.theatres (city, is_active);
CREATE INDEX ix_theatres_city_lower
    ON public.theatres (LOWER(city));
CREATE INDEX ix_shows_movie_starts_at
    ON public.shows (movie_id, starts_at)
    WHERE status = 'SCHEDULED';
CREATE INDEX ix_shows_theatre_starts_at
    ON public.shows (theatre_id, starts_at)
    WHERE status = 'SCHEDULED';
CREATE INDEX ix_show_seats_show_status
    ON public.show_seats (show_id, status);
CREATE INDEX ix_seat_locks_expires_at
    ON public.seat_locks (expires_at);
CREATE INDEX ix_seat_locks_owner_token
    ON public.seat_locks (profile_id, lock_token_hash);
CREATE INDEX ix_bookings_profile_created
    ON public.bookings (profile_id, created_at DESC);
CREATE INDEX ix_bookings_status_expires_at
    ON public.bookings (status, expires_at)
    WHERE expires_at IS NOT NULL;
CREATE INDEX ix_booking_seats_booking
    ON public.booking_seats (booking_id);
CREATE INDEX ix_payments_booking_created
    ON public.payments (booking_id, created_at DESC);
CREATE INDEX ix_refunds_payment_created
    ON public.refunds (payment_id, created_at DESC);
CREATE INDEX ix_notifications_profile_created
    ON public.notifications (profile_id, created_at DESC);

CREATE OR REPLACE FUNCTION public.set_updated_at()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = ''
AS $$
BEGIN
    NEW.updated_at = now();
    RETURN NEW;
END;
$$;

CREATE TRIGGER profiles_set_updated_at
    BEFORE UPDATE ON public.profiles
    FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();
CREATE TRIGGER movies_set_updated_at
    BEFORE UPDATE ON public.movies
    FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();
CREATE TRIGGER theatres_set_updated_at
    BEFORE UPDATE ON public.theatres
    FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();
CREATE TRIGGER shows_set_updated_at
    BEFORE UPDATE ON public.shows
    FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();
CREATE TRIGGER show_seats_set_updated_at
    BEFORE UPDATE ON public.show_seats
    FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();
CREATE TRIGGER bookings_set_updated_at
    BEFORE UPDATE ON public.bookings
    FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();
CREATE TRIGGER payments_set_updated_at
    BEFORE UPDATE ON public.payments
    FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();
CREATE TRIGGER refunds_set_updated_at
    BEFORE UPDATE ON public.refunds
    FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

CREATE OR REPLACE FUNCTION public.prevent_profile_role_change()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
BEGIN
    IF NEW.role_code IS DISTINCT FROM OLD.role_code
       AND COALESCE(auth.role(), '') <> 'service_role'
       AND session_user NOT IN ('postgres', 'supabase_admin') THEN
        RAISE EXCEPTION 'Profile role changes require a trusted server';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER profiles_prevent_role_change
    BEFORE UPDATE OF role_code ON public.profiles
    FOR EACH ROW EXECUTE FUNCTION public.prevent_profile_role_change();

CREATE OR REPLACE FUNCTION public.handle_new_auth_user()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
BEGIN
    INSERT INTO public.profiles (id, full_name)
    VALUES (NEW.id, NEW.raw_user_meta_data ->> 'full_name')
    ON CONFLICT (id) DO NOTHING;
    RETURN NEW;
END;
$$;

CREATE TRIGGER on_auth_user_created
    AFTER INSERT ON auth.users
    FOR EACH ROW EXECUTE FUNCTION public.handle_new_auth_user();

REVOKE ALL ON FUNCTION public.set_updated_at() FROM PUBLIC;
REVOKE ALL ON FUNCTION public.prevent_profile_role_change() FROM PUBLIC;
REVOKE ALL ON FUNCTION public.handle_new_auth_user() FROM PUBLIC;
