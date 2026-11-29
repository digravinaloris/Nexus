"""Database-backed audit export queries and compatibility re-exports."""
from nexus_runtime.core import col
from audit_helpers.export_utils import _safe_csv_cell, _build_audit_csv_bytes, _build_audit_pdf_bytes


def _get_audit_records(guild_id, limit=500):
    return list(col.audit.find({"guild_id": str(guild_id)}).sort("timestamp", -1).limit(limit))
