from datetime import timedelta

from channels.db import database_sync_to_async
from django.contrib.auth import get_user_model
from django.test import TransactionTestCase, override_settings
from rest_framework_simplejwt.tokens import AccessToken, RefreshToken
from notifications.tests.helpers import (
    IN_MEMORY_CHANNEL_LAYERS,
    authenticate_connection,
    notification_connection,
)


@override_settings(CHANNEL_LAYERS=IN_MEMORY_CHANNEL_LAYERS)
class WebSocketAuthenticationTests(TransactionTestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="notification-user")
        self.token = str(AccessToken.for_user(self.user))

    async def test_valid_access_token_authenticates(self):
        connection = notification_connection()
        try:
            self.assertEqual(
                await authenticate_connection(connection, self.token),
                {"type": "authenticated"},
            )
        finally:
            await connection.disconnect()

    async def test_invalid_expired_and_refresh_tokens_are_rejected(self):
        expired = AccessToken.for_user(self.user)
        expired.set_exp(lifetime=timedelta(seconds=-1))
        forged = self.token.rsplit(".", 1)[0] + ".invalid"
        for token in ("invalid", forged, str(expired), str(RefreshToken.for_user(self.user))):
            with self.subTest(token_type=token[:7]):
                connection = notification_connection()
                try:
                    await connection.connect()
                    await connection.send_json_to({"type": "authenticate", "access_token": token})
                    self.assertEqual(
                        await connection.receive_output(),
                        {"type": "websocket.close", "code": 4401},
                    )
                finally:
                    await connection.disconnect()

    async def test_inactive_and_deleted_users_are_rejected(self):
        await database_sync_to_async(
            get_user_model().objects.filter(pk=self.user.pk).update
        )(is_active=False)
        for deleted in (False, True):
            if deleted:
                await database_sync_to_async(self.user.delete)()
            connection = notification_connection()
            try:
                await connection.connect()
                await connection.send_json_to({"type": "authenticate", "access_token": self.token})
                self.assertEqual((await connection.receive_output())["code"], 4401)
            finally:
                await connection.disconnect()

    @override_settings(WEBSOCKET_AUTH_TIMEOUT=0.05)
    async def test_missing_authentication_times_out(self):
        connection = notification_connection()
        try:
            await connection.connect()
            self.assertEqual((await connection.receive_output())["code"], 4408)
        finally:
            await connection.disconnect()

    async def test_untrusted_and_missing_origins_are_rejected(self):
        for origin in ("https://untrusted.example.com", None):
            connection = notification_connection(origin)
            try:
                connected, _ = await connection.connect()
                self.assertFalse(connected)
            finally:
                await connection.disconnect()

    async def test_malformed_and_non_authentication_messages_are_rejected(self):
        for message in (
            "not-json", "[]", '{"type":"broadcast"}',
            '{"type":"authenticate","access_token":null}',
        ):
            connection = notification_connection()
            try:
                await connection.connect()
                await connection.send_to(text_data=message)
                self.assertEqual((await connection.receive_output())["code"], 4400)
            finally:
                await connection.disconnect()

    async def test_binary_messages_are_rejected(self):
        connection = notification_connection()
        try:
            await connection.connect()
            await connection.send_to(bytes_data=b"authenticate")
            self.assertEqual((await connection.receive_output())["code"], 4400)
        finally:
            await connection.disconnect()

    async def test_oversized_authentication_is_rejected(self):
        connection = notification_connection()
        try:
            await connection.connect()
            await connection.send_to(text_data="x" * 4097)
            self.assertEqual((await connection.receive_output())["code"], 1009)
        finally:
            await connection.disconnect()

    async def test_connection_closes_when_access_token_expires(self):
        token = AccessToken.for_user(self.user)
        token.set_exp(lifetime=timedelta(seconds=2))
        connection = notification_connection()
        try:
            await authenticate_connection(connection, str(token))
            self.assertEqual((await connection.receive_output(timeout=3))["code"], 4401)
        finally:
            await connection.disconnect()
