from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.utils import timezone


DOCUMENT_NOTIFICATIONS_GROUP = "document_notifications"
DOCUMENT_EVENTS = {"document.created", "document.updated"}


def publish_document_event(event, document_id):
    if event not in DOCUMENT_EVENTS:
        raise ValueError("Unsupported document event.")
    async_to_sync(get_channel_layer().group_send)(
        DOCUMENT_NOTIFICATIONS_GROUP,
        {
            "type": "document.notification",
            "payload": {
                "event": event,
                "document_id": document_id,
                "occurred_at": timezone.now().isoformat(),
            },
        },
    )
