import asyncio
import json
import time
from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncWebsocketConsumer
from django.conf import settings
from rest_framework.exceptions import AuthenticationFailed
from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.exceptions import TokenError
from notifications.services import DOCUMENT_NOTIFICATIONS_GROUP


class NotificationConsumer(AsyncWebsocketConsumer):
    max_message_bytes = 4096

    async def connect(self):
        self.authenticated = False
        self.expires_at = None
        self.timer = None
        self.auth_deadline = time.monotonic() + settings.WEBSOCKET_AUTH_TIMEOUT
        await self.accept()
        self.timer = asyncio.create_task(
            self.close_after(settings.WEBSOCKET_AUTH_TIMEOUT, 4408)
        )

    async def close_after(self, seconds, code):
        await asyncio.sleep(seconds)
        await self.close(code=code)

    @database_sync_to_async
    def authenticate(self, raw_token):
        authentication = JWTAuthentication()
        token = authentication.get_validated_token(raw_token)
        user = authentication.get_user(token)
        return user, token["exp"]

    async def receive(self, text_data=None, bytes_data=None):
        if bytes_data is not None or text_data is None:
            await self.close(code=4400)
            return
        if len(text_data.encode("utf-8")) > self.max_message_bytes:
            await self.close(code=1009)
            return
        if self.authenticated:
            await self.close(code=4400)
            return

        try:
            message = json.loads(text_data)
        except ValueError:
            await self.close(code=4400)
            return
        if (
                not isinstance(message, dict)
                or message.get("type") != "authenticate"
                or not isinstance(message.get("access_token"), str)
        ):
            await self.close(code=4400)
            return

        try:
            user, expires_at = await self.authenticate(message["access_token"])
        except (AuthenticationFailed, TokenError):
            await self.close(code=4401)
            return

        if time.monotonic() >= self.auth_deadline:
            await self.close(code=4408)
            return
        if expires_at <= time.time():
            await self.close(code=4401)
            return
        self.scope["user"] = user
        self.expires_at = expires_at
        await self.channel_layer.group_add(DOCUMENT_NOTIFICATIONS_GROUP, self.channel_name)
        self.authenticated = True
        if time.monotonic() >= self.auth_deadline or expires_at <= time.time():
            await self.close(code=4401)
            return
        self.timer.cancel()
        await asyncio.gather(self.timer, return_exceptions=True)
        self.timer = asyncio.create_task(self.close_after(expires_at - time.time(), 4401))
        await self.send(text_data=json.dumps({"type": "authenticated"}))

    async def document_notification(self, event):
        if not self.authenticated:
            return
        if self.expires_at <= time.time():
            await self.close(code=4401)
            return
        await self.send(text_data=json.dumps(event["payload"]))

    async def disconnect(self, close_code):
        if self.timer is not None:
            self.timer.cancel()
            await asyncio.gather(self.timer, return_exceptions=True)
        if self.authenticated:
            await self.channel_layer.group_discard(
                DOCUMENT_NOTIFICATIONS_GROUP, self.channel_name
            )
