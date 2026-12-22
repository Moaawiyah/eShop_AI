# Source: manufacturer documentation (manual)

| Field | Value |
|---|---|
| Task, decision | SHOP-128, [ADR-0029](../adr/0029-realworld-catalog-profile.md) rules 3 and 4 |
| Status | In use. **There is no adapter:** nothing in the application reads manufacturer sites |
| Authorization basis | Owner approval of 2026-12-22 for "manually verified factual specifications" ([source evaluation](realworld-sources.md#approvals)) |
| Permitted | Reading an official specification page, support page, datasheet or manual, and recording a fact with its URL and a short quote as evidence |
| Never | Crawling, copying descriptions, photographs or logos, bypassing a block, retailer or review sites, memory as evidence |
| Storage | The local manifest only. Quotes stay in it: the database and the storefront get the value and the link |
| Attribution shown | The product page links the page behind each value and shows the date it was checked |

Two checks run on every record:

1. `python -m app.realworld check` refuses a value that its quote does not state, a missing source and a second
   record for one model.
2. The quotes were compared with the text of each cited page (one request per page). A value whose
   quote was not found was dropped.
