from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import make_password
from django.core.cache import cache
from django.db.models.signals import pre_save
from rest_framework import status
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient, APITestCase

from apps.users.tests.factories import SuperuserFactory, UserFactory

OLD_PASSWORD = "quiet-harbour-58-lamps"
NEW_PASSWORD = "amber-lantern-73-coves"
WEAK_PASSWORDS = [
    ("Kq7#vR", "This password is too short. It must contain at least 8 characters."),
    ("4829173650", "This password is entirely numeric."),
    ("password123", "This password is too common."),
]

User = get_user_model()


class UserManagementAPITestCase(APITestCase):
    def setUp(self):
        cache.clear()
        self.admin = SuperuserFactory(username="admin", email="admin@example.org")
        self.admin.set_password(OLD_PASSWORD)
        self.admin.save()
        self.admin_token = Token.objects.create(user=self.admin)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {self.admin_token.key}")
        self.member = UserFactory(username="member", email="member@example.org")
        self.member.set_password(OLD_PASSWORD)
        self.member.save()
        self.member_token = Token.objects.create(user=self.member)

    def _url(self, user):
        return f"/api/v1/auth/management/users/{user.pk}/"

    def _profile_status(self, key):
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Token {key}")
        return client.get("/api/v1/auth/profile").status_code

    def _login(self, username, password):
        return APIClient().post("/api/v1/auth/token/login", {"username": username, "password": password}, format="json")


