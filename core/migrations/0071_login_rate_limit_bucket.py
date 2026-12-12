from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0070_pdf_export_job'),
    ]

    operations = [
        migrations.CreateModel(
            name='LoginRateLimitBucket',
            fields=[
                ('key', models.CharField(max_length=64, primary_key=True, serialize=False)),
                ('attempts', models.PositiveIntegerField(default=0)),
                ('expires_at', models.DateTimeField(db_index=True)),
            ],
        ),
    ]
