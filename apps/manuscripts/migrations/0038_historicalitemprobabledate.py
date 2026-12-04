import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('common', '0021_append_locus_column'),
        ('manuscripts', '0037_copy_date_assessments_to_historicalitem'),
    ]

    operations = [
        migrations.CreateModel(
            name='HistoricalItemProbableDate',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('date', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to='common.date')),
                ('historical_item', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='probable_date_links', to='manuscripts.historicalitem')),
            ],
            options={
                'verbose_name': 'item probable date',
            },
        ),
        migrations.AddField(
            model_name='historicalitem',
            name='probable_dates',
            field=models.ManyToManyField(blank=True, related_name='probable_for_historical_items', through='manuscripts.HistoricalItemProbableDate', to='common.date'),
        ),
        migrations.AddConstraint(
            model_name='historicalitemprobabledate',
            constraint=models.UniqueConstraint(fields=('historical_item', 'date'), name='historical_item_probable_date_unique'),
        ),
    ]
