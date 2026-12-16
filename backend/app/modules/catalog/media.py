"""Read-only media serving `GET /api/v1/media/{key}` (SHOP-062, ADR-0018).

Serves only keys the server generated (strict grammar, so `..`, absolute paths, backslashes
and encoded traversal never reach the filesystem), with the content type derived from the
stored extension, never from the request. Responses carry `X-Content-Type-Options: nosniff`,
a `Content-Disposition: inline` filename-free header and a long immutable cache lifetime
(keys are content hashes). Any invalid or unknown key is a plain 404; no directory listing.
"""

from __future__ import annotations

from fastapi import APIRouter, Request, Response

from app.integrations.errors import IntegrationError
from app.integrations.storage.keys import CONTENT_TYPE_EXTENSIONS, validate_key
from app.modules.catalog.errors import MediaNotFoundError

router = APIRouter(prefix="/media", tags=["media"])
CONTENT_TYPES = {extension: ctype for ctype, extension in CONTENT_TYPE_EXTENSIONS.items()}
CACHE_CONTROL = "public, max-age=31536000, immutable"


@router.get(
    "/{key:path}",
    operation_id="media_get",
    summary="Read a stored product image (read-only)",
    response_class=Response,
    responses={
        200: {"content": {ctype: {} for ctype in CONTENT_TYPES.values()}},
        404: {"description": "Unknown media key (problem details)."},
    },
)
async def get_media(request: Request, key: str) -> Response:
    try:
        data = await request.app.state.integrations.storage.read_object(validate_key(key))
    except IntegrationError:
        data = None
    if data is None:
        raise MediaNotFoundError
    return Response(
        data,
        media_type=CONTENT_TYPES[key.rsplit(".", 1)[-1]],
        headers={
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": CACHE_CONTROL,
            "Content-Disposition": "inline",
        },
    )
