from django.db import migrations


def _key(label):
    return ' '.join(label.split()).casefold()


def link_probable_text_dates(apps, schema_editor):
    Date = apps.get_model('common', 'Date')
    HistoricalItem = apps.get_model('manuscripts', 'HistoricalItem')
    HistoricalItemProbableDate = apps.get_model('manuscripts', 'HistoricalItemProbableDate')

    date_ids = {}
    keys = {}
    for date_id, label in Date.objects.order_by('id').values_list('id', 'date'):
        keys[date_id] = _key(label)
        if keys[date_id]:
            date_ids.setdefault(keys[date_id], date_id)

    links = []
    items = HistoricalItem.objects.exclude(probable_text_date='').values_list('id', 'date_id', 'probable_text_date')
    for item_id, attributed_date_id, text in items:
        key = _key(text)
        date_id = date_ids.get(key)
        if date_id is not None and key != keys.get(attributed_date_id):
            links.append(HistoricalItemProbableDate(historical_item_id=item_id, date_id=date_id))
    HistoricalItemProbableDate.objects.bulk_create(links, ignore_conflicts=True)


class Migration(migrations.Migration):

    dependencies = [
        ('manuscripts', '0038_historicalitemprobabledate'),
    ]

    operations = [
        migrations.RunPython(link_probable_text_dates, migrations.RunPython.noop),
    ]
