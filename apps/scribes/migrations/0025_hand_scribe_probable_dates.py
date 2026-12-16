import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('common', '0021_append_locus_column'),
        ('scribes', '0024_scribe_scriptorium_to_fk'),
    ]

    operations = [
        migrations.AddField(
            model_name='hand',
            name='dating_notes',
            field=models.TextField(blank=True, db_default='', default=''),
        ),
        migrations.AddField(
            model_name='scribe',
            name='dating_notes',
            field=models.TextField(blank=True, db_default='', default=''),
        ),
        migrations.CreateModel(
            name='HandProbableDate',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('date', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to='common.date')),
                ('hand', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='probable_date_links', to='scribes.hand')),
            ],
            options={
                'verbose_name': 'hand probable date',
            },
        ),
        migrations.AddField(
            model_name='hand',
            name='probable_dates',
            field=models.ManyToManyField(blank=True, related_name='probable_for_hands', through='scribes.HandProbableDate', to='common.date'),
        ),
        migrations.CreateModel(
            name='ScribeProbableDate',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('date', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to='common.date')),
                ('scribe', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='probable_date_links', to='scribes.scribe')),
            ],
            options={
                'verbose_name': 'scribe probable date',
            },
        ),
        migrations.AddField(
            model_name='scribe',
            name='probable_dates',
            field=models.ManyToManyField(blank=True, related_name='probable_for_scribes', through='scribes.ScribeProbableDate', to='common.date'),
        ),
        migrations.AddConstraint(
            model_name='handprobabledate',
            constraint=models.UniqueConstraint(fields=('hand', 'date'), name='scribes_handprobabledate_unique'),
        ),
        migrations.AddConstraint(
            model_name='scribeprobabledate',
            constraint=models.UniqueConstraint(fields=('scribe', 'date'), name='scribes_scribeprobabledate_unique'),
        ),
    ]
