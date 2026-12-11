"""Ta'm teglarini yaratadi va mavjud taomlarga avtomatik biriktiradi (apps/catalog/tagging.py)."""
from django.db import migrations


def forwards(apps, schema_editor):
    from apps.catalog.tagging import auto_tag

    auto_tag(apps.get_model("catalog", "Product"), apps.get_model("catalog", "Tag"), apps.get_model("catalog", "RecipeItem"))


class Migration(migrations.Migration):
    dependencies = [("catalog", "0005_product_tags")]

    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
