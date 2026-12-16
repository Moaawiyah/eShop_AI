"""Import errors mapped to problem details (ARCHITECTURE 3.8). Messages are fixed texts."""

from __future__ import annotations

from app.core.errors import AppError


class UploadTooLargeError(AppError):
    status_code = 413
    code = "import_file_too_large"
    title = "File too large"

    def __init__(self, limit: int) -> None:
        super().__init__(f"The file is larger than the {limit // 1_048_576} MB limit.")


class UnsupportedUploadError(AppError):
    status_code = 415
    code = "import_file_type_unsupported"
    title = "Unsupported file type"

    def __init__(self, detail: str = "Upload a .csv or .json file.") -> None:
        super().__init__(detail)


class InvalidImportFileError(AppError):
    status_code = 422
    code = "invalid_import_file"
    title = "Invalid import file"

    def __init__(self, detail: str) -> None:
        super().__init__(detail)


class InvalidImportRequestError(AppError):
    status_code = 422
    code = "invalid_import_request"
    title = "Invalid import request"

    def __init__(self, detail: str) -> None:
        super().__init__(detail)


class ImportNotFoundError(AppError):
    status_code = 404
    code = "import_not_found"
    title = "Import not found"

    def __init__(self) -> None:
        super().__init__("The import or upload does not exist.")


class ImportNotRetryableError(AppError):
    status_code = 409
    code = "import_not_retryable"
    title = "Import cannot be retried"

    def __init__(self) -> None:
        super().__init__("Only a failed or partially succeeded import can be retried.")


class ImportNotFinishedError(AppError):
    status_code = 409
    code = "import_not_finished"
    title = "Import not finished"

    def __init__(self) -> None:
        super().__init__("The import is still queued or running; review it once it has finished.")


class NothingToRetryError(AppError):
    status_code = 409
    code = "nothing_to_retry"
    title = "Nothing to retry"

    def __init__(self) -> None:
        super().__init__("This import has no failed or released records left to retry.")


class DuplicateDecisionLockedError(AppError):
    status_code = 409
    code = "duplicate_decision_locked"
    title = "Decision is final"

    def __init__(self) -> None:
        super().__init__(
            "A retry already took over this record; its decision can no longer change."
        )


class JobNotFoundError(AppError):
    status_code = 404
    code = "job_not_found"
    title = "Job not found"

    def __init__(self) -> None:
        super().__init__("The job does not exist.")


class JobNotRetryableError(AppError):
    status_code = 409
    code = "job_not_retryable"
    title = "Job cannot be retried"

    def __init__(self) -> None:
        super().__init__("Only a failed or partially succeeded job can be retried.")


class JobNotDiscardableError(AppError):
    status_code = 409
    code = "job_not_discardable"
    title = "Job cannot be discarded"

    def __init__(self) -> None:
        super().__init__("Only a job in the dead-letter queue can be discarded.")


class ImportFileExpiredError(AppError):
    status_code = 409
    code = "import_file_expired"
    title = "Staged file expired"

    def __init__(self) -> None:
        super().__init__("The staged file expired. Upload it again to review and confirm.")
