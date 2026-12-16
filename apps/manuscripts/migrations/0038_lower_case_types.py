from django.db import migrations, models
from django.db.models.functions import Lower


def lower_case_types(apps, schema_editor):
    for model in ('HistoricalItem', 'Repository'):
        apps.get_model('manuscripts', model).objects.exclude(type=Lower('type')).update(type=Lower('type'))


class Migration(migrations.Migration):

    dependencies = [
        ('manuscripts', '0037_copy_date_assessments_to_historicalitem'),
    ]

    operations = [
        migrations.AlterField(
            model_name='historicalitem',
            name='type',
            field=models.CharField(choices=[('agreement', 'Agreement'), ('brieve', 'Brieve'), ('brieve-charter', 'Brieve-charter'), ('charter', 'Charter'), ('charter/brieve', 'Charter/brieve'), ('diploma', 'Diploma'), ('inquest', 'Inquest'), ('letter', 'Letter'), ('memorandum', 'Memorandum'), ('notification', 'Notification'), ('notitia', 'Notitia'), ('papal letter', 'Papal letter'), ('receipt', 'Receipt'), ('settlement', 'Settlement')], max_length=20),
        ),
        migrations.AlterField(
            model_name='repository',
            name='type',
            field=models.CharField(choices=[('library', 'Library'), ('institution', 'Institution'), ('person', 'Person'), ('online resource', 'Online resource'), ('unknown', 'Unknown')], max_length=30, null=True),
        ),
        migrations.RunPython(lower_case_types, migrations.RunPython.noop),
    ]
