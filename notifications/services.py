from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.utils import timezone

from common.customlogs import make_log


DOCUMENT_NOTIFICATIONS_GROUP = "document_notifications"
DOCUMENT_EVENTS = {"document.created", "document.updated"}


def publish_document_event(event, document_id):
    if event not in DOCUMENT_EVENTS:
        raise ValueError("Unsupported document event.")
    try:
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
    except Exception as e:
        make_log("error", f"Document notification failed: {event} {document_id}: {e}", exc_info=True)
