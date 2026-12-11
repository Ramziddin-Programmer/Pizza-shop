"""
Audit Log — o'chirib bo'lmaydigan jurnal: baza darajasida ham UPDATE va DELETE taqiqlanadi
(kod / admin panel / to'g'ridan-to'g'ri SQL orqali ham). Faqat INSERT ruxsat.
"""
from django.db import migrations

SQLITE = [
    """CREATE TRIGGER IF NOT EXISTS audit_auditlog_no_update BEFORE UPDATE ON audit_auditlog
       BEGIN SELECT RAISE(ABORT, 'Audit Log yozuvlarini o''zgartirib bo''lmaydi'); END;""",
    """CREATE TRIGGER IF NOT EXISTS audit_auditlog_no_delete BEFORE DELETE ON audit_auditlog
       BEGIN SELECT RAISE(ABORT, 'Audit Log yozuvlarini o''chirib bo''lmaydi'); END;""",
]
SQLITE_DROP = ["DROP TRIGGER IF EXISTS audit_auditlog_no_update;", "DROP TRIGGER IF EXISTS audit_auditlog_no_delete;"]

POSTGRES = [
    """CREATE OR REPLACE FUNCTION audit_auditlog_append_only() RETURNS trigger AS $$
       BEGIN RAISE EXCEPTION 'Audit Log yozuvlarini o''zgartirib yoki o''chirib bo''lmaydi'; END; $$ LANGUAGE plpgsql;""",
    """DROP TRIGGER IF EXISTS audit_auditlog_append_only ON audit_auditlog;""",
    """CREATE TRIGGER audit_auditlog_append_only BEFORE UPDATE OR DELETE ON audit_auditlog
       FOR EACH ROW EXECUTE FUNCTION audit_auditlog_append_only();""",
]
POSTGRES_DROP = [
    "DROP TRIGGER IF EXISTS audit_auditlog_append_only ON audit_auditlog;",
    "DROP FUNCTION IF EXISTS audit_auditlog_append_only();",
]


def _run(schema_editor, statements):
    with schema_editor.connection.cursor() as cursor:
        for sql in statements:
            cursor.execute(sql)


def forwards(apps, schema_editor):
    vendor = schema_editor.connection.vendor
    if vendor == "sqlite":
        _run(schema_editor, SQLITE)
    elif vendor == "postgresql":
        _run(schema_editor, POSTGRES)


def backwards(apps, schema_editor):
    vendor = schema_editor.connection.vendor
    if vendor == "sqlite":
        _run(schema_editor, SQLITE_DROP)
    elif vendor == "postgresql":
        _run(schema_editor, POSTGRES_DROP)


class Migration(migrations.Migration):
    dependencies = [("audit", "0002_alter_auditlog_action")]

    operations = [migrations.RunPython(forwards, backwards)]
