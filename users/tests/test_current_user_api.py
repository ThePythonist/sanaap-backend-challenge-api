from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from users.permissions import ADMIN, EDITOR


class CurrentUserApiTests(TestCase):
    def test_user_without_role_or_profile_can_retrieve_safe_account(self):
        user = get_user_model().objects.create_user(username="plain", email="plain@example.com")
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {AccessToken.for_user(user)}")
        response = client.get("/api/v1/users/me/")
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.data["role"])
        self.assertEqual(response.data["email"], "plain@example.com")
        self.assertNotIn("password", response.data)

    def test_superuser_and_role_member_get_effective_role(self):
        for user, role in (
            (get_user_model().objects.create_superuser(username="admin", password="Strong-password-872!"), ADMIN),
            (get_user_model().objects.create_user(username="editor"), EDITOR),
        ):
            if role == EDITOR:
                user.groups.add(Group.objects.get(name=EDITOR))
            client = APIClient()
            client.credentials(HTTP_AUTHORIZATION=f"Bearer {AccessToken.for_user(user)}")
            self.assertEqual(client.get("/api/v1/users/me/").data["role"], role)
