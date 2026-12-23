"""purchase_item_event_id — добавить event_id в purchase_items (FK на events.id, SET NULL, индекс).

Idempotent: inspector-guard на наличие колонки, FK и индекса.

Revision ID: a9c1e3f5b7d9
Revises: f8a2c4e6b0d1
Create Date: 2026-12-23 00:00:00.000000
"""
from alembic import op
import sqlalchemy as sa

revision = "a9c1e3f5b7d9"
down_revision = "f8a2c4e6b0d1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    conn = op.get_bind()
    insp = sa.inspect(conn)
    if "purchase_items" not in set(insp.get_table_names()):
        return

    cols = {c["name"] for c in insp.get_columns("purchase_items")}
    if "event_id" not in cols:
        op.add_column("purchase_items", sa.Column("event_id", sa.Integer(), nullable=True))

    fks = {fk.get("name") for fk in insp.get_foreign_keys("purchase_items")}
    fk_cols = [tuple(fk.get("constrained_columns") or ()) for fk in insp.get_foreign_keys("purchase_items")]
    if "fk_purchase_items_event_id" not in fks and ("event_id",) not in fk_cols:
        op.create_foreign_key(
            "fk_purchase_items_event_id",
            "purchase_items",
            "events",
            ["event_id"],
            ["id"],
            ondelete="SET NULL",
        )

    indexes = {ix["name"] for ix in insp.get_indexes("purchase_items")}
    if "ix_purchase_items_event_id" not in indexes:
        op.create_index("ix_purchase_items_event_id", "purchase_items", ["event_id"])


def downgrade() -> None:
    conn = op.get_bind()
    insp = sa.inspect(conn)
    if "purchase_items" not in set(insp.get_table_names()):
        return

    indexes = {ix["name"] for ix in insp.get_indexes("purchase_items")}
    if "ix_purchase_items_event_id" in indexes:
        op.drop_index("ix_purchase_items_event_id", table_name="purchase_items")

    fks = {fk.get("name") for fk in insp.get_foreign_keys("purchase_items")}
    if "fk_purchase_items_event_id" in fks:
        op.drop_constraint("fk_purchase_items_event_id", "purchase_items", type_="foreignkey")

    cols = {c["name"] for c in insp.get_columns("purchase_items")}
    if "event_id" in cols:
        op.drop_column("purchase_items", "event_id")
