from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase
from drf_spectacular.generators import SchemaGenerator
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from users.permissions import ADMIN, EDITOR, VIEWER


class UserManagementApiTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.admin = get_user_model().objects.create_superuser(username="root", password="Strong-password-872!")
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {AccessToken.for_user(self.admin)}")

    def test_create_user_hashes_password_and_returns_safe_fields(self):
        response = self.client.post("/api/v1/users/", {
            "username": "new-editor", "password": "Complex-password-872!", "role": EDITOR,
            "email": "editor@example.com", "first_name": "Editor",
        }, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["role"], EDITOR)
        self.assertNotIn("password", response.data)
        user = get_user_model().objects.get(username="new-editor")
        self.assertTrue(user.check_password("Complex-password-872!"))
        self.assertEqual(list(user.groups.values_list("name", flat=True)), [EDITOR])
        self.assertEqual(response.data["last_name"], "")

    def test_model_and_password_validation_reject_invalid_fields(self):
        valid = {"username": "valid-name", "password": "Complex-password-872!", "role": VIEWER}
        invalid_fields = (
            ("username", "name with spaces"),
            ("email", "not-an-email"),
            ("email", f"{'a' * 250}@example.com"),
            ("role", "owner"),
        )
        for field, value in invalid_fields:
            payload = {**valid, field: value}
            response = self.client.post("/api/v1/users/", payload, format="json")
            self.assertEqual(response.status_code, 400, response.data)
            self.assertIn(field, response.data)

        response = self.client.post(
            "/api/v1/users/",
            {**valid, "username": "weak-password-user", "password": "short"},
            format="json",
        )
        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn("password", response.data)

    def test_normalized_duplicate_username_returns_validation_error(self):
        response = self.client.post(
            "/api/v1/users/",
            {"username": "ｒｏｏｔ", "password": "Complex-password-872!", "role": VIEWER},
            format="json",
        )
        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn("username", response.data)

    def test_normalization_expansion_beyond_model_limit_returns_validation_error(self):
        username = "ﬃ" * 60
        response = self.client.post(
            "/api/v1/users/",
            {"username": username, "password": "Complex-password-872!", "role": VIEWER},
            format="json",
        )

        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn("username", response.data)
        self.assertFalse(get_user_model().objects.filter(username="ffi" * 60).exists())

    def test_extra_privileged_fields_are_rejected(self):
        response = self.client.post("/api/v1/users/", {
            "username": "unsafe", "password": "Complex-password-872!", "role": VIEWER,
            "is_staff": True, "is_superuser": True, "groups": [], "user_permissions": [],
        }, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertFalse(get_user_model().objects.filter(username="unsafe").exists())

    def test_list_is_paginated_and_detail_is_selected_by_query_parameter(self):
        user = get_user_model().objects.create_user(username="listed")
        user.groups.add(Group.objects.get(name=VIEWER))
        listing = self.client.get("/api/v1/users/")
        self.assertEqual(listing.status_code, 200)
        self.assertEqual(listing.data["count"], 2)
        detail = self.client.get(f"/api/v1/users/?user_id={user.pk}")
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.data["role"], VIEWER)
        self.assertEqual(self.client.get("/api/v1/users/?user_id=nope").status_code, 400)
        self.assertEqual(self.client.get("/api/v1/users/?user_id=99999").status_code, 404)

    def test_listing_accepts_pagination_and_generated_next_link(self):
        for index in range(10):
            get_user_model().objects.create_user(username=f"page-user-{index}")

        response = self.client.get("/api/v1/users/?page=2&page_size=5")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["current_page"], 2)
        self.assertEqual(len(response.data["results"]), 5)
        self.assertIn("page=3", response.data["next"])

    def test_user_listing_uses_prefetched_groups_for_role_serialization(self):
        editor = get_user_model().objects.create_user(username="query-editor")
        editor.groups.add(Group.objects.get(name=EDITOR))
        self.client.force_authenticate(self.admin)

        with self.assertNumQueries(3):
            response = self.client.get("/api/v1/users/")

        self.assertEqual(response.status_code, 200)
        editor_data = next(user for user in response.data["results"] if user["username"] == "query-editor")
        self.assertEqual(editor_data["role"], EDITOR)

    def test_get_schema_documents_both_shapes_and_pagination_parameters(self):
        schema = SchemaGenerator().get_schema(request=None, public=True)
        operation = schema["paths"]["/api/v1/users/"]["get"]
        parameter_names = {parameter["name"] for parameter in operation["parameters"]}
        response_schema = operation["responses"]["200"]["content"]["application/json"]["schema"]
        if "$ref" in response_schema:
            component_name = response_schema["$ref"].rsplit("/", 1)[-1]
            response_schema = schema["components"]["schemas"][component_name]

        self.assertTrue({"user_id", "page", "page_size"}.issubset(parameter_names))
        self.assertIn("oneOf", response_schema)

    def test_management_access_ignores_staff_flag_and_requires_one_admin_role(self):
        self.client.force_authenticate(user=self.admin)
        self.admin.is_superuser = False
        self.admin.is_staff = True
        self.admin.save(update_fields=("is_superuser", "is_staff"))
        self.assertEqual(self.client.get("/api/v1/users/").status_code, 403)
        self.admin.groups.add(Group.objects.get(name=ADMIN))
        self.assertEqual(self.client.get("/api/v1/users/").status_code, 200)

    def test_non_admin_cannot_manage_users_and_anonymous_is_unauthenticated(self):
        editor = get_user_model().objects.create_user(username="not-admin", password="Strong-password-872!")
        editor.groups.add(Group.objects.get(name=EDITOR))
        client = APIClient()
        client.force_authenticate(editor)
        self.assertEqual(client.get("/api/v1/users/").status_code, 403)
        self.assertEqual(client.post("/api/v1/users/", {}, format="json").status_code, 403)
        self.assertEqual(client.put("/api/v1/users/role/?user_id=1", {}, format="json").status_code, 403)
        client.force_authenticate(None)
        self.assertEqual(client.get("/api/v1/users/").status_code, 401)

        viewer = get_user_model().objects.create_user(username="not-admin-viewer")
        viewer.groups.add(Group.objects.get(name=VIEWER))
        client.force_authenticate(viewer)
        self.assertEqual(client.get("/api/v1/users/").status_code, 403)
