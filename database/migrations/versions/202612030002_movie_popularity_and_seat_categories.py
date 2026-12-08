from alembic import op

revision = "202612030002"
down_revision = "202612030001"
branch_labels = None
depends_on = None


def upgrade():
    op.execute(
        """
        ALTER TABLE public.movies
        ADD COLUMN IF NOT EXISTS popularity_score numeric(12, 4)
        NOT NULL DEFAULT 0 CHECK (popularity_score >= 0);

        CREATE INDEX IF NOT EXISTS ix_movies_public_popularity
            ON public.movies (popularity_score DESC, title)
            WHERE status IN ('NOW_SHOWING', 'UPCOMING');

        INSERT INTO public.seat_categories (name, price_multiplier)
        VALUES
            ('Regular', 1.000),
            ('Premium', 1.250),
            ('Recliner', 1.750),
            ('VIP', 2.000)
        ON CONFLICT (name) DO NOTHING;
        """
    )


def downgrade():
    op.execute(
        """
        DROP INDEX IF EXISTS public.ix_movies_public_popularity;
        ALTER TABLE public.movies DROP COLUMN IF EXISTS popularity_score;
        """
    )
