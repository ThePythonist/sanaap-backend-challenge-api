from celery import shared_task
from django.utils import timezone
from common.models import IdempotencyRecord


@shared_task
def cleanup_expired_idempotency_records():
    deleted, _ = IdempotencyRecord.objects.filter(expires_at__lte=timezone.now()).delete()
    return deleted
