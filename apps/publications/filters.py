"""Filters for the publications endpoints."""

from functools import reduce
import operator

from django.db.models import Q
from django.utils.html import escape
from django_filters import rest_framework as filters
from rest_framework.filters import SearchFilter

from .models import Publication


class PublicationFilterSet(filters.FilterSet):
    keyword = filters.CharFilter(field_name="keywords__slug")

    class Meta:
        model = Publication
        fields = ["is_blog_post", "is_news", "is_featured"]


class EscapedTextSearchFilter(SearchFilter):
    """SearchFilter that also matches each term HTML-escaped. Guest comments are stored
    escaped (create_public_comment), so a raw search for O'Brien or & would miss them."""

    def filter_queryset(self, request, queryset, view):
        search_fields = self.get_search_fields(view, request)
        terms = self.get_search_terms(request)
        if not search_fields or not terms:
            return queryset
        lookups = [self.construct_search(str(field), queryset) for field in search_fields]
        for term in terms:
            variants = {term, escape(term)}
            queryset = queryset.filter(
                reduce(operator.or_, (Q(**{lookup: value}) for lookup in lookups for value in variants))
            )
        return queryset
