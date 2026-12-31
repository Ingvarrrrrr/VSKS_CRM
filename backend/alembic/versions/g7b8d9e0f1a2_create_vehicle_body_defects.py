"""create_vehicle_body_defects — таблица 3D-дефектов кузова для 3D-гаража.

Idempotent: inspector-guard на наличие таблицы.

Revision ID: g7b8d9e0f1a2
Revises: b2d4f6a8c0e2
Create Date: 2026-12-31 00:00:00.000000
"""
from alembic import op
import sqlalchemy as sa

revision = "g7b8d9e0f1a2"
down_revision = "b2d4f6a8c0e2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    conn = op.get_bind()
    insp = sa.inspect(conn)
    tables = set(insp.get_table_names())

    if "vehicle_body_defects" not in tables:
        op.create_table(
            "vehicle_body_defects",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column(
                "vehicle_id",
                sa.Integer(),
                sa.ForeignKey("vehicles.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("title", sa.String(length=200), nullable=False),
            sa.Column("comment", sa.Text(), nullable=True),
            sa.Column("zone", sa.String(length=120), nullable=True),
            sa.Column("severity", sa.String(length=20), nullable=False, server_default="medium"),
            sa.Column("status", sa.String(length=20), nullable=False, server_default="open"),
            sa.Column("pos_x", sa.Float(), nullable=False),
            sa.Column("pos_y", sa.Float(), nullable=False),
            sa.Column("pos_z", sa.Float(), nullable=False),
            sa.Column("normal_x", sa.Float(), nullable=True),
            sa.Column("normal_y", sa.Float(), nullable=True),
            sa.Column("normal_z", sa.Float(), nullable=True),
            sa.Column(
                "linked_repair_id",
                sa.Integer(),
                sa.ForeignKey("vehicle_repairs.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column(
                "linked_purchase_item_id",
                sa.Integer(),
                sa.ForeignKey("purchase_items.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column(
                "created_by_id",
                sa.Integer(),
                sa.ForeignKey("users.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=False,
            ),
            sa.Column(
                "updated_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=False,
            ),
        )
        op.create_index("ix_vehicle_body_defects_id", "vehicle_body_defects", ["id"])
        op.create_index(
            "ix_vehicle_body_defects_vehicle_id", "vehicle_body_defects", ["vehicle_id"]
        )


def downgrade() -> None:
    conn = op.get_bind()
    insp = sa.inspect(conn)
    if "vehicle_body_defects" in set(insp.get_table_names()):
        op.drop_table("vehicle_body_defects")
