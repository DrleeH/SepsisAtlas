"""Store pooled meta-analysis results for every eligible filter combination."""

from __future__ import annotations

import csv
import os
import sys
import time

import duckdb
import numpy as np

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "web", "backend"))

import meta_filters  # noqa: E402

DB = os.path.join(ROOT, "sepsis_expr_offline.duckdb")
OPTIONS = os.path.join(ROOT, "data", "meta_filter", "meta_filter_options.csv")
RUN_LEVELS = {"contrast", "species", "sample", "route", "time_bin"}


def selection_from_option(row: dict[str, str]) -> dict[str, str]:
    selection = {key: "All" for key in meta_filters.LEVELS}
    for key in meta_filters.LEVELS:
        if row["choice_level"] == key:
            selection[key] = row["choice_value"]
            break
        if row.get(key):
            selection[key] = row[key]
    return selection


def runnable_rows() -> list[dict[str, str]]:
    with open(OPTIONS, newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    kept = []
    seen = set()
    for row in rows:
        if row.get("eligible") != "1" or row.get("choice_level") not in RUN_LEVELS:
            continue
        selection = selection_from_option(row)
        key = meta_filters._pool_key(selection, 3)
        if key in seen:
            continue
        seen.add(key)
        kept.append(row)
    return kept


def main() -> None:
    rows = runnable_rows()
    con = duckdb.connect(DB)
    con.execute("DROP TABLE IF EXISTS meta_pool_gene")
    con.execute("DROP TABLE IF EXISTS meta_pool")
    con.execute(
        """
        CREATE TABLE meta_pool (
          pool_key VARCHAR PRIMARY KEY,
          effect_type VARCHAR,
          n_datasets INTEGER,
          n_genes INTEGER
        )
        """
    )
    con.execute(
        """
        CREATE TABLE meta_pool_gene (
          pool_key VARCHAR,
          gene_key VARCHAR,
          log_fc DOUBLE,
          se DOUBLE,
          ci_low DOUBLE,
          ci_high DOUBLE,
          p_value DOUBLE,
          fdr DOUBLE,
          i2 DOUBLE,
          n_studies INTEGER,
          sig BOOLEAN,
          PRIMARY KEY (pool_key, gene_key)
        )
        """
    )

    def q(sql, params=None):
        cur = con.execute(sql, params or [])
        if cur.description is None:
            return []
        cols = [item[0] for item in cur.description]
        return [dict(zip(cols, rec)) for rec in cur.fetchall()]

    def fetch_np(sql, params=None):
        return con.execute(sql, params or []).fetchnumpy()

    t_all = time.time()
    n_genes = 0
    for index, row in enumerate(rows, start=1):
        selection = selection_from_option(row)
        t0 = time.time()
        payload = meta_filters._compute_selection(selection, q, fetch_np, 3)
        genes = payload["genes"]
        pool_key = meta_filters._pool_key(selection, 3)
        con.execute(
            "INSERT INTO meta_pool VALUES (?, ?, ?, ?)",
            [pool_key, payload["effect_type"], len(payload["studies"]), len(genes)],
        )
        if genes:
            n = len(genes)
            con.register(
                "meta_batch",
                {
                    "pool_key": np.array([pool_key] * n, dtype=object),
                    "gene_key": np.array([item["gene_key"] for item in genes], dtype=object),
                    "log_fc": np.array([item["logFC"] for item in genes], dtype=np.float64),
                    "se": np.array([item["se"] for item in genes], dtype=np.float64),
                    "ci_low": np.array([item["ci_low"] for item in genes], dtype=np.float64),
                    "ci_high": np.array([item["ci_high"] for item in genes], dtype=np.float64),
                    "p_value": np.array([item["p_value"] for item in genes], dtype=np.float64),
                    "fdr": np.array([item["fdr"] for item in genes], dtype=np.float64),
                    "i2": np.array([item["I2"] for item in genes], dtype=np.float64),
                    "n_studies": np.array([item["n_studies"] for item in genes], dtype=np.int32),
                    "sig": np.array([bool(item["sig"]) for item in genes]),
                },
            )
            con.execute(
                """
                INSERT INTO meta_pool_gene
                SELECT pool_key, gene_key, log_fc, se, ci_low, ci_high, p_value, fdr, i2, n_studies, sig
                FROM meta_batch
                """
            )
        n_genes += len(genes)
        if index == 1 or index % 20 == 0 or index == len(rows):
            print(
                f"{index}/{len(rows)} {time.time() - t0:.1f}s genes={len(genes)} "
                f"{selection['module']}|{selection['treatment']}|{selection['contrast']}|{selection['species']}|{selection['sample']}|{selection['route']}|{selection['time_bin']}",
                flush=True,
            )
    con.execute("CHECKPOINT")
    size = con.execute(
        "SELECT database_size, free_blocks FROM pragma_database_size()"
    ).fetchone()
    print(
        f"BUILD_DONE pools={len(rows)} gene_rows={n_genes} seconds={time.time() - t_all:.0f} size={size}",
        flush=True,
    )
    con.close()


if __name__ == "__main__":
    main()
