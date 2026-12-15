"""API tests for auth (token login/logout) and user profile."""

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import make_password
from django.core.cache import cache
from django.test import override_settings
from django.utils import translation
from rest_framework import status
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient, APITestCase

from apps.users.tests.factories import UserFactory

User = get_user_model()


class TokenAuthAPITestCase(APITestCase):
    def setUp(self):
        cache.clear()  # throttle history is process-local and TestCase never resets it
        self.user = UserFactory(username="testuser", email="test@example.com")
        self.user.set_password("testpass123")
        self.user.save()

    def test_token_login_success(self):
        response = self.client.post(
            "/api/v1/auth/token/login",
            {"username": "testuser", "password": "testpass123"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn("auth_token", response.data)
        self.assertTrue(len(response.data["auth_token"]) > 0)

    def test_token_login_invalid_credentials(self):
        response = self.client.post(
            "/api/v1/auth/token/login",
            {"username": "testuser", "password": "wrongpassword"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def _login(self, **extra):
        return self.client.post(
            "/api/v1/auth/token/login",
            {"username": "testuser", "password": "wrongpassword"},
            format="json",
            **extra,
        )

    def test_login_is_throttled(self):
        for _ in range(10):
            self.assertNotEqual(self._login().status_code, status.HTTP_429_TOO_MANY_REQUESTS)
        self.assertEqual(self._login().status_code, status.HTTP_429_TOO_MANY_REQUESTS)

    def test_login_is_throttled_for_authenticated_requests(self):
        self.client.force_authenticate(user=self.user)
        for _ in range(10):
            self.assertNotEqual(self._login().status_code, status.HTTP_429_TOO_MANY_REQUESTS)
        self.assertEqual(self._login().status_code, status.HTTP_429_TOO_MANY_REQUESTS)

    @override_settings(REST_FRAMEWORK={**settings.REST_FRAMEWORK, "NUM_PROXIES": 2})
    def test_login_bucket_keys_on_the_num_proxies_hop(self):
        for i in range(10):
            response = self._login(HTTP_X_FORWARDED_FOR=f"{i}.{i}.{i}.{i}, 9.9.9.9, 10.0.0.1")
            self.assertNotEqual(response.status_code, status.HTTP_429_TOO_MANY_REQUESTS)
        # Same second-from-last hop → same bucket, whatever prefix the client invents.
        response = self._login(HTTP_X_FORWARDED_FOR="1.1.1.1, 9.9.9.9, 10.0.0.1")
        self.assertEqual(response.status_code, status.HTTP_429_TOO_MANY_REQUESTS)
        # Different second-from-last hop → different bucket (fails if NUM_PROXIES were 1).
        response = self._login(HTTP_X_FORWARDED_FOR="1.1.1.1, 8.8.8.8, 10.0.0.1")
        self.assertNotEqual(response.status_code, status.HTTP_429_TOO_MANY_REQUESTS)

    def test_profile_requires_auth(self):
        response = self.client.get("/api/v1/auth/profile")
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_profile_returns_current_user(self):
        self.client.force_authenticate(user=self.user)
        response = self.client.get("/api/v1/auth/profile")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["username"], "testuser")
        self.assertEqual(response.data["email"], "test@example.com")
        self.assertIn("is_superuser", response.data)

    def test_profile_states_the_users_capabilities(self):
        self.client.force_authenticate(user=self.user)
        response = self.client.get("/api/v1/auth/profile")
        self.assertEqual(
            response.data["capabilities"],
            {"annotate": True, "annotate_editorially": False, "read_drafts": False, "manage": False},
        )

        self.user.is_superuser = True
        self.user.save()
        response = self.client.get("/api/v1/auth/profile")
        self.assertEqual(
            response.data["capabilities"],
            {"annotate": True, "annotate_editorially": True, "read_drafts": True, "manage": True},
        )


class ProfileUpdateAPITestCase(APITestCase):
    def setUp(self):
        self.user = UserFactory(username="testuser", first_name="Old", last_name="Name", email="old@example.com")
        self.client.force_authenticate(user=self.user)

    def test_patch_updates_name_and_email_and_answers_with_the_profile(self):
        response = self.client.patch(
            "/api/v1/auth/profile",
            {"first_name": "Ada", "last_name": "Lovelace", "email": "ada@example.com"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["first_name"], "Ada")
        self.assertEqual(response.data["capabilities"]["manage"], False)
        self.user.refresh_from_db()
        self.assertEqual(
            (self.user.first_name, self.user.last_name, self.user.email), ("Ada", "Lovelace", "ada@example.com")
        )

    def test_patch_cannot_change_the_username_or_the_role_flags(self):
        response = self.client.patch(
            "/api/v1/auth/profile",
            {"first_name": "Ada", "username": "boss", "is_staff": True, "is_superuser": True, "is_active": False},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.user.refresh_from_db()
        self.assertEqual(self.user.first_name, "Ada")
        self.assertEqual((self.user.last_name, self.user.email), ("Name", "old@example.com"))
        self.assertEqual(self.user.username, "testuser")
        self.assertFalse(self.user.is_staff)
        self.assertFalse(self.user.is_superuser)
        self.assertTrue(self.user.is_active)

    def test_patch_does_not_undo_role_or_password_changes_made_meanwhile(self):
        User.objects.filter(pk=self.user.pk).update(
            is_superuser=True, is_active=False, password=make_password("Set-by-an-admin-4")
        )

        response = self.client.patch("/api/v1/auth/profile", {"first_name": "Ada"}, format="json")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.user.refresh_from_db()
        self.assertEqual(self.user.first_name, "Ada")
        self.assertTrue(self.user.is_superuser)
        self.assertFalse(self.user.is_active)
        self.assertTrue(self.user.check_password("Set-by-an-admin-4"))

    def test_an_invalid_email_is_reported_in_french_or_german(self):
        self.addCleanup(translation.deactivate)
        messages = {"fr": "Saisissez une adresse e-mail valide.", "de": "Gib eine gültige E-Mail Adresse an."}
        for language, message in messages.items():
            with self.subTest(language):
                response = self.client.patch(
                    "/api/v1/auth/profile", {"email": "nope"}, format="json", HTTP_ACCEPT_LANGUAGE=language
                )
                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
                self.assertEqual(response.json()["email"], [message])


class ChangePasswordAPITestCase(APITestCase):
    NEW_PASSWORD = "Ax-new-quill-9"

    def setUp(self):
        cache.clear()
        self.user = UserFactory(username="testuser", email="test@example.com")
        self.user.set_password("testpass123")
        self.user.save()
        self.old_key = Token.objects.create(user=self.user).key
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {self.old_key}")

    def _change(self, current_password, new_password, **extra):
        return self.client.post(
            "/api/v1/auth/change-password",
            {"current_password": current_password, "new_password": new_password},
            format="json",
            **extra,
        )

    def _profile_status(self, key):
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Token {key}")
        return client.get("/api/v1/auth/profile").status_code

    def _login_status(self, password):
        return (
            APIClient()
            .post("/api/v1/auth/token/login", {"username": "testuser", "password": password}, format="json")
            .status_code
        )

    def _assert_nothing_changed(self):
        self.assertEqual(self._profile_status(self.old_key), status.HTTP_200_OK)
        self.assertEqual(self._login_status("testpass123"), status.HTTP_200_OK)

    def test_change_sets_the_password_and_replaces_the_token(self):
        response = self._change("testpass123", self.NEW_PASSWORD)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        new_key = response.data["auth_token"]
        self.assertNotEqual(new_key, self.old_key)
        self.assertEqual(self._profile_status(self.old_key), status.HTTP_401_UNAUTHORIZED)
        self.assertEqual(self._profile_status(new_key), status.HTTP_200_OK)
        self.assertEqual(self._login_status("testpass123"), status.HTTP_400_BAD_REQUEST)
        self.assertEqual(self._login_status(self.NEW_PASSWORD), status.HTTP_200_OK)

    def test_wrong_current_password_changes_nothing(self):
        response = self._change("not-my-password", self.NEW_PASSWORD)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("current_password", response.data)
        self._assert_nothing_changed()

    def test_new_password_must_pass_every_password_validator(self):
        weak_passwords = {
            "too short": "Ab1-x",
            "all digits": "38472916503",
            "too common": "password123",
            "too like the username": "testuser-99",
        }
        for reason, weak in weak_passwords.items():
            with self.subTest(reason):
                response = self._change("testpass123", weak)
                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
                self.assertIn("new_password", response.data)
        self._assert_nothing_changed()

    def test_errors_are_reported_in_french_or_german(self):
        self.addCleanup(translation.deactivate)
        messages = {
            "fr": (
                "Mot de passe invalide.",
                "Ce mot de passe est trop court. Il doit contenir au minimum 8 caractères.",
            ),
            "de": (
                "Das Passwort ist ungültig.",
                "Dieses Passwort ist zu kurz. Es muss mindestens 8 Zeichen enthalten.",
            ),
        }
        for language, (wrong_current, too_short) in messages.items():
            with self.subTest(language):
                response = self._change("not-my-password", self.NEW_PASSWORD, HTTP_ACCEPT_LANGUAGE=language)
                self.assertEqual(response.json()["current_password"], [wrong_current])
                response = self._change("testpass123", "Ab1-x", HTTP_ACCEPT_LANGUAGE=language)
                self.assertIn(too_short, response.json()["new_password"])
        self._assert_nothing_changed()

    def test_password_changes_are_throttled(self):
        for _ in range(10):
            self.assertNotEqual(self._change("wrong", self.NEW_PASSWORD).status_code, status.HTTP_429_TOO_MANY_REQUESTS)
        self.assertEqual(self._change("wrong", self.NEW_PASSWORD).status_code, status.HTTP_429_TOO_MANY_REQUESTS)
