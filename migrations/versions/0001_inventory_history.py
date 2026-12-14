"""Create device inventory and diagnostic history."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "devices",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("device_id", sa.String, nullable=False, unique=True),
        sa.Column("host", sa.String, nullable=False),
        sa.Column("port", sa.Integer, nullable=False),
        sa.Column("platform", sa.String, nullable=False),
        sa.Column("username", sa.String, nullable=False),
        sa.Column("credential_ref", sa.String(64), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("port BETWEEN 1 AND 65535", name="valid_port"),
        sa.CheckConstraint("platform IN ('linux', 'cisco_ios', 'sonic')", name="valid_platform"),
    )
    op.create_table(
        "diagnostic_runs",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "device_pk",
            sa.Integer,
            sa.ForeignKey("devices.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("diagnostic_type", sa.String, nullable=False),
        sa.Column("status", sa.String, nullable=False),
        sa.Column("result", postgresql.JSONB, nullable=False),
        sa.Column("duration_ms", sa.Float, nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("diagnostic_type IN ('tcp', 'dns', 'icmp', 'ssh')", name="valid_type"),
        sa.CheckConstraint("duration_ms >= 0", name="valid_duration"),
        sa.CheckConstraint("completed_at >= started_at", name="valid_times"),
    )
    op.create_index("ix_runs_device_id", "diagnostic_runs", ["device_pk", "id"])


def downgrade() -> None:
    op.drop_table("diagnostic_runs")
    op.drop_table("devices")
