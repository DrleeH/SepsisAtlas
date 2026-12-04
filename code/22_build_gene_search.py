"""Precompute per-gene module counts used by the all-module search."""

from __future__ import annotations

import os
import time

import duckdb

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
DB = os.environ.get("SEPSIS_DUCKDB", os.path.join(ROOT, "sepsis_expr_offline.duckdb"))

SQL = """
CREATE OR REPLACE TABLE gene_search AS
WITH limma_sig AS (
  SELECT e.gene_key, a.module, a.accession AS dataset
  FROM expr e
  JOIN analysis a USING (analysis_id)
  WHERE e.fdr < 0.05
    AND a.result_kind = 'limma'
    AND e.gene_key IS NOT NULL
    AND e.gene_key <> ''
),
limma_counts AS (
  SELECT gene_key,
         count(DISTINCT dataset) FILTER (WHERE module = 'Differential expression') AS n_de,
         count(DISTINCT dataset) FILTER (WHERE module = 'External stimulus') AS n_stimulus,
         count(DISTINCT dataset) FILTER (WHERE module = 'Genetic perturbation') AS n_perturbation
  FROM limma_sig
  GROUP BY 1
),
time_sets AS (
  SELECT gene_key, dataset
  FROM limma_sig
  WHERE module = 'Time series'
  UNION
  SELECT s.gene_key, a.accession AS dataset
  FROM patient_slope s
  JOIN analysis a USING (analysis_id)
  WHERE s.slope_fdr < 0.05
    AND s.gene_key IS NOT NULL
    AND s.gene_key <> ''
),
time_counts AS (
  SELECT gene_key, count(DISTINCT dataset) AS n_time
  FROM time_sets
  GROUP BY 1
),
prog_counts AS (
  SELECT o.gene_key, count(DISTINCT a.accession) AS n_prognosis
  FROM or_hr o
  JOIN analysis a USING (analysis_id)
  WHERE o.p_value < 0.05
    AND o.gene_key IS NOT NULL
    AND o.gene_key <> ''
  GROUP BY 1
),
paper_counts AS (
  SELECT gene_key, count(DISTINCT pubmed_id) AS n_papers
  FROM tm_text
  WHERE gene_key IS NOT NULL
    AND gene_key <> ''
    AND pubmed_id IS NOT NULL
    AND pubmed_id <> ''
  GROUP BY 1
),
present AS (
  SELECT gene_key FROM expr WHERE gene_key IS NOT NULL AND gene_key <> ''
  UNION
  SELECT gene_key FROM or_hr WHERE gene_key IS NOT NULL AND gene_key <> ''
  UNION
  SELECT gene_key FROM patient_slope WHERE gene_key IS NOT NULL AND gene_key <> ''
  UNION
  SELECT gene_key FROM tm_text WHERE gene_key IS NOT NULL AND gene_key <> ''
)
SELECT p.gene_key,
       coalesce(l.n_de, 0)::INTEGER AS n_de,
       coalesce(l.n_stimulus, 0)::INTEGER AS n_stimulus,
       coalesce(l.n_perturbation, 0)::INTEGER AS n_perturbation,
       coalesce(g.n_prognosis, 0)::INTEGER AS n_prognosis,
       coalesce(t.n_time, 0)::INTEGER AS n_time,
       coalesce(c.n_papers, 0)::INTEGER AS n_papers
FROM present p
LEFT JOIN limma_counts l USING (gene_key)
LEFT JOIN prog_counts g USING (gene_key)
LEFT JOIN time_counts t USING (gene_key)
LEFT JOIN paper_counts c USING (gene_key)
"""


def main() -> None:
    con = duckdb.connect(DB)
    con.execute("SET memory_limit='2500MB'")
    t0 = time.time()
    con.execute("DROP TABLE IF EXISTS gene_search")
    con.execute(SQL)
    con.execute("CREATE UNIQUE INDEX idx_gene_search_key ON gene_search(gene_key)")
    row = con.execute(
        """
        SELECT count(*) AS n,
               count(*) FILTER (WHERE gene_key = 'TNF') AS tnf
        FROM gene_search
        """
    ).fetchone()
    tnf = con.execute(
        """
        SELECT n_de, n_stimulus, n_perturbation, n_prognosis, n_time, n_papers
        FROM gene_search WHERE gene_key = 'TNF'
        """
    ).fetchone()
    con.execute("CHECKPOINT")
    print(f"BUILD_DONE genes={row[0]} seconds={time.time() - t0:.0f} TNF={tnf}")
    con.close()


if __name__ == "__main__":
    main()
