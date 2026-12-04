"""Callable meta-analysis filters and selection-based random-effects runs."""

from __future__ import annotations

import csv
import hashlib
import math
import os
import pickle
import threading
from collections import OrderedDict
from typing import Any, Callable

import meta_analysis

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
FILTER_DIR = os.path.join(ROOT, "data", "meta_filter")
LEVELS = ("module", "treatment", "contrast", "species", "sample", "route", "time_bin")
ALL = "All"
MIN_DATASETS = 3

EFFECT_LABEL = {
    "logFC": "logFC",
    "logOR": "log odds ratio",
    "logHR": "log hazard ratio",
    "slope": "slope",
}

_lock = threading.Lock()
_tags: list[dict[str, str]] | None = None
_options: list[dict[str, str]] | None = None
_levels: list[dict[str, str]] | None = None
_meta_cache: OrderedDict[str, dict[str, Any]] = OrderedDict()
_inflight: dict[str, dict[str, Any]] = {}
_CACHE_MAX = 8
_CACHE_DIR = os.path.join(os.path.dirname(__file__), "..", ".meta_cache")
_cache_pruned = False


def _load() -> None:
    global _tags, _options, _levels
    if _tags is not None:
        return
    with open(os.path.join(FILTER_DIR, "meta_analysis_tags.csv"), newline="", encoding="utf-8") as handle:
        _tags = list(csv.DictReader(handle))
    with open(os.path.join(FILTER_DIR, "meta_filter_options.csv"), newline="", encoding="utf-8") as handle:
        _options = list(csv.DictReader(handle))
    with open(os.path.join(FILTER_DIR, "meta_filter_levels.csv"), newline="", encoding="utf-8") as handle:
        _levels = list(csv.DictReader(handle))


def _norm(value: str | None) -> str:
    text = (value or "").strip()
    return "" if text in {"", ALL} else text


def _parent_ok(row: dict[str, str], selection: dict[str, str], level: str) -> bool:
    if row.get("choice_level") != level:
        return False
    index = LEVELS.index(level)
    for key in LEVELS[:index]:
        wanted = _norm(selection.get(key))
        have = row.get(key) or ""
        if wanted:
            if have != wanted:
                return False
        elif have:
            return False
    for key in LEVELS[index + 1 :]:
        if row.get(key):
            return False
    return True


def choices(selection: dict[str, str]) -> dict[str, Any]:
    _load()
    assert _options is not None and _levels is not None
    out: dict[str, list[dict[str, Any]]] = {}
    for level in LEVELS:
        rows = [row for row in _options if _parent_ok(row, selection, level)]
        items = [
            {
                "value": row["choice_value"],
                "n_datasets": int(row["n_datasets"] or 0),
                "n_analyses": int(row["n_analyses"] or 0),
                "eligible": row.get("eligible") == "1",
                "match_field": row.get("match_field") or level,
            }
            for row in rows
        ]
        items.sort(key=lambda item: (-item["n_datasets"], item["value"]))
        out[level] = items
    matched = select_tags(selection) if _norm(selection.get("contrast")) else []
    effect = matched[0]["effect_type"] if matched else "logFC"
    datasets = len({row["accession"] for row in matched if row.get("accession")})
    return {
        "levels": _levels,
        "choices": out,
        "pool": {
            "n_datasets": datasets,
            "n_analyses": len(matched),
            "eligible": datasets >= MIN_DATASETS,
            "effect_type": effect,
            "effect_label": EFFECT_LABEL.get(effect, effect),
            "min_datasets": MIN_DATASETS,
        },
    }


def select_tags(selection: dict[str, str]) -> list[dict[str, str]]:
    _load()
    assert _tags is not None
    module = _norm(selection.get("module"))
    treatment = _norm(selection.get("treatment"))
    contrast = _norm(selection.get("contrast"))
    species = _norm(selection.get("species"))
    sample = _norm(selection.get("sample"))
    route = _norm(selection.get("route"))
    time_bin = _norm(selection.get("time_bin"))
    if not module or not treatment or not contrast:
        return []
    kept: list[dict[str, str]] = []
    for row in _tags:
        if row["module"] != module:
            continue
        if treatment == "Fungal":
            if row["treatment_family"] != "Fungal":
                continue
        elif row["treatment"] != treatment:
            continue
        if contrast not in {row["contrast"], row["contrast_broad"]}:
            continue
        if species and row["species"] != species:
            continue
        if sample and row["sample"] != sample:
            continue
        if route and row["route"] != route:
            continue
        if time_bin and row["time_bin"] != time_bin:
            continue
        kept.append(row)
    return kept


