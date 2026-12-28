"""The Watchdog (SHOP-090, FR-PLAT-006, ADR-0028): `python -m app.watchdog`.

A process of its own that keeps working while the API, the worker, PostgreSQL or Redis is down or
silent. It detects and reports only: read-only accounts, no writes, no restarts, no calls outside
the system. `probes` asks, `checks` judges one round, `states` decides when a state changes,
`report` keeps what the internal port serves, `rounds` runs it all, `launch` puts it together.
"""
