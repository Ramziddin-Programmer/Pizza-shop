"""
Bir martalik birlashtirish: eski ikki bazali lokal o'rnatmadagi `auth_secure.sqlite3` (foydalanuvchilar, parol xeshlari,
sessiyalar, Audit Log, axes, ruxsatlar) asosiy bazaga (`db.sqlite3`) ko'chiriladi. Jadval tuzilmasi, indekslar va
Audit Log triggerlari (o'zgartirib / o'chirib bo'lmaslik) aynan saqlanadi.

    python manage.py merge_auth_db             # --dry-run: faqat nima qilinishini ko'rsatadi
    python manage.py merge_auth_db --source boshqa/yo'l/auth_secure.sqlite3

Xavfsiz: asosiy bazada shu nomdagi jadval bor bo'lsa — hech narsa o'zgartirilmaydi (xato). Hammasi bitta
tranzaksiyada: xato bo'lsa asosiy baza o'zgarmaydi. Manba fayl o'chirilmaydi (tekshirib, keyin o'zingiz o'chirasiz).
Faqat SQLite uchun: PostgreSQL da hali ma'lumot yo'q (yangi o'rnatma bitta bazada boshlanadi).
"""
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection

SKIP = {"django_migrations", "sqlite_sequence"}


class Command(BaseCommand):
    help = "Eski auth_secure.sqlite3 ni asosiy bazaga birlashtiradi (bir martalik)."

    def add_arguments(self, parser):
        parser.add_argument("--source", default=str(Path(settings.BASE_DIR) / "auth_secure.sqlite3"))
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, *args, source, dry_run, **options):
        if connection.vendor != "sqlite":
            raise CommandError("Bu buyruq faqat lokal SQLite bazasi uchun.")
        src = Path(source)
        if not src.exists():
            self.stdout.write(self.style.WARNING(f"{src} topilmadi — birlashtiradigan narsa yo'q."))
            return

        with connection.cursor() as cur:
            cur.execute("ATTACH DATABASE %s AS old", [str(src)])
            try:
                self._merge(cur, dry_run)
            finally:
                cur.execute("DETACH DATABASE old")

    def _merge(self, cur, dry_run):
        cur.execute("SELECT name FROM main.sqlite_master WHERE type='table'")
        existing = {r[0] for r in cur.fetchall()}
        cur.execute("SELECT type, name, tbl_name, sql FROM old.sqlite_master WHERE sql IS NOT NULL")
        objects = cur.fetchall()
        tables = [(name, sql) for typ, name, _t, sql in objects if typ == "table" and name not in SKIP]
        indexes = [sql for typ, _n, tbl, sql in objects if typ == "index" and tbl not in SKIP]
        triggers = [sql for typ, _n, tbl, sql in objects if typ == "trigger" and tbl not in SKIP]

        clash = sorted(name for name, _ in tables if name in existing)
        if clash:
            raise CommandError(f"Asosiy bazada bu jadvallar allaqachon bor: {', '.join(clash)}. Birlashtirish to'xtatildi.")
        if not tables:
            self.stdout.write("Ko'chiriladigan jadval yo'q.")
            return

        for name, _ in tables:
            cur.execute(f'SELECT COUNT(*) FROM old."{name}"')
            self.stdout.write(f"  {name}: {cur.fetchone()[0]} qator")
        if dry_run:
            self.stdout.write(self.style.WARNING("--dry-run: hech narsa o'zgartirilmadi."))
            return

        cur.execute("BEGIN")
        try:
            # Avval hamma jadvallar (bir-biriga FK bilan bog'langan), keyin ma'lumotlar
            for _name, sql in tables:
                cur.execute(sql)
            for name, _sql in tables:
                cur.execute(f'INSERT INTO main."{name}" SELECT * FROM old."{name}"')
            for sql in indexes + triggers:
                cur.execute(sql)
            # AUTOINCREMENT hisoblagichlari: yangi ID lar eski ID lar bilan to'qnashmasin
            cur.execute("SELECT name FROM old.sqlite_master WHERE name='sqlite_sequence'")
            if cur.fetchone():
                names = [name for name, _ in tables]
                marks = ",".join("%s" for _ in names)
                cur.execute(f"DELETE FROM main.sqlite_sequence WHERE name IN ({marks})", names)
                cur.execute(f"INSERT INTO main.sqlite_sequence SELECT name, seq FROM old.sqlite_sequence WHERE name IN ({marks})", names)
            cur.execute("COMMIT")
        except Exception:
            cur.execute("ROLLBACK")
            raise
        self.stdout.write(self.style.SUCCESS(
            f"Tayyor: {len(tables)} ta jadval asosiy bazaga ko'chirildi. Tekshirib ko'rgach, {Path(settings.BASE_DIR) / 'auth_secure.sqlite3'} "
            "faylini o'chirishingiz mumkin."
        ))
