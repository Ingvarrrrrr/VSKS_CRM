"""create_budget_forecasts_tables — таблицы прогноза расходов (budget_forecasts).

Idempotent: inspector-guard на наличие таблиц.

Revision ID: f8a2c4e6b0d1
Revises: c3e5a7b9d1f3
Create Date: 2026-12-17 00:00:00.000000
"""
from alembic import op
import sqlalchemy as sa

revision = "f8a2c4e6b0d1"
down_revision = "c3e5a7b9d1f3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    conn = op.get_bind()
    insp = sa.inspect(conn)
    tables = set(insp.get_table_names())

    if "budget_forecasts" not in tables:
        op.create_table(
            "budget_forecasts",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("org_id", sa.Integer(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=True),
            sa.Column("created_by_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("name", sa.String(500), nullable=False),
            sa.Column("target_year", sa.Integer(), nullable=False),
            sa.Column("source_type", sa.String(50), nullable=False),
            sa.Column("target_subsidy_id", sa.Integer(), sa.ForeignKey("subsidies.id", ondelete="SET NULL"), nullable=True),
            sa.Column("source_subsidy_ids", sa.JSON(), nullable=False),
            sa.Column("year_weights", sa.JSON(), nullable=False),
            sa.Column("exclude_payroll", sa.Boolean(), nullable=False, server_default=sa.text("false")),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        )
        op.create_index("ix_budget_forecasts_id", "budget_forecasts", ["id"])
        op.create_index("ix_budget_forecasts_org_id", "budget_forecasts", ["org_id"])

    if "budget_forecast_items" not in tables:
        op.create_table(
            "budget_forecast_items",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("forecast_id", sa.Integer(), sa.ForeignKey("budget_forecasts.id", ondelete="CASCADE"), nullable=False),
            sa.Column("parent_id", sa.Integer(), sa.ForeignKey("budget_forecast_items.id", ondelete="CASCADE"), nullable=True),
            sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("code", sa.String(100), nullable=True),
            sa.Column("name", sa.String(1000), nullable=False),
            sa.Column("level", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("is_group", sa.Boolean(), nullable=False, server_default=sa.text("false")),
            sa.Column("item_type", sa.String(30), nullable=False, server_default="other"),
            sa.Column("annual_plan", sa.Numeric(15, 2), nullable=False, server_default="0"),
            sa.Column("mode", sa.String(30), nullable=False, server_default="history"),
            sa.Column("matched_category_ids", sa.JSON(), nullable=False),
            sa.Column("matched_category_names", sa.JSON(), nullable=False),
            sa.Column("match_confidence", sa.Float(), nullable=True),
            sa.Column("match_reason", sa.Text(), nullable=True),
            sa.Column("contracting_months", sa.JSON(), nullable=False),
            sa.Column("payment_months", sa.JSON(), nullable=False),
            sa.Column("raw_note", sa.Text(), nullable=True),
        )
        op.create_index("ix_budget_forecast_items_id", "budget_forecast_items", ["id"])
        op.create_index("ix_budget_forecast_items_forecast_id", "budget_forecast_items", ["forecast_id"])
        op.create_index("ix_budget_forecast_items_parent_id", "budget_forecast_items", ["parent_id"])

    if "feo_forecast_mappings" not in tables:
        op.create_table(
            "feo_forecast_mappings",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("org_id", sa.Integer(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=True),
            sa.Column("normalized_name", sa.String(500), nullable=False),
            sa.Column("matched_category_ids", sa.JSON(), nullable=False),
            sa.Column("matched_category_names", sa.JSON(), nullable=False),
            sa.Column("item_type", sa.String(30), nullable=True),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.UniqueConstraint("org_id", "normalized_name", name="uq_feo_forecast_mappings_org_name"),
        )
        op.create_index("ix_feo_forecast_mappings_id", "feo_forecast_mappings", ["id"])
        op.create_index("ix_feo_forecast_mappings_org_id", "feo_forecast_mappings", ["org_id"])
        op.create_index("ix_feo_forecast_mappings_normalized_name", "feo_forecast_mappings", ["normalized_name"])


def downgrade() -> None:
    conn = op.get_bind()
    insp = sa.inspect(conn)
    tables = set(insp.get_table_names())
    if "feo_forecast_mappings" in tables:
        op.drop_table("feo_forecast_mappings")
    if "budget_forecast_items" in tables:
        op.drop_table("budget_forecast_items")
    if "budget_forecasts" in tables:
        op.drop_table("budget_forecasts")
