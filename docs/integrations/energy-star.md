# Integration: `energy_star` (ENERGY STAR certified products)

| Field | `energy_star` |
|---|---|
| Task, decision | SHOP-128, [ADR-0029](../adr/0029-realworld-catalog-profile.md), [ADR-0017](../adr/0017-product-data-sources.md) |
| Status | Implemented; **disabled by default**; operator command only, never called by the web application |
| Provider ID, code | `energy_star`; `backend/app/integrations/product_data/realworld/sources/energy_star.py`, `compose_energy_star.py` |
| Official documentation | SODA API of `data.energystar.gov` (`dev.socrata.com`) |
| Licence and terms (reviewed 2026-12-22) | US EPA data, "by default in the public domain" (`edg.epa.gov/EPA_Data_License.html`) |
| Authorization basis | Owner approval of 2026-12-22 ([source evaluation](realworld-sources.md#approvals)); open data, no account, no key |
| Datasets | Certified Displays `qbg3-d468`, Televisions `pd96-rr3d`, Computers `rxdj-2c88` |
| Fields used | brand, model, UPC, type, panel, resolution, screen size, maximum luminance, USB-C power delivery, operating system, processor maker |
| Redistribution | Permitted; the project still keeps the records in local storage |
| Attribution shown | The product page names the source, links the certified record and shows the date |
| Rate limits | No number published without an app token. Gatekeeper policy: 10 requests a minute, 200 a day, 1 at a time |
| Trademark | The ENERGY STAR mark is registered: the name is used in text only, the logo never |

## What is never taken

- **Memory, storage, processor model, battery and touch screen** of computers: the dataset lists tested
  configurations, and buyers choose these.
- **A value on which the rows of one model disagree.**
- **A UPC** that is not valid, not the only one of the model, or listed for two models.
- **Release years:** some market dates in this source are implausible.
- **Model names with wildcards** and internal codes. They are skipped, not repaired.

Television sizes of one series count as one product. Monitors are sold as separate models per size and count
separately. Computers count once per product line and screen size.
