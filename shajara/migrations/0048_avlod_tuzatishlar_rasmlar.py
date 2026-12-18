from django.db import migrations, models


def seed(apps, schema_editor):
    from shajara.avlod import seed_blocks
    from shajara.avlod_more import seed_pictures
    blocks = apps.get_model("shajara", "TarixBlok")
    seed_blocks(blocks)
    # the chapter tells the politics of the past only, not of today
    blocks.objects.filter(key="shht-2022").update(is_active=False)
    seed_pictures(apps.get_model("shajara", "TarixRasm"), apps.get_model("shajara", "TarixBlok"))


class Migration(migrations.Migration):
    dependencies = [("shajara", "0047_tarix_rasm_boshlangich")]
    operations = [
        migrations.AddField(
            model_name="avlodtarixi",
            name="edits",
            field=models.JSONField(blank=True, default=dict, verbose_name="Oila tuzatishlari"),
        ),
        migrations.RunPython(seed, migrations.RunPython.noop),
    ]
