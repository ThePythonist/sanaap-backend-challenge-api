from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient


class LoginTests(TestCase):
    def setUp(self):
        cache.clear()
        get_user_model().objects.create_user(username="login-user", password="Strong-password-872!")

    def test_repeated_failed_logins_are_throttled(self):
        client = APIClient()
        for _ in range(10):
            response = client.post(
                "/api/v1/auth/login/", {"username": "login-user", "password": "wrong"}, format="json",
            )
            self.assertEqual(response.status_code, 401)
        response = client.post(
            "/api/v1/auth/login/", {"username": "login-user", "password": "wrong"}, format="json",
        )
        self.assertEqual(response.status_code, 429)

    def test_logout_endpoint_is_not_exposed(self):
        self.assertEqual(APIClient().post("/api/v1/auth/logout/", {}, format="json").status_code, 404)
