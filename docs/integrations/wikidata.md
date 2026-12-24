# Integration: `wikidata` (Wikidata structured data)

| Field | `wikidata` |
|---|---|
| Task, decision | SHOP-128, [ADR-0029](../adr/0029-realworld-catalog-profile.md), [ADR-0017](../adr/0017-product-data-sources.md) |
| Status | Implemented; **disabled by default**; operator command only, never called by the web application |
| Provider ID, code | `wikidata`; `backend/app/integrations/product_data/realworld/sources/wikidata.py`, `compose_wikidata.py` |
| Official interfaces | Query service `query.wikidata.org/sparql` (class members), action API `www.wikidata.org/w/api.php` (`wbgetentities`) |
| Licence and terms (reviewed 2026-12-22) | Structured data is CC0 (`wikidata.org/wiki/Wikidata:Licensing`) |
| Authorization basis | Owner approval of 2026-12-22 ([source evaluation](realworld-sources.md#approvals)); no account, no key |
| Fields used | Label, cores, threads, socket, thermal design power, shading units, graphics memory, operating system, mass, battery capacity, platform, release date, Commons image title |
| Redistribution | Permitted (CC0); the project still keeps the records in local storage |
| Attribution shown | Not required; the product page still names Wikidata and links the statement behind each value |
| User-Agent | `eShop_AI/0.1 (https://github.com/Moaawiyah/eShop_AI)`, approved by the owner for Wikimedia |
| Rate limits | Query service: 60 s of processing a minute. Gatekeeper policy: 100 requests a minute, 500 an hour, 1 at a time; `maxlag=5` |
| Planned change | The query service v1 ends in June 2027: change `QUERY_URL` before then |

## What is never taken

- A statement that can mean two things: clock frequency (base or boost), a phone's storage (which
  variant), inception (announced or sold), Intel power figures (base or turbo).
- A property with several best-rank values, a deprecated statement or an unexpected unit.
- An operating system version: only the family (Android, iOS) is kept, because Wikidata mixes launch and update versions.
- A value outside a plausible range for its kind (a phone battery of 6 mAh).
- An item whose label is not the public name of a product line, a mobile variant, or a phone without
  a release date.
