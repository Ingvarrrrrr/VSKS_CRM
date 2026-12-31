"""purchase_item_vehicle_id — добавить vehicle_id в purchase_items (FK на vehicles.id, SET NULL, индекс).

Idempotent: inspector-guard на наличие колонки, FK и индекса.

Revision ID: h8c9e0f1a2b3
Revises: g7b8d9e0f1a2
Create Date: 2026-12-31 12:00:00.000000
"""
from alembic import op
import sqlalchemy as sa

revision = "h8c9e0f1a2b3"
down_revision = "g7b8d9e0f1a2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    conn = op.get_bind()
    insp = sa.inspect(conn)
    if "purchase_items" not in set(insp.get_table_names()):
        return

    cols = {c["name"] for c in insp.get_columns("purchase_items")}
    if "vehicle_id" not in cols:
        op.add_column("purchase_items", sa.Column("vehicle_id", sa.Integer(), nullable=True))

    fks = {fk.get("name") for fk in insp.get_foreign_keys("purchase_items")}
    fk_cols = [tuple(fk.get("constrained_columns") or ()) for fk in insp.get_foreign_keys("purchase_items")]
    if "fk_purchase_items_vehicle_id" not in fks and ("vehicle_id",) not in fk_cols:
        op.create_foreign_key(
            "fk_purchase_items_vehicle_id",
            "purchase_items",
            "vehicles",
            ["vehicle_id"],
            ["id"],
            ondelete="SET NULL",
        )

    indexes = {ix["name"] for ix in insp.get_indexes("purchase_items")}
    if "ix_purchase_items_vehicle_id" not in indexes:
        op.create_index("ix_purchase_items_vehicle_id", "purchase_items", ["vehicle_id"])


def downgrade() -> None:
    conn = op.get_bind()
    insp = sa.inspect(conn)
    if "purchase_items" not in set(insp.get_table_names()):
        return

    indexes = {ix["name"] for ix in insp.get_indexes("purchase_items")}
    if "ix_purchase_items_vehicle_id" in indexes:
        op.drop_index("ix_purchase_items_vehicle_id", table_name="purchase_items")

    fks = {fk.get("name") for fk in insp.get_foreign_keys("purchase_items")}
    if "fk_purchase_items_vehicle_id" in fks:
        op.drop_constraint("fk_purchase_items_vehicle_id", "purchase_items", type_="foreignkey")

    cols = {c["name"] for c in insp.get_columns("purchase_items")}
    if "vehicle_id" in cols:
        op.drop_column("purchase_items", "vehicle_id")
