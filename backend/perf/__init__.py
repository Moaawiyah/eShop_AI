"""Synthetic performance dataset and catalog benchmark (SHOP-028, FR-IMP-024).

Developer tooling outside `app`: it never ships in the backend image and is
never run at application start-up. Data is generated deterministically from a
seed; loading is possible only into a database whose name ends in `_perf`.
"""

DATASET_VERSION = "perf-v1"
DEFAULT_SEED = 20261201
SOURCE = "perf"
