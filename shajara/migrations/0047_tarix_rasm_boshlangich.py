from django.db import migrations


def seed(apps, schema_editor):
    from shajara.avlod_more import seed_pictures
    seed_pictures(apps.get_model("shajara", "TarixRasm"), apps.get_model("shajara", "TarixBlok"))


class Migration(migrations.Migration):
    dependencies = [("shajara", "0046_tarix_rasmlar")]
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
