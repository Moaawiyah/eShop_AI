# Integration: `wikimedia_commons` and `image_ingest` (photographs)

| Field | Value |
|---|---|
| Task, decision | SHOP-128 and SHOP-062, [ADR-0029](../adr/0029-realworld-catalog-profile.md) rule 7, [ADR-0018](../adr/0018-product-image-storage.md) |
| Status | Implemented; **disabled by default**. The metadata lookup is an operator command; the download runs only in the worker of the `realworld` stack |
| Provider IDs, code | `wikimedia_commons`: `backend/app/integrations/product_data/realworld/sources/commons.py`; `image_ingest`: `backend/app/integrations/storage/ingest.py` |
| Official interface | Action API `commons.wikimedia.org/w/api.php` (`imageinfo`, `extmetadata`, `categories`) |
| Licence and terms (reviewed 2026-12-22) | Per file. Accepted: CC0, public domain, CC BY and CC BY-SA 2.0 to 4.0. Refused: NC, ND, GFDL only, country ports, no stated licence |
| Authorization basis | Owner approval of 2026-12-22 ([source evaluation](realworld-sources.md#approvals)) |
| Attribution shown | On the product page: author, licence with a link to its deed, link to the Commons page, and a note that the photograph was resized |
| Storage | Local media volume of the `realworld` stack, re-encoded as WebP of at most 800 px. Never committed, never hotlinked |
| User-Agent | `eShop_AI/0.1 (https://github.com/Moaawiyah/eShop_AI)` |
| Rate limits | Wikimedia: at most 2 concurrent downloads. Gatekeeper policy: 60 requests a minute, 1 at a time; standard 960 px thumbnails |
| Hosts | API: `commons.wikimedia.org`. Downloads: `upload.wikimedia.org`, `thumb.wikimedia.org` |

## Review of a photograph

Software checks the licence, the file type and that no Commons licence review or deletion request is open.
It cannot tell what a photograph shows, so every match is looked at and the reason is recorded in the local
`photographs.json` (`title`, `review`, `reviewed_on`):

1. The exact model is confirmed by visible markings, or by the file's category and description together with
   the visible design. A file title alone is not enough.
2. No sibling model, no generated image, no drawing presented as a photograph.
3. No screen filled with wallpaper or an interface, no box art: these carry their own copyright.
4. A product without such a photograph shows the labelled placeholder.

The adapter refuses a still taken from a video unless its Commons licence review is complete, and any file with an open
review or deletion request. Public domain and CC0 are the uploader's claim: the review looks at the file page for signs
that the uploader is not the author.

To withdraw a photograph, remove its entry, run `python -m app.realworld photographs` and import again. The import
deletes the image record at once and the worker deletes the stored file. An older download job that is still queued
stores nothing, because the product records which photograph the latest import wants (`products.photograph_ref`).
