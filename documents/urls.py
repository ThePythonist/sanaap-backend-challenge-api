from django.urls import path
from documents.views import DocumentAuditView, DocumentDownloadView, DocumentView

urlpatterns = [
    path("", DocumentView.as_view(), name="documents"),
    path("download/", DocumentDownloadView.as_view(), name="document-download"),
    path("audit/", DocumentAuditView.as_view(), name="document-audit"),
]
