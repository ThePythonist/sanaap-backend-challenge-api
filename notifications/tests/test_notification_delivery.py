from asgiref.sync import sync_to_async
from channels.layers import get_channel_layer
from django.contrib.auth import get_user_model
from django.test import TransactionTestCase, override_settings
from rest_framework_simplejwt.tokens import AccessToken
from notifications.services import DOCUMENT_NOTIFICATIONS_GROUP, publish_document_event
from notifications.tests.helpers import (
    IN_MEMORY_CHANNEL_LAYERS,
    authenticate_connection,
    notification_connection,
)


@override_settings(CHANNEL_LAYERS=IN_MEMORY_CHANNEL_LAYERS)
class NotificationDeliveryTests(TransactionTestCase):
    def setUp(self):
        self.tokens = [
            str(AccessToken.for_user(get_user_model().objects.create_user(username=name)))
            for name in ("first", "second")
        ]

    async def test_document_events_reach_all_authenticated_users_only(self):
        connections = [notification_connection() for _ in range(3)]
        try:
            for connection, token in zip(connections, self.tokens):
                await authenticate_connection(connection, token)
            await connections[2].connect()
            for event in ("document.created", "document.updated"):
                await sync_to_async(publish_document_event)(event, 42)
                first = await connections[0].receive_json_from()
                second = await connections[1].receive_json_from()
                self.assertEqual(first, second)
                self.assertEqual(first["event"], event)
                self.assertEqual(first["document_id"], 42)
                self.assertIn("occurred_at", first)
                self.assertTrue(await connections[2].receive_nothing(timeout=0.05))
        finally:
            for connection in connections:
                await connection.disconnect()
        self.assertNotIn(DOCUMENT_NOTIFICATIONS_GROUP, get_channel_layer().groups)

    async def test_authenticated_clients_cannot_publish_events(self):
        connection = notification_connection()
        try:
            await authenticate_connection(connection, self.tokens[0])
            await connection.send_json_to({"event": "document.created", "document_id": 42})
            self.assertEqual((await connection.receive_output())["code"], 4400)
        finally:
            await connection.disconnect()

    def test_publisher_rejects_unsupported_events(self):
        with self.assertRaises(ValueError):
            publish_document_event("document.deleted", 42)
