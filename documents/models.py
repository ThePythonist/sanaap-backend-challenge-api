from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone


class Document(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "در انتظار پردازش"
        READY = "ready", "آماده"
        FAILED = "failed", "ناموفق"
        DELETING = "deleting", "در حال حذف"
        DELETED = "deleted", "حذف شده"

    title = models.CharField(max_length=200, verbose_name="عنوان")
    description = models.TextField(blank=True, verbose_name="توضیحات")
    uploader = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="uploaded_documents", verbose_name="بارگذار")
    modified_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="modified_documents", verbose_name="آخرین ویرایشگر")
    object_key = models.CharField(max_length=500, blank=True, verbose_name="کلید فایل")
    original_filename = models.CharField(max_length=255, blank=True, verbose_name="نام فایل")
    content_type = models.CharField(max_length=100, blank=True, verbose_name="نوع محتوا")
    size = models.PositiveBigIntegerField(default=0, verbose_name="حجم فایل")
    checksum = models.CharField(max_length=64, blank=True, verbose_name="چکیده فایل")
    revision = models.PositiveIntegerField(default=0, verbose_name="نسخه")
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING, db_index=True, verbose_name="وضعیت")
    created_at = models.DateTimeField(default=timezone.now, editable=False, verbose_name="تاریخ ایجاد")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="تاریخ ویرایش")
    deleted_at = models.DateTimeField(null=True, blank=True, verbose_name="تاریخ حذف")

    class Meta:
        verbose_name = "سند"
        verbose_name_plural = "اسناد"
        indexes = [models.Index(fields=("status", "id"), name="document_status_id_idx")]

    def __str__(self):
        return self.title


class DocumentOperation(models.Model):
    class Kind(models.TextChoices):
        CREATE = "create", "ایجاد"
        REPLACE = "replace", "جایگزینی"
        DELETE = "delete", "حذف"

    class Status(models.TextChoices):
        PENDING = "pending", "در انتظار"
        RUNNING = "running", "در حال اجرا"
        SUCCEEDED = "succeeded", "موفق"
        FAILED = "failed", "ناموفق"

    document = models.ForeignKey(Document, on_delete=models.CASCADE, related_name="operations", verbose_name="سند")
    requester = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="document_operations", verbose_name="درخواست‌کننده")
    kind = models.CharField(max_length=12, choices=Kind.choices, verbose_name="نوع عملیات")
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING, db_index=True, verbose_name="وضعیت")
    base_revision = models.PositiveIntegerField(default=0, verbose_name="نسخه پایه")
    proposed_title = models.CharField(max_length=200, blank=True, verbose_name="عنوان پیشنهادی")
    proposed_description = models.TextField(blank=True, verbose_name="توضیحات پیشنهادی")
    staging_path = models.CharField(max_length=1000, blank=True, verbose_name="مسیر موقت")
    destination_key = models.CharField(max_length=500, blank=True, verbose_name="کلید مقصد")
    obsolete_key = models.CharField(max_length=500, blank=True, verbose_name="کلید قدیمی")
    original_filename = models.CharField(max_length=255, blank=True, verbose_name="نام فایل")
    content_type = models.CharField(max_length=100, blank=True, verbose_name="نوع محتوا")
    size = models.PositiveBigIntegerField(default=0, verbose_name="حجم")
    checksum = models.CharField(max_length=64, blank=True, verbose_name="چکیده فایل")
    safe_error = models.CharField(max_length=500, blank=True, verbose_name="خطای امن")
    created_at = models.DateTimeField(default=timezone.now, editable=False, verbose_name="تاریخ ایجاد")
    completed_at = models.DateTimeField(null=True, blank=True, verbose_name="تاریخ پایان")

    class Meta:
        verbose_name = "عملیات سند"
        verbose_name_plural = "عملیات اسناد"
        constraints = [models.UniqueConstraint(fields=("document",), condition=Q(status__in=("pending", "running")), name="document_one_active_operation")]
        indexes = [models.Index(fields=("status", "created_at"), name="doc_op_status_created_idx")]

    def __str__(self):
        return f"{self.kind} {self.document_id} ({self.status})"


class DocumentAuditLog(models.Model):
    class Action(models.TextChoices):
        METADATA_READ = "metadata_read", "خواندن متادیتا"
        METADATA_UPDATE = "metadata_update", "ویرایش متادیتا"
        DOWNLOAD = "download_authorized", "مجوز دانلود"
        CREATE = "create", "ایجاد"
        REPLACE = "replace", "جایگزینی"
        DELETE = "delete", "حذف"
        RETRY = "retry", "تلاش مجدد"
        DISPATCH = "dispatch", "ارسال به صف"

    class Outcome(models.TextChoices):
        ACCEPTED = "accepted", "پذیرفته شد"
        SCHEDULED = "scheduled", "زمان‌بندی شد"
        SUCCEEDED = "succeeded", "موفق"
        FAILED = "failed", "ناموفق"

    document = models.ForeignKey(Document, null=True, on_delete=models.SET_NULL, related_name="audit_events", verbose_name="سند")
    document_id_snapshot = models.PositiveBigIntegerField(verbose_name="شناسه سند")
    title_snapshot = models.CharField(max_length=200, blank=True, verbose_name="عنوان سند")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="document_audit_events", verbose_name="کاربر")
    operation = models.ForeignKey(DocumentOperation, null=True, blank=True, on_delete=models.SET_NULL, related_name="audit_events", verbose_name="عملیات")
    action = models.CharField(max_length=32, choices=Action.choices, verbose_name="رویداد")
    outcome = models.CharField(max_length=16, choices=Outcome.choices, verbose_name="نتیجه")
    revision = models.PositiveIntegerField(default=0, verbose_name="نسخه")
    details = models.JSONField(default=dict, blank=True, verbose_name="جزئیات امن")
    created_at = models.DateTimeField(default=timezone.now, editable=False, verbose_name="زمان")

    class Meta:
        verbose_name = "گزارش ممیزی سند"
        verbose_name_plural = "گزارش‌های ممیزی اسناد"
        ordering = ("-id",)
        indexes = [models.Index(fields=("document_id_snapshot", "id"), name="doc_audit_identity_idx")]

    def __str__(self):
        return f"{self.action} {self.document_id_snapshot} ({self.outcome})"
