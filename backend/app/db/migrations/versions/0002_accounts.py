"""password accounts; remove demo flags

Revision ID: 0002
Revises: 0001
"""
import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("password_hash", sa.String(length=300), nullable=True))
    op.add_column("users", sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True))
    op.drop_column("organizations", "is_demo")
    op.drop_column("bids", "is_demo")


def downgrade() -> None:
    op.add_column("bids", sa.Column("is_demo", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("organizations", sa.Column("is_demo", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.drop_column("users", "last_login_at")
    op.drop_column("users", "password_hash")
