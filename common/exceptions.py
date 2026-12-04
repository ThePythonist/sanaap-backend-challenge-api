from rest_framework.exceptions import APIException


class DocumentBusy(APIException):
    status_code = 409
    default_detail = "A document operation is already in progress."
    default_code = "document_busy"


class DocumentUnavailable(APIException):
    status_code = 409
    default_detail = "The document is not available for this operation."
    default_code = "document_unavailable"


class DocumentTooLarge(APIException):
    status_code = 413
    default_detail = "The document must be 10 MiB or smaller."
    default_code = "document_too_large"


class IdempotencyConflict(APIException):
    status_code = 409
    default_detail = "This idempotency key was already used for a different request."
    default_code = "idempotency_conflict"


class IdempotencyPayloadTooLarge(APIException):
    status_code = 413
    default_detail = "Idempotent request bodies must be 1 MiB or smaller."
    default_code = "idempotency_payload_too_large"


class OperationNoLongerApplicable(Exception):
    pass
