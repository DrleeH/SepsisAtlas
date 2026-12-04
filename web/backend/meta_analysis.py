"""Random-effects meta-analysis for curated DE cohorts."""

from __future__ import annotations

import csv
import math
import os
import threading
from typing import Any, Callable

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
COHORT_DIR = os.path.join(ROOT, "data", "clinical_info")

COHORTS = {
    "clinical_sepsis_whole_blood": {
        "id": "clinical_sepsis_whole_blood",
        "label": "Clinical sepsis vs control",
        "module": "Differential expression",
        "species": "Human",
        "sample_class": "Blood",
        "sample": "Whole blood",
        "file": "meta_cohort_clinical_sepsis_wb.csv",
        "description": (
            "Human whole-blood contrasts of clinical sepsis versus healthy or untreated "
            "controls. One contrast per dataset; LPS dose and time are not required."
        ),
    },
}

_cache: dict[str, dict[str, Any]] = {}
_cache_lock = threading.Lock()


def norm_ppf(p: float) -> float:
    """Acklam's inverse normal CDF."""
    if p <= 0.0 or p >= 1.0 or not math.isfinite(p):
        return float("nan")
    a = [
        -3.969683028665376e01,
        2.209460984245205e02,
        -2.759285104469687e02,
        1.383577518672690e02,
        -3.066479806614716e01,
        2.506628277459239e00,
    ]
    b = [
        -5.447609879822406e01,
        1.615858368580607e02,
        -1.556989798598866e02,
        6.680131188771972e01,
        -1.328068155288572e01,
    ]
    c = [
        -7.784894002430293e-03,
        -3.223964580411365e-01,
        -2.400758277161838e00,
        -2.549732539343734e00,
        4.374664141464968e00,
        2.938163982698783e00,
    ]
    d = [
        7.784695709041462e-03,
        3.224671290700398e-01,
        2.445134137142996e00,
        3.754408661907416e00,
    ]
    plow = 0.02425
    phigh = 1.0 - plow
    if p < plow:
        q = math.sqrt(-2.0 * math.log(p))
        return (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / (
            (((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1.0
        )
    if p > phigh:
        q = math.sqrt(-2.0 * math.log(1.0 - p))
        return -(((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / (
            (((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1.0
        )
    q = p - 0.5
    r = q * q
    return (
        (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5])
        * q
        / (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1.0)
    )


def norm_ppf_array(p):
    """Vectorized Acklam inverse normal CDF. Same coefficients as norm_ppf."""
    import numpy as np

    a = (
        -3.969683028665376e01,
        2.209460984245205e02,
        -2.759285104469687e02,
        1.383577518672690e02,
        -3.066479806614716e01,
        2.506628277459239e00,
    )
    b = (
        -5.447609879822406e01,
        1.615858368580607e02,
        -1.556989798598866e02,
        6.680131188771972e01,
        -1.328068155288572e01,
    )
    c = (
        -7.784894002430293e-03,
        -3.223964580411365e-01,
        -2.400758277161838e00,
        -2.549732539343734e00,
        4.374664141464968e00,
        2.938163982698783e00,
    )
    d = (
        7.784695709041462e-03,
        3.224671290700398e-01,
        2.445134137142996e00,
        3.754408661907416e00,
    )
    p = np.asarray(p, dtype=np.float64)
    out = np.empty(p.shape, dtype=np.float64)
    low = p < 0.02425
    high = p > 0.97575
    mid = ~(low | high)

    def tail(x):
        q = np.sqrt(-2.0 * np.log(x))
        num = (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5])
        den = ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1.0)
        return num / den

    if np.any(low):
        out[low] = tail(p[low])
    if np.any(high):
        out[high] = -tail(1.0 - p[high])
    if np.any(mid):
        q = p[mid] - 0.5
        r = q * q
        out[mid] = (
            (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5])
            * q
            / (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1.0)
        )
    return out


def load_cohort_rows(cohort_id: str) -> list[dict[str, str]]:
    info = COHORTS.get(cohort_id)
    if not info:
        raise KeyError(cohort_id)
    path = os.path.join(COHORT_DIR, info["file"])
    with open(path, newline="", encoding="utf-8-sig") as handle:
        return list(csv.DictReader(handle))


def list_cohorts() -> list[dict[str, Any]]:
    out = []
    for cid, info in COHORTS.items():
        rows = load_cohort_rows(cid)
        out.append(
            {
                **{k: v for k, v in info.items() if k != "file"},
                "n_datasets": len(rows),
            }
        )
    return out


def _bh_fdr(pvals: list[float]) -> list[float]:
    n = len(pvals)
    if not n:
        return []
    order = sorted(range(n), key=lambda i: pvals[i])
    fdr = [1.0] * n
    prev = 1.0
    for rank in range(n, 0, -1):
        i = order[rank - 1]
        val = pvals[i] * n / rank
        prev = min(prev, val)
        fdr[i] = min(1.0, prev)
    return fdr


def _dl_meta(effects: list[tuple[float, float]]) -> dict[str, float] | None:
    k = len(effects)
    if k < 2:
        return None
    weights = [1.0 / (se * se) for _, se in effects]
    ys = [yi for yi, _ in effects]
    sw = sum(weights)
    if sw <= 0:
        return None
    mu = sum(w * y for w, y in zip(weights, ys)) / sw
    q = sum(w * (y - mu) ** 2 for w, y in zip(weights, ys))
    c = sw - sum(w * w for w in weights) / sw
    tau2 = max(0.0, (q - (k - 1)) / c) if c > 0 else 0.0
    w2 = [1.0 / (se * se + tau2) for _, se in effects]
    sw2 = sum(w2)
    if sw2 <= 0:
        return None
    mu2 = sum(w * y for w, y in zip(w2, ys)) / sw2
    se2 = math.sqrt(1.0 / sw2)
    z = mu2 / se2 if se2 > 0 else 0.0
    p = math.erfc(abs(z) / math.sqrt(2.0))
    i2 = max(0.0, (q - (k - 1)) / q) * 100.0 if q > 0 else 0.0
    return {
        "logFC": mu2,
        "se": se2,
        "ci_low": mu2 - 1.96 * se2,
        "ci_high": mu2 + 1.96 * se2,
        "p_value": p,
        "tau2": tau2,
        "Q": q,
        "I2": i2,
        "n_studies": float(k),
    }


def run_cohort_meta(
    cohort_id: str,
    q_fn: Callable[[str, list[Any] | None], list[dict[str, Any]]],
    min_n: int = 3,
) -> dict[str, Any]:
    cache_key = f"{cohort_id}|min_n={min_n}"
    with _cache_lock:
        hit = _cache.get(cache_key)
        if hit is not None:
            return hit

    info = COHORTS[cohort_id]
    cohort_rows = load_cohort_rows(cohort_id)
    studies: list[dict[str, Any]] = []
    analysis_ids: list[int] = []
    for row in cohort_rows:
        found = q_fn(
            """
            SELECT analysis_id, accession, contrast, n_case, n_control
            FROM analysis
            WHERE module = 'Differential expression'
              AND accession = ?
              AND contrast = ?
            LIMIT 1
            """,
            [row["accession"], row["contrast"]],
        )
        if not found:
            continue
        rec = found[0]
        aid = int(rec["analysis_id"])
        analysis_ids.append(aid)
        studies.append(
            {
                "analysis_id": aid,
                "accession": rec["accession"],
                "contrast": rec["contrast"],
                "n_case": rec.get("n_case"),
                "n_control": rec.get("n_control"),
                "case": row.get("case") or "",
                "control": row.get("control") or "",
                "note": row.get("note") or "",
            }
        )
    if not analysis_ids:
        raise ValueError("no analyses matched the cohort")

    placeholders = ",".join(["?"] * len(analysis_ids))
    de_rows = q_fn(
        f"""
        SELECT analysis_id, gene, gene_key, logFC, p_value
        FROM de
        WHERE analysis_id IN ({placeholders})
          AND logFC IS NOT NULL
          AND p_value IS NOT NULL
          AND p_value > 0 AND p_value < 1
        """,
        analysis_ids,
    )

    by_gene: dict[str, list[tuple[float, float, str, int]]] = {}
    for row in de_rows:
        logfc = row.get("logFC")
        p = row.get("p_value")
        gk = (row.get("gene_key") or row.get("gene") or "").strip().upper()
        if not gk or logfc is None or p is None:
            continue
        try:
            logfc_f = float(logfc)
            p_f = float(p)
        except (TypeError, ValueError):
            continue
        z = abs(norm_ppf(1.0 - p_f / 2.0))
        if not (z > 0) or not math.isfinite(logfc_f):
            continue
        se = abs(logfc_f) / z
        if not (se > 0) or not math.isfinite(se):
            continue
        by_gene.setdefault(gk, []).append(
            (logfc_f, se, str(row.get("gene") or gk), int(row["analysis_id"]))
        )

    genes: list[dict[str, Any]] = []
    for gk, items in by_gene.items():
        if len(items) < min_n:
            continue
        meta = _dl_meta([(yi, se) for yi, se, _, _ in items])
        if not meta:
            continue
        genes.append(
            {
                "gene": items[0][2],
                "gene_key": gk,
                "logFC": meta["logFC"],
                "se": meta["se"],
                "ci_low": meta["ci_low"],
                "ci_high": meta["ci_high"],
                "p_value": meta["p_value"],
                "I2": meta["I2"],
                "n_studies": int(meta["n_studies"]),
            }
        )
    genes.sort(key=lambda r: r["p_value"])
    fdrs = _bh_fdr([float(r["p_value"]) for r in genes])
    for row, fdr in zip(genes, fdrs):
        row["fdr"] = fdr
        row["sig"] = bool(fdr < 0.05)

    n_up = sum(1 for r in genes if r["sig"] and r["logFC"] > 0)
    n_down = sum(1 for r in genes if r["sig"] and r["logFC"] < 0)
    n_ns = len(genes) - n_up - n_down

    payload = {
        "cohort": {
            **{k: v for k, v in info.items() if k != "file"},
            "n_datasets": len(studies),
            "min_n": min_n,
            "method": "DerSimonian–Laird random-effects meta-analysis of logFC; SE from two-sided P.",
        },
        "studies": studies,
        "summary": {
            "n_genes": len(genes),
            "n_up": n_up,
            "n_down": n_down,
            "n_ns": n_ns,
            "n_sig_fdr": sum(1 for r in genes if r["fdr"] < 0.05),
        },
        "genes": genes,
    }
    with _cache_lock:
        _cache[cache_key] = payload
    return payload


def gene_forest(
    cohort_id: str,
    gene: str,
    q_fn: Callable[[str, list[Any] | None], list[dict[str, Any]]],
    min_n: int = 3,
) -> dict[str, Any]:
    payload = run_cohort_meta(cohort_id, q_fn, min_n=min_n)
    key = gene.strip().upper()
    studies = {s["analysis_id"]: s for s in payload["studies"]}
    aids = list(studies)
    if not aids:
        return {"gene": gene, "gene_key": key, "points": [], "meta": None}
    placeholders = ",".join(["?"] * len(aids))
    rows = q_fn(
        f"""
        SELECT analysis_id, gene, gene_key, logFC, p_value, fdr
        FROM de
        WHERE analysis_id IN ({placeholders})
          AND upper(gene_key) = ?
          AND logFC IS NOT NULL
          AND p_value IS NOT NULL
          AND p_value > 0 AND p_value < 1
        """,
        aids + [key],
    )
    points = []
    effects: list[tuple[float, float]] = []
    for row in rows:
        aid = int(row["analysis_id"])
        study = studies.get(aid)
        if not study:
            continue
        logfc = float(row["logFC"])
        p = float(row["p_value"])
        z = abs(norm_ppf(1.0 - p / 2.0))
        if not (z > 0):
            continue
        se = abs(logfc) / z
        effects.append((logfc, se))
        points.append(
            {
                "dataset": study["accession"],
                "contrast": study["contrast"],
                "analysis_id": aid,
                "logFC": logfc,
                "ci_low": logfc - 1.96 * se,
                "ci_high": logfc + 1.96 * se,
                "p_value": p,
                "fdr": row.get("fdr"),
                "n_case": study.get("n_case"),
                "n_control": study.get("n_control"),
            }
        )
    points.sort(key=lambda r: r["dataset"])
    meta = _dl_meta(effects) if len(effects) >= 2 else None
    meta_row = next((g for g in payload["genes"] if g["gene_key"] == key), None)
    return {
        "gene": (rows[0]["gene"] if rows else gene),
        "gene_key": key,
        "points": points,
        "meta": meta_row
        or (
            {
                "gene": gene,
                "gene_key": key,
                **meta,
                "fdr": None,
                "sig": False,
            }
            if meta
            else None
        ),
    }
