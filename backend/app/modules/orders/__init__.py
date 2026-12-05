"""Orders module: checkout use case, order state machine, order history and cancellation.

Calls cart, catalog, inventory and payments only through their public interfaces
(ARCHITECTURE 3.3). Nothing else imports this module; the router is mounted by `app.api`.
"""