def _one_per_dataset(
    tags: list[dict[str, str]],
    q_fn: Callable[[str, list[Any] | None], list[dict[str, Any]]],
) -> list[dict[str, Any]]:
    ids = [int(row["analysis_id"]) for row in tags]
    if not ids:
        return []
    placeholders = ",".join(["?"] * len(ids))
    found = q_fn(
        f"""
        SELECT analysis_id, accession, contrast, n_case, n_control, species, sample_detail
        FROM analysis
        WHERE analysis_id IN ({placeholders})
        """,
        ids,
    )
    by_acc: dict[str, dict[str, Any]] = {}
    for row in found:
        acc = str(row.get("accession") or "")
        if not acc:
            continue
        score = int(row.get("n_case") or 0) + int(row.get("n_control") or 0)
        current = by_acc.get(acc)
        if current is None or score > current["_score"] or (
            score == current["_score"] and int(row["analysis_id"]) < int(current["analysis_id"])
        ):
            by_acc[acc] = {**row, "_score": score}
    studies = list(by_acc.values())
    for row in studies:
        row.pop("_score", None)
    studies.sort(key=lambda row: str(row.get("accession")))
    return studies


def _effect_sql(effect_table: str) -> str:
    if effect_table == "or_hr":
        return """
            SELECT analysis_id, gene, gene_key, effect AS logFC, p_value, fdr, ci_low, ci_high
            FROM or_hr
        """
    if effect_table == "patient_slope":
        return """
            SELECT analysis_id, gene, gene_key, mean_slope AS logFC, slope_p AS p_value,
                   slope_fdr AS fdr, NULL AS ci_low, NULL AS ci_high
            FROM patient_slope
        """
    return """
        SELECT analysis_id, gene, gene_key, logFC, p_value, fdr, NULL AS ci_low, NULL AS ci_high
        FROM de
    """


def _se(effect: float, p_value: float, ci_low: Any, ci_high: Any) -> float | None:
    try:
        lo = float(ci_low) if ci_low is not None else float("nan")
        hi = float(ci_high) if ci_high is not None else float("nan")
    except (TypeError, ValueError):
        lo, hi = float("nan"), float("nan")
    if math.isfinite(lo) and math.isfinite(hi) and hi > lo:
        return (hi - lo) / (2 * 1.96)
    if not (0 < p_value < 1) or not math.isfinite(effect):
        return None
    z = abs(meta_analysis.norm_ppf(1.0 - p_value / 2.0))
    if not (z > 0):
        return None
    se = abs(effect) / z
    if not (se > 0) or not math.isfinite(se):
        return None
    return se


def _selection_key(selection: dict[str, str]) -> str:
    return "|".join(selection.get(key) or ALL for key in LEVELS)


def _db_stamp() -> str:
    path = os.path.join(ROOT, "sepsis_expr_offline.duckdb")
    try:
        st = os.stat(path)
    except OSError:
        return "0"
    return f"{st.st_mtime_ns}-{st.st_size}"


def _cache_file(key: str) -> str:
    stamp = _db_stamp()
    digest = hashlib.sha1(f"v1|{stamp}|{key}".encode()).hexdigest()
    return os.path.join(_CACHE_DIR, f"{stamp}-{digest}.pkl")


def _prune_cache(stamp: str) -> None:
    global _cache_pruned
    if _cache_pruned:
        return
    _cache_pruned = True
    try:
        names = os.listdir(_CACHE_DIR)
    except OSError:
        return
    prefix = f"{stamp}-"
    for name in names:
        if name.endswith(".pkl") and not name.startswith(prefix):
            try:
                os.remove(os.path.join(_CACHE_DIR, name))
            except OSError:
                pass


def _disk_load(key: str) -> dict[str, Any] | None:
    path = _cache_file(key)
    if not os.path.isfile(path):
        return None
    try:
        with open(path, "rb") as handle:
            payload = pickle.load(handle)
    except (OSError, pickle.PickleError, EOFError):
        return None
    if not isinstance(payload, dict) or "genes" not in payload:
        return None
    return payload


