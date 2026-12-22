"""Audit database failures must not leak exception details into logs."""
from types import SimpleNamespace

from audit_services import audit


class _FailingCollection:
    def insert_one(self, document):
        raise RuntimeError("mongodb://private-user:private-password@db.internal")

    def find(self, query):
        raise RuntimeError("mongodb://private-user:private-password@db.internal")


def test_audit_database_failures_log_exception_type_only(monkeypatch, capsys):
    monkeypatch.setattr(
        audit,
        "col",
        SimpleNamespace(audit=_FailingCollection(), sanctions=_FailingCollection()),
    )

    audit.record_audit("123", "456", "Moderator", "Updated settings", "details")
    assert audit.get_audit_log("123") == []

    output = capsys.readouterr().out
    assert output.count("[AUDIT]") == 3
    assert output.count("(RuntimeError)") == 3
    assert "private-user" not in output
    assert "private-password" not in output
    assert "db.internal" not in output
