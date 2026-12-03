from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase

from users.permissions import ADMIN, EDITOR, VIEWER, get_effective_role, is_admin


class RoleResolutionTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="role-user", password="Strong-password-872!")

    def test_single_dms_role_resolves_and_unrelated_groups_are_ignored(self):
        self.user.groups.add(Group.objects.get(name=EDITOR), Group.objects.create(name="support"))
        self.assertEqual(get_effective_role(self.user), EDITOR)
        self.assertFalse(is_admin(self.user))

    def test_missing_and_conflicting_roles_fail_closed(self):
        self.assertIsNone(get_effective_role(self.user))
        self.user.groups.add(Group.objects.get(name=ADMIN), Group.objects.get(name=VIEWER))
        self.assertIsNone(get_effective_role(self.user))
        self.assertFalse(is_admin(self.user))

    def test_superuser_is_admin_and_staff_alone_is_not(self):
        self.user.is_staff = True
        self.user.save(update_fields=("is_staff",))
        self.assertFalse(is_admin(self.user))
        self.user.is_superuser = True
        self.user.save(update_fields=("is_superuser",))
        self.assertEqual(get_effective_role(self.user), ADMIN)
        self.assertTrue(is_admin(self.user))
