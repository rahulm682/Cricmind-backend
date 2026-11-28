from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.cache import cache
from django.urls import reverse
from rest_framework.test import APITestCase
from rest_framework.throttling import SimpleRateThrottle

from cricket.models import UserProfile

GOOD_PASSWORD = "Str0ng-Pass-123!"


class RegisterTests(APITestCase):
    def setUp(self):
        cache.clear()
        self.url = reverse("register")

    def payload(self, **overrides):
        data = {"email": "Fan@Example.com", "password": GOOD_PASSWORD, "first_name": "Asha", "last_name": "K"}
        data.update(overrides)
        return data

    def test_success_normalises_email_and_creates_profile(self):
        response = self.client.post(self.url, self.payload(favorite_team="CSK"), format="json")
        self.assertEqual(response.status_code, 201)
        user = User.objects.get(username="fan@example.com")
        self.assertEqual(UserProfile.objects.get(user=user).favorite_team, "CSK")

    def test_weak_password_is_rejected(self):
        response = self.client.post(self.url, self.payload(password="12345678"), format="json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("password", response.data["fields"])
        self.assertTrue(response.data["error"])
        self.assertFalse(User.objects.exists())

    def test_invalid_email_is_rejected(self):
        response = self.client.post(self.url, self.payload(email="not-an-email"), format="json")
        self.assertEqual(response.status_code, 400)

    def test_duplicate_email_is_case_insensitive(self):
        self.assertEqual(self.client.post(self.url, self.payload(), format="json").status_code, 201)
        again = self.client.post(self.url, self.payload(email="FAN@example.com"), format="json")
        self.assertEqual(again.status_code, 400)
        self.assertEqual(User.objects.count(), 1)

    def test_registration_is_throttled_per_ip(self):
        with patch.dict(SimpleRateThrottle.THROTTLE_RATES, {"register": "2/min"}):
            for i in range(2):
                self.client.post(self.url, self.payload(email=f"u{i}@example.com"), format="json")
            response = self.client.post(self.url, self.payload(email="u9@example.com"), format="json")
        self.assertEqual(response.status_code, 429)
        self.assertIn("retry_after", response.data)


class TokenTests(APITestCase):
    def setUp(self):
        cache.clear()
        User.objects.create_user("a@example.com", "a@example.com", GOOD_PASSWORD)

    def login(self):
        return self.client.post(
            reverse("token_obtain_pair"), {"username": "a@example.com", "password": GOOD_PASSWORD}, format="json"
        )

    def test_logout_blacklists_the_refresh_token(self):
        tokens = self.login().data
        logout = self.client.post(reverse("logout"), {"refresh": tokens["refresh"]}, format="json")
        self.assertEqual(logout.status_code, 205)
        reuse = self.client.post(reverse("token_refresh"), {"refresh": tokens["refresh"]}, format="json")
        self.assertEqual(reuse.status_code, 401)

    def test_refresh_rotates_and_old_token_dies(self):
        tokens = self.login().data
        first = self.client.post(reverse("token_refresh"), {"refresh": tokens["refresh"]}, format="json")
        self.assertEqual(first.status_code, 200)
        self.assertIn("refresh", first.data)
        replay = self.client.post(reverse("token_refresh"), {"refresh": tokens["refresh"]}, format="json")
        self.assertEqual(replay.status_code, 401)

    def test_bad_logout_token_is_400(self):
        response = self.client.post(reverse("logout"), {"refresh": "garbage"}, format="json")
        self.assertEqual(response.status_code, 400)

    def test_delete_account_requires_correct_password(self):
        user = User.objects.get(username="a@example.com")
        self.client.force_authenticate(user)
        wrong = self.client.delete(reverse("me"), {"password": "nope"}, format="json")
        self.assertEqual(wrong.status_code, 403)
        ok = self.client.delete(reverse("me"), {"password": GOOD_PASSWORD}, format="json")
        self.assertEqual(ok.status_code, 204)
        self.assertFalse(User.objects.filter(pk=user.pk).exists())
