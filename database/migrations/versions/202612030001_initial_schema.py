from pathlib import Path

from alembic import op

revision = "202612030001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    database_dir = Path(__file__).resolve().parents[2]
    op.execute((database_dir / "schema.sql").read_text(encoding="utf-8"))
    op.execute((database_dir / "policies.sql").read_text(encoding="utf-8"))


def downgrade():
    op.execute(
        """
        DROP TRIGGER IF EXISTS on_auth_user_created ON auth.users;
        DROP FUNCTION IF EXISTS public.handle_new_auth_user();
        DROP FUNCTION IF EXISTS public.prevent_profile_role_change();
        DROP FUNCTION IF EXISTS public.set_updated_at();

        DROP TABLE IF EXISTS
            public.notifications,
            public.favorites,
            public.refunds,
            public.payments,
            public.booking_seats,
            public.bookings,
            public.auth_sessions,
            public.seat_locks,
            public.show_seats,
            public.shows,
            public.seats,
            public.seat_categories,
            public.screens,
            public.theatres,
            public.movie_genres,
            public.genres,
            public.movies,
            public.profiles,
            public.roles
        CASCADE;

        DROP TYPE IF EXISTS
            public.notification_status,
            public.refund_status,
            public.payment_status,
            public.booking_seat_status,
            public.booking_status,
            public.show_seat_status,
            public.show_status,
            public.movie_status
        CASCADE;
        """
    )
