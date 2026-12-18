from django.db import migrations


def load(apps, schema_editor):
    from shajara.avlod import seed_blocks
    seed_blocks(apps.get_model("shajara", "TarixBlok"))


class Migration(migrations.Migration):

    dependencies = [
        ("shajara", "0042_avlodlar_tarixi"),
    ]

    operations = [
        migrations.RunPython(load, migrations.RunPython.noop),
    ]
