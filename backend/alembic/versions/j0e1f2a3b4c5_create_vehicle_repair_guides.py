"""create_vehicle_repair_guides — пошаговые 3D-ремонты для моделей общей библиотеки.

Idempotent: inspector-guard на наличие таблицы, ограничений и индексов.

Revision ID: j0e1f2a3b4c5
Revises: i9d0e1f2a3b4
Create Date: 2027-01-01 11:00:00.000000
"""
from alembic import op
import sqlalchemy as sa

revision = "j0e1f2a3b4c5"
down_revision = "i9d0e1f2a3b4"
branch_labels = None
depends_on = None


def _ensure_index(insp, table: str, name: str, cols: list[str], unique: bool = False) -> None:
    existing = {ix["name"] for ix in insp.get_indexes(table)}
    if name not in existing:
        op.create_index(name, table, cols, unique=unique)


def upgrade() -> None:
    conn = op.get_bind()
    insp = sa.inspect(conn)
    tables = set(insp.get_table_names())

    if "vehicle_repair_guides" not in tables:
        op.create_table(
            "vehicle_repair_guides",
            sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
            sa.Column(
                "library_model_id",
                sa.Integer(),
                sa.ForeignKey("vehicle_library_models.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("slug", sa.String(120), nullable=False),
            sa.Column("title", sa.String(255), nullable=False),
            sa.Column("category", sa.String(60), nullable=False, server_default="other"),
            sa.Column("difficulty", sa.String(30), nullable=False, server_default="medium"),
            sa.Column("estimated_minutes", sa.Integer(), nullable=True),
            sa.Column("summary", sa.Text(), nullable=True),
            sa.Column("source_label", sa.String(200), nullable=True),
            sa.Column("tools_json", sa.JSON(), nullable=False),
            sa.Column("parts_json", sa.JSON(), nullable=False),
            sa.Column("steps_json", sa.JSON(), nullable=False),
            sa.Column("created_by_user_id", sa.Integer(), nullable=True),
            sa.Column("created_by_org_id", sa.Integer(), nullable=True),
            sa.Column("created_by_org_name", sa.String(255), nullable=True),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=False,
            ),
            sa.UniqueConstraint("library_model_id", "slug", name="uq_vehicle_repair_guides_model_slug"),
        )
        insp = sa.inspect(conn)

    _ensure_index(insp, "vehicle_repair_guides", "ix_vehicle_repair_guides_id", ["id"])
    _ensure_index(
        insp,
        "vehicle_repair_guides",
        "ix_vehicle_repair_guides_library_model_id",
        ["library_model_id"],
    )


def downgrade() -> None:
    conn = op.get_bind()
    insp = sa.inspect(conn)
    if "vehicle_repair_guides" in set(insp.get_table_names()):
        op.drop_table("vehicle_repair_guides")
