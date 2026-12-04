from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.db import close_old_connections
from django.test import TestCase, TransactionTestCase, skipUnlessDBFeature
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from users.permissions import ADMIN, EDITOR, VIEWER
from users.services import assign_user_role


class RoleAssignmentApiTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.admin = get_user_model().objects.create_superuser(username="root", password="Strong-password-872!")
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {AccessToken.for_user(self.admin)}")
        self.target = get_user_model().objects.create_user(username="target")
        self.target.groups.add(Group.objects.get(name=EDITOR), Group.objects.create(name="support"))

    def test_role_change_replaces_only_dms_membership(self):
        response = self.client.put(f"/api/v1/users/role/?user_id={self.target.pk}", {"role": VIEWER}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["role"], VIEWER)
        self.assertEqual(set(self.target.groups.values_list("name", flat=True)), {VIEWER, "support"})

    def test_self_change_and_superuser_target_are_rejected(self):
        response = self.client.put(f"/api/v1/users/role/?user_id={self.admin.pk}", {"role": VIEWER}, format="json")
        self.assertEqual(response.status_code, 403)
        self.target.is_superuser = True
        self.target.save(update_fields=("is_superuser",))
        response = self.client.put(f"/api/v1/users/role/?user_id={self.target.pk}", {"role": VIEWER}, format="json")
        self.assertEqual(response.status_code, 403)

    def test_assignment_service_preserves_existing_role_when_group_write_fails(self):
        target = get_user_model().objects.create_user(username="rollback-target")
        target.groups.add(Group.objects.get(name=EDITOR))
        with patch("users.services.Group.objects.get_or_create", side_effect=RuntimeError("membership write failed")):
            with self.assertRaises(RuntimeError):
                assign_user_role(actor=self.admin, user_id=target.pk, role=VIEWER)
        self.assertEqual(list(target.groups.values_list("name", flat=True)), [EDITOR])

    def test_role_change_is_immediately_visible_with_existing_jwt(self):
        editor = get_user_model().objects.create_user(username="editor")
        editor.groups.add(Group.objects.get(name=EDITOR))
        token = str(AccessToken.for_user(editor))
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        self.assertEqual(client.get("/api/v1/users/me/").data["role"], EDITOR)
        self.client.put(f"/api/v1/users/role/?user_id={editor.pk}", {"role": VIEWER}, format="json")
        self.assertEqual(client.get("/api/v1/users/me/").data["role"], VIEWER)

    def test_missing_target_and_required_query_parameter(self):
        self.assertEqual(self.client.put("/api/v1/users/role/", {"role": VIEWER}, format="json").status_code, 400)
        self.assertEqual(self.client.put("/api/v1/users/role/?user_id=99999", {"role": VIEWER}, format="json").status_code, 404)

    def test_role_assignment_rejects_unknown_query_parameters(self):
        response = self.client.put(
            f"/api/v1/users/role/?user_id={self.target.pk}&role=owner",
            {"role": VIEWER},
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("role", response.data)


class RoleAssignmentConcurrencyTests(TransactionTestCase):
    @skipUnlessDBFeature("has_select_for_update")
    def test_competing_role_assignments_leave_one_dms_role(self):
        admin = get_user_model().objects.create_superuser(username="concurrency-root", password="Strong-password-872!")
        target = get_user_model().objects.create_user(username="concurrency-target")
        barrier = Barrier(2)

        def assign(role):
            close_old_connections()
            try:
                actor = get_user_model().objects.get(pk=admin.pk)
                barrier.wait(timeout=5)
                assign_user_role(actor=actor, user_id=target.pk, role=role)
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [executor.submit(assign, role) for role in (EDITOR, VIEWER)]
            for future in futures:
                future.result(timeout=10)

        target.refresh_from_db()
        roles = set(target.groups.filter(name__in=(ADMIN, EDITOR, VIEWER)).values_list("name", flat=True))
        self.assertEqual(len(roles), 1)
        self.assertIn(roles.pop(), (EDITOR, VIEWER))
