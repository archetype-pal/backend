from apps.search.documents.utils import date_fields, drop_none


def build_scribe_document(obj) -> dict:
    period = date_fields(obj.period)
    doc = {
        "id": obj.id,
        "name": obj.name,
        "period": period["date"],
        "date_min": period["date_min"],
        "date_max": period["date_max"],
        "scriptorium": obj.scriptorium.name if obj.scriptorium else "",
    }
    return drop_none(doc)
