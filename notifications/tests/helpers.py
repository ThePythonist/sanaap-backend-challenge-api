from channels.routing import URLRouter
from channels.security.websocket import OriginValidator
from channels.testing import WebsocketCommunicator
from notifications.routing import websocket_urlpatterns


IN_MEMORY_CHANNEL_LAYERS = {
    "default": {"BACKEND": "channels.layers.InMemoryChannelLayer"},
}
TEST_ORIGIN = "https://frontend.example.com"


def notification_connection(origin=TEST_ORIGIN):
    application = OriginValidator(URLRouter(websocket_urlpatterns), [TEST_ORIGIN])
    return WebsocketCommunicator(
        application,
        "/ws/notifications/",
        headers=[(b"origin", origin.encode())] if origin else [],
    )


async def authenticate_connection(connection, token):
    connected, _ = await connection.connect()
    assert connected
    await connection.send_json_to({"type": "authenticate", "access_token": token})
    return await connection.receive_json_from()
