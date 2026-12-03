from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest import skipIf
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import IntegrityError, close_old_connections, connection
from django.test import TestCase, TransactionTestCase
from rest_framework.exceptions import ValidationError

from users.permissions import EDITOR
from users.services import create_user


class UserCreationTransactionTests(TestCase):
    def test_group_creation_failure_rolls_back_account_creation(self):
        with patch("users.services.Group.objects.get_or_create", side_effect=RuntimeError("group write failed")):
            with self.assertRaises(RuntimeError):
                create_user(
                    username="rolled-back-user",
                    password="Complex-password-872!",
                    role=EDITOR,
                )

        self.assertFalse(get_user_model().objects.filter(username="rolled-back-user").exists())

    def test_unrelated_integrity_errors_are_not_reported_as_username_conflicts(self):
        with patch("users.services.User.objects.create_user", side_effect=IntegrityError("unrelated constraint")):
            with self.assertRaises(IntegrityError):
                create_user(
                    username="unrelated-error-user",
                    password="Complex-password-872!",
                    role=EDITOR,
                )


class UserCreationConcurrencyTests(TransactionTestCase):
    @skipIf(connection.vendor != "postgresql", "Concurrent uniqueness check requires PostgreSQL.")
    def test_concurrent_duplicate_creations_return_one_validation_error(self):
        barrier = Barrier(2)

        def create_duplicate():
            close_old_connections()
            try:
                barrier.wait(timeout=5)
                create_user(
                    username="concurrent-user",
                    password="Complex-password-872!",
                    role=EDITOR,
                )
                return "created"
            except ValidationError as exc:
                self.assertIn("username", exc.detail)
                return "duplicate"
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(lambda _: create_duplicate(), range(2)))

        self.assertCountEqual(results, ["created", "duplicate"])
        self.assertEqual(get_user_model().objects.filter(username="concurrent-user").count(), 1)
