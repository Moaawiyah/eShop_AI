"""Command line: `generate`, `load` and `benchmark` (run from `backend/`)."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import sys
import time
from collections.abc import Sequence
from pathlib import Path

from pydantic import ValidationError

from app.core.logging import configure_logging
from app.core.settings import Settings
from app.database.engine import Database
from app.modules.auth.passwords import PasswordService
from perf import DEFAULT_SEED
from perf.benchmark import DEFAULT_ITERATIONS, DEFAULT_WARMUP, run_benchmark
from perf.commerce_loader import clear_commerce, load_commerce, product_index
from perf.dataset import (
    DEFAULT_CUSTOMERS,
    DEFAULT_ORDERS,
    DEFAULT_PRODUCTS,
    DatasetSize,
    generate,
    write,
)
from perf.guard import RefusedError, ensure_perf_target
from perf.loader import load_dataset
from perf.workload import build_workload

logger = logging.getLogger("perf")
DEFAULT_OUTPUT_DIR = Path(".perf-data")
PASSWORD_VARIABLE = "PERF_CUSTOMER_PASSWORD"  # noqa: S105 - the variable's name, not a secret


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m perf", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, help_text in (
        ("generate", "write the dataset files (JSON Lines and manifest)"),
        ("load", "load products into the *_perf database"),
        ("benchmark", "benchmark catalog queries on the *_perf database"),
        (
            "workload",
            "write the seeded k6 request pool (reads product ids from the *_perf database)",
        ),
    ):
        command = commands.add_parser(name, help=help_text)
        command.add_argument("--seed", type=int, default=DEFAULT_SEED)
        if name == "load":
            command.add_argument(
                "--commerce",
                action="store_true",
                help=f"also load the customers and orders (password from ${PASSWORD_VARIABLE})",
            )
        if name == "workload":
            command.add_argument("--output", type=Path, required=True)
        if name != "benchmark":
            command.add_argument("--products", type=int, default=DEFAULT_PRODUCTS)
            command.add_argument("--customers", type=int, default=DEFAULT_CUSTOMERS)
            command.add_argument("--orders", type=int, default=DEFAULT_ORDERS)
        if name == "generate":
            command.add_argument("--output", type=Path, default=DEFAULT_OUTPUT_DIR)
        if name == "benchmark":
            command.add_argument("--output", type=Path, help="write the JSON result here")
            command.add_argument("--warmup", type=int, default=DEFAULT_WARMUP)
            command.add_argument("--iterations", type=int, default=DEFAULT_ITERATIONS)
    return parser


async def run_load(settings: Settings, args: argparse.Namespace, size: DatasetSize) -> None:
    started = time.perf_counter()
    dataset = generate(args.seed, size)
    logger.info("Generated dataset in %.1f s", time.perf_counter() - started)
    password_hash = await customer_password_hash() if args.commerce else None
    database = Database(settings)
    try:
        async with database.session() as session, session.begin():
            if password_hash is not None:
                await clear_commerce(session)  # orders reference the products being replaced
            counts = await load_dataset(session, dataset)
            if password_hash is not None:
                counts |= await load_commerce(session, dataset, password_hash)
    finally:
        await database.dispose()
    logger.info("Loaded in %.1f s: %s", time.perf_counter() - started, counts)


async def customer_password_hash() -> str:
    """Argon2id hash of the run-time customer password (never read from a file or logged)."""
    return await PasswordService().hash(os.environ[PASSWORD_VARIABLE])


async def run_workload(settings: Settings, args: argparse.Namespace, size: DatasetSize) -> None:
    dataset = generate(args.seed, size)
    database = Database(settings)
    try:
        async with database.session() as session:
            ids = {ext: pid for ext, (pid, _) in (await product_index(session)).items()}
    finally:
        await database.dispose()
    document = json.dumps(build_workload(args.seed, dataset, ids), sort_keys=True, indent=1)
    args.output.write_text(document + "\n", encoding="utf-8")
    logger.info("Wrote the workload to %s", args.output)


async def run_bench(settings: Settings, args: argparse.Namespace) -> None:
    database = Database(settings)
    try:
        report = await run_benchmark(database, args.seed, args.warmup, args.iterations)
    finally:
        await database.dispose()
    document = json.dumps(report, indent=2, sort_keys=True) + "\n"
    if args.output:
        args.output.write_text(document, encoding="utf-8")
    else:
        sys.stdout.write(document)


def main(argv: Sequence[str]) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)  # exits with status 2 on unknown arguments
    configure_logging("INFO", "console")
    size = DatasetSize()
    if args.command != "benchmark":
        try:
            size = DatasetSize(args.products, args.customers, args.orders)
        except ValueError as error:
            parser.error(str(error))
    if args.command == "generate":
        files = write(generate(args.seed, size), args.output)
        logger.info("Wrote %s to %s", ", ".join(sorted(files)), args.output)
        return 0
    try:
        settings = Settings()
    except ValidationError:
        logger.error("Refusing to run: invalid configuration")
        return 1
    try:
        ensure_perf_target(settings)
    except RefusedError as error:
        logger.error("%s", error)
        return 1
    if args.command == "load":
        if args.commerce and not os.environ.get(PASSWORD_VARIABLE):
            logger.error("%s must be set to load customers", PASSWORD_VARIABLE)
            return 1
        asyncio.run(run_load(settings, args, size))
    elif args.command == "workload":
        asyncio.run(run_workload(settings, args, size))
    else:
        asyncio.run(run_bench(settings, args))
    return 0
