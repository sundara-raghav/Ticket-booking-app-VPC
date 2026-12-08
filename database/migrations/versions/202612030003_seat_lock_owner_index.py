from alembic import op

revision = "202612030003"
down_revision = "202612030002"
branch_labels = None
depends_on = None


def upgrade():
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS ix_seat_locks_owner_token
            ON public.seat_locks (profile_id, lock_token_hash);
        """
    )


def downgrade():
    op.execute("DROP INDEX IF EXISTS public.ix_seat_locks_owner_token;")
