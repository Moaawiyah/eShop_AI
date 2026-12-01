"""`uv run python -m perf <generate|load|benchmark>` (from `backend/`)."""

import sys

from perf.cli import main

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
