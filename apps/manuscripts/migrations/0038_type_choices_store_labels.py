from django.conf import settings
from django.db import migrations, models


def restore_label_case(apps, schema_editor):
    for model, labels in (
        ('HistoricalItem', settings.HISTORICAL_ITEM_TYPES),
        ('Repository', settings.REPOSITORY_TYPES),
    ):
        queryset = apps.get_model('manuscripts', model).objects
        for label in labels:
            queryset.filter(type__iexact=label).exclude(type=label).update(type=label)


class Migration(migrations.Migration):

    dependencies = [
        ('manuscripts', '0037_copy_date_assessments_to_historicalitem'),
    ]

    operations = [
        migrations.AlterField(
            model_name='historicalitem',
            name='type',
            field=models.CharField(choices=[('Agreement', 'Agreement'), ('Brieve', 'Brieve'), ('Brieve-Charter', 'Brieve-Charter'), ('Charter', 'Charter'), ('Charter/Brieve', 'Charter/Brieve'), ('Diploma', 'Diploma'), ('Inquest', 'Inquest'), ('Letter', 'Letter'), ('Memorandum', 'Memorandum'), ('Notification', 'Notification'), ('Notitia', 'Notitia'), ('Papal letter', 'Papal letter'), ('Receipt', 'Receipt'), ('Settlement', 'Settlement')], max_length=20),
        ),
        migrations.AlterField(
            model_name='repository',
            name='type',
            field=models.CharField(choices=[('Library', 'Library'), ('Institution', 'Institution'), ('Person', 'Person'), ('Online Resource', 'Online Resource'), ('Unknown', 'Unknown')], max_length=30, null=True),
        ),
        migrations.RunPython(restore_label_case, migrations.RunPython.noop),
    ]
