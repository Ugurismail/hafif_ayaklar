from django.db import migrations, models
from django.db.models.functions import Length


def check_existing_slugs(apps, schema_editor):
    questions = apps.get_model('core', 'Question').objects.using(schema_editor.connection.alias)
    if questions.alias(slug_length=Length('slug')).filter(slug_length__gt=255).exists():
        raise RuntimeError(
            "255 karakteri aşan başlık adresi var. Adresleri korumak için geçiş durduruldu."
        )


class Migration(migrations.Migration):
    dependencies = [('core', '0073_site_word_snapshot')]

    operations = [
        migrations.RunPython(check_existing_slugs, migrations.RunPython.noop),
        migrations.AlterField(
            model_name='question',
            name='slug',
            field=models.SlugField(blank=True, max_length=255, unique=True),
        ),
    ]
