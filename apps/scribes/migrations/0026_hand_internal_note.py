from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('scribes', '0025_hand_scribe_probable_dates'),
    ]

    operations = [
        migrations.AddField(
            model_name='hand',
            name='internal_note',
            field=models.TextField(blank=True, db_default='', default=''),
        ),
    ]
