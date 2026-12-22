"""Wikimedia Commons file metadata through the official API (licence, author, page).

Decides nothing about what a photograph shows: that review is recorded by hand. It does refuse a
file whose licence is not permitted, and a file copied from another site whose Commons licence
review is not complete (ADR-0029 rule 7).
"""

from __future__ import annotations

import html
import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from app.integrations.product_data.realworld.licences import licence_id
from app.integrations.product_data.realworld.sources.base import JsonSource

API_URL = "https://commons.wikimedia.org/w/api.php"
BATCH = 25
THUMBNAIL_WIDTH = 960  # a standard Wikimedia width; the original when the file is smaller
_TAG = re.compile(r"<[^>]*>")
REVIEW_OPEN = (
    "license review needed",
    "possibly unfree",
    "deletion requests",
    "copyright viol",
    "flickr images needing",
    "flickr review needed",
)
FROM_VIDEO = ("images from youtube", "still images of youtube", "images from vimeo")
REVIEW_DONE = "files from external sources with reviewed licenses"


@dataclass(frozen=True, slots=True)
class CommonsFile:
    title: str
    url: str
    page_url: str
    license: str
    author: str
    width: int
    height: int
    categories: tuple[str, ...]


def plain_text(markup: str) -> str:
    """`Artist` is HTML from a wiki page: tags dropped, entities decoded, whitespace collapsed."""
    return " ".join(html.unescape(_TAG.sub(" ", markup)).split())


class WikimediaCommons(JsonSource):
    name = "wikimedia_commons"

    async def files(self, titles: Iterable[str]) -> dict[str, CommonsFile | str]:
        """By title: the usable file, or the reason it is refused."""
        wanted = list(dict.fromkeys(titles))
        found: dict[str, CommonsFile | str] = {}
        for start in range(0, len(wanted), BATCH):
            payload = await self._json(
                "file_info",
                API_URL,
                {
                    "action": "query",
                    "format": "json",
                    "formatversion": "2",
                    "prop": "imageinfo|categories",
                    "titles": "|".join(f"File:{t}" for t in wanted[start : start + BATCH]),
                    "iiprop": "url|size|mime|extmetadata",
                    "iiurlwidth": str(THUMBNAIL_WIDTH),
                    "iiextmetadatafilter": "LicenseShortName|Artist",
                    "cllimit": "500",
                    "maxlag": "5",
                },
            )
            try:
                pages = payload["query"]["pages"]
                for page in pages:
                    title = str(page["title"]).removeprefix("File:")
                    found[title] = self._file(title, page)
            except (KeyError, TypeError):
                raise self._invalid("unexpected file result", "file_info") from None
        return found

    @staticmethod
    def _file(title: str, page: dict[str, Any]) -> CommonsFile | str:
        if page.get("missing") or not page.get("imageinfo"):
            return "the file does not exist"
        info = page["imageinfo"][0]
        categories = tuple(
            str(c["title"]).removeprefix("Category:") for c in page.get("categories", ())
        )
        if blocked := [c for c in categories if c.lower().startswith(REVIEW_OPEN)]:
            return f"licence not settled: {blocked[0]}"
        lowered = [c.lower() for c in categories]
        if any(c.startswith(FROM_VIDEO) for c in lowered) and REVIEW_DONE not in lowered:
            return "licence not settled: a video still without a completed review"
        if info.get("mime") not in ("image/jpeg", "image/png", "image/webp"):
            return "not a photograph format"
        metadata = info.get("extmetadata", {})
        short_name = str(metadata.get("LicenseShortName", {}).get("value", ""))
        licence = licence_id(short_name)
        if licence is None:
            return f"licence not permitted: {short_name or 'none stated'}"
        author = plain_text(str(metadata.get("Artist", {}).get("value", "")))
        if not author:
            return "no author stated"
        # Query strings are tracking only; the path alone identifies the file.
        url = str(info.get("thumburl") or info["url"]).split("?", 1)[0]
        return CommonsFile(
            title=title,
            url=url,
            page_url=str(info["descriptionurl"]),
            license=licence,
            author=author[:200],
            width=int(info["width"]),
            height=int(info["height"]),
            categories=categories,
        )
