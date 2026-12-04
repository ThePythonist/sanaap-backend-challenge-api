# Live document notifications

The `notifications` app provides live broadcasts for authenticated users.
Successful document creation and update workflows publish after state commit;
deletion does not currently have a supported live event.

## Configuration

Set these variables in `.env` before starting the stack:

```dotenv
CACHE_URL=redis://redis:6379/1
CHANNEL_REDIS_URL=redis://redis:6379/2
WEBSOCKET_ALLOWED_ORIGINS=http://localhost,http://127.0.0.1
WEBSOCKET_AUTH_TIMEOUT=5
```

Origins describe the browser page, including its scheme and non-default port.
For example, a frontend on port 3000 needs `http://localhost:3000`. An empty origin
list denies all WebSocket connections, including clients without an Origin header.
Configure explicit HTTPS origins and use `wss://` in production. HTTP CORS settings
do not apply to WebSockets. Do not configure wildcard origins.

Redis database 0 remains the Celery broker/result backend, database 1 is Django's
cache, and database 2 carries Channels messages. The logical databases share one
Redis process and its memory/availability; they are not security or resource
boundaries. Django's default cache timeout is 300 seconds with a `sanaap` key prefix.
The cache holds each user's effective role and DRF login throttle counters;
document data and signed URLs are not cached.

## Browser connection

Obtain an access JWT from `POST /api/v1/auth/login/` with username and password.
Keep the access token out of URLs and logs. Send it as the first WebSocket message:

```javascript
const socket = new WebSocket("ws://localhost/ws/notifications/");
socket.onopen = () => socket.send(JSON.stringify({
  type: "authenticate",
  access_token: accessToken,
}));
socket.onmessage = ({ data }) => console.log(JSON.parse(data));
```

The server accepts the transport connection before authentication but joins no
notification group until the JWT and active user are verified. It replies:

```json
{"type": "authenticated"}
```

After authentication this is a receive-only connection: additional client messages
close the socket. Authentication messages are limited to 4096 UTF-8 bytes; binary
messages are rejected. The Docker startup command also caps WebSocket frames and
messages at 4096 bytes before application parsing. Nginx limits `/ws/` to 20 concurrent requests/connections per
source IP (including users sharing an IP). Daphne sends pings every 20 seconds and
waits 30 seconds for a pong. Browser clients handle protocol pings automatically.

| Close code | Meaning |
| --- | --- |
| 4400 | Malformed message or unsupported client action |
| 4401 | Invalid/expired token, inactive/missing user, or connection token expired |
| 4408 | First-message authentication deadline exceeded |
| 1009 | Message exceeds application size limit |

A server-level frame/message size violation may terminate the transport without
sending a close frame; clients should handle an abnormal disconnect as well.

An invalid origin is rejected before the WebSocket handshake completes. Refresh
tokens are not accepted as access tokens. Connections close when their access token
expires; refresh through the HTTP refresh endpoint and reconnect with the new token.
There is no in-socket refresh. User deactivation or role changes after connection
do not immediately revoke that connection. The current access lifetime is 15 minutes.

## Events and publishing

```json
{
  "event": "document.created",
  "document_id": 42,
  "occurred_at": "2026-12-03T10:00:00+00:00"
}
```

The other supported event is `document.updated`. All authenticated connected users
receive these events. Payloads contain no file contents or download credentials.
There is no notification table, unread state, guaranteed delivery, or offline
replay. Refresh the document list after reconnecting.

From a synchronous view or Celery task:

```python
from django.db import transaction
from notifications.services import publish_document_event

transaction.on_commit(
    lambda: publish_document_event("document.created", document.pk)
)
```

Call this only once the actual storage operation succeeds. If storage is performed
by a worker, publish from the worker after its final database commit, not from the
initial upload request. The publisher propagates Redis failures to its caller; a
committed document cannot be rolled back by notification failure. Document
workflows log and tolerate publication failure after commit without repeating
storage or document side effects.

## Tests

Ordinary consumer/component tests use an in-memory channel layer and require the
test database, but do not require Redis:

```sh
docker compose exec web python manage.py test --exclude-tag=redis_integration
```

Opt-in tests use the configured Redis cache and channel layer. Run against a
development/test stack: a test broadcast uses the shared notifications group.
Cache checks use unique keys and never flush Redis.

```sh
docker compose exec -e RUN_REDIS_INTEGRATION_TESTS=1 web python manage.py test --tag=redis_integration
```

These integration tests verify Redis connectivity and broadcast delivery; they do
not exercise Nginx. For proxy verification, use a browser served from an allowed
origin, connect using the example above, and publish an event from a Django shell.
