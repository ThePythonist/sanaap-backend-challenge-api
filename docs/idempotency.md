# Idempotent API writes

The shared `@idempotent` decorator lives in `common/idempotency.py`. It is opt-in: apply it only to authenticated DRF `POST`, `PUT`, or `PATCH` handlers where repeating the operation could create duplicate effects.

```python
from common.idempotency import idempotent


class CreateOrderView(APIView):
    @idempotent
    def post(self, request):
        order = create_order(request.user, request.data)
        return Response({"id": order.pk}, status=201)
```

The client creates a unique key for each intended action and sends it in the `Idempotency-Key` header. It must reuse the same key when retrying that action and use a new key for a new action.

The decorator stores the authenticated user, request fingerprint, JSON response body, status, and selected response headers in the database. A matching retry within 24 hours replays the saved response. Reusing the key with a different method, path, query string, content type, or body returns `409 Conflict`. Missing keys return `400 Bad Request`. Old records expire after 24 hours and Celery Beat removes them daily at 03:00 in the configured timezone.

This helper supports JSON responses and request bodies up to 1 MiB. It wraps the view and record write in one database transaction. That protects database changes made by the view, but a database transaction cannot undo an external side effect such as a payment-provider call. For those operations, also pass an idempotency key to the provider or use an outbox workflow. Avoid decorating endpoints that return secrets because response bodies are stored in the database for the replay window.
