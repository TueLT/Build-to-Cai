"""Kiểm database vừa khôi phục (Spec 104 §4) trên PostgreSQL thật: URL migrator đổi host sang instance drill, đạt khi
schema ở head Alembic và có pgvector; lỗi kết nối chỉ in loại lỗi, không in URL."""

import json

from sqlalchemy.engine import make_url

from scripts import restore_smoke


def test_drill_url_keeps_credentials_and_tls_and_swaps_host():
    url = restore_smoke.drill_url("cai-staging-drill-1.abc.ap-southeast-1.rds.amazonaws.com", {
        "CAI_ADMIN_DATABASE_URL": "postgresql://cai_migrator:p%40ss@cai-staging-postgres.abc.rds.amazonaws.com:5432/cai"
                                  "?sslmode=verify-full&sslrootcert=/etc/ssl/certs/rds-global-bundle.pem"})
    parsed = make_url(url)
    assert parsed.host == "cai-staging-drill-1.abc.ap-southeast-1.rds.amazonaws.com"
    assert (parsed.username, parsed.password, parsed.database) == ("cai_migrator", "p@ss", "cai")
    assert parsed.query == {"sslmode": "verify-full", "sslrootcert": "/etc/ssl/certs/rds-global-bundle.pem"}


def test_restored_database_at_head_passes(engine, database_url, monkeypatch, capsys):
    monkeypatch.setenv("CAI_ADMIN_DATABASE_URL", make_url(database_url).set(host="primary.invalid")
                       .render_as_string(hide_password=False))
    host = make_url(database_url).host
    assert restore_smoke.main(["--host", host]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["ok"] and result["alembic_version"] == result["alembic_heads"] and result["tables"] > 0
    assert result["vector"]


def test_unreachable_host_fails_without_printing_the_url(database_url, monkeypatch, capsys):
    monkeypatch.setenv("CAI_ADMIN_DATABASE_URL", database_url)
    assert restore_smoke.main(["--host", "drill.invalid"]) == 1
    out = capsys.readouterr().out
    assert json.loads(out) == {"ok": False, "error": "OperationalError"}
    assert make_url(database_url).password not in out
