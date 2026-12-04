import os
from unittest import skipUnless

from asgiref.sync import sync_to_async
from channels.layers import get_channel_layer
from django.contrib.auth import get_user_model
from django.test import TransactionTestCase, override_settings, tag
from rest_framework_simplejwt.tokens import AccessToken
from notifications.services import publish_document_event
from notifications.tests.helpers import authenticate_connection, notification_connection


@tag("redis_integration")
@skipUnless(os.environ.get("RUN_REDIS_INTEGRATION_TESTS") == "1", "Real Redis tests are opt-in.")
@override_settings(CHANNEL_LAYERS={
    "default": {
        "BACKEND": "channels_redis.core.RedisChannelLayer",
        "CONFIG": {
            "hosts": [os.environ.get("CHANNEL_REDIS_URL", "redis://redis:6379/2")],
            "prefix": f"sanaap_integration_{os.getpid()}",
        },
    },
})
class RedisChannelLayerIntegrationTests(TransactionTestCase):
    def setUp(self):
        user = get_user_model().objects.create_user(username="redis-notifications")
        self.token = str(AccessToken.for_user(user))

    async def test_publisher_delivers_through_configured_redis_layer(self):
        layer = get_channel_layer()
        self.assertEqual(layer.__class__.__module__, "channels_redis.core")
        connections = [notification_connection(), notification_connection()]
        try:
            for connection in connections:
                await authenticate_connection(connection, self.token)
            await sync_to_async(publish_document_event)("document.created", 91)
            for connection in connections:
                event = await connection.receive_json_from(timeout=3)
                self.assertEqual(event["document_id"], 91)
                self.assertEqual(event["event"], "document.created")
        finally:
            for connection in connections:
                await connection.disconnect()
            await layer.close_pools()
