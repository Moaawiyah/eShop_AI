"""Approved open-data sources of the `realworld` catalog (ADR-0029, approved 2026-12-22).

Read-only adapters over the shared `HttpClient`: SSRF allow-list, Gatekeeper decision before each
request, size caps and bounded retries. Every one is disabled by default and used only by the
operator command `python -m app.realworld collect`; the web application never calls them.
"""

from app.integrations.product_data.realworld.sources.commons import CommonsFile, WikimediaCommons
from app.integrations.product_data.realworld.sources.energy_star import EnergyStar, Row
from app.integrations.product_data.realworld.sources.wikidata import Item, Wikidata

__all__ = ["CommonsFile", "EnergyStar", "Item", "Row", "Wikidata", "WikimediaCommons"]
