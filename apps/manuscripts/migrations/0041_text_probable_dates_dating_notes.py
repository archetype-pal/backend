import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('common', '0021_append_locus_column'),
        ('manuscripts', '0040_text_textitempart'),
    ]

    operations = [
        migrations.AddField(
            model_name='text',
            name='dating_notes',
            field=models.TextField(blank=True, db_default='', default=''),
        ),
        migrations.CreateModel(
            name='TextProbableDate',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('date', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to='common.date')),
                ('text', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='probable_date_links', to='manuscripts.text')),
            ],
            options={
                'verbose_name': 'text probable date',
            },
        ),
        migrations.AddField(
            model_name='text',
            name='probable_dates',
            field=models.ManyToManyField(blank=True, related_name='probable_for_texts', through='manuscripts.TextProbableDate', to='common.date'),
        ),
        migrations.AddConstraint(
            model_name='textprobabledate',
            constraint=models.UniqueConstraint(fields=('text', 'date'), name='text_probable_date_unique'),
        ),
    ]
