"""Oferta va Maxfiylik siyosati — boshlang'ich qoralama (apps/core/legal_drafts.py). Mavjud yozuvlarga tegmaydi."""
from django.db import migrations

# Matnlar legal_drafts.py dan olinadi (faqat yangi o'rnatmada yoziladi; keyin admin panelda tahrirlanadi)
from apps.core import legal_drafts as d


def seed(apps, schema_editor):
    LegalPage = apps.get_model("core", "LegalPage")
    pages = [
        ("offer", d.OFFER_TITLE_UZ, d.OFFER_TITLE_RU, d.OFFER_UZ, d.OFFER_RU),
        ("privacy", d.PRIVACY_TITLE_UZ, d.PRIVACY_TITLE_RU, d.PRIVACY_UZ, d.PRIVACY_RU),
    ]
    for kind, title_uz, title_ru, body_uz, body_ru in pages:
        LegalPage.objects.get_or_create(kind=kind, defaults={
            "title": title_uz, "title_uz": title_uz, "title_ru": title_ru,
            "body": body_uz, "body_uz": body_uz, "body_ru": body_ru, "version": "1.0",
        })


class Migration(migrations.Migration):
    dependencies = [("core", "0009_legalpage")]

    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
