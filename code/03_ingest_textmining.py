#!/usr/bin/env python3
"""Rebuild text-mining tables from the supported PubTator relations."""

from __future__ import annotations

import argparse
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "web", "backend"))

import duckdb  # noqa: E402
import textmining  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--db",
        default=os.environ.get("SEPSIS_DUCKDB", os.path.join(ROOT, "sepsis_expr_offline.duckdb")),
    )
    parser.add_argument(
        "--relations",
        default=os.environ.get("SEPSIS_TM_RELATIONS", textmining.RELATIONS_TSV),
    )
    args = parser.parse_args()
    if not os.path.exists(args.db):
        print(f"missing duckdb: {args.db}", file=sys.stderr)
        return 1
    if not os.path.exists(args.relations):
        print(f"missing relations: {args.relations}", file=sys.stderr)
        return 1
    con = duckdb.connect(args.db)
    stats = textmining.ingest_relations(con, args.relations)
    con.execute("CHECKPOINT")
    con.close()
    print(
        "textmining",
        stats,
        "db_mb",
        round(os.path.getsize(args.db) / 1024**2, 1),
    )
    return 0 if stats.get("ready") else 2


if __name__ == "__main__":
    raise SystemExit(main())
