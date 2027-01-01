"""create_vehicle_library — общая библиотека автомобилей (модели, PDF-руководства, страницы, 3D-сканы).

Idempotent: inspector-guard на наличие таблиц и индексов.

Revision ID: i9d0e1f2a3b4
Revises: h8c9e0f1a2b3
Create Date: 2027-01-01 09:00:00.000000
"""
from alembic import op
import sqlalchemy as sa

revision = "i9d0e1f2a3b4"
down_revision = "h8c9e0f1a2b3"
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

    if "vehicle_library_models" not in tables:
        op.create_table(
            "vehicle_library_models",
            sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
            sa.Column("brand", sa.String(100), nullable=False),
            sa.Column("model", sa.String(150), nullable=False),
            sa.Column("generation", sa.String(100), nullable=True),
            sa.Column("normalized_key", sa.String(260), nullable=False),
            sa.Column("body_type", sa.String(100), nullable=True),
            sa.Column("created_by_user_id", sa.Integer(), nullable=True),
            sa.Column("created_by_org_id", sa.Integer(), nullable=True),
            sa.Column("created_by_org_name", sa.String(255), nullable=True),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=False,
            ),
        )
        insp = sa.inspect(conn)
    _ensure_index(insp, "vehicle_library_models", "ix_vehicle_library_models_id", ["id"])
    _ensure_index(
        insp,
        "vehicle_library_models",
        "ix_vehicle_library_models_normalized_key",
        ["normalized_key"],
        unique=True,
    )

    if "vehicle_manuals" not in tables:
        op.create_table(
            "vehicle_manuals",
            sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
            sa.Column(
                "library_model_id",
                sa.Integer(),
                sa.ForeignKey("vehicle_library_models.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("title", sa.String(255), nullable=False),
            sa.Column("manual_type", sa.String(40), nullable=False, server_default="owner"),
            sa.Column("file_name", sa.String(255), nullable=False),
            sa.Column("stored_path", sa.String(500), nullable=False),
            sa.Column("file_size", sa.BigInteger(), nullable=False),
            sa.Column("sha256", sa.String(64), nullable=False),
            sa.Column("page_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("uploaded_by_user_id", sa.Integer(), nullable=True),
            sa.Column("uploaded_by_org_id", sa.Integer(), nullable=True),
            sa.Column("uploaded_by_org_name", sa.String(255), nullable=True),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=False,
            ),
        )
        insp = sa.inspect(conn)
    _ensure_index(insp, "vehicle_manuals", "ix_vehicle_manuals_id", ["id"])
    _ensure_index(insp, "vehicle_manuals", "ix_vehicle_manuals_library_model_id", ["library_model_id"])
    _ensure_index(insp, "vehicle_manuals", "ix_vehicle_manuals_sha256", ["sha256"])

    if "vehicle_manual_pages" not in tables:
        op.create_table(
            "vehicle_manual_pages",
            sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
            sa.Column(
                "manual_id",
                sa.Integer(),
                sa.ForeignKey("vehicle_manuals.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("page_number", sa.Integer(), nullable=False),
            sa.Column("text_content", sa.Text(), nullable=False),
        )
        insp = sa.inspect(conn)
    _ensure_index(insp, "vehicle_manual_pages", "ix_vehicle_manual_pages_id", ["id"])
    _ensure_index(insp, "vehicle_manual_pages", "ix_vehicle_manual_pages_manual_id", ["manual_id"])

    if "vehicle_3d_scans" not in tables:
        op.create_table(
            "vehicle_3d_scans",
            sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
            sa.Column(
                "library_model_id",
                sa.Integer(),
                sa.ForeignKey("vehicle_library_models.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("title", sa.String(255), nullable=False),
            sa.Column("scan_scope", sa.String(40), nullable=False, server_default="exterior"),
            sa.Column("source_app", sa.String(60), nullable=True),
            sa.Column("file_name", sa.String(255), nullable=False),
            sa.Column("stored_path", sa.String(500), nullable=False),
            sa.Column("original_size", sa.BigInteger(), nullable=False),
            sa.Column("compressed_size", sa.BigInteger(), nullable=False),
            sa.Column("is_draco", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("sha256", sa.String(64), nullable=False),
            sa.Column("uploaded_by_user_id", sa.Integer(), nullable=True),
            sa.Column("uploaded_by_org_id", sa.Integer(), nullable=True),
            sa.Column("uploaded_by_org_name", sa.String(255), nullable=True),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=False,
            ),
        )
        insp = sa.inspect(conn)
    _ensure_index(insp, "vehicle_3d_scans", "ix_vehicle_3d_scans_id", ["id"])
    _ensure_index(insp, "vehicle_3d_scans", "ix_vehicle_3d_scans_library_model_id", ["library_model_id"])
    _ensure_index(insp, "vehicle_3d_scans", "ix_vehicle_3d_scans_sha256", ["sha256"])


def downgrade() -> None:
    conn = op.get_bind()
    insp = sa.inspect(conn)
    tables = set(insp.get_table_names())
    for name in ("vehicle_3d_scans", "vehicle_manual_pages", "vehicle_manuals", "vehicle_library_models"):
        if name in tables:
            op.drop_table(name)
