import django.db.models.deletion
import django.db.models.functions.text
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('common', '0021_append_locus_column'),
        ('manuscripts', '0039_link_probable_text_dates'),
    ]

    operations = [
        migrations.CreateModel(
            name='Text',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('name', models.CharField(max_length=200)),
                ('date', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='text_dates', to='common.date')),
            ],
            options={
                'verbose_name': 'text',
                'ordering': ['name'],
            },
        ),
        migrations.CreateModel(
            name='TextItemPart',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('locus', models.CharField(blank=True, db_default='', default='', max_length=60)),
                ('copy_date', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='text_copy_dates', to='common.date')),
                ('item_part', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='text_links', to='manuscripts.itempart')),
                ('text', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='item_part_links', to='manuscripts.text')),
            ],
            options={
                'verbose_name': 'text in an item part',
                'verbose_name_plural': 'texts in item parts',
                'ordering': ['item_part', 'id'],
            },
        ),
        migrations.AddConstraint(
            model_name='text',
            constraint=models.UniqueConstraint(django.db.models.functions.text.Lower('name'), name='manuscripts_text_name_ci_unique'),
        ),
        migrations.AddConstraint(
            model_name='textitempart',
            constraint=models.UniqueConstraint(fields=('item_part', 'text'), name='manuscripts_textitempart_unique'),
        ),
    ]
