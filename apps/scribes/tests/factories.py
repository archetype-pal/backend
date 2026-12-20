import factory

from apps.common.tests.factories import DateFactory


class ScriptFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = "scribes.Script"

    name = factory.Sequence(lambda n: f"Script {n}")


class ScribeFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = "scribes.Scribe"

    name = factory.Faker("name")
    period = factory.SubFactory("apps.common.tests.factories.DateFactory")
    scriptorium = factory.SubFactory("apps.common.tests.factories.PlaceFactory")


class HandFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = "scribes.Hand"

    name = factory.Faker("name")
    scribe = factory.SubFactory(ScribeFactory)
    script = factory.SubFactory(ScriptFactory)
    item_part = factory.SubFactory("apps.manuscripts.tests.factories.ItemPartFactory")
    date = factory.SubFactory("apps.common.tests.factories.DateFactory")
    place = factory.SubFactory("apps.common.tests.factories.PlaceFactory")


class HandDescriptionFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = "scribes.HandDescription"

    hand = factory.SubFactory(HandFactory)
    content = factory.Faker("text")


def dates_with_labels_out_of_year_order():
    late, middle, early = (
        DateFactory(date=label, min_weight=low, max_weight=high)
        for label, low, high in [("1150 x 1160", 1150, 1160), ("s. xi ex.", 1070, 1099), ("s. xi", 1000, 1099)]
    )
    return [early, middle, late]
