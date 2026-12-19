"""Where the worker's health signal lives by default (SHOP-075).

Constants only, without imports: `app.worker_health` must start on the standard library alone, and
the settings (`app.core.settings_jobs`) need the same default without depending on an entry point.
"""

# Compose mounts a tmpfs at /tmp (the root file system is read-only); override on other systems.
DEFAULT_HEARTBEAT_FILE = "/tmp/eshop-worker-heartbeat"  # noqa: S108
