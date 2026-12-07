from insurance_shared.errors import BusinessRuleViolation, Conflict, DomainError, NotFound


class ClaimNotFound(NotFound):
    error_type = "claim_not_found"

    def __init__(self) -> None:
        super().__init__("Claim not found.")


class DocumentNotFound(NotFound):
    error_type = "document_not_found"

    def __init__(self) -> None:
        super().__init__("Document not found.")


class ClaimClosed(Conflict):
    error_type = "claim_closed"

    def __init__(self) -> None:
        super().__init__("Documents cannot be added to a closed claim.")


class DocumentAlreadyUploaded(Conflict):
    error_type = "document_already_uploaded"

    def __init__(self) -> None:
        super().__init__("This file has already been uploaded to this claim.")


class FileTooLarge(DomainError):
    status_code = 413
    error_type = "file_too_large"
    title = "Content Too Large"

    def __init__(self, max_bytes: int) -> None:
        super().__init__(f"Files must not exceed {max_bytes // (1024 * 1024)} MB.")


class UnsupportedMediaType(DomainError):
    status_code = 415
    error_type = "unsupported_media_type"
    title = "Unsupported Media Type"

    def __init__(self) -> None:
        super().__init__("Only PDF, JPEG and PNG files are accepted.")


class EmptyFile(BusinessRuleViolation):
    error_type = "empty_file"

    def __init__(self) -> None:
        super().__init__("The uploaded file is empty.")


class DocumentLimitReached(BusinessRuleViolation):
    error_type = "document_limit_reached"

    def __init__(self, limit: int) -> None:
        super().__init__(f"A claim can have at most {limit} documents.")


class MedicalDocumentsNotApplicable(BusinessRuleViolation):
    error_type = "medical_documents_not_applicable"

    def __init__(self) -> None:
        super().__init__("Medical documents can only be added to a claim that declares an injury.")


class DocumentIntegrityError(DomainError):
    status_code = 500
    error_type = "document_integrity_error"
    title = "Internal Server Error"

    def __init__(self) -> None:
        super().__init__("The stored document failed its integrity check.")