def _disk_store(key: str, payload: dict[str, Any]) -> None:
    path = _cache_file(key)
    stamp = path.rsplit("/", 1)[-1].split("-", 1)[0]
    try:
        os.makedirs(_CACHE_DIR, exist_ok=True)
        _prune_cache(stamp)
        tmp = path + ".tmp"
        with open(tmp, "wb") as handle:
            pickle.dump(payload, handle, protocol=pickle.HIGHEST_PROTOCOL)
        os.replace(tmp, path)
    except OSError:
        return


def _remember(key: str, payload: dict[str, Any]) -> None:
    _meta_cache[key] = payload
    _meta_cache.move_to_end(key)
    while len(_meta_cache) > _CACHE_MAX:
        _meta_cache.popitem(last=False)


def _column_sql(effect_table: str, marks: str) -> str:
    if effect_table == "or_hr":
        return f"""
            SELECT upper(trim(coalesce(nullif(gene_key, ''), gene))) AS gene_key,
                   effect AS logFC, p_value, ci_low, ci_high
            FROM or_hr
            WHERE analysis_id IN ({marks})
              AND effect IS NOT NULL AND p_value > 0 AND p_value < 1
            ORDER BY 1
        """
    if effect_table == "patient_slope":
        return f"""
            SELECT upper(trim(coalesce(nullif(gene_key, ''), gene))) AS gene_key,
                   mean_slope AS logFC, slope_p AS p_value
            FROM patient_slope
            WHERE analysis_id IN ({marks})
              AND mean_slope IS NOT NULL AND slope_p > 0 AND slope_p < 1
            ORDER BY 1
        """
    return f"""
        SELECT upper(trim(coalesce(nullif(gene_key, ''), gene))) AS gene_key,
               logFC, p_value
        FROM de
        WHERE analysis_id IN ({marks})
          AND logFC IS NOT NULL AND p_value > 0 AND p_value < 1
        ORDER BY 1
    """


def _as_float64(col):
    import numpy as np

    if np.ma.isMaskedArray(col):
        return np.ma.filled(np.ma.asarray(col, dtype=np.float64), np.nan)
    return np.asarray(col, dtype=np.float64)


def _genes_from_columns(cols: dict[str, Any], min_n: int) -> list[dict[str, Any]]:
    import numpy as np

    gk = np.asarray(cols["gene_key"])
    y = _as_float64(cols["logFC"])
    p = _as_float64(cols["p_value"])
    pp = 1.0 - p * 0.5
    finite_p = (pp > 0.0) & (pp < 1.0) & np.isfinite(y)
    z = np.zeros(y.shape, dtype=np.float64)
    if np.any(finite_p):
        z[finite_p] = np.abs(meta_analysis.norm_ppf_array(pp[finite_p]))
    se = np.zeros(y.shape, dtype=np.float64)
    np.divide(np.abs(y), z, out=se, where=z > 0)
    if "ci_low" in cols:
        lo = _as_float64(cols["ci_low"])
        hi = _as_float64(cols["ci_high"])
        half = (hi - lo) / (2.0 * 1.96)
        use = np.isfinite(half) & (half > 0) & np.isfinite(lo) & np.isfinite(hi) & (hi > lo)
        se = np.where(use, half, se)
        ok = np.isfinite(y) & np.isfinite(se) & (se > 0) & (use | ((z > 0) & finite_p))
    else:
        ok = finite_p & (z > 0) & np.isfinite(se) & (se > 0)
    gk = gk[ok]
    ys = y[ok]
    ss = se[ok]
    genes: list[dict[str, Any]] = []
    n = int(len(gk))
    i = 0
    while i < n:
        key = str(gk[i] or "").strip()
        j = i + 1
        while j < n and str(gk[j] or "").strip() == key:
            j += 1
        if key and j - i >= min_n:
            meta = meta_analysis._dl_meta(list(zip(ys[i:j].tolist(), ss[i:j].tolist())))
            if meta:
                genes.append(
                    {
                        "gene": key,
                        "gene_key": key,
                        "logFC": meta["logFC"],
                        "se": meta["se"],
                        "ci_low": meta["ci_low"],
                        "ci_high": meta["ci_high"],
                        "p_value": meta["p_value"],
                        "I2": meta["I2"],
                        "n_studies": int(meta["n_studies"]),
                    }
                )
        i = j
    genes.sort(key=lambda row: row["p_value"])
    fdrs = meta_analysis._bh_fdr([float(row["p_value"]) for row in genes])
    for row, fdr in zip(genes, fdrs):
        row["fdr"] = fdr
        row["sig"] = bool(fdr < 0.05)
    return genes


