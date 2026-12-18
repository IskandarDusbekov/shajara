from django.db import migrations


def check_blocks(apps, schema_editor):
    from shajara.avlod import apply_checks

    apply_checks(apps.get_model("shajara", "TarixBlok"))


class Migration(migrations.Migration):
    dependencies = [("shajara", "0043_tarix_bloklari")]

    operations = [migrations.RunPython(check_blocks, migrations.RunPython.noop)]
