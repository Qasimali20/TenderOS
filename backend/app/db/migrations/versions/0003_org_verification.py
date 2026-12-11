"""organisation verification

Revision ID: 0003
Revises: 0002
"""
import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("organizations", sa.Column("verification_status", sa.String(length=20), nullable=False, server_default="unverified"))
    op.add_column("organizations", sa.Column("registration_number", sa.String(length=120), nullable=True))
    op.add_column("organizations", sa.Column("verification_document_id", sa.String(length=40), nullable=True))
    op.add_column("organizations", sa.Column("verification_note", sa.Text(), nullable=True))
    op.add_column("organizations", sa.Column("verification_requested_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("organizations", sa.Column("verified_by", sa.String(length=40), nullable=True))
    op.add_column("organizations", sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index("ix_organizations_verification_status", "organizations", ["verification_status"])
    op.alter_column("organizations", "verification_status", server_default=None)
    # Platform organisations (administration, and the holder of public notices) are the platform itself.
    op.execute("UPDATE organizations SET verification_status = 'verified' WHERE organization_type = 'platform'")


def downgrade() -> None:
    op.drop_index("ix_organizations_verification_status", table_name="organizations")
    for column in ("verified_at", "verified_by", "verification_requested_at", "verification_note",
                   "verification_document_id", "registration_number", "verification_status"):
        op.drop_column("organizations", column)