def _payload(selection: dict[str, str], effect_type: str, studies: list[dict[str, Any]], genes: list[dict[str, Any]]) -> dict[str, Any]:
    label = EFFECT_LABEL.get(effect_type, effect_type)
    return {
        "selection": {key: selection.get(key) or ALL for key in LEVELS},
        "effect_type": effect_type,
        "effect_label": label,
        "studies": studies,
        "genes": genes,
        "method": (
            f"DerSimonian–Laird random-effects meta-analysis of {label}. "
            "One contrast per dataset. Standard errors come from the confidence interval when present, otherwise from the two-sided P value."
        ),
    }


def _compute_selection(
    selection: dict[str, str],
    q_fn: Callable[[str, list[Any] | None], list[dict[str, Any]]],
    fetch_np: Callable[[str, list[Any] | None], dict[str, Any]] | None,
    min_n: int,
) -> dict[str, Any]:
    tags = select_tags(selection)
    if not tags:
        raise ValueError("no analyses match this selection")
    studies = _one_per_dataset(tags, q_fn)
    if len(studies) < MIN_DATASETS:
        raise ValueError("fewer than 3 datasets")
    effect_table = tags[0]["effect_table"]
    effect_type = tags[0]["effect_type"]
    ids = [int(row["analysis_id"]) for row in studies]
    if fetch_np is not None:
        marks = ",".join(["?"] * len(ids))
        cols = fetch_np(_column_sql(effect_table, marks), ids)
        genes = _genes_from_columns(cols, min_n)
        return _payload(selection, effect_type, studies, genes)
    placeholders = ",".join(["?"] * len(ids))
    rows = q_fn(
        f"""
        SELECT * FROM (
            {_effect_sql(effect_table)}
        ) effects
        WHERE analysis_id IN ({placeholders})
          AND logFC IS NOT NULL
          AND p_value IS NOT NULL
          AND p_value > 0 AND p_value < 1
        """,
        ids,
    )
    by_gene: dict[str, list[tuple[float, float, str]]] = {}
    for row in rows:
        gk = str(row.get("gene_key") or row.get("gene") or "").strip().upper()
        if not gk or row.get("logFC") is None or row.get("p_value") is None:
            continue
        try:
            effect = float(row["logFC"])
            p_value = float(row["p_value"])
        except (TypeError, ValueError):
            continue
        se = _se(effect, p_value, row.get("ci_low"), row.get("ci_high"))
        if se is None:
            continue
        by_gene.setdefault(gk, []).append((effect, se, str(row.get("gene") or gk)))
    genes = []
    for gk, items in by_gene.items():
        if len(items) < min_n:
            continue
        meta = meta_analysis._dl_meta([(yi, se) for yi, se, _ in items])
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
    genes.sort(key=lambda row: row["p_value"])
    fdrs = meta_analysis._bh_fdr([float(row["p_value"]) for row in genes])
    for row, fdr in zip(genes, fdrs):
        row["fdr"] = fdr
        row["sig"] = bool(fdr < 0.05)
    return _payload(selection, effect_type, studies, genes)


