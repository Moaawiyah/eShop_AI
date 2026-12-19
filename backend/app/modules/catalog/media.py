"""Read-only media serving `GET /api/v1/media/{key}` (SHOP-062, ADR-0018).

Serves only keys the server generated (strict grammar, so `..`, absolute paths, backslashes
and encoded traversal never reach the filesystem), with the content type derived from the
stored extension, never from the request. Responses carry `X-Content-Type-Options: nosniff`,
a `Content-Disposition: inline` filename-free header and a long immutable cache lifetime
(keys are content hashes). The body is streamed in chunks and the route is
rate limited per client network (`RATE_LIMIT_MEDIA_PER_MINUTE`, fails open like search). Any
invalid or unknown key is a plain 404; no directory listing.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import StreamingResponse

from app.integrations.errors import IntegrationError
from app.integrations.storage.keys import CONTENT_TYPE_EXTENSIONS, validate_key
from app.modules.catalog.errors import MediaNotFoundError
from app.platform.rate_limit_http import media_rate_limit

router = APIRouter(prefix="/media", tags=["media"])
CONTENT_TYPES = {extension: ctype for ctype, extension in CONTENT_TYPE_EXTENSIONS.items()}
CACHE_CONTROL = "public, max-age=31536000, immutable"


@router.get(
    "/{key:path}",
    operation_id="media_get",
    summary="Read a stored product image (read-only)",
    response_class=Response,
    dependencies=[Depends(media_rate_limit)],
    responses={
        200: {"content": {ctype: {} for ctype in CONTENT_TYPES.values()}},
        404: {"description": "Unknown media key (problem details)."},
        429: {"description": "Too many requests (problem details)."},
    },
)
async def get_media(request: Request, key: str) -> Response:
    try:
        stream = await request.app.state.integrations.storage.open_object(validate_key(key))
    except IntegrationError:
        stream = None
    if stream is None:
        raise MediaNotFoundError
    return StreamingResponse(  # chunked: the file is never loaded into memory at once
        stream.chunks,
        media_type=CONTENT_TYPES[key.rsplit(".", 1)[-1]],
        headers={
            "Content-Length": str(stream.size),
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": CACHE_CONTROL,
            "Content-Disposition": "inline",
        },
    )
