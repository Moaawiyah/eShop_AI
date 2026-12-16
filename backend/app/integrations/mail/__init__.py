"""Email sender adapters (ADR-0003, ADR-0019): SMTP to the local mail catcher, memory fake.

The port (`EmailSender`, `EmailMessage`, the two error types) is defined by the notifications
platform component and re-exported by `port.py`. There is deliberately no adapter for a real
relay: that needs the owner's approval, an ADR and its own adapter.
"""
