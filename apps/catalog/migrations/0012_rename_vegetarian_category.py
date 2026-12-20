"""Kategoriya nomi o'zbekcha sahifada inglizcha qolgan edi: "Vegetarian" → "Sabzavotli" (faqat o'zgartirilmagan nom)."""
from django.db import migrations


def forwards(apps, schema_editor):
    apps.get_model("catalog", "Category").objects.filter(name="Vegetarian").update(name="Sabzavotli")


def backwards(apps, schema_editor):
    apps.get_model("catalog", "Category").objects.filter(name="Sabzavotli", slug="vegetarian").update(name="Vegetarian")


class Migration(migrations.Migration):
    dependencies = [("catalog", "0011_branchproductstop_reason_until")]
    operations = [migrations.RunPython(forwards, backwards)]