class TokenRevocationTests(UserManagementAPITestCase):
    def test_password_reset_signs_the_user_out(self):
        response = self.client.patch(self._url(self.member), {"password": NEW_PASSWORD}, format="json")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(self._profile_status(self.member_token.key), status.HTTP_401_UNAUTHORIZED)
        login = self._login("member", NEW_PASSWORD)
        self.assertEqual(login.status_code, status.HTTP_200_OK)
        self.assertNotEqual(login.data["auth_token"], self.member_token.key)
        self.assertEqual(self._profile_status(login.data["auth_token"]), status.HTTP_200_OK)

    def test_password_reset_through_put_signs_the_user_out(self):
        response = self.client.put(
            self._url(self.member), {"username": "member", "password": NEW_PASSWORD}, format="json"
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(self._profile_status(self.member_token.key), status.HTTP_401_UNAUTHORIZED)

    def test_deactivation_revokes_the_token_for_good(self):
        response = self.client.patch(self._url(self.member), {"is_active": False}, format="json")
        self.assertEqual(response.status_code, status.HTTP_200_OK)

        response = self.client.patch(self._url(self.member), {"is_active": True}, format="json")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(self._profile_status(self.member_token.key), status.HTTP_401_UNAUTHORIZED)
        self.assertFalse(Token.objects.filter(user=self.member).exists())

    def test_reactivating_an_already_inactive_account_revokes_its_old_token(self):
        User.objects.filter(pk=self.member.pk).update(is_active=False)

        response = self.client.patch(self._url(self.member), {"is_active": True}, format="json")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(self._profile_status(self.member_token.key), status.HTTP_401_UNAUTHORIZED)
        self.assertFalse(Token.objects.filter(user=self.member).exists())

    def test_name_edit_does_not_overwrite_a_concurrent_password_change(self):
        # Simulate another writer changing the password between get_object() and save().
        def write_concurrent_password(sender, instance, **kwargs):
            if instance.pk == self.member.pk:
                User.objects.filter(pk=instance.pk).update(password=make_password(NEW_PASSWORD))

        uid = "test_name_edit_concurrent_password_change"
        pre_save.connect(write_concurrent_password, sender=User, dispatch_uid=uid)
        self.addCleanup(pre_save.disconnect, sender=User, dispatch_uid=uid)

        response = self.client.patch(self._url(self.member), {"first_name": "Harriet"}, format="json")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.member.refresh_from_db()
        self.assertEqual(self.member.first_name, "Harriet")
        self.assertTrue(self.member.check_password(NEW_PASSWORD))

    def test_deactivation_through_put_revokes_the_token(self):
        response = self.client.put(self._url(self.member), {"username": "member", "is_active": False}, format="json")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertFalse(Token.objects.filter(user=self.member).exists())

    def test_other_edits_keep_the_token(self):
        edits = [
            ("patch", {"first_name": "Harriet", "email": "harriet@example.org"}),
            ("patch", {"password": ""}),
            ("patch", {"is_active": True}),
            ("put", {"username": "member", "last_name": "Vane"}),
            ("put", {"username": "member", "is_active": True, "password": ""}),
        ]
        for method, payload in edits:
            with self.subTest(method=method, payload=payload):
                response = getattr(self.client, method)(self._url(self.member), payload, format="json")

                self.assertEqual(response.status_code, status.HTTP_200_OK)
                self.assertEqual(self._profile_status(self.member_token.key), status.HTTP_200_OK)

    def test_superuser_resetting_their_own_password_is_signed_out(self):
        response = self.client.patch(self._url(self.admin), {"password": NEW_PASSWORD}, format="json")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(self.client.get("/api/v1/auth/management/users/").status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertEqual(self._login("admin", NEW_PASSWORD).status_code, status.HTTP_200_OK)


class PasswordValidationTests(UserManagementAPITestCase):
    def _create(self, payload):
        return self.client.post("/api/v1/auth/management/users/", payload, format="json")

    def test_weak_passwords_are_rejected_on_create(self):
        cases = [({"username": "newcomer", "password": password}, message) for password, message in WEAK_PASSWORDS]
        cases += [
            ({"username": "quentinblake", "password": "quentinblake7"}, "The password is too similar to the username."),
            (
                {"username": "newcomer", "email": "mortimer.wilberforce@example.org", "password": "wilberforce42"},
                "The password is too similar to the email address.",
            ),
        ]
        for payload, message in cases:
            with self.subTest(password=payload["password"]):
                response = self._create(payload)

                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
                self.assertEqual(response.data["password"], [message])
                self.assertFalse(User.objects.filter(username=payload["username"]).exists())

    def test_weak_passwords_are_rejected_on_update_and_change_nothing(self):
        cases = [({"password": password}, message) for password, message in WEAK_PASSWORDS]
        cases += [
            ({"password": "member99"}, "The password is too similar to the username."),
            ({"username": "quentinblake", "password": "quentinblake7"}, "The password is too similar to the username."),
            (
                {"email": "mortimer.wilberforce@example.org", "password": "wilberforce42"},
                "The password is too similar to the email address.",
            ),
        ]
        for payload, message in cases:
            with self.subTest(password=payload["password"]):
                response = self.client.patch(self._url(self.member), payload, format="json")

                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
                self.assertEqual(response.data["password"], [message])
                self.member.refresh_from_db()
                self.assertEqual(self.member.username, "member")
                self.assertEqual(self.member.email, "member@example.org")
                self.assertTrue(self.member.check_password(OLD_PASSWORD))
                self.assertEqual(self._profile_status(self.member_token.key), status.HTTP_200_OK)

    def test_a_strong_password_is_accepted(self):
        response = self._create({"username": "newcomer", "password": NEW_PASSWORD})

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertNotIn("password", response.data)
        self.assertTrue(User.objects.get(username="newcomer").check_password(NEW_PASSWORD))

        response = self.client.patch(self._url(self.member), {"password": NEW_PASSWORD}, format="json")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.member.refresh_from_db()
        self.assertTrue(self.member.check_password(NEW_PASSWORD))

    def test_a_blank_or_missing_password_on_create_gives_an_unusable_password(self):
        for index, extra in enumerate([{}, {"password": ""}, {"password": "   "}]):
            with self.subTest(extra=extra):
                response = self._create({"username": f"newcomer{index}", **extra})

                self.assertEqual(response.status_code, status.HTTP_201_CREATED)
                self.assertFalse(User.objects.get(username=f"newcomer{index}").has_usable_password())

    def test_a_blank_or_missing_password_on_update_keeps_the_password_and_token(self):
        for payload in [{"first_name": "Harriet"}, {"password": ""}, {"password": "   "}]:
            with self.subTest(payload=payload):
                response = self.client.patch(self._url(self.member), payload, format="json")

                self.assertEqual(response.status_code, status.HTTP_200_OK)
                self.member.refresh_from_db()
                self.assertTrue(self.member.check_password(OLD_PASSWORD))
                self.assertEqual(self._profile_status(self.member_token.key), status.HTTP_200_OK)


class FreshInstallTests(APITestCase):
    def test_a_fresh_install_has_no_accounts(self):
        # The migrations built this database, as they build a new site's.
        self.assertFalse(User.objects.exists())
