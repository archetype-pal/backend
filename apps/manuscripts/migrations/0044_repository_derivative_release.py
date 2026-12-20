# Whether an archive lets us publish crops of its images (AI programme W0.4).
# It starts as `unknown`, so nothing is cleared until someone records a yes.

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('manuscripts', '0043_text_probable_dates_dating_notes'),
    ]

    operations = [
        migrations.AddField(
            model_name='repository',
            name='derivative_release',
            field=models.CharField(choices=[('unknown', 'Unknown — not yet asked'), ('pending', 'Asked, awaiting an answer'), ('permitted', 'Permitted in writing'), ('prohibited', 'Refused')], db_default='unknown', default='unknown', max_length=16),
        ),
    ]
