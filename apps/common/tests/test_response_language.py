from django.utils import translation
import pytest

pytestmark = pytest.mark.django_db

NOT_SIGNED_IN = "Authentication credentials were not provided."


@pytest.fixture(autouse=True)
def _back_to_the_default_language():
    yield
    translation.deactivate()


def _error_detail(api_client, **headers):
    response = api_client.get("/api/v1/auth/profile", **headers)
    assert response.status_code == 401
    return response.json()["detail"]


@pytest.mark.parametrize(
    ("accept_language", "detail"),
    [
        ("fr", "Informations d'authentification non fournies."),
        ("de", "Anmeldedaten fehlen."),
        ("fr-FR,fr;q=0.9,en;q=0.8", "Informations d'authentification non fournies."),
    ],
)
def test_errors_come_in_french_or_german_when_asked(api_client, accept_language, detail):
    assert _error_detail(api_client, HTTP_ACCEPT_LANGUAGE=accept_language) == detail


@pytest.mark.parametrize("headers", [{}, {"HTTP_ACCEPT_LANGUAGE": "es"}], ids=["no language", "not a site language"])
def test_errors_come_in_english_otherwise(api_client, headers):
    assert _error_detail(api_client, **headers) == NOT_SIGNED_IN
