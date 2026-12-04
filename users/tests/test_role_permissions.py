from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.cache import cache
from django.test import TestCase

from users.permissions import ADMIN, EDITOR, VIEWER, get_effective_role


class RoleResolutionTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = get_user_model().objects.create_user(username="role-user", password="Strong-password-872!")

    def test_single_dms_role_resolves_and_unrelated_groups_are_ignored(self):
        self.user.groups.add(Group.objects.get(name=EDITOR), Group.objects.create(name="support"))
        self.assertEqual(get_effective_role(self.user), EDITOR)

    def test_missing_and_conflicting_roles_fail_closed(self):
        self.assertIsNone(get_effective_role(self.user))
        self.user.groups.add(Group.objects.get(name=ADMIN), Group.objects.get(name=VIEWER))
        self.assertIsNone(get_effective_role(self.user))

    def test_superuser_is_admin_and_staff_alone_is_not(self):
        self.user.is_staff = True
        self.user.save(update_fields=("is_staff",))
        self.assertIsNone(get_effective_role(self.user))
        self.user.is_superuser = True
        self.user.save(update_fields=("is_superuser",))
        self.assertEqual(get_effective_role(self.user), ADMIN)

    def test_role_is_served_from_cache_after_the_first_lookup(self):
        self.user.groups.add(Group.objects.get(name=EDITOR))
        self.assertEqual(get_effective_role(self.user), EDITOR)
        with self.assertNumQueries(0):
            self.assertEqual(get_effective_role(self.user), EDITOR)

    def test_role_change_invalidates_the_cached_role(self):
        self.user.groups.add(Group.objects.get(name=EDITOR))
        self.assertEqual(get_effective_role(self.user), EDITOR)
        self.user.groups.set([Group.objects.get(name=VIEWER)])
        self.assertEqual(get_effective_role(self.user), VIEWER)

    def test_cache_failure_falls_back_to_the_database(self):
        self.user.groups.add(Group.objects.get(name=EDITOR))
        with patch("users.permissions.cache.get", side_effect=OSError("cache unavailable")), \
             patch("users.permissions.cache.set", side_effect=OSError("cache unavailable")):
            self.assertEqual(get_effective_role(self.user), EDITOR)
