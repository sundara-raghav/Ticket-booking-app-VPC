ALTER TABLE public.profiles ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.auth_sessions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.movies ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.genres ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.movie_genres ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.theatres ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.screens ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.seat_categories ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.seats ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.shows ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.show_seats ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.seat_locks ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.bookings ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.booking_seats ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.payments ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.refunds ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.favorites ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.notifications ENABLE ROW LEVEL SECURITY;

CREATE POLICY profiles_read_own
    ON public.profiles FOR SELECT TO authenticated
    USING (id = (SELECT auth.uid()));
CREATE POLICY profiles_update_own
    ON public.profiles FOR UPDATE TO authenticated
    USING (id = (SELECT auth.uid()))
    WITH CHECK (id = (SELECT auth.uid()));

CREATE POLICY movies_read_published
    ON public.movies FOR SELECT TO anon, authenticated
    USING (status IN ('NOW_SHOWING', 'UPCOMING'));
CREATE POLICY genres_read_public
    ON public.genres FOR SELECT TO anon, authenticated
    USING (true);
CREATE POLICY movie_genres_read_public
    ON public.movie_genres FOR SELECT TO anon, authenticated
    USING (
        EXISTS (
            SELECT 1 FROM public.movies
            WHERE movies.id = movie_genres.movie_id
              AND movies.status IN ('NOW_SHOWING', 'UPCOMING')
        )
    );
CREATE POLICY theatres_read_active
    ON public.theatres FOR SELECT TO anon, authenticated
    USING (is_active);
CREATE POLICY screens_read_public
    ON public.screens FOR SELECT TO anon, authenticated
    USING (
        EXISTS (
            SELECT 1 FROM public.theatres
            WHERE theatres.id = screens.theatre_id AND theatres.is_active
        )
    );
CREATE POLICY seat_categories_read_public
    ON public.seat_categories FOR SELECT TO anon, authenticated
    USING (true);
CREATE POLICY seats_read_public
    ON public.seats FOR SELECT TO anon, authenticated
    USING (is_active);
CREATE POLICY shows_read_scheduled
    ON public.shows FOR SELECT TO anon, authenticated
    USING (
        status = 'SCHEDULED'
        AND EXISTS (
            SELECT 1 FROM public.movies
            WHERE movies.id = shows.movie_id
              AND movies.status IN ('NOW_SHOWING', 'UPCOMING')
        )
    );
CREATE POLICY show_seats_read_public
    ON public.show_seats FOR SELECT TO anon, authenticated
    USING (true);

CREATE POLICY bookings_read_own
    ON public.bookings FOR SELECT TO authenticated
    USING (profile_id = (SELECT auth.uid()));
CREATE POLICY booking_seats_read_own
    ON public.booking_seats FOR SELECT TO authenticated
    USING (
        EXISTS (
            SELECT 1 FROM public.bookings
            WHERE bookings.id = booking_seats.booking_id
              AND bookings.profile_id = (SELECT auth.uid())
        )
    );
CREATE POLICY payments_read_own
    ON public.payments FOR SELECT TO authenticated
    USING (
        EXISTS (
            SELECT 1 FROM public.bookings
            WHERE bookings.id = payments.booking_id
              AND bookings.profile_id = (SELECT auth.uid())
        )
    );
CREATE POLICY refunds_read_own
    ON public.refunds FOR SELECT TO authenticated
    USING (
        EXISTS (
            SELECT 1
            FROM public.payments
            JOIN public.bookings ON bookings.id = payments.booking_id
            WHERE payments.id = refunds.payment_id
              AND bookings.profile_id = (SELECT auth.uid())
        )
    );

CREATE POLICY favorites_manage_own
    ON public.favorites FOR ALL TO authenticated
    USING (profile_id = (SELECT auth.uid()))
    WITH CHECK (profile_id = (SELECT auth.uid()));
CREATE POLICY notifications_read_own
    ON public.notifications FOR SELECT TO authenticated
    USING (profile_id = (SELECT auth.uid()));
CREATE POLICY notifications_update_own
    ON public.notifications FOR UPDATE TO authenticated
    USING (profile_id = (SELECT auth.uid()))
    WITH CHECK (profile_id = (SELECT auth.uid()));

GRANT SELECT ON
    public.movies,
    public.genres,
    public.movie_genres,
    public.theatres,
    public.screens,
    public.seat_categories,
    public.seats,
    public.shows,
    public.show_seats
TO anon, authenticated;

GRANT SELECT, UPDATE ON public.profiles TO authenticated;
GRANT SELECT ON
    public.bookings,
    public.booking_seats,
    public.payments,
    public.refunds,
    public.notifications
TO authenticated;
GRANT SELECT, INSERT, DELETE ON public.favorites TO authenticated;
GRANT UPDATE (read_at) ON public.notifications TO authenticated;
