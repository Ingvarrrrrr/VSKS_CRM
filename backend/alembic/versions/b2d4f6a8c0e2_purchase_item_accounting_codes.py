"""purchase_item_accounting_codes — добавить okpd2_code, kosgu_code, debit_account, codes_locked_by_user в purchase_items.

Idempotent: inspector-guard на наличие каждой колонки.

Revision ID: b2d4f6a8c0e2
Revises: a9c1e3f5b7d9
Create Date: 2026-12-23 00:00:00.000000
"""
from alembic import op
import sqlalchemy as sa

revision = "b2d4f6a8c0e2"
down_revision = "a9c1e3f5b7d9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    conn = op.get_bind()
    insp = sa.inspect(conn)
    if "purchase_items" not in set(insp.get_table_names()):
        return

    cols = {c["name"] for c in insp.get_columns("purchase_items")}
    if "okpd2_code" not in cols:
        op.add_column("purchase_items", sa.Column("okpd2_code", sa.String(length=32), nullable=True))
    if "kosgu_code" not in cols:
        op.add_column("purchase_items", sa.Column("kosgu_code", sa.String(length=16), nullable=True))
    if "debit_account" not in cols:
        op.add_column("purchase_items", sa.Column("debit_account", sa.String(length=32), nullable=True))
    if "codes_locked_by_user" not in cols:
        op.add_column(
            "purchase_items",
            sa.Column("codes_locked_by_user", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        )


def downgrade() -> None:
    conn = op.get_bind()
    insp = sa.inspect(conn)
    if "purchase_items" not in set(insp.get_table_names()):
        return

    cols = {c["name"] for c in insp.get_columns("purchase_items")}
    for col_name in ("codes_locked_by_user", "debit_account", "kosgu_code", "okpd2_code"):
        if col_name in cols:
            op.drop_column("purchase_items", col_name)
