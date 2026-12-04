import django.db.models.deletion
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="Document",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("title", models.CharField(max_length=200, verbose_name="عنوان")),
                ("description", models.TextField(blank=True, verbose_name="توضیحات")),
                ("object_key", models.CharField(blank=True, max_length=500, verbose_name="کلید فایل")),
                ("original_filename", models.CharField(blank=True, max_length=255, verbose_name="نام فایل")),
                ("content_type", models.CharField(blank=True, max_length=100, verbose_name="نوع محتوا")),
                ("size", models.PositiveBigIntegerField(default=0, verbose_name="حجم فایل")),
                ("checksum", models.CharField(blank=True, max_length=64, verbose_name="چکیده فایل")),
                ("revision", models.PositiveIntegerField(default=0, verbose_name="نسخه")),
                ("status", models.CharField(choices=[("pending", "در انتظار پردازش"), ("ready", "آماده"), ("failed", "ناموفق"), ("deleting", "در حال حذف"), ("deleted", "حذف شده")], db_index=True, default="pending", max_length=16, verbose_name="وضعیت")),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False, verbose_name="تاریخ ایجاد")),
                ("updated_at", models.DateTimeField(auto_now=True, verbose_name="تاریخ ویرایش")),
                ("deleted_at", models.DateTimeField(blank=True, null=True, verbose_name="تاریخ حذف")),
                ("modified_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="modified_documents", to=settings.AUTH_USER_MODEL, verbose_name="آخرین ویرایشگر")),
                ("uploader", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="uploaded_documents", to=settings.AUTH_USER_MODEL, verbose_name="بارگذار")),
            ],
            options={
                "verbose_name": "سند",
                "verbose_name_plural": "اسناد",
            },
        ),
        migrations.CreateModel(
            name="DocumentOperation",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("kind", models.CharField(choices=[("create", "ایجاد"), ("replace", "جایگزینی"), ("delete", "حذف")], max_length=12, verbose_name="نوع عملیات")),
                ("status", models.CharField(choices=[("pending", "در انتظار"), ("running", "در حال اجرا"), ("succeeded", "موفق"), ("failed", "ناموفق")], db_index=True, default="pending", max_length=12, verbose_name="وضعیت")),
                ("base_revision", models.PositiveIntegerField(default=0, verbose_name="نسخه پایه")),
                ("proposed_title", models.CharField(blank=True, max_length=200, verbose_name="عنوان پیشنهادی")),
                ("proposed_description", models.TextField(blank=True, verbose_name="توضیحات پیشنهادی")),
                ("staging_path", models.CharField(blank=True, max_length=1000, verbose_name="مسیر موقت")),
                ("destination_key", models.CharField(blank=True, max_length=500, verbose_name="کلید مقصد")),
                ("obsolete_key", models.CharField(blank=True, max_length=500, verbose_name="کلید قدیمی")),
                ("original_filename", models.CharField(blank=True, max_length=255, verbose_name="نام فایل")),
                ("content_type", models.CharField(blank=True, max_length=100, verbose_name="نوع محتوا")),
                ("size", models.PositiveBigIntegerField(default=0, verbose_name="حجم")),
                ("checksum", models.CharField(blank=True, max_length=64, verbose_name="چکیده فایل")),
                ("safe_error", models.CharField(blank=True, max_length=500, verbose_name="خطای امن")),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False, verbose_name="تاریخ ایجاد")),
                ("completed_at", models.DateTimeField(blank=True, null=True, verbose_name="تاریخ پایان")),
                ("document", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="operations", to="documents.document", verbose_name="سند")),
                ("requester", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="document_operations", to=settings.AUTH_USER_MODEL, verbose_name="درخواست‌کننده")),
            ],
            options={
                "verbose_name": "عملیات سند",
                "verbose_name_plural": "عملیات اسناد",
            },
        ),
        migrations.CreateModel(
            name="DocumentAuditLog",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("document_id_snapshot", models.PositiveBigIntegerField(verbose_name="شناسه سند")),
                ("title_snapshot", models.CharField(blank=True, max_length=200, verbose_name="عنوان سند")),
                ("action", models.CharField(choices=[("metadata_read", "خواندن متادیتا"), ("metadata_update", "ویرایش متادیتا"), ("download_authorized", "مجوز دانلود"), ("create", "ایجاد"), ("replace", "جایگزینی"), ("delete", "حذف"), ("retry", "تلاش مجدد"), ("dispatch", "ارسال به صف")], max_length=32, verbose_name="رویداد")),
                ("outcome", models.CharField(choices=[("accepted", "پذیرفته شد"), ("scheduled", "زمان‌بندی شد"), ("succeeded", "موفق"), ("failed", "ناموفق")], max_length=16, verbose_name="نتیجه")),
                ("revision", models.PositiveIntegerField(default=0, verbose_name="نسخه")),
                ("details", models.JSONField(blank=True, default=dict, verbose_name="جزئیات امن")),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False, verbose_name="زمان")),
                ("actor", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="document_audit_events", to=settings.AUTH_USER_MODEL, verbose_name="کاربر")),
                ("document", models.ForeignKey(null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="audit_events", to="documents.document", verbose_name="سند")),
                ("operation", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="audit_events", to="documents.documentoperation", verbose_name="عملیات")),
            ],
            options={
                "verbose_name": "گزارش ممیزی سند",
                "verbose_name_plural": "گزارش‌های ممیزی اسناد",
                "ordering": ("-id",),
            },
        ),
        migrations.AddIndex(
            model_name="document",
            index=models.Index(fields=["status", "id"], name="document_status_id_idx"),
        ),
        migrations.AddIndex(
            model_name="documentoperation",
            index=models.Index(fields=["status", "created_at"], name="doc_op_status_created_idx"),
        ),
        migrations.AddConstraint(
            model_name="documentoperation",
            constraint=models.UniqueConstraint(condition=models.Q(("status__in", ("pending", "running"))), fields=("document",), name="document_one_active_operation"),
        ),
        migrations.AddIndex(
            model_name="documentauditlog",
            index=models.Index(fields=["document_id_snapshot", "id"], name="doc_audit_identity_idx"),
        ),
    ]