def run_selection(
    selection: dict[str, str],
    q_fn: Callable[[str, list[Any] | None], list[dict[str, Any]]],
    min_n: int = 3,
    fetch_np: Callable[[str, list[Any] | None], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    key = _selection_key(selection) + f"|min={min_n}"
    with _lock:
        hit = _meta_cache.get(key)
        if hit is not None:
            _meta_cache.move_to_end(key)
            return hit
        slot = _inflight.get(key)
        if slot is None:
            slot = {"event": threading.Event(), "error": None}
            _inflight[key] = slot
            owner = True
        else:
            owner = False
    if not owner:
        slot["event"].wait(timeout=180)
        with _lock:
            hit = _meta_cache.get(key)
        if hit is not None:
            return hit
        if slot.get("error") is not None:
            raise slot["error"]
        raise RuntimeError("meta selection failed")
    try:
        cached = _disk_load(key)
        if cached is None:
            cached = _compute_selection(selection, q_fn, fetch_np, min_n)
            _disk_store(key, cached)
        with _lock:
            _remember(key, cached)
        return cached
    except Exception as exc:
        slot["error"] = exc
        raise
    finally:
        with _lock:
            _inflight.pop(key, None)
        slot["event"].set()


def _effect_rows(
    q_fn: Callable[[str, list[Any] | None], list[dict[str, Any]]],
    table: str,
    ids: list[int],
    keys: list[str],
) -> list[dict[str, Any]]:
    if not ids or not keys:
        return []
    id_marks = ",".join(["?"] * len(ids))
    key_marks = ",".join(["?"] * len(keys))
    if table == "or_hr":
        body = f"""
            SELECT analysis_id, gene, gene_key, effect AS logFC, p_value, fdr, ci_low, ci_high
            FROM or_hr
            WHERE analysis_id IN ({id_marks})
              AND upper(gene_key) IN ({key_marks})
              AND effect IS NOT NULL AND p_value > 0 AND p_value < 1
        """
    elif table == "patient_slope":
        body = f"""
            SELECT analysis_id, gene, gene_key, mean_slope AS logFC, slope_p AS p_value,
                   slope_fdr AS fdr, NULL AS ci_low, NULL AS ci_high
            FROM patient_slope
            WHERE analysis_id IN ({id_marks})
              AND upper(gene_key) IN ({key_marks})
              AND mean_slope IS NOT NULL AND slope_p > 0 AND slope_p < 1
        """
    else:
        body = f"""
            SELECT analysis_id, gene, gene_key, logFC, p_value, fdr, NULL AS ci_low, NULL AS ci_high
            FROM de
            WHERE analysis_id IN ({id_marks})
              AND upper(gene_key) IN ({key_marks})
              AND logFC IS NOT NULL AND p_value > 0 AND p_value < 1
        """
    return q_fn(body, ids + keys)


def _pool_key(selection: dict[str, str], min_n: int) -> str:
    return _selection_key(selection) + f"|min={min_n}"


def _stored_pool(
    q_fn: Callable[[str, list[Any] | None], list[dict[str, Any]]],
    pool_key: str,
    gene_key: str,
) -> tuple[str, dict[str, Any] | None] | None:
    """Return the precomputed effect type and one gene, or None if this pool was not stored."""
    try:
        ready = q_fn("SELECT effect_type FROM meta_pool WHERE pool_key = ?", [pool_key])
    except Exception:
        return None
    if not ready:
        return None
    rows = q_fn(
        """
        SELECT gene_key, log_fc AS logFC, se, ci_low, ci_high, p_value, fdr,
               i2 AS I2, n_studies, sig
        FROM meta_pool_gene
        WHERE pool_key = ? AND gene_key = ?
        """,
        [pool_key, gene_key],
    )
    row = None
    if rows:
        row = rows[0]
        row["gene"] = row["gene_key"]
        row["n_studies"] = int(row["n_studies"])
        row["sig"] = bool(row["sig"])
    return str(ready[0]["effect_type"]), row


def _stored_fdr(
    q_fn: Callable[[str, list[Any] | None], list[dict[str, Any]]],
    pool_key: str,
    exclude: set[str],
    p_value: float,
) -> float:
    if exclude:
        marks = ",".join(["?"] * len(exclude))
        sql = f"SELECT p_value FROM meta_pool_gene WHERE pool_key = ? AND gene_key NOT IN ({marks})"
        params: list[Any] = [pool_key, *sorted(exclude)]
    else:
        sql = "SELECT p_value FROM meta_pool_gene WHERE pool_key = ?"
        params = [pool_key]
    family = [float(row["p_value"]) for row in q_fn(sql, params) if row.get("p_value") is not None]
    family.append(float(p_value))
    return float(meta_analysis._bh_fdr(family)[-1])


def gene_forest(
    selection: dict[str, str],
    gene: str,
    q_fn: Callable[[str, list[Any] | None], list[dict[str, Any]]],
    min_n: int = 3,
    resolved: dict[str, Any] | None = None,
    fetch_np: Callable[[str, list[Any] | None], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    key = gene.strip().upper()
    info = resolved or {}
    human_keys = [str(item).upper() for item in info.get("human_keys") or [key]]
    mouse_keys = [str(item).upper() for item in info.get("mouse_keys") or [key]]
    display = str(info.get("display") or key)
    stored = _stored_pool(q_fn, _pool_key(selection, min_n), key)
    stored_meta: dict[str, Any] | None = None
    gene_rows: list[dict[str, Any]] | None = None
    if stored is None:
        payload = run_selection(selection, q_fn, min_n=min_n, fetch_np=fetch_np)
        effect_type = payload["effect_type"]
        effect_label = payload["effect_label"]
        method = payload["method"]
        studies = {int(row["analysis_id"]): row for row in payload["studies"]}
        gene_rows = payload["genes"]
    else:
        effect_type, stored_meta = stored
        tags = select_tags(selection)
        if not tags:
            raise ValueError("no analyses match this selection")
        studies = {int(row["analysis_id"]): row for row in _one_per_dataset(tags, q_fn)}
        effect_label = EFFECT_LABEL.get(effect_type, effect_type)
        method = (
            f"DerSimonian–Laird random-effects meta-analysis of {effect_label}. "
            "One contrast per dataset. Standard errors come from the confidence interval when present, otherwise from the two-sided P value."
        )
    table = select_tags(selection)[0]["effect_table"]
    same_keys = set(human_keys) == set(mouse_keys)
    if same_keys:
        rows = _effect_rows(q_fn, table, list(studies), human_keys)
    else:
        human_ids = [aid for aid, study in studies.items() if study.get("species") == "Human"]
        mouse_ids = [aid for aid, study in studies.items() if study.get("species") == "Mouse"]
        rows = _effect_rows(q_fn, table, human_ids, human_keys)
        rows.extend(_effect_rows(q_fn, table, mouse_ids, mouse_keys))
    prefer = [item.upper() for item in (info.get("human_symbol"), info.get("mouse_symbol"), display) if item]
    rank = {symbol: index for index, symbol in enumerate(prefer)}
    rows.sort(key=lambda row: rank.get(str(row.get("gene_key") or "").upper(), 50))
    seen: set[int] = set()
    points = []
    for row in rows:
        aid = int(row["analysis_id"])
        if aid in seen or aid not in studies:
            continue
        seen.add(aid)
        effect = float(row["logFC"])
        p_value = float(row["p_value"])
        se = _se(effect, p_value, row.get("ci_low"), row.get("ci_high"))
        if se is None:
            continue
        study = studies[aid]
        points.append(
            {
                "dataset": study["accession"],
                "contrast": study["contrast"],
                "analysis_id": aid,
                "gene": row.get("gene") or display,
                "logFC": effect,
                "ci_low": effect - 1.96 * se,
                "ci_high": effect + 1.96 * se,
                "p_value": p_value,
                "fdr": row.get("fdr"),
                "n_case": study.get("n_case"),
                "n_control": study.get("n_control"),
            }
        )
    points.sort(key=lambda row: float(row["logFC"]), reverse=True)
    expanded = set(human_keys) | set(mouse_keys)
    if expanded == {key}:
        if stored is None:
            meta_row = next((item for item in (gene_rows or []) if item["gene_key"] == key), None)
        else:
            meta_row = stored_meta
    elif len(points) < min_n:
        meta_row = None
    else:
        pooled = meta_analysis._dl_meta([(float(row["logFC"]), _se_of_point(row)) for row in points])
        meta_row = None
        if pooled:
            if stored is None:
                family = [
                    float(item["p_value"])
                    for item in (gene_rows or [])
                    if item["gene_key"] not in expanded and item.get("p_value") is not None
                ]
                family.append(float(pooled["p_value"]))
                fdr = meta_analysis._bh_fdr(family)[-1]
            else:
                fdr = _stored_fdr(q_fn, _pool_key(selection, min_n), expanded, float(pooled["p_value"]))
            meta_row = {
                "gene": display,
                "gene_key": (info.get("human_symbol") or info.get("mouse_symbol") or display).upper(),
                "logFC": pooled["logFC"],
                "se": pooled["se"],
                "ci_low": pooled["ci_low"],
                "ci_high": pooled["ci_high"],
                "p_value": pooled["p_value"],
                "fdr": fdr,
                "I2": pooled["I2"],
                "n_studies": int(pooled["n_studies"]),
                "sig": bool(fdr < 0.05),
            }
    return {
        "gene": display if info.get("display") else (rows[0]["gene"] if rows else gene),
        "gene_key": key,
        "resolution": info.get("note") or "",
        "effect_type": effect_type,
        "effect_label": effect_label,
        "method": method,
        "n_datasets": len(studies),
        "points": points,
        "meta": meta_row,
    }


def _se_of_point(row: dict[str, Any]) -> float:
    effect = float(row["logFC"])
    half = (float(row["ci_high"]) - float(row["ci_low"])) / (2 * 1.96)
    if half > 0 and math.isfinite(half):
        return half
    se = _se(effect, float(row["p_value"]), None, None)
    return se if se is not None else 1.0
