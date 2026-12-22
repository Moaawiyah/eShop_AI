"""Product import endpoints under `/api/v1/admin/imports` (SHOP-055, FR-IMP-002..005, 014..016).

Reads need `imports.read`; the three writes (dry-run upload, confirm, retry) need `imports.write`
and are listed in `audit_actions.ADMIN_WRITE_AUDIT_ACTIONS`. The file is sent as the raw request
body (`text/csv` or `application/json`; name and source in the query) and read as a stream with
a hard size limit. Mounted by `app.api.router`; CSRF and Origin checks come from there.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path, Query, Request, Response, status
from fastapi.responses import PlainTextResponse

from app.core.permissions import Permission
from app.core.settings import Settings
from app.database.session import SessionDep
from app.modules.admin.audit_actions import ADMIN_PREFIX
from app.modules.auth.authorization import Actor, require_permission
from app.modules.catalog.admin_errors import VerifiedFactsError
from app.modules.catalog.dependencies import ProfileDep
from app.modules.imports.presenters import dry_run_response, import_response
from app.modules.imports.reading import ImportReader
from app.modules.imports.schemas import (
    DryRunResponse,
    ImportConfirm,
    ImportDetailResponse,
    ImportErrorListResponse,
    ImportListResponse,
    ImportResponse,
    ImportStatus,
)
from app.modules.imports.service import ImportService
from app.modules.imports.upload import build_upload, read_limited
from app.platform.jobs import JobQueue, RetryPolicy

PROBLEMS: dict[int | str, dict[str, Any]] = {
    401: {"description": "Not signed in (problem details)."},
    403: {"description": "Missing permission, or CSRF validation failed (problem details)."},
    404: {"description": "Unknown import or upload (problem details)."},
    409: {"description": "Not possible in this state or catalog profile (problem details)."},
    413: {"description": "The file exceeds the upload limit (problem details)."},
    415: {"description": "Not a CSV or JSON file (problem details)."},
    422: {"description": "Invalid request or unreadable file (problem details)."},
}
Reader = Annotated[Actor, require_permission(Permission.IMPORTS_READ)]
Writer = Annotated[Actor, require_permission(Permission.IMPORTS_WRITE)]
ImportId = Annotated[int, Path(ge=1, le=9_223_372_036_854_775_807)]
Page = Annotated[int, Query(ge=1, le=10_000)]
RAW_FILE = {
    "required": True,
    "content": {
        "text/csv": {"schema": {"type": "string", "format": "binary"}},
        "application/json": {"schema": {"type": "string", "format": "binary"}},
    },
}


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


router = APIRouter(
    prefix=f"{ADMIN_PREFIX.removeprefix('/api/v1')}/imports",
    tags=["admin-imports"],
    dependencies=[Depends(_no_store)],
)


def _settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def get_service(request: Request, session: SessionDep) -> ImportService:
    settings = _settings(request)
    queue = JobQueue(RetryPolicy(max_attempts=settings.job_max_attempts))
    parser = request.app.state.integrations.product_data
    return ImportService(session, queue, parser, settings, settings.catalog_image_hosts)


def get_reader(session: SessionDep) -> ImportReader:
    return ImportReader(session, JobQueue())


Service = Annotated[ImportService, Depends(get_service)]
Reading = Annotated[ImportReader, Depends(get_reader)]


@router.post(
    "/dry-runs",
    operation_id="admin_imports_dry_run",
    response_model=DryRunResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Upload a CSV or JSON file; dry run, catalog not written (`imports.write`)",
    openapi_extra={"requestBody": RAW_FILE},
    responses={code: PROBLEMS[code] for code in (401, 403, 409, 413, 415, 422)},
)
async def dry_run_upload(
    actor: Writer,
    service: Service,
    request: Request,
    profile: ProfileDep,
    filename: Annotated[str, Query(min_length=1, max_length=255)],
    source: Annotated[str, Query(min_length=2, max_length=40)] = "file-import",
) -> DryRunResponse:
    if profile.sources_required:  # an upload could claim any source; the operator command checks it
        raise VerifiedFactsError("This catalog is filled by the verified import command only.")
    settings = _settings(request)
    length = request.headers.get("content-length", "")
    body = await read_limited(
        request.stream(),
        settings.import_max_upload_bytes,
        int(length) if length.isdigit() else None,
    )
    upload = build_upload(filename, request.headers.get("content-type", ""), body)
    file, result = await service.stage(actor, upload, source)
    return dry_run_response(file, result, settings.import_report_max_rows)


@router.post(
    "",
    operation_id="admin_imports_confirm",
    response_model=ImportResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Confirm a dry-run upload: enqueue the import job (`imports.write`)",
    responses={code: PROBLEMS[code] for code in (401, 403, 404, 409, 422)},
)
async def confirm_import(
    actor: Writer, payload: ImportConfirm, service: Service, response: Response
) -> ImportResponse:
    job, created = await service.confirm(actor, payload.upload_id)
    if not created:
        response.status_code = status.HTTP_200_OK  # the upload was already confirmed
    return import_response(job)


@router.get(
    "",
    operation_id="admin_imports_list",
    response_model=ImportListResponse,
    summary="Import job history, newest first (`imports.read`)",
    responses={code: PROBLEMS[code] for code in (401, 403, 422)},
)
async def list_imports(
    _: Reader,
    reader: Reading,
    import_status: Annotated[ImportStatus | None, Query(alias="status")] = None,
    source: Annotated[str | None, Query(max_length=40, pattern=r"^[a-z0-9_-]+$")] = None,
    page: Page = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 25,
) -> ImportListResponse:
    return await reader.history(import_status, source, page, page_size)


@router.get(
    "/{import_id}",
    operation_id="admin_imports_get",
    response_model=ImportDetailResponse,
    summary="One import with counts, attempts and retry links (`imports.read`)",
    responses={code: PROBLEMS[code] for code in (401, 403, 404, 422)},
)
async def get_import(_: Reader, import_id: ImportId, reader: Reading) -> ImportDetailResponse:
    return await reader.detail(import_id)


@router.get(
    "/{import_id}/errors",
    operation_id="admin_imports_errors",
    response_model=ImportErrorListResponse,
    summary="Row errors and duplicates of an import (`imports.read`)",
    responses={code: PROBLEMS[code] for code in (401, 403, 404, 422)},
)
async def list_errors(
    _: Reader,
    import_id: ImportId,
    reader: Reading,
    page: Page = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 50,
) -> ImportErrorListResponse:
    return await reader.errors(import_id, page, page_size)


@router.get(
    "/{import_id}/errors.csv",
    operation_id="admin_imports_errors_csv",
    response_class=PlainTextResponse,
    summary="Row errors as a CSV download, formulas neutralized (`imports.read`)",
    responses={code: PROBLEMS[code] for code in (401, 403, 404, 422)},
)
async def export_errors(_: Reader, import_id: ImportId, reader: Reading) -> PlainTextResponse:
    return PlainTextResponse(
        await reader.errors_csv(import_id),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="import-{import_id}-errors.csv"'},
    )


@router.post(
    "/{import_id}/retry",
    operation_id="admin_imports_retry",
    response_model=ImportResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Retry a failed or partial import as a new linked attempt (`imports.write`)",
    responses={code: PROBLEMS[code] for code in (401, 403, 404, 409, 422)},
)
async def retry_import(
    actor: Writer, import_id: ImportId, service: Service, response: Response
) -> ImportResponse:
    job, created = await service.retry(actor, import_id)
    if not created:
        response.status_code = status.HTTP_200_OK  # this import was already retried
    return import_response(job)
