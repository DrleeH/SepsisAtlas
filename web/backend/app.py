#!/usr/bin/env python3
"""Sepsis Atlas API — read-only DuckDB warehouse for mapped GEO mRNA analyses."""

from __future__ import annotations

import csv
import io
import json
import math
import os
import re
import threading
from typing import Any

import duckdb
from fastapi import Body, FastAPI, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse

import ask_sql
import gene_ask
import meta_analysis
import meta_filters
import textmining
import visits

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
DB_PATH = os.environ.get("SEPSIS_DUCKDB", os.path.join(ROOT, "sepsis_expr_offline.duckdb"))
CLINICAL_PATH = os.path.join(ROOT, "data", "clinical_info", "de_clinical_info_en.csv")
STIMULUS_PATH = os.path.join(ROOT, "data", "clinical_info", "stimulus_clinical_info_en.csv")
PERTURB_PATH = os.path.join(ROOT, "data", "clinical_info", "perturb_clinical_info_en.csv")
TS_PATH = os.path.join(ROOT, "data", "clinical_info", "ts_clinical_info_en.csv")
PROG_NOTE_PATH = os.path.join(ROOT, "data", "clinical_info", "prognosis_notes.json")

MODULES = [
    "Differential expression",
    "External stimulus",
    "Genetic perturbation",
    "Prognosis",
    "Time series",
]

DE_COLS = [
    "module",
    "dataset",
    "contrast",
    "stratum",
    "species",
    "sample_type",
    "sample_detail",
    "case_group",
    "control_group",
    "n_case",
    "n_control",
    "gene",
    "gene_key",
    "logFC",
    "p_value",
    "fdr",
    "analysis_id",
]

OR_COLS = [
    "module",
    "dataset",
    "contrast",
    "species",
    "sample_type",
    "sample_detail",
    "case_group",
    "control_group",
    "n_case",
    "n_control",
    "gene",
    "gene_key",
    "effect",
    "ci_low",
    "ci_high",
    "p_value",
    "fdr",
    "status",
    "analysis_id",
    "result_kind",
]

SLOPE_COLS = [
    "dataset",
    "stratum",
    "species",
    "sample_type",
    "sample_detail",
    "gene",
    "gene_key",
    "mean_slope",
    "n_patients",
    "slope_t",
    "slope_p",
    "slope_fdr",
    "mean_rho",
    "median_rho",
    "analysis_id",
]

_lock = threading.Lock()
_stats: dict[str, Any] = {}

SEARCH_MODULES = [
    "Differential expression",
    "External stimulus",
    "Genetic perturbation",
    "Prognosis",
    "Time series",
]
P_CUT = 0.05
FDR_CUT = 0.05
DOWNLOADS_ENABLED = False

app = FastAPI(title="Sepsis Atlas", version="0.2.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

con = duckdb.connect(DB_PATH, read_only=True)
_duck_mem = os.environ.get("SEPSIS_DUCKDB_MEMORY", "").strip()
if _duck_mem and re.fullmatch(r"\d+(?:\.\d+)?(?:MB|GB|MiB|GiB)", _duck_mem, flags=re.IGNORECASE):
    con.execute(f"SET memory_limit='{_duck_mem}'")


def clean(v: Any) -> Any:
    if isinstance(v, float):
        if math.isnan(v) or math.isinf(v):
            return None
        return float(v)
    if v is None:
        return None
    if isinstance(v, bytes):
        return v.decode("utf-8", "replace")
    return v


def rows_to_dicts(cur) -> list[dict[str, Any]]:
    cols = [d[0] for d in cur.description]
    out = []
    for rec in cur.fetchall():
        out.append({c: clean(v) for c, v in zip(cols, rec)})
    return out


def q(sql: str, params: list[Any] | None = None) -> list[dict[str, Any]]:
    with _lock:
        cur = con.execute(sql, params or [])
        return rows_to_dicts(cur)


def q1(sql: str, params: list[Any] | None = None) -> dict[str, Any] | None:
    rows = q(sql, params)
    return rows[0] if rows else None


def fetch_np(sql: str, params: list[Any] | None = None):
    with _lock:
        return con.execute(sql, params or []).fetchnumpy()


_note_cache: dict[int, str] = {}


def gene_key(symbol: str) -> str:
    g = (symbol or "").strip().upper()
    if not g:
        raise HTTPException(400, "gene is required")
    if len(g) > 40:
        raise HTTPException(400, "gene symbol too long")
    return g


def require_module(module: str) -> str:
    if module not in MODULES:
        raise HTTPException(400, f"unknown module: {module}")
    return module


def require_downloads() -> None:
    if not DOWNLOADS_ENABLED:
        raise HTTPException(403, "Downloads are temporarily closed.")


def analysis_row(aid: int) -> dict[str, Any]:
    row = q1("SELECT * FROM analysis WHERE analysis_id = ?", [aid])
    if not row:
        raise HTTPException(404, "analysis not found")
    return row


def table_for_kind(kind: str) -> tuple[str, str, list[str]]:
    if kind == "limma":
        return "de", "de", ["gene", "logFC", "p_value", "fdr"]
    if kind in ("OR", "HR"):
        return "or_hr", "or_hr", ["gene", "effect", "ci_low", "ci_high", "p_value", "fdr"]
    if kind == "slope":
        return (
            "ts_slope",
            "ts_slope",
            [
                "gene",
                "mean_slope",
                "n_patients",
                "slope_t",
                "slope_p",
                "slope_fdr",
                "mean_rho",
                "median_rho",
            ],
        )
    raise HTTPException(400, f"unknown result kind: {kind}")


def _warm_meta() -> None:
    selection = {
        "module": "Differential expression",
        "treatment": "Clinical",
        "contrast": "Sepsis vs control",
        "species": "All",
        "sample": "All",
        "route": "All",
        "time_bin": "All",
    }
    try:
        meta_filters.gene_forest(selection, "IL1B", q, fetch_np=fetch_np)
    except Exception as exc:
        print(f"meta warmup failed: {exc}")


@app.on_event("startup")
def startup() -> None:
    global _stats
    modules = q(
        """
        SELECT module, result_kind, count(*) AS n_analyses,
               count(DISTINCT accession) AS n_datasets
        FROM analysis
        GROUP BY 1, 2
        ORDER BY 1, 2
        """
    )
    species = q(
        """
        SELECT species, count(DISTINCT accession) AS n_datasets
        FROM analysis
        GROUP BY 1
        ORDER BY 1
        """
    )
    samples = q(
        """
        SELECT sample_type, count(DISTINCT accession) AS n_datasets
        FROM analysis
        GROUP BY 1
        ORDER BY 1
        """
    )
    totals = q1(
        """
        SELECT
          (SELECT count(*) FROM analysis) AS n_analyses,
          (SELECT count(DISTINCT accession) FROM analysis) AS n_datasets,
          (SELECT coalesce(sum(i.n_rows), 0) FROM ingest_log i JOIN analysis a USING (analysis_id) WHERE a.result_kind = 'limma') AS n_de_rows,
          (SELECT coalesce(sum(i.n_rows), 0) FROM ingest_log i JOIN analysis a USING (analysis_id) WHERE a.result_kind IN ('OR','HR')) AS n_or_hr_rows,
          (SELECT coalesce(sum(i.n_rows), 0) FROM ingest_log i JOIN analysis a USING (analysis_id) WHERE a.result_kind = 'slope') AS n_slope_rows,
          (SELECT count(*) FROM analysis WHERE module = 'Differential expression') AS n_catalog_de,
          (SELECT count(*) FROM analysis WHERE module = 'Time series') AS n_catalog_ts,
          (
            SELECT coalesce(sum(n), 0) FROM (
              SELECT max(coalesce(n_case, 0) + coalesce(n_control, 0)) AS n
              FROM analysis
              GROUP BY accession, coalesce(sample_detail, '')
            )
          ) AS n_samples
        """
    ) or {}
    human = next((r["n_datasets"] for r in species if r["species"] == "Human"), 0)
    mouse = next((r["n_datasets"] for r in species if r["species"] == "Mouse"), 0)
    try:
        tm = textmining.bind(con, lock=_lock)
    except Exception as exc:
        print(f"text-mining bind failed: {exc}")
        tm = {"ready": False, "n_edges": 0, "n_texts": 0, "n_genes": 0}
    _stats = {
        **totals,
        "n_human_datasets": human,
        "n_mouse_datasets": mouse,
        "n_tm_edges": tm.get("n_edges") or 0,
        "n_tm_texts": tm.get("n_texts") or 0,
        "n_tm_genes": tm.get("n_genes") or 0,
        "modules": modules,
        "species": species,
        "sample_types": samples,
        "module_names": MODULES,
        "search_modules": SEARCH_MODULES,
        "description": (
            "Sepsis Atlas is a mapped GEO mRNA resource for sepsis. "
            "It compiles differential expression, external stimulus, genetic perturbation, "
            "prognosis, time-series, and PubMed text-mining analyses. miRNA and lncRNA "
            "expression tables are excluded."
        ),
    }
    threading.Thread(target=_warm_meta, name="meta-warm", daemon=True).start()


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {"ok": True, "db": os.path.basename(DB_PATH), "textmining": textmining.stats()}


@app.get("/api/stats")
def stats() -> dict[str, Any]:
    return _stats


@app.post("/api/visit")
def visit(request: Request, response: Response) -> dict[str, Any]:
    try:
        vid, counts = visits.record(request.cookies.get("sa_vid"))
    except Exception as exc:
        print(f"visit count failed: {exc}")
        raise HTTPException(503, "visit count unavailable") from exc
    response.set_cookie(
        "sa_vid",
        vid,
        max_age=60 * 60 * 24 * 400,
        httponly=True,
        samesite="lax",
        path="/",
    )
    return counts


@app.get("/api/textmining/gene")
def textmining_gene(gene: str = Query(...)) -> dict[str, Any]:
    g = (gene or "").strip()
    if not g:
        raise HTTPException(400, "gene is required")
    return textmining.query_gene(resolve_gene_key(g))


@app.get("/api/textmining/gene.csv")
def textmining_gene_csv(gene: str = Query(...)) -> StreamingResponse:
    require_downloads()
    payload = textmining.query_gene(resolve_gene_key(gene))
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        ["PubMed", "Source", "Relation", "Target", "Term", "Confidence", "Evidence", "Tissue", "System", "Species"]
    )
    for r in payload.get("records") or []:
        writer.writerow(
            [
                r.get("pubmed_id") or "",
                r.get("source") or "",
                r.get("relation") or "",
                r.get("target") or "",
                r.get("term") or "",
                r.get("confidence") if r.get("confidence") is not None else "",
                r.get("evidence") or "",
                r.get("tissue") or "",
                r.get("system") or "",
                r.get("species") or "",
            ]
        )
    key = payload.get("gene_key") or "gene"
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="textmining_{key}.csv"'},
    )


def _filter_where(
    module: str | None,
    species: str | None,
    sample_type: str | None,
) -> tuple[str, list[Any]]:
    where = ["1=1"]
    params: list[Any] = []
    if module:
        require_module(module)
        where.append("module = ?")
        params.append(module)
    if species:
        where.append("species = ?")
        params.append(species)
    if sample_type:
        where.append("sample_type = ?")
        params.append(sample_type)
    return " AND ".join(where), params


def _p_sig(row: dict[str, Any], key: str = "p_value", cut: float = P_CUT) -> bool:
    v = row.get(key)
    try:
        return v is not None and float(v) < cut
    except (TypeError, ValueError):
        return False


def summarize_de(
    de: list[dict[str, Any]],
    sig_key: str = "p_value",
    cut: float = P_CUT,
) -> dict[str, Any]:
    n_contrasts = len(de)
    n_datasets = len({r.get("dataset") for r in de if r.get("dataset")})
    sig = [r for r in de if _p_sig(r, sig_key, cut)]
    up = [r for r in sig if r.get("logFC") is not None and float(r["logFC"]) > 0]
    down = [r for r in sig if r.get("logFC") is not None and float(r["logFC"]) < 0]
    top = None
    pool = [r for r in (sig or de) if r.get("logFC") is not None]
    if pool:
        hit = max(pool, key=lambda r: abs(float(r["logFC"] or 0)))
        top = {
            "dataset": hit.get("dataset"),
            "case_group": hit.get("case_group"),
            "control_group": hit.get("control_group"),
            "stimulus": hit.get("stimulus"),
            "sample_detail": hit.get("sample_detail"),
            "sample_type": hit.get("sample_type"),
            "logFC": hit.get("logFC"),
            "fdr": hit.get("fdr"),
            "p_value": hit.get("p_value"),
        }
    by_type: dict[str, dict[str, Any]] = {}
    for r in de:
        t = r.get("sample_type") or "Unknown"
        slot = by_type.setdefault(t, {"sample_type": t, "n_up": 0, "n_down": 0, "n_ns": 0})
        fc = r.get("logFC")
        if _p_sig(r, sig_key, cut) and fc is not None:
            if float(fc) > 0:
                slot["n_up"] += 1
            elif float(fc) < 0:
                slot["n_down"] += 1
            else:
                slot["n_ns"] += 1
        else:
            slot["n_ns"] += 1
    by_model = {
        name: {"sample_type": name, "n_up": 0, "n_down": 0, "n_ns": 0}
        for name in ("LPS", "CLP")
    }
    for r in de:
        blob = f"{r.get('case_group') or ''} {r.get('contrast') or ''}".upper()
        lps = "LPS" in blob
        clp = "CLP" in blob
        if lps and clp:
            name = "LPS+CLP"
        elif lps:
            name = "LPS"
        elif clp:
            name = "CLP"
        else:
            continue
        slot = by_model.setdefault(name, {"sample_type": name, "n_up": 0, "n_down": 0, "n_ns": 0})
        fc = r.get("logFC")
        if _p_sig(r, sig_key, cut) and fc is not None:
            if float(fc) > 0:
                slot["n_up"] += 1
            elif float(fc) < 0:
                slot["n_down"] += 1
            else:
                slot["n_ns"] += 1
        else:
            slot["n_ns"] += 1
    return {
        "n_contrasts": n_contrasts,
        "n_datasets": n_datasets,
        "n_de_datasets": len({r.get("dataset") for r in sig if r.get("dataset")}),
        "n_up_datasets": len({r.get("dataset") for r in up if r.get("dataset")}),
        "n_down_datasets": len({r.get("dataset") for r in down if r.get("dataset")}),
        "n_up_contrasts": len(up),
        "n_down_contrasts": len(down),
        "n_ns_contrasts": n_contrasts - len(sig),
        "top": top,
        "largest_abs": _abs_extreme(sig, largest=True),
        "smallest_abs": _abs_extreme(sig, largest=False),
        "sig_places": _sig_places(sig),
        "by_sample_type": list(by_type.values()),
        "by_model": list(by_model.values()),
        "pie": {"up": len(up), "down": len(down), "ns": n_contrasts - len(sig)},
    }


def _abs_extreme(rows: list[dict[str, Any]], largest: bool) -> dict[str, Any] | None:
    pool = [r for r in rows if r.get("logFC") is not None]
    if not pool:
        return None
    hit = (max if largest else min)(pool, key=lambda r: abs(float(r["logFC"])))
    return {
        "dataset": hit.get("dataset"),
        "species": hit.get("species"),
        "case_group": hit.get("case_group"),
        "control_group": hit.get("control_group"),
        "stimulus": hit.get("stimulus"),
        "sample_detail": hit.get("sample_detail"),
        "sample_type": hit.get("sample_type"),
        "logFC": hit.get("logFC"),
        "fdr": hit.get("fdr"),
        "p_value": hit.get("p_value"),
    }


def _sig_places(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    places: dict[tuple[str, str], dict[str, Any]] = {}
    for r in rows:
        sample_type = r.get("sample_type") or "Unknown"
        detail = r.get("sample_detail") or "Unknown"
        slot = places.setdefault(
            (sample_type, detail),
            {
                "sample_type": sample_type,
                "sample_detail": detail,
                "datasets": set(),
                "n_up": 0,
                "n_down": 0,
            },
        )
        if r.get("dataset"):
            slot["datasets"].add(r["dataset"])
        fc = r.get("logFC")
        if fc is not None and float(fc) > 0:
            slot["n_up"] += 1
        elif fc is not None and float(fc) < 0:
            slot["n_down"] += 1
    out = [
        {
            "sample_type": slot["sample_type"],
            "sample_detail": slot["sample_detail"],
            "n_datasets": len(slot["datasets"]),
            "n_up": slot["n_up"],
            "n_down": slot["n_down"],
        }
        for slot in places.values()
    ]
    out.sort(key=lambda x: (-x["n_datasets"], x["sample_detail"]))
    return out


def summarize_slope(slope: list[dict[str, Any]]) -> dict[str, Any]:
    n = len(slope)
    n_datasets = len({r.get("dataset") for r in slope if r.get("dataset")})
    sig = [r for r in slope if r.get("slope_fdr") is not None and float(r["slope_fdr"]) < FDR_CUT]
    up = [r for r in sig if r.get("mean_slope") is not None and float(r["mean_slope"]) > 0]
    down = [r for r in sig if r.get("mean_slope") is not None and float(r["mean_slope"]) < 0]
    top = None
    pool = [r for r in (sig or slope) if r.get("mean_slope") is not None]
    if pool:
        hit = max(pool, key=lambda r: abs(float(r["mean_slope"] or 0)))
        top = {
            "dataset": hit.get("dataset"),
            "stratum": hit.get("stratum"),
            "sample_detail": hit.get("sample_detail"),
            "sample_type": hit.get("sample_type"),
            "mean_slope": hit.get("mean_slope"),
            "slope_fdr": hit.get("slope_fdr"),
        }
    by_type: dict[str, dict[str, Any]] = {}
    for r in slope:
        t = r.get("sample_type") or "Unknown"
        slot = by_type.setdefault(t, {"sample_type": t, "n_up": 0, "n_down": 0, "n_ns": 0})
        fdr, sl = r.get("slope_fdr"), r.get("mean_slope")
        if fdr is not None and float(fdr) < FDR_CUT and sl is not None:
            if float(sl) > 0:
                slot["n_up"] += 1
            elif float(sl) < 0:
                slot["n_down"] += 1
            else:
                slot["n_ns"] += 1
        else:
            slot["n_ns"] += 1
    return {
        "n_rows": n,
        "n_datasets": n_datasets,
        "n_up": len(up),
        "n_down": len(down),
        "n_ns": n - len(sig),
        "top": top,
        "by_sample_type": list(by_type.values()),
        "pie": {"up": len(up), "down": len(down), "ns": n - len(sig)},
    }


def collect_aliases(g: str) -> dict[str, str]:
    rows = q(
        """
        SELECT species, gene, count(*) AS n
        FROM v_de
        WHERE gene_key = ?
        GROUP BY 1, 2
        ORDER BY n DESC
        """,
        [g],
    )
    out: dict[str, str] = {}
    for r in rows:
        sp = r.get("species")
        if sp and sp not in out:
            out[str(sp)] = str(r.get("gene") or g)
    return out


LABEL_EN = {
    "全血": "Whole blood",
    "全血 (腹腔)": "Whole blood",
    "全血 (肺部)": "Whole blood",
    "多形核白细胞": "Neutrophils",
    "血液": "Whole blood",
    "细胞": "Cells",
    "死亡": "Dead",
    "存活": "Alive",
}


def _en_label(v: Any) -> str:
    text = _txt(v)
    return LABEL_EN.get(text, text)


def _txt(v: Any) -> str:
    if v is None:
        return ""
    s = str(v).strip()
    if not s or s.lower() in {"nan", "none", "na", "null"}:
        return ""
    return s.rstrip(".")


def _n_label(v: Any) -> str:
    if v is None:
        return ""
    try:
        return f"n={int(v)}"
    except (TypeError, ValueError):
        try:
            return f"n={int(float(v))}"
        except (TypeError, ValueError):
            return ""


def _group_phrase(role: str, name: Any, n: Any, original: Any) -> str:
    label = _txt(name)
    if not label:
        return ""
    extra: list[str] = []
    nb = _n_label(n)
    if nb:
        extra.append(nb)
    orig = _txt(original)
    if orig and orig.lower() != label.lower():
        extra.append(f"source label: {orig}")
    if extra:
        return f"{role}: {label} ({'; '.join(extra)})"
    return f"{role}: {label}"


def compose_note(row: dict[str, Any], extra: dict[str, Any] | None = None) -> str:
    extra = extra or {}
    bits: list[str] = []
    seen: set[str] = set()

    def add(piece: str) -> None:
        p = _txt(piece)
        if not p:
            return
        key = p.lower()
        if key in seen:
            return
        seen.add(key)
        bits.append(p)

    loc: list[str] = []
    for raw in (
        row.get("species") or extra.get("Species"),
        row.get("sample_type") or extra.get("Sample_type"),
        row.get("sample_detail") or extra.get("Sample_detail"),
    ):
        t = _txt(raw)
        if t and t not in loc:
            loc.append(t)
    if loc:
        add(" · ".join(loc))

    case = row.get("case_group") or extra.get("Case")
    ctrl = row.get("control_group") or extra.get("Control")
    n_case = row.get("n_case") if row.get("n_case") is not None else extra.get("N_case")
    n_ctrl = row.get("n_control") if row.get("n_control") is not None else extra.get("N_control")
    case_s = _group_phrase("Case", case, n_case, extra.get("Case_original"))
    ctrl_s = _group_phrase("Control", ctrl, n_ctrl, extra.get("Control_original"))
    contrast = _txt(row.get("contrast") or extra.get("Contrast"))
    if contrast:
        add(f"Contrast: {contrast}")
    if case_s or ctrl_s:
        add(" vs ".join(x for x in (case_s, ctrl_s) if x))
        add("Positive logFC means higher expression in the Case group")

    stratum = _txt(row.get("stratum") or extra.get("Stratum"))
    if stratum:
        add(f"Stratum: {stratum}")
    groups = _txt(extra.get("Groups"))
    if groups:
        add(f"Analysis groups: {groups}")
    pheno = _txt(extra.get("Phenotype"))
    if pheno:
        add(f"Phenotype: {pheno}")
    tps = _txt(extra.get("Timepoints"))
    unit = _txt(extra.get("Time_unit"))
    if tps:
        add(f"Timepoints: {tps}" + (f" {unit}" if unit else ""))
    design = _txt(extra.get("Design"))
    if design:
        add(f"Design: {design}")
    n_ind = _n_label(extra.get("N_individuals")).replace("n=", "")
    n_samp = _n_label(extra.get("N_samples")).replace("n=", "")
    if n_ind or n_samp:
        add(f"Cohort: {n_ind or '?'} individuals, {n_samp or '?'} samples")

    interp = _txt(extra.get("Interpretation"))
    generic_interp = interp.lower().startswith("case '") and "positive logfc" in interp.lower()
    if interp and not generic_interp:
        add(interp)

    catalog_note = _txt(extra.get("Note") or extra.get("Analysis_note"))
    if catalog_note:
        compact = catalog_note.lower()
        simple = compact.startswith("case:") and "control:" in compact and len(catalog_note) < 140
        if not simple:
            for sent in catalog_note.replace("; ", ". ").split(". "):
                add(sent)

    return ". ".join(bits) + ("." if bits else "")


def short_or_hr_note(row: dict[str, Any], extra: dict[str, Any] | None = None) -> str:
    extra = extra or {}
    species = _txt(row.get("species") or extra.get("Species"))
    sample = _txt(row.get("sample_detail") or extra.get("Sample_detail") or row.get("sample_type") or extra.get("Sample_type"))
    if sample and not sample.isupper():
        sample = sample[0].lower() + sample[1:]
    head = " ".join(part for part in (species, sample) if part)
    case = _txt(row.get("case_group") or extra.get("Case")) or "Dead"
    ctrl = _txt(row.get("control_group") or extra.get("Control")) or "Alive"
    source = _txt(extra.get("Interpretation")) or _txt(extra.get("Note"))
    endpoint = ""
    matched = re.search(r"dead vs alive \((.*)\)\s*\.?\s*$", re.split(r"\b(?:OR|HR)>1\b", source, maxsplit=1)[0], re.I)
    if matched:
        endpoint = matched.group(1).strip().rstrip(".")
        if endpoint.lower().replace(" ", "") in {"dead/alive", "deadversusalive"}:
            endpoint = ""
    tail = f"{case} versus {ctrl}"
    if endpoint:
        tail += f" ({endpoint})"
    kind = "Hazard ratio" if row.get("result_kind") == "HR" else "Odds ratio"
    body = f"{head}. {tail}." if head else f"{tail}."
    return f"{kind}. {body}"


def load_clinical() -> dict[tuple[str, str], dict[str, str]]:
    table: dict[tuple[str, str], dict[str, str]] = {}
    if not os.path.exists(CLINICAL_PATH):
        return table
    with open(CLINICAL_PATH, newline="", encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            dataset = (row.get("GSE ID") or "").strip()
            contrast = (row.get("Contrast") or "").strip()
            if dataset and contrast:
                table[(dataset, contrast)] = row
    return table


CLINICAL = load_clinical()


def load_stimulus() -> dict[tuple[str, str], dict[str, str]]:
    table: dict[tuple[str, str], dict[str, str]] = {}
    if not os.path.exists(STIMULUS_PATH):
        return table
    with open(STIMULUS_PATH, newline="", encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            dataset = (row.get("GSE ID") or "").strip()
            contrast = (row.get("Contrast") or "").strip()
            if dataset and contrast:
                table[(dataset, contrast)] = row
    return table


STIMULUS = load_stimulus()


def load_prog_notes() -> dict[tuple[str, str], str]:
    table: dict[tuple[str, str], str] = {}
    if not os.path.exists(PROG_NOTE_PATH):
        return table
    with open(PROG_NOTE_PATH, encoding="utf-8") as handle:
        raw = json.load(handle)
    if not isinstance(raw, dict):
        return table
    for key, text in raw.items():
        dataset, _, kind = str(key).partition("|")
        note = str(text or "").strip()
        if dataset and kind in ("OR", "HR") and note:
            table[(dataset, kind)] = note
    return table


PROG_NOTES = load_prog_notes()


def load_perturb() -> dict[tuple[str, str], dict[str, str]]:
    table: dict[tuple[str, str], dict[str, str]] = {}
    if not os.path.exists(PERTURB_PATH):
        return table
    with open(PERTURB_PATH, newline="", encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            dataset = (row.get("GSE ID") or "").strip()
            contrast = (row.get("Contrast") or "").strip()
            if dataset and contrast:
                table[(dataset, contrast)] = row
    return table


PERTURB = load_perturb()


def load_timeseries() -> dict[str, list[dict[str, str]]]:
    table: dict[str, list[dict[str, str]]] = {}
    if not os.path.exists(TS_PATH):
        return table
    with open(TS_PATH, newline="", encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            dataset = (row.get("GSE ID") or "").strip()
            if dataset:
                table.setdefault(dataset, []).append(row)
    return table


TS_SERIES = load_timeseries()

CLASS_EN = {
    "血液": "Blood",
    "组织": "Tissue",
    "细胞": "Cell",
    "尿液": "Urine",
    "未注明": "Unspecified",
}

PROG_SAMPLE_EN = {
    "全血": "Whole blood",
    "全血 (腹腔)": "Whole blood (abdominal)",
    "全血 (肺部)": "Whole blood (lung)",
    "多形核白细胞": "Neutrophils",
}


def _zh(text: str) -> bool:
    return any("\u4e00" <= ch <= "\u9fff" for ch in text)


def load_dataset_labels() -> dict[tuple[str, str], dict[str, Any]]:
    """English sample labels from the annotation tables, keyed by module and accession."""
    labels: dict[tuple[str, str], dict[str, Any]] = {}

    def add(module: str, dataset: str, species: str, sample_class: str, sample: str) -> None:
        if not dataset or _zh(species) or _zh(sample_class) or _zh(sample):
            return
        bucket = labels.setdefault((module, dataset), {"species": set(), "pairs": set()})
        if species:
            bucket["species"].add(species)
        bucket["pairs"].add((sample_class, sample))

    for module, table in (
        ("Differential expression", CLINICAL),
        ("External stimulus", STIMULUS),
        ("Genetic perturbation", PERTURB),
    ):
        for (dataset, _contrast), row in table.items():
            add(module, dataset, _txt(row.get("Species")), _txt(row.get("Sample class")), _txt(row.get("Sample")))
    for dataset, rows in TS_SERIES.items():
        for row in rows:
            add("Time series", dataset, _txt(row.get("Species")), _txt(row.get("Sample class")), _txt(row.get("Sample")))
    for row in q(
        """
        SELECT accession, species, sample_type, sample_detail
        FROM analysis
        WHERE module = 'Prognosis'
        """
    ):
        add(
            "Prognosis",
            _txt(row.get("accession")),
            _txt(row.get("species")),
            CLASS_EN.get(_txt(row.get("sample_type")), _txt(row.get("sample_type"))),
            PROG_SAMPLE_EN.get(_txt(row.get("sample_detail")), _txt(row.get("sample_detail"))),
        )
    return labels


DATASET_LABELS = load_dataset_labels()
WAREHOUSE_KEYS = {(r["module"], r["accession"]) for r in q("SELECT DISTINCT module, accession FROM analysis")}


def dataset_labels(module: str, accession: str) -> dict[str, str]:
    hit = DATASET_LABELS.get((module, accession))
    if not hit:
        return {"species": "", "sample_type": "", "sample_detail": ""}
    return {
        "species": "; ".join(sorted(hit["species"])),
        "sample_type": "; ".join(sorted({c for c, _s in hit["pairs"] if c})),
        "sample_detail": "; ".join(sorted({s for _c, s in hit["pairs"] if s})),
    }


def label_match(
    module: str,
    accession: str,
    species: str | None,
    sample_type: str | None,
    sample_detail: str | None,
) -> bool:
    hit = DATASET_LABELS.get((module, accession))
    if not hit:
        return not any((species, sample_type, sample_detail))
    if species and species not in hit["species"]:
        return False
    pairs = hit["pairs"]
    if sample_type:
        pairs = {pair for pair in pairs if pair[0] == sample_type}
    if sample_detail:
        pairs = {pair for pair in pairs if pair[1] == sample_detail}
    return bool(pairs) if (sample_type or sample_detail) else True


FOCAL_REFERENCE = {
    "LPS": "Control",
    "low": "high",
    "SepticShock": "CardiogenicShock",
    "Survived": "Died",
    "Survivor": "NonSurvivor",
    "SAPSII_Low": "SAPSII_High",
}

PRETTY_GROUP = {
    "LPS": "LPS",
    "Control": "control",
    "control": "control",
    "SepticShock": "septic shock",
    "CardiogenicShock": "cardiogenic shock",
    "Survived": "survived",
    "Died": "died",
    "Survivor": "survivors",
    "NonSurvivor": "non-survivors",
    "SAPSII_Low": "SAPS II low",
    "SAPSII_High": "SAPS II high",
    "Dusp1KO": "Dusp1 knockout",
    "Dusp1_KO": "Dusp1 knockout",
    "AJ": "A/J",
    "C57BL6J": "C57BL/6J",
    "dose10": "10 ng/mL",
    "dose100": "100 ng/mL",
    "dose1000": "1000 ng/mL",
    "Old": "old",
    "Young": "young",
    "Saureus": "S. aureus",
    "Ecoli": "E. coli",
    "CS": "CS",
    "low": "low",
    "high": "high",
    "medium": "medium",
    "placebo": "placebo",
    "Placebo": "placebo",
    "Clarithromycin": "clarithromycin",
    "Sham": "sham",
    "sham": "sham",
    "CLP": "CLP",
    "WT": "WT",
    "NOS2KO": "NOS2 knockout",
    "Alive": "alive",
    "Dead": "dead",
    "SecondarySepsis": "secondary sepsis",
    "SterileInflammation": "sterile inflammation",
    "Pam": "Pam",
    "Sepsis": "sepsis",
    "SIRS": "SIRS",
    "Healthy": "healthy",
    "PCI": "PCI",
}


def _pretty_group(name: str) -> str:
    raw = (name or "").strip()
    if not raw:
        return ""
    if raw in PRETTY_GROUP:
        return PRETTY_GROUP[raw]
    spaced = re.sub(r"([a-z])([A-Z])", r"\1 \2", raw).replace("_", " ")
    return spaced[:1].lower() + spaced[1:]


def _phrase(text: str) -> str:
    raw = (text or "").strip()
    if not raw:
        return ""
    first = re.split(r"[, ]", raw, maxsplit=1)[0]
    if first.isupper() and re.search(r"[A-Z]", first):
        return raw
    return raw[:1].lower() + raw[1:]


def _parse_groups(text: str) -> list[str]:
    names = []
    for part in (text or "").split(";"):
        name = part.split("=", 1)[0].strip()
        if name:
            names.append(name)
    return names


def _focal_from_file(path: str) -> tuple[str, str] | None:
    if not path or not os.path.exists(path):
        return None
    try:
        with open(path, newline="", encoding="utf-8", errors="replace") as handle:
            row = next(csv.DictReader(handle), None)
    except OSError:
        return None
    name = ((row or {}).get("contrast") or "").strip()
    if name.startswith("group_group"):
        return name[len("group_group") :], ""
    if "_vs_" in name:
        left, right = name.split("_vs_", 1)
        return left, right
    return None


_TWOGROUP_RE = re.compile(r"^TwoGroup_(.+)_vs_(.+)$")


def _comparison_label(focal: str, reference: str, stratum: str) -> str:
    left = _pretty_group(focal)
    right = _pretty_group(reference)
    if left and right:
        body = f"{left[:1].upper()}{left[1:]} vs {right}"
    else:
        body = left[:1].upper() + left[1:] if left else ""
    site = {"Abdominal": "Abdominal infection", "Pulmonary": "Pulmonary infection"}.get(
        (stratum or "").strip(), (stratum or "").strip()
    )
    if site and body:
        return f"{site}, {body[:1].lower()}{body[1:]}"
    return body


def load_pair_meta() -> dict[Any, dict[str, str]]:
    rows = q(
        """
        SELECT a.analysis_id, a.accession,
               CASE a.contrast_type
                 WHEN 'group_main' THEN 'GroupMain'
                 WHEN 'time_x_group' THEN 'TimexGroup'
                 ELSE a.contrast
               END AS contrast,
               coalesce(a.stratum, '') AS stratum,
               coalesce(a.sample_detail, '') AS sample_detail,
               coalesce(a.species, '') AS species,
               coalesce(a.source_file, '') AS source_file,
               '' AS groups,
               coalesce(a.sample_detail, '') AS cat_sample,
               coalesce(a.species, '') AS cat_species
        FROM analysis a
        WHERE a.module = 'Time series'
          AND a.contrast_type IN ('group_main', 'time_x_group')
        """
    )
    group_files: dict[tuple[str, str], str] = {}
    group_names: dict[tuple[str, str], list[str]] = {}
    for row in rows:
        key = (str(row.get("accession") or ""), str(row.get("stratum") or ""))
        names = _parse_groups(str(row.get("groups") or ""))
        if names:
            group_names[key] = names
        if row.get("contrast") == "GroupMain" and row.get("source_file"):
            group_files[key] = str(row["source_file"])
    meta: dict[Any, dict[str, str]] = {}
    for row in rows:
        key = (str(row.get("accession") or ""), str(row.get("stratum") or ""))
        stratum = str(row.get("stratum") or "")
        named_pair = _TWOGROUP_RE.match(stratum)
        parsed = _focal_from_file(group_files.get(key, ""))
        names = group_names.get(key) or _parse_groups(str(row.get("groups") or ""))
        levels = sorted(names)
        focal, reference = "", ""
        label_stratum = stratum
        if named_pair:
            focal, reference = named_pair.group(1), named_pair.group(2)
            label_stratum = ""
        elif parsed and parsed[1]:
            focal, reference = parsed
        elif parsed:
            focal = parsed[0]
            others = [name for name in levels if name != focal]
            reference = others[0] if others else FOCAL_REFERENCE.get(focal, "")
        elif len(levels) >= 2:
            reference, focal = levels[0], levels[1]
        sample = str(row.get("cat_sample") or row.get("sample_detail") or "")
        species = str(row.get("cat_species") or row.get("species") or "")
        meta[row.get("analysis_id")] = {
            "comparison": _comparison_label(focal, reference, label_stratum),
            "sample": sample,
            "species": species,
            "stratum": stratum,
        }
    return meta


PAIR_META = load_pair_meta()


STRATUM_ALIAS = {
    "li": "liver",
    "lu": "lung",
    "he": "heart",
    "ki": "kidney",
    "sp": "spleen",
    "si": "small intestine",
    "sk": "skin",
    "co": "colon",
    "br": "brain",
    "bm": "bone marrow",
    "th": "thymus",
    "iln": "lymph node",
    "pbmc": "pbmc",
    "aj": "a/j",
    "c57bl6j": "c57bl",
    "wt": "wild type",
    "dusp1_ko": "dusp1",
    "sepsiscombined": "interaction",
}


def _ts_blob(row: dict[str, Any]) -> str:
    raw = f"{row.get('stratum') or ''} {row.get('sample_detail') or ''}"
    blob = raw.lower().replace("-", " ").replace("/", " ")
    extra = STRATUM_ALIAS.get(str(row.get("stratum") or "").strip().lower())
    if extra:
        blob = f"{blob} {extra.lower()}"
    return blob


def _ts_sample_ok(token: str, blob: str) -> bool:
    token = (token or "").lower().strip()
    if not token:
        return True
    if token == "blood":
        return bool(re.search(r"\bblood\b", blob)) and "marrow" not in blob
    return token in blob


def _ts_group_ok(token: str, blob: str) -> bool:
    token = (token or "").lower().strip()
    if not token:
        return True
    if token == "survivor":
        return "nonsurvivor" not in blob and "survivor" in blob
    if token.startswith("dose"):
        return re.search(rf"(?<!\d){re.escape(token)}(?!\d)", blob) is not None
    return token in blob


def _match_ts_series(row: dict[str, Any]) -> dict[str, str] | None:
    dataset = str(row.get("dataset") or row.get("accession") or "").strip()
    candidates = TS_SERIES.get(dataset) or []
    if not candidates:
        return None
    if len(candidates) == 1:
        return candidates[0]
    blob = _ts_blob(row)
    scored = [
        item
        for item in candidates
        if _ts_sample_ok(item.get("Match sample") or "", blob)
        and _ts_group_ok(item.get("Match group") or "", blob)
    ]
    if len(scored) == 1:
        return scored[0]
    by_group = [
        item
        for item in candidates
        if (item.get("Match group") or "").strip()
        and _ts_group_ok(item.get("Match group") or "", blob)
    ]
    return by_group[0] if len(by_group) == 1 else None


_NOTE_RE = re.compile(
    r"^(?P<head>.+?), (?P<n>\d+) samples from (?P<ind>\d+) individuals"
    r"(?P<groups> \([^)]+\))?, with time points at (?P<time>.+)\.$"
)


def _series_in_comparison(series: str, comparison: str) -> bool:
    name = (series or "").strip().lower()
    text = (comparison or "").strip().lower()
    if not name or not text:
        return False
    if name == "survivors":
        return re.search(r"(?<!non-)survivors\b", text) is not None
    return re.search(rf"(?<![a-z]){re.escape(name)}(?![a-z])", text) is not None


def _match_pair_clinical(dataset: str, comparison: str) -> dict[str, str] | None:
    candidates = TS_SERIES.get(dataset) or []
    text = (comparison or "").lower()
    vs_rows = [
        item
        for item in candidates
        if " vs " in (item.get("Series") or "").lower() or (item.get("Match group") or "") == "interaction"
    ]
    if len(vs_rows) == 1 and " vs " in text:
        return vs_rows[0]
    named = [item for item in candidates if _series_in_comparison(item.get("Series") or "", comparison)]
    if len(named) == 1:
        return named[0]
    return None


def _merged_pair_note(dataset: str, comparison: str) -> str:
    candidates = TS_SERIES.get(dataset) or []
    named = [item for item in candidates if _series_in_comparison(item.get("Series") or "", comparison)]
    pool = named if len(named) >= 2 else []
    parsed = []
    for item in pool:
        matched = _NOTE_RE.match((item.get("Note") or "").strip())
        if not matched:
            return ""
        parsed.append(matched)
    times = {item.group("time") for item in parsed}
    if len(times) != 1:
        return ""
    heads = [item.group("head") for item in parsed]
    parts = [head.split(", ") for head in heads]
    width = min(len(part) for part in parts)
    shared = 0
    while shared < width and len({part[shared] for part in parts}) == 1:
        shared += 1
    prefix_parts = parts[0][:shared]
    if not prefix_parts:
        tail = 0
        while tail < width and len({part[-(tail + 1)] for part in parts}) == 1:
            tail += 1
        prefix_parts = parts[0][-tail:] if tail else []
    prefix = ", ".join(prefix_parts).rstrip(" ,")
    if not prefix:
        return ""
    group = (comparison or "").strip()
    if group:
        first = group.split(" ", 1)[0]
        if any(ch.islower() for ch in first):
            group = group[0].lower() + group[1:]
        head = f"{prefix}, {group}"
    else:
        head = prefix
    n = sum(int(item.group("n")) for item in parsed)
    ind = sum(int(item.group("ind")) for item in parsed)
    sizes: list[str] = []
    for item in parsed:
        chunk = (item.group("groups") or "").strip().strip("()")
        if chunk and chunk not in sizes:
            sizes.append(chunk)
    size_clause = f" ({' and '.join(sizes)})" if sizes else ""
    return (
        f"{head}, {n} samples from {ind} individuals{size_clause}, "
        f"with time points at {next(iter(times))}."
    )


def _write_ts_sample(row: dict[str, Any], hit: dict[str, str]) -> None:
    if hit.get("Species"):
        row["species"] = hit["Species"]
    if hit.get("Sample class"):
        row["sample_type"] = hit["Sample class"]
    if hit.get("Sample"):
        row["sample_detail"] = hit["Sample"]
    row["cell_type"] = hit.get("Cell type") or ""
    row["series"] = hit.get("Series") or ""


def apply_timeseries(row: dict[str, Any]) -> bool:
    contrast = str(row.get("contrast") or "")
    if contrast == "TimeTrend":
        hit = _match_ts_series(row)
        if not hit:
            return False
        _write_ts_sample(row, hit)
        row["time_points"] = hit.get("Time points") or ""
        row["time_values"] = hit.get("Time values") or ""
        row["note"] = hit.get("Note") or row.get("note") or ""
        return True
    if contrast not in ("TimexGroup", "GroupMain"):
        return False
    info = PAIR_META.get(row.get("analysis_id"))
    if not info or not info.get("comparison"):
        return False
    comparison = info["comparison"]
    dataset = str(row.get("dataset") or row.get("accession") or "").strip()
    merged = _merged_pair_note(dataset, comparison)
    hit = None if merged else (_match_ts_series(row) or _match_pair_clinical(dataset, comparison))
    if hit:
        _write_ts_sample(row, hit)
        row["note"] = hit.get("Note") or ""
    else:
        row["species"] = info.get("species") or row.get("species") or ""
        row["sample_detail"] = info.get("sample") or row.get("sample_detail") or ""
        row["series"] = comparison
        named = [item for item in (TS_SERIES.get(dataset) or []) if _series_in_comparison(item.get("Series") or "", comparison)]
        shared_species = {(item.get("Species") or "").strip() for item in named}
        shared_sample = {(item.get("Sample") or "").strip() for item in named}
        shared_species.discard("")
        shared_sample.discard("")
        if len(shared_species) == 1:
            row["species"] = next(iter(shared_species))
        if len(shared_sample) == 1:
            row["sample_detail"] = next(iter(shared_sample))
        row["note"] = _merged_pair_note(dataset, comparison)
    row["comparison"] = comparison
    row["effect_kind"] = "Time × group" if contrast == "TimexGroup" else "Group"
    return True


def apply_stimulus(row: dict[str, Any]) -> bool:
    dataset = str(row.get("dataset") or row.get("accession") or "").strip()
    contrast = str(row.get("contrast") or "").strip()
    hit = STIMULUS.get((dataset, contrast))
    if not hit:
        return False
    row["stimulus"] = hit.get("Stimulus") or ""
    if hit.get("Species"):
        row["species"] = hit["Species"]
    if hit.get("Sample class"):
        row["sample_type"] = hit["Sample class"]
    if hit.get("Sample"):
        row["sample_detail"] = hit["Sample"]
    row["cell_type"] = hit.get("Cell type") or ""
    row["note"] = hit.get("Note") or row.get("note") or ""
    return True


def apply_perturb(row: dict[str, Any]) -> bool:
    dataset = str(row.get("dataset") or row.get("accession") or "").strip()
    contrast = str(row.get("contrast") or "").strip()
    hit = PERTURB.get((dataset, contrast))
    if not hit:
        return False
    row["perturbation"] = hit.get("Perturbation") or ""
    if hit.get("Species"):
        row["species"] = hit["Species"]
    if hit.get("Sample class"):
        row["sample_type"] = hit["Sample class"]
    if hit.get("Sample"):
        row["sample_detail"] = hit["Sample"]
    row["cell_type"] = hit.get("Cell type") or ""
    row["note"] = hit.get("Note") or row.get("note") or ""
    return True


def apply_clinical(row: dict[str, Any]) -> bool:
    dataset = str(row.get("dataset") or row.get("accession") or "").strip()
    contrast = str(row.get("contrast") or "").strip()
    hit = CLINICAL.get((dataset, contrast))
    if not hit:
        return False
    row["case_group"] = hit.get("Case") or row.get("case_group")
    row["control_group"] = hit.get("Control") or row.get("control_group")
    if hit.get("Species"):
        row["species"] = hit["Species"]
    if hit.get("Sample class"):
        row["sample_type"] = hit["Sample class"]
    if hit.get("Sample"):
        row["sample_detail"] = hit["Sample"]
    row["cell_type"] = hit.get("Cell type") or ""
    row["model"] = hit.get("Model") or ""
    row["note"] = hit.get("Note") or row.get("note") or ""
    return True


def present_english(row: dict[str, Any]) -> dict[str, Any]:
    """Replace dataset annotation fields with the English annotation table."""
    module = str(row.get("module") or row.get("module_label") or "")
    accession = str(row.get("accession") or row.get("dataset") or "")
    if module == "Differential expression":
        apply_clinical(row)
    elif module == "External stimulus":
        if apply_stimulus(row) and row.get("stimulus"):
            row["case_group"] = row["stimulus"]
            row["control_group"] = ""
    elif module == "Genetic perturbation":
        if apply_perturb(row) and row.get("perturbation"):
            row["case_group"] = row["perturbation"]
            row["control_group"] = ""
    elif module == "Time series":
        apply_timeseries(row)
    elif module == "Prognosis":
        sample_class = CLASS_EN.get(_txt(row.get("sample_type")), _txt(row.get("sample_type")))
        sample = PROG_SAMPLE_EN.get(_txt(row.get("sample_detail")), _txt(row.get("sample_detail")))
        if sample_class and not _zh(sample_class):
            row["sample_type"] = sample_class
        if sample and not _zh(sample):
            row["sample_detail"] = sample
        row["case_group"] = _en_label(row.get("case_group"))
        row["control_group"] = _en_label(row.get("control_group"))
    labels = dataset_labels(module, accession)
    for key in ("species", "sample_type", "sample_detail"):
        if _zh(str(row.get(key) or "")):
            row[key] = labels.get(key) or ""
    for key in ("case_group", "control_group"):
        if _zh(str(row.get(key) or "")):
            row[key] = ""
    return row


def attach_notes(rows: list[dict[str, Any]], kind: str = "de") -> None:
    ids = [r.get("analysis_id") for r in rows if r.get("analysis_id") is not None]
    if not ids:
        for r in rows:
            r["note"] = compose_note(r)
        return
    uniq = list(dict.fromkeys(ids))
    placeholders = ",".join(["?"] * len(uniq))
    meta: dict[Any, dict[str, Any]] = {}
    found = q(
        f"""
        SELECT analysis_id, note AS Note, model AS Interpretation,
               case_group AS "Case", control_group AS "Control",
               contrast AS Contrast, sample_type AS Sample_type,
               sample_detail AS Sample_detail, species AS Species,
               n_case AS N_case, n_control AS N_control
        FROM analysis
        WHERE analysis_id IN ({placeholders})
        """,
        uniq,
    )
    for r in found:
        meta[r["analysis_id"]] = r
    for r in rows:
        extra = meta.get(r.get("analysis_id"))
        if r.get("result_kind") in ("OR", "HR"):
            sample = _en_label(r.get("sample_detail")) or _en_label(r.get("sample_type"))
            r["sample_detail"] = sample
            r["case_group"] = _en_label(r.get("case_group")) or "Dead"
            r["control_group"] = _en_label(r.get("control_group")) or "Alive"
            dataset = str(r.get("dataset") or r.get("accession") or "").strip()
            kind = str(r.get("result_kind") or "")
            r["note"] = PROG_NOTES.get((dataset, kind)) or short_or_hr_note(r, extra)
        else:
            r["note"] = compose_note(r, extra)
        r["gene"] = r.get("gene_key") or r.get("gene")


@app.get("/api/filters")
def filters(
    module: str | None = None,
    species: str | None = None,
    sample_type: str | None = None,
) -> dict[str, Any]:
    species_vals: set[str] = set()
    class_vals: set[str] = set()
    sample_vals: set[str] = set()
    for mod, acc in WAREHOUSE_KEYS:
        if module and mod != module:
            continue
        hit = DATASET_LABELS.get((mod, acc))
        if not hit:
            continue
        species_vals.update(hit["species"])
        if species and species not in hit["species"]:
            continue
        for sample_class, sample in hit["pairs"]:
            if sample_class:
                class_vals.add(sample_class)
            if sample_type and sample_class != sample_type:
                continue
            if sample:
                sample_vals.add(sample)
    return {
        "modules": MODULES,
        "search_modules": SEARCH_MODULES,
        "species": sorted(species_vals),
        "sample_type": sorted(class_vals),
        "sample_detail": sorted(sample_vals) if sample_type else [],
    }


@app.get("/api/search/gene")
def search_gene(
    gene: str = Query(...),
    module: str = Query("Differential expression"),
) -> dict[str, Any]:
    g = resolve_gene_key(gene)
    m = require_module(module)
    de = q(
        f"""
        SELECT {", ".join(DE_COLS)}
        FROM v_de
        WHERE gene_key = ? AND module = ?
        ORDER BY p_value NULLS LAST, abs(logFC) DESC
        """,
        [g, m],
    )
    or_hr: list[dict[str, Any]] = []
    slope: list[dict[str, Any]] = []
    if m == "Prognosis":
        or_hr = q(
            f"""
            SELECT {", ".join(OR_COLS)}
            FROM v_or_hr
            WHERE gene_key = ?
            ORDER BY p_value NULLS LAST
            """,
            [g],
        )
    if m == "Time series":
        slope = q(
            f"""
            SELECT {", ".join(SLOPE_COLS)}
            FROM v_ts_slope
            WHERE gene_key = ?
            ORDER BY slope_fdr NULLS LAST
            """,
            [g],
        )
    aliases = collect_aliases(g)
    canonical = aliases.get("Human") or g
    attach_notes(de, "de")
    attach_notes(or_hr, "de")
    attach_notes(slope, "slope")
    if m == "Differential expression":
        de = [row for row in de if apply_clinical(row)]
    elif m == "External stimulus":
        de = [row for row in de if apply_stimulus(row)]
    elif m == "Genetic perturbation":
        de = [row for row in de if apply_perturb(row)]
    elif m == "Time series":
        de = [row for row in de if apply_timeseries(row)]
    if m in ("Differential expression", "External stimulus", "Genetic perturbation"):
        summary = summarize_de(de, "fdr", FDR_CUT)
    else:
        summary = summarize_de(de)
    summary["slope"] = summarize_slope(slope)
    return {
        "gene": canonical,
        "gene_key": g,
        "aliases": aliases,
        "module": m,
        "de": de,
        "or_hr": or_hr,
        "slope": slope,
        "n_de": len(de),
        "n_or_hr": len(or_hr),
        "n_slope": len(slope),
        "summary": summary,
    }


def _like_prefix(key: str) -> str:
    escaped = key.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return escaped + "%"


def _count_map(sql: str, params: list[Any]) -> dict[str, int]:
    return {str(r["gene_key"]): int(r["n"] or 0) for r in q(sql, params) if r.get("gene_key")}


def _name_groups(key: str) -> tuple[list[str], list[str]]:
    rows = q(
        """
        SELECT upper(approved_symbol) AS gene_key, name_type
        FROM gene_name
        WHERE name_key = ?
        """,
        [key],
    )
    symbols: set[str] = set()
    aliases: set[str] = set()
    for row in rows:
        gk = str(row.get("gene_key") or "")
        if not gk:
            continue
        if row.get("name_type") == "symbol":
            symbols.add(gk)
        elif row.get("name_type") == "alias":
            aliases.add(gk)
    return sorted(symbols), sorted(aliases)


_gene_search_ready: bool | None = None


def _has_gene_search() -> bool:
    global _gene_search_ready
    if _gene_search_ready is not None:
        return _gene_search_ready
    try:
        q("SELECT 1 AS n FROM gene_search LIMIT 1")
        _gene_search_ready = True
    except Exception:
        _gene_search_ready = False
    return _gene_search_ready


def _present_keys(keys: list[str]) -> list[str]:
    if not keys:
        return []
    marks = ",".join("?" * len(keys))
    if _has_gene_search():
        found = {
            str(row["gene_key"])
            for row in q(
                f"SELECT gene_key FROM gene_search WHERE gene_key IN ({marks})",
                keys,
            )
            if row.get("gene_key")
        }
        return [key for key in keys if key in found]
    found = {
        str(row["gene_key"])
        for row in q(
            f"""
            SELECT DISTINCT gene_key FROM (
              SELECT gene_key FROM v_de WHERE gene_key IN ({marks})
              UNION ALL SELECT gene_key FROM v_or_hr WHERE gene_key IN ({marks})
              UNION ALL SELECT gene_key FROM v_ts_slope WHERE gene_key IN ({marks})
            )
            """,
            keys + keys + keys,
        )
        if row.get("gene_key")
    }
    found.update(textmining.present_keys([key for key in keys if key not in found]))
    return [key for key in keys if key in found]


def resolve_gene_key(typed: str) -> str:
    """Use the approved symbol when a former name points at one gene in the warehouse."""
    key = gene_key(typed)
    symbols, aliases = _name_groups(key)
    for group in (symbols, aliases):
        present = _present_keys(group)
        if len(present) == 1:
            return present[0]
    return key


def _overview_keys(key: str, like: str, limit: int = 20) -> tuple[str, list[str]]:
    symbols, aliases = _name_groups(key)
    official = _present_keys(symbols)
    if official:
        return "exact", official[:limit]
    former = _present_keys(aliases)
    if former:
        return "alias", former[:limit]
    if _has_gene_search():
        exact_expr = q1("SELECT gene_key FROM gene_search WHERE gene_key = ? LIMIT 1", [key])
        if exact_expr:
            return "exact", [key]
        expr = [
            str(r["gene_key"])
            for r in q(
                """
                SELECT gene_key FROM gene_search
                WHERE gene_key LIKE ? ESCAPE '\\'
                ORDER BY length(gene_key), gene_key
                LIMIT ?
                """,
                [like, limit],
            )
            if r.get("gene_key")
        ]
        return ("prefix" if expr else "none"), expr
    exact_expr = q1(
        """
        SELECT gene_key FROM (
          SELECT gene_key FROM v_de WHERE gene_key = ?
          UNION ALL SELECT gene_key FROM v_or_hr WHERE gene_key = ?
          UNION ALL SELECT gene_key FROM v_ts_slope WHERE gene_key = ?
        ) LIMIT 1
        """,
        [key, key, key],
    )
    if exact_expr or textmining.has_gene(key):
        return "exact", [key]
    expr = [
        str(r["gene_key"])
        for r in q(
            """
            SELECT DISTINCT gene_key FROM (
              SELECT gene_key FROM v_de WHERE gene_key LIKE ? ESCAPE '\\'
              UNION ALL SELECT gene_key FROM v_or_hr WHERE gene_key LIKE ? ESCAPE '\\'
              UNION ALL SELECT gene_key FROM v_ts_slope WHERE gene_key LIKE ? ESCAPE '\\'
            )
            ORDER BY length(gene_key), gene_key
            LIMIT ?
            """,
            [like, like, like, limit * 2],
        )
        if r.get("gene_key")
    ]
    keys = sorted(set(expr) | set(textmining.prefix_keys(like, limit * 2)), key=lambda item: (len(item), item))[:limit]
    return ("prefix" if keys else "none"), keys


def _overview_labels(keys: list[str], typed: str) -> dict[str, str]:
    if not keys:
        return {}
    marks = ",".join("?" * len(keys))
    rows = q(
        f"""
        SELECT gene_key, gene, count(*) AS n
        FROM (
          SELECT gene_key, gene FROM v_de WHERE gene_key IN ({marks})
          UNION ALL SELECT gene_key, gene FROM v_or_hr WHERE gene_key IN ({marks})
          UNION ALL SELECT gene_key, gene FROM v_ts_slope WHERE gene_key IN ({marks})
        )
        WHERE gene IS NOT NULL AND gene <> ''
        GROUP BY 1, 2
        """,
        keys + keys + keys,
    )
    grouped: dict[str, dict[str, int]] = {}
    for row in rows:
        gk = str(row.get("gene_key") or "")
        gene = str(row.get("gene") or "")
        if gk and gene:
            grouped.setdefault(gk, {})[gene] = int(row.get("n") or 0)
    want = typed.strip()
    labels: dict[str, str] = {}
    for gk in keys:
        spellings = grouped.get(gk) or {}
        if want in spellings:
            labels[gk] = want
        elif gk in spellings:
            labels[gk] = gk
        elif spellings:
            labels[gk] = max(spellings, key=lambda gene: (spellings[gene], gene))
        else:
            labels[gk] = gk
    return labels


def _species_pairs(keys: list[str]) -> dict[str, tuple[str | None, str | None]]:
    if not keys:
        return {}
    wanted = set(keys)
    marks = ",".join("?" * len(keys))
    pairs: dict[str, tuple[str | None, str | None]] = {}
    for row in q(
        f"""
        SELECT human_symbol, mouse_symbol
        FROM ortholog
        WHERE upper(human_symbol) IN ({marks}) OR upper(mouse_symbol) IN ({marks})
        """,
        keys + keys,
    ):
        human = str(row.get("human_symbol") or "").strip() or None
        mouse = str(row.get("mouse_symbol") or "").strip() or None
        for symbol in (human, mouse):
            if symbol and symbol.upper() in wanted:
                pairs[symbol.upper()] = (human, mouse)
    missing = [key for key in keys if key not in pairs]
    if missing:
        marks = ",".join("?" * len(missing))
        found: dict[str, dict[str, str]] = {}
        for row in q(
            f"""
            SELECT upper(approved_symbol) AS gene_key, species, approved_symbol
            FROM gene_name
            WHERE name_type = 'symbol' AND upper(approved_symbol) IN ({marks})
            """,
            missing,
        ):
            gk = str(row.get("gene_key") or "")
            species = str(row.get("species") or "")
            symbol = str(row.get("approved_symbol") or "").strip()
            if gk and symbol and species in ("Human", "Mouse"):
                found.setdefault(gk, {})[species] = symbol
        for gk in missing:
            slot = found.get(gk, {})
            pairs[gk] = (slot.get("Human"), slot.get("Mouse"))
    return pairs


def _former_names(keys: list[str], typed: str) -> dict[str, list[str]]:
    if not keys:
        return {}
    marks = ",".join("?" * len(keys))
    rows = q(
        f"""
        SELECT upper(approved_symbol) AS gene_key, name
        FROM gene_name
        WHERE name_type = 'alias' AND upper(approved_symbol) IN ({marks})
        """,
        keys,
    )
    grouped: dict[str, dict[str, str]] = {}
    for row in rows:
        gk = str(row.get("gene_key") or "")
        name = str(row.get("name") or "").strip()
        if not gk or not name or name.upper() == gk:
            continue
        grouped.setdefault(gk, {})[name.upper()] = name
    want = typed.strip().upper()
    return {
        gk: sorted(names.values(), key=lambda name: (name.upper() != want, name.upper()))
        for gk, names in grouped.items()
    }


@app.get("/api/search/overview")
def search_overview(qtext: str = Query(..., alias="q")) -> dict[str, Any]:
    typed = (qtext or "").strip()
    key = gene_key(typed)
    match, keys = _overview_keys(key, _like_prefix(key))
    if not keys:
        return {"q": typed, "gene_key": key, "match": match, "genes": []}
    marks = ",".join("?" * len(keys))
    if _has_gene_search():
        stored = q(
            f"""
            SELECT gene_key, n_de, n_stimulus, n_perturbation, n_prognosis, n_time, n_papers
            FROM gene_search
            WHERE gene_key IN ({marks})
            """,
            keys,
        )
        de_counts = {str(r["gene_key"]): int(r["n_de"] or 0) for r in stored}
        stim_counts = {str(r["gene_key"]): int(r["n_stimulus"] or 0) for r in stored}
        pert_counts = {str(r["gene_key"]): int(r["n_perturbation"] or 0) for r in stored}
        prog_counts = {str(r["gene_key"]): int(r["n_prognosis"] or 0) for r in stored}
        ts_counts = {str(r["gene_key"]): int(r["n_time"] or 0) for r in stored}
        papers = {str(r["gene_key"]): int(r["n_papers"] or 0) for r in stored}
        labels = {gk: gk for gk in keys}
    else:
        de_counts = _count_map(
            f"""
            SELECT gene_key, count(DISTINCT dataset) AS n
            FROM v_de
            WHERE module = 'Differential expression' AND fdr < 0.05 AND gene_key IN ({marks})
            GROUP BY 1
            """,
            keys,
        )
        stim_counts = _count_map(
            f"""
            SELECT gene_key, count(DISTINCT dataset) AS n
            FROM v_de
            WHERE module = 'External stimulus' AND fdr < 0.05 AND gene_key IN ({marks})
            GROUP BY 1
            """,
            keys,
        )
        pert_counts = _count_map(
            f"""
            SELECT gene_key, count(DISTINCT dataset) AS n
            FROM v_de
            WHERE module = 'Genetic perturbation' AND fdr < 0.05 AND gene_key IN ({marks})
            GROUP BY 1
            """,
            keys,
        )
        prog_counts = _count_map(
            f"""
            SELECT gene_key, count(DISTINCT dataset) AS n
            FROM v_or_hr
            WHERE p_value < 0.05 AND gene_key IN ({marks})
            GROUP BY 1
            """,
            keys,
        )
        ts_counts = _count_map(
            f"""
            SELECT gene_key, count(DISTINCT dataset) AS n
            FROM (
              SELECT gene_key, dataset FROM v_de
              WHERE module = 'Time series' AND fdr < 0.05 AND gene_key IN ({marks})
              UNION
              SELECT gene_key, dataset FROM v_ts_slope
              WHERE slope_fdr < 0.05 AND gene_key IN ({marks})
            )
            GROUP BY 1
            """,
            keys + keys,
        )
        papers = textmining.paper_counts(keys)
        labels = _overview_labels(keys, typed)
    pairs = _species_pairs(keys)
    alias_keys = set(keys)
    for human, mouse in pairs.values():
        if human:
            alias_keys.add(human.upper())
        if mouse:
            alias_keys.add(mouse.upper())
    former = _former_names(sorted(alias_keys), typed)
    genes = []
    for gk in keys:
        human, mouse = pairs.get(gk, (None, None))
        if not human and not mouse:
            human = labels.get(gk, gk)
        names: dict[str, str] = {}
        for source in (gk, (human or "").upper(), (mouse or "").upper()):
            if not source:
                continue
            for name in former.get(source, []):
                names[name.upper()] = name
        official = {(human or "").upper(), (mouse or "").upper(), gk}
        former_names = sorted(
            (name for token, name in names.items() if token not in official),
            key=lambda name: (name.upper() != typed.strip().upper(), name.upper()),
        )
        genes.append(
            {
            "gene": human or mouse or labels.get(gk, gk),
            "gene_key": gk,
            "human_gene": human,
            "mouse_gene": mouse,
            "former_names": former_names,
            "papers": papers.get(gk, 0),
            "differential_expression": de_counts.get(gk, 0),
            "external_stimulus": stim_counts.get(gk, 0),
            "genetic_perturbation": pert_counts.get(gk, 0),
            "prognosis": prog_counts.get(gk, 0),
            "time_series": ts_counts.get(gk, 0),
            }
        )
    return {"q": typed, "gene_key": key, "match": match, "genes": genes}


def _chart_num(value: Any) -> float | None:
    if value is None:
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    if num != num:
        return None
    return num


def _sig_chart_row(row: dict[str, Any]) -> bool:
    fdr = _chart_num(row.get("fdr"))
    fc = _chart_num(row.get("logFC"))
    return fdr is not None and fc is not None and fdr < FDR_CUT and fc != 0


@app.get("/api/gene/page")
def gene_page(gene: str = Query(...)) -> dict[str, Any]:
    """One payload for the gene overview. Skips table notes and unused columns."""
    typed = (gene or "").strip()
    g = resolve_gene_key(typed)
    modules = (
        "Differential expression",
        "External stimulus",
        "Genetic perturbation",
        "Time series",
    )
    rows = q(
        f"""
        SELECT {", ".join(DE_COLS)}
        FROM v_de
        WHERE gene_key = ? AND module IN ({", ".join("?" * len(modules))})
        """,
        [g, *modules],
    )
    grouped: dict[str, list[dict[str, Any]]] = {name: [] for name in modules}
    for row in rows:
        grouped.setdefault(str(row.get("module") or ""), []).append(row)
    de_rows = [row for row in grouped["Differential expression"] if apply_clinical(row)]
    stim_rows = [row for row in grouped["External stimulus"] if apply_stimulus(row) and _sig_chart_row(row)]
    pert_rows = [row for row in grouped["Genetic perturbation"] if apply_perturb(row) and _sig_chart_row(row)]
    trend_rows = [
        row
        for row in grouped["Time series"]
        if str(row.get("contrast") or "") == "TimeTrend" and apply_timeseries(row)
    ]
    or_hr = q(
        f"""
        SELECT {", ".join(OR_COLS)}
        FROM v_or_hr
        WHERE gene_key = ?
        ORDER BY p_value NULLS LAST
        """,
        [g],
    )
    aliases = collect_aliases(g)
    literature = textmining.query_gene(g)
    return {
        "gene": aliases.get("Human") or g,
        "gene_key": g,
        "aliases": aliases,
        "literature": {
            "summary": literature.get("summary") or "",
            "nodes": literature.get("nodes") or [],
            "edges": literature.get("edges") or [],
            "drug_nodes": literature.get("drug_nodes") or [],
            "drug_edges": literature.get("drug_edges") or [],
        },
        "differential": {
            "summary": summarize_de(de_rows, "fdr", FDR_CUT),
            "points": [
                {"dataset": row.get("dataset"), "logFC": row.get("logFC"), "fdr": row.get("fdr")}
                for row in de_rows
            ],
        },
        "stimulus": {
            "points": [
                {
                    "stimulus": row.get("stimulus"),
                    "sample_detail": row.get("sample_detail"),
                    "species": row.get("species"),
                    "dataset": row.get("dataset"),
                    "logFC": row.get("logFC"),
                    "fdr": row.get("fdr"),
                }
                for row in stim_rows
            ]
        },
        "perturbation": {
            "points": [
                {
                    "perturbation": row.get("perturbation"),
                    "sample_detail": row.get("sample_detail"),
                    "dataset": row.get("dataset"),
                    "species": row.get("species"),
                    "logFC": row.get("logFC"),
                    "fdr": row.get("fdr"),
                }
                for row in pert_rows
            ]
        },
        "prognosis": {
            "points": [
                {
                    "dataset": row.get("dataset"),
                    "result_kind": row.get("result_kind"),
                    "sample_detail": _en_label(row.get("sample_detail")) or _en_label(row.get("sample_type")),
                    "effect": row.get("effect"),
                    "ci_low": row.get("ci_low"),
                    "ci_high": row.get("ci_high"),
                    "p_value": row.get("p_value"),
                    "fdr": row.get("fdr"),
                }
                for row in or_hr
                if row.get("result_kind") in ("OR", "HR")
            ]
        },
        "time_series": {
            "points": [
                {
                    "dataset": row.get("dataset"),
                    "series": row.get("series"),
                    "sample_detail": row.get("sample_detail"),
                    "species": row.get("species"),
                    "logFC": row.get("logFC"),
                    "fdr": row.get("fdr"),
                    "time_values": row.get("time_values"),
                    "time_points": row.get("time_points"),
                    "contrast": "TimeTrend",
                }
                for row in trend_rows
            ]
        },
    }


@app.get("/api/search/gene.csv")
def search_gene_csv(
    gene: str = Query(...),
    module: str = Query("Differential expression"),
) -> StreamingResponse:
    require_downloads()
    payload = search_gene(gene, module)
    buf = io.StringIO()
    writer = csv.writer(buf)
    de_page = payload.get("module") == "Differential expression"
    stim_page = payload.get("module") == "External stimulus"
    pert_page = payload.get("module") == "Genetic perturbation"
    prog_page = payload.get("module") == "Prognosis"
    ts_page = payload.get("module") == "Time series"
    header = ["Dataset", "Case", "Control", "logFC", "Pvalue", "FDR", "Sample_detail", "Note"]
    if de_page:
        header = ["Dataset", "Species", "Case", "Control", "logFC", "Pvalue", "FDR", "Model", "Note"]
    elif stim_page:
        header = ["Dataset", "Species", "Stimulus", "logFC", "Pvalue", "FDR", "Sample class", "Sample", "Cell type", "Note"]
    elif pert_page:
        header = ["Dataset", "Species", "Perturbation", "logFC", "Pvalue", "FDR", "Sample class", "Sample", "Cell type", "Note"]
    if ts_page:
        header = ["Dataset", "Species", "Sample", "Series", "logFC", "Pvalue", "FDR", "Note"]
    if not prog_page:
        writer.writerow(header)
    for r in payload["de"]:
        if prog_page:
            continue
        if ts_page:
            if r.get("contrast") != "TimeTrend":
                continue
            writer.writerow(
                [
                    r.get("dataset") or "",
                    r.get("species") or "",
                    r.get("sample_detail") or "",
                    r.get("series") or "",
                    r.get("logFC") if r.get("logFC") is not None else "",
                    r.get("p_value") if r.get("p_value") is not None else "",
                    r.get("fdr") if r.get("fdr") is not None else "",
                    r.get("note") or "",
                ]
            )
            continue
        if de_page:
            row = [
                r.get("dataset") or "",
                r.get("species") or "",
                r.get("case_group") or "",
                r.get("control_group") or "",
                r.get("logFC") if r.get("logFC") is not None else "",
                r.get("p_value") if r.get("p_value") is not None else "",
                r.get("fdr") if r.get("fdr") is not None else "",
                r.get("model") or "",
                r.get("note") or "",
            ]
        elif stim_page:
            row = [
                r.get("dataset") or "",
                r.get("species") or "",
                r.get("stimulus") or "",
                r.get("logFC") if r.get("logFC") is not None else "",
                r.get("p_value") if r.get("p_value") is not None else "",
                r.get("fdr") if r.get("fdr") is not None else "",
                r.get("sample_type") or "",
                r.get("sample_detail") or "",
                r.get("cell_type") or "",
                r.get("note") or "",
            ]
        elif pert_page:
            row = [
                r.get("dataset") or "",
                r.get("species") or "",
                r.get("perturbation") or "",
                r.get("logFC") if r.get("logFC") is not None else "",
                r.get("p_value") if r.get("p_value") is not None else "",
                r.get("fdr") if r.get("fdr") is not None else "",
                r.get("sample_type") or "",
                r.get("sample_detail") or "",
                r.get("cell_type") or "",
                r.get("note") or "",
            ]
        else:
            row = [
                r.get("dataset") or "",
                r.get("case_group") or "",
                r.get("control_group") or "",
                r.get("logFC") if r.get("logFC") is not None else "",
                r.get("p_value") if r.get("p_value") is not None else "",
                r.get("fdr") if r.get("fdr") is not None else "",
                r.get("sample_detail") or "",
                r.get("note") or "",
            ]
        writer.writerow(row)
    if payload["or_hr"]:
        if not prog_page:
            writer.writerow([])
        if prog_page:
            writer.writerow(["Dataset", "Sample", "OR_HR", "CI_low", "CI_high", "Pvalue", "FDR", "Note"])
        else:
            writer.writerow(["Dataset", "Model", "Case", "Control", "OR_HR", "CI_low", "CI_high", "Pvalue", "Note"])
        for r in payload["or_hr"]:
            if prog_page:
                writer.writerow(
                    [
                        r.get("dataset") or "",
                        r.get("sample_detail") or "",
                        r.get("effect") if r.get("effect") is not None else "",
                        r.get("ci_low") if r.get("ci_low") is not None else "",
                        r.get("ci_high") if r.get("ci_high") is not None else "",
                        r.get("p_value") if r.get("p_value") is not None else "",
                        r.get("fdr") if r.get("fdr") is not None else "",
                        r.get("note") or "",
                    ]
                )
            else:
                writer.writerow(
                    [
                        r.get("dataset") or "",
                        r.get("result_kind") or "",
                        r.get("case_group") or "",
                        r.get("control_group") or "",
                        r.get("effect") if r.get("effect") is not None else "",
                        r.get("ci_low") if r.get("ci_low") is not None else "",
                        r.get("ci_high") if r.get("ci_high") is not None else "",
                        r.get("p_value") if r.get("p_value") is not None else "",
                        r.get("note") or "",
                    ]
                )
    if ts_page:
        pairs = [r for r in payload["de"] if r.get("contrast") in ("TimexGroup", "GroupMain")]
        if pairs:
            writer.writerow([])
            writer.writerow(["Dataset", "Species", "Sample", "Comparison", "Effect", "logFC", "Pvalue", "FDR", "Note"])
            for r in pairs:
                writer.writerow(
                    [
                        r.get("dataset") or "",
                        r.get("species") or "",
                        r.get("sample_detail") or "",
                        r.get("comparison") or "",
                        r.get("effect_kind") or "",
                        r.get("logFC") if r.get("logFC") is not None else "",
                        r.get("p_value") if r.get("p_value") is not None else "",
                        r.get("fdr") if r.get("fdr") is not None else "",
                        r.get("note") or "",
                    ]
                )
    if payload["slope"] and not ts_page:
        writer.writerow([])
        writer.writerow(["Dataset", "Stratum", "Sample_detail", "Mean_slope", "N_patients", "Pvalue", "FDR", "Note"])
        for r in payload["slope"]:
            writer.writerow(
                [
                    r.get("dataset") or "",
                    r.get("stratum") or "",
                    r.get("sample_detail") or "",
                    r.get("mean_slope") if r.get("mean_slope") is not None else "",
                    r.get("n_patients") if r.get("n_patients") is not None else "",
                    r.get("slope_p") if r.get("slope_p") is not None else "",
                    r.get("slope_fdr") if r.get("slope_fdr") is not None else "",
                    r.get("note") or "",
                ]
            )
    filename = f"{payload['gene_key']}_{module.replace(' ', '_')}.csv"
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.get("/api/download/dataset/{accession}.csv")
def download_dataset_csv(
    accession: str,
    module: str | None = None,
) -> StreamingResponse:
    require_downloads()
    if module:
        require_module(module)
    where = ["a.accession = ?"]
    params: list[Any] = [accession]
    if module:
        where.append("a.module = ?")
        params.append(module)
    wsql = " AND ".join(where)
    sql = f"""
        SELECT
          a.accession,
          a.module,
          a.result_kind,
          a.contrast,
          a.case_group,
          a.control_group,
          a.sample_detail,
          coalesce(d.gene, o.gene, s.gene) AS gene,
          d.logFC,
          o.effect,
          s.mean_slope,
          coalesce(d.p_value, o.p_value, s.slope_p) AS p_value,
          coalesce(d.fdr, o.fdr, s.slope_fdr) AS fdr
        FROM analysis a
        LEFT JOIN de d ON d.analysis_id = a.analysis_id AND a.result_kind = 'limma'
        LEFT JOIN or_hr o ON o.analysis_id = a.analysis_id AND a.result_kind IN ('OR','HR')
        LEFT JOIN ts_slope s ON s.analysis_id = a.analysis_id AND a.result_kind = 'slope'
        WHERE {wsql}
          AND coalesce(d.gene, o.gene, s.gene) IS NOT NULL
        ORDER BY a.module, a.contrast, gene
    """

    def generate():
        header = [
            "Dataset",
            "Module",
            "Kind",
            "Contrast",
            "Case",
            "Control",
            "Sample_detail",
            "Gene",
            "logFC",
            "Effect",
            "Mean_slope",
            "Pvalue",
            "FDR",
        ]
        first = io.StringIO()
        csv.writer(first).writerow(header)
        yield first.getvalue()
        # A private connection, so a paused download cannot hold the shared query lock.
        local = duckdb.connect(DB_PATH, read_only=True)
        try:
            local.execute("SET memory_limit='512MB'")
            local.execute("SET threads=1")
            cur = local.execute(sql, params)
            while True:
                recs = cur.fetchmany(4000)
                if not recs:
                    break
                chunk = io.StringIO()
                w = csv.writer(chunk)
                for rec in recs:
                    w.writerow(["" if v is None else v for v in rec])
                yield chunk.getvalue()
        finally:
            local.close()

    acc = accession.replace(" ", "_")
    mod = (module or "all").replace(" ", "_")
    return StreamingResponse(
        generate(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{acc}_{mod}.csv"'},
    )


@app.get("/api/browse")
def browse(
    module: str | None = None,
    species: str | None = None,
    sample_type: str | None = None,
    sample_detail: str | None = None,
    qstr: str | None = Query(None, alias="q"),
    limit: int = 40,
    offset: int = 0,
) -> dict[str, Any]:
    where = ["1=1"]
    params: list[Any] = []
    if module:
        require_module(module)
        where.append("module = ?")
        params.append(module)
    if qstr and qstr.strip():
        where.append("accession ILIKE ?")
        params.append(f"%{qstr.strip()}%")
    wsql = " AND ".join(where)
    rows = q(
        f"""
        SELECT
          accession AS dataset,
          module,
          count(*) AS n_analyses,
          sum(CASE WHEN result_kind = 'limma' THEN 1 ELSE 0 END) AS n_limma,
          sum(CASE WHEN result_kind IN ('OR','HR') THEN 1 ELSE 0 END) AS n_or_hr,
          sum(CASE WHEN result_kind = 'slope' THEN 1 ELSE 0 END) AS n_slope
        FROM analysis
        WHERE {wsql}
        GROUP BY accession, module
        ORDER BY accession, module
        """,
        params,
    )
    items = []
    for it in rows:
        if not label_match(it["module"], it["dataset"], species, sample_type, sample_detail):
            continue
        labels = dataset_labels(it["module"], it["dataset"])
        it["species"] = labels["species"]
        it["sample_type"] = labels["sample_type"]
        it["sample_detail"] = labels["sample_detail"]
        it["case_group"] = None
        it["control_group"] = None
        it["title"] = None
        items.append(it)
    total = len(items)
    page = items[offset : offset + limit]
    return {"total": total, "limit": limit, "offset": offset, "items": page}


@app.get("/api/dataset/{accession}")
def dataset_detail(accession: str, module: str | None = None) -> dict[str, Any]:
    params: list[Any] = [accession]
    extra = ""
    if module:
        require_module(module)
        extra = " AND module = ?"
        params.append(module)
    analyses = q(
        f"""
        SELECT analysis_id, result_kind, module, module AS module_label, accession, contrast, stratum,
               species, sample_type, sample_detail, case_group, control_group, n_case, n_control,
               gpl, model, note
        FROM analysis
        WHERE accession = ? {extra}
        ORDER BY module, result_kind, contrast
        """,
        params,
    )
    analyses = [
        present_english(row)
        for row in analyses
        if row.get("module_label") != "Differential expression" or apply_clinical(row)
    ]
    if not analyses:
        raise HTTPException(404, "dataset not found")
    shown = module or analyses[0].get("module") or ""
    labels = dataset_labels(shown, accession)
    note = next((row.get("note") for row in analyses if row.get("note") and not _zh(str(row.get("note")))), None)
    platform = str(next((row.get("gpl") for row in analyses if row.get("gpl")), "") or "")
    if platform.isdigit():
        platform = f"GPL{platform}"
    return {
        "meta": {
            "dataset": accession,
            "species": labels["species"],
            "sample_type": labels["sample_type"],
            "sample_detail": labels["sample_detail"],
            "platform": platform,
            "note": note,
        },
        "analyses": analyses,
    }


@app.get("/api/analysis/{aid}/table")
def analysis_table(
    aid: int,
    limit: int = 50,
    offset: int = 0,
    sort: str = "p_value",
    dir: str = Query("asc"),
    qstr: str | None = Query(None, alias="q"),
    fdr_max: float | None = None,
    p_max: float | None = None,
) -> dict[str, Any]:
    row = analysis_row(aid)
    table, _, cols = table_for_kind(row["result_kind"])
    allowed = set(cols)
    if sort not in allowed:
        if "p_value" in allowed:
            sort = "p_value"
        elif "slope_p" in allowed:
            sort = "slope_p"
        elif "fdr" in allowed:
            sort = "fdr"
        elif "slope_fdr" in allowed:
            sort = "slope_fdr"
        else:
            sort = cols[0]
    direction = "DESC" if dir.lower() == "desc" else "ASC"
    where = ["analysis_id = ?"]
    params: list[Any] = [aid]
    if qstr:
        where.append("gene ILIKE ?")
        params.append(f"%{qstr.strip()}%")
    p_col = "p_value" if "p_value" in allowed else ("slope_p" if "slope_p" in allowed else None)
    fdr_col = "fdr" if "fdr" in allowed else ("slope_fdr" if "slope_fdr" in allowed else None)
    if p_max is not None and p_col:
        where.append(f"{p_col} <= ?")
        params.append(p_max)
    if fdr_max is not None and fdr_col:
        where.append(f"{fdr_col} <= ?")
        params.append(fdr_max)
    wsql = " AND ".join(where)
    total = q1(f"SELECT count(*) AS n FROM {table} WHERE {wsql}", params) or {"n": 0}
    data = q(
        f"""
        SELECT {", ".join(cols)}
        FROM {table}
        WHERE {wsql}
        ORDER BY {sort} {direction} NULLS LAST
        LIMIT ? OFFSET ?
        """,
        params + [limit, offset],
    )
    return {
        "analysis": row,
        "columns": cols,
        "rows": data,
        "total": int(total["n"] or 0),
        "limit": limit,
        "offset": offset,
        "sort": sort,
        "dir": direction.lower(),
    }


@app.get("/api/analysis/{aid}/plot")
def analysis_plot(aid: int, max_points: int = 8000) -> dict[str, Any]:
    row = analysis_row(aid)
    kind = row["result_kind"]
    if kind == "limma":
        use_fdr = (row.get("module") or row.get("module_label")) == "Differential expression"
        sig_sql = "fdr IS NOT NULL AND fdr < 0.05" if use_fdr else "p_value IS NOT NULL AND p_value < 0.05"
        rest_sql = "(fdr IS NULL OR fdr >= 0.05)" if use_fdr else "(p_value IS NULL OR p_value >= 0.05)"
        sig = q(
            f"""
            SELECT gene, logFC, p_value, fdr
            FROM de
            WHERE analysis_id = ? AND {sig_sql}
            ORDER BY abs(logFC) DESC
            LIMIT 4000
            """,
            [aid],
        )
        rest = q(
            f"""
            SELECT gene, logFC, p_value, fdr
            FROM de
            WHERE analysis_id = ? AND {rest_sql}
            ORDER BY random()
            LIMIT 2500
            """,
            [aid],
        )
        points = [{**p, "sig": True} for p in sig] + [{**p, "sig": False} for p in rest]
        n_sig = q1(f"SELECT count(*) AS n FROM de WHERE analysis_id = ? AND {sig_sql}", [aid])
        n_all = q1("SELECT count(*) AS n FROM de WHERE analysis_id = ?", [aid])
        return {
            "type": "volcano",
            "analysis": row,
            "points": points[:max_points],
            "n_sig": int((n_sig or {}).get("n") or 0),
            "n_all": int((n_all or {}).get("n") or 0),
        }
    if kind in ("OR", "HR"):
        points = q(
            """
            SELECT gene, effect, ci_low, ci_high, fdr, p_value
            FROM or_hr
            WHERE analysis_id = ?
            ORDER BY p_value NULLS LAST
            LIMIT 40
            """,
            [aid],
        )
        return {"type": "forest", "analysis": row, "points": points}
    if kind == "slope":
        points = q(
            """
            SELECT gene, mean_slope, slope_p, slope_fdr
            FROM ts_slope
            WHERE analysis_id = ?
            ORDER BY slope_fdr NULLS LAST
            LIMIT 4000
            """,
            [aid],
        )
        return {"type": "slope", "analysis": row, "points": points}
    raise HTTPException(400, "no plot for this analysis")


@app.get("/api/download/manifest")
def download_manifest() -> dict[str, Any]:
    rows = q(
        """
        SELECT analysis_id, accession, module, module AS module_label, contrast, result_kind,
               species, sample_type, sample_detail, case_group, control_group, n_case, n_control, stratum
        FROM analysis
        ORDER BY module, accession, contrast
        """
    )
    for row in rows:
        present_english(row)
    return {"n": len(rows), "rows": rows}


@app.get("/api/download/analysis/{aid}.csv")
def download_analysis_csv(aid: int) -> StreamingResponse:
    require_downloads()
    row = analysis_row(aid)
    table, _, cols = table_for_kind(row["result_kind"])
    with _lock:
        cur = con.execute(
            f"SELECT {', '.join(cols)} FROM {table} WHERE analysis_id = ? ORDER BY 1",
            [aid],
        )
        header = [d[0] for d in cur.description]
        recs = cur.fetchall()
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(header)
    for rec in recs:
        writer.writerow(["" if v is None else v for v in rec])
    acc = row.get("accession") or "analysis"
    contrast = row.get("contrast") or row.get("result_kind")
    filename = f"{acc}_{contrast}_{row['result_kind']}.csv".replace(" ", "_")
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.get("/api/download/catalog.csv")
def download_catalog_csv() -> StreamingResponse:
    require_downloads()
    rows = q(
        """
        SELECT accession, module, species, sample_type, sample_detail,
               contrast, case_group, control_group, n_case, n_control, note
        FROM analysis
        ORDER BY module, accession
        """
    )
    header = [
        "Dataset",
        "Module_label",
        "Species",
        "Sample_class",
        "Sample",
        "Contrast",
        "Case",
        "Control",
        "N_case",
        "N_control",
        "Note",
    ]
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(header)
    for row in rows:
        present_english(row)
        note = row.get("note") or ""
        if _zh(str(note)):
            note = ""
        writer.writerow(
            [
                row.get("accession") or "",
                row.get("module") or "",
                row.get("species") or "",
                row.get("sample_type") or "",
                row.get("sample_detail") or "",
                row.get("contrast") or "",
                row.get("case_group") or "",
                row.get("control_group") or "",
                "" if row.get("n_case") is None else row.get("n_case"),
                "" if row.get("n_control") is None else row.get("n_control"),
                note,
            ]
        )
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="septx_catalog.csv"'},
    )


def _meta_volcano_points(genes: list[dict[str, Any]], limit: int = 5000) -> list[dict[str, Any]]:
    sig = [g for g in genes if g.get("sig")]
    rest = [g for g in genes if not g.get("sig")]
    rest.sort(key=lambda g: abs(float(g.get("logFC") or 0)), reverse=True)
    picked = sig + rest[: max(0, limit - len(sig))]
    if len(picked) > limit:
        picked = picked[:limit]
    return [
        {
            "gene": g.get("gene"),
            "gene_key": g.get("gene_key"),
            "logFC": g.get("logFC"),
            "fdr": g.get("fdr"),
            "p_value": g.get("p_value"),
            "sig": bool(g.get("sig")),
            "n_studies": g.get("n_studies"),
        }
        for g in picked
    ]


@app.get("/api/meta/cohorts")
def meta_cohorts() -> dict[str, Any]:
    return {"cohorts": meta_analysis.list_cohorts()}


def _meta_selection(
    module: str,
    treatment: str,
    contrast: str,
    species: str,
    sample: str,
    route: str,
    time_bin: str,
) -> dict[str, str]:
    return {
        "module": module,
        "treatment": treatment,
        "contrast": contrast,
        "species": species,
        "sample": sample,
        "route": route,
        "time_bin": time_bin,
    }


@app.get("/api/meta/filters")
def meta_filter_choices(
    module: str = Query("Differential expression"),
    treatment: str = Query("Clinical"),
    contrast: str = Query("Sepsis vs control"),
    species: str = Query("All"),
    sample: str = Query("All"),
    route: str = Query("All"),
    time_bin: str = Query("All"),
) -> dict[str, Any]:
    return meta_filters.choices(
        _meta_selection(module, treatment, contrast, species, sample, route, time_bin)
    )


def _approved_hit(rows: list[dict[str, Any]], species: str) -> tuple[str | None, bool]:
    approved = sorted({str(row.get("approved_symbol") or "") for row in rows if row.get("species") == species and row.get("approved_symbol")})
    approved = [item for item in approved if item]
    if len(approved) != 1:
        return None, False
    is_symbol = any(row.get("species") == species and row.get("name_type") == "symbol" for row in rows)
    return approved[0], is_symbol


def _ortholog_symbol(symbol: str, wanted: str) -> str | None:
    column = "mouse_symbol" if wanted == "mouse" else "human_symbol"
    source = "human_symbol" if wanted == "mouse" else "mouse_symbol"
    row = q1(
        f"SELECT {column} AS symbol FROM ortholog WHERE upper({source}) = ?",
        [symbol.upper()],
    )
    text = str(row.get("symbol") or "").strip() if row else ""
    return text or None


def _symbol_keys(species: str, symbol: str | None) -> list[str]:
    if not symbol:
        return []
    rows = q(
        """
        SELECT DISTINCT name_key
        FROM gene_name
        WHERE species = ?
          AND upper(approved_symbol) = ?
          AND ambiguous IS NOT TRUE
          AND (n_approved IS NULL OR n_approved = 1)
        """,
        [species, symbol.upper()],
    )
    keys = {str(row.get("name_key") or "").upper() for row in rows}
    keys.add(symbol.upper())
    keys.discard("")
    return sorted(keys)


def resolve_meta_gene(typed: str) -> dict[str, Any]:
    """Map a typed symbol to current human and mouse names, then to stored gene keys.

    Former names become the current approved symbol. Human and mouse are pooled only
    when they are the same gene or a one-to-one ortholog pair. A spelling that points
    at a different gene in the other species is not mixed in.
    """
    key = gene_key(typed)
    rows = q(
        """
        SELECT species, approved_symbol, name_type
        FROM gene_name
        WHERE name_key = ?
          AND species IN ('Human', 'Mouse')
          AND ambiguous IS NOT TRUE
          AND (n_approved IS NULL OR n_approved = 1)
        """,
        [key],
    )
    human, human_is_symbol = _approved_hit(rows, "Human")
    mouse, mouse_is_symbol = _approved_hit(rows, "Mouse")
    dropped_mouse = ""
    dropped_human = ""

    if human and mouse:
        mouse_orth = _ortholog_symbol(human, "mouse")
        human_orth = _ortholog_symbol(mouse, "human")
        linked = human.upper() == mouse.upper() or (
            (mouse_orth and mouse_orth.upper() == mouse.upper())
            or (human_orth and human_orth.upper() == human.upper())
        )
        if linked:
            human = human_orth or human
            mouse = mouse_orth or mouse
        elif human_is_symbol and not mouse_is_symbol:
            dropped_mouse = mouse
            mouse = _ortholog_symbol(human, "mouse")
        elif mouse_is_symbol and not human_is_symbol:
            dropped_human = human
            human = _ortholog_symbol(mouse, "human")
        else:
            dropped_mouse = mouse
            mouse = _ortholog_symbol(human, "mouse")
    elif human:
        mouse = _ortholog_symbol(human, "mouse")
    elif mouse:
        human = _ortholog_symbol(mouse, "human")

    if not human and not mouse:
        return {
            "input": key,
            "human_symbol": None,
            "mouse_symbol": None,
            "human_keys": [key],
            "mouse_keys": [key],
            "display": key,
            "note": "",
        }

    human_keys = _symbol_keys("Human", human)
    mouse_keys = _symbol_keys("Mouse", mouse)
    if not human_keys and not mouse_keys:
        human_keys = [key]
        mouse_keys = [key]
    display = human or mouse or key
    current = [part for part in (f"human {human}" if human else "", f"mouse {mouse}" if mouse else "") if part]
    typed_is_current = key in {(human or "").upper(), (mouse or "").upper()}
    if dropped_mouse and human:
        note = (
            f"{key} is a former name of human {human}. "
            f"Mouse {key} is {dropped_mouse} and was not pooled."
        )
    elif dropped_human and mouse:
        note = (
            f"{key} is the mouse gene {mouse}. "
            f"Human {key} is {dropped_human} and was not pooled."
        )
    elif human and mouse and human.upper() != mouse.upper() and typed_is_current:
        note = f"Human {human} and mouse {mouse} are pooled as one gene."
    elif not typed_is_current:
        note = f"{key} is a former name of {' and '.join(current)}."
    else:
        note = ""
    return {
        "input": key,
        "human_symbol": human,
        "mouse_symbol": mouse,
        "human_keys": human_keys,
        "mouse_keys": mouse_keys,
        "display": display,
        "note": note,
    }


def _note_from_row(module: str, row: dict[str, Any], accession: str, contrast: str) -> str:
    row = dict(row)
    row["module"] = module
    row["accession"] = accession
    row["dataset"] = accession
    if contrast:
        row["contrast"] = contrast
    present_english(row)
    note = _txt(row.get("note"))
    if note and not _zh(note):
        return note
    built = compose_note(row)
    if built and not _zh(built):
        return built.rstrip(".") + "."
    return ""


def meta_study_note(module: str, accession: str, contrast: str, analysis_id: int | None) -> str:
    if analysis_id is not None and analysis_id in _note_cache:
        return _note_cache[analysis_id]
    row = (
        q1("SELECT * FROM analysis WHERE analysis_id = ?", [analysis_id])
        if analysis_id is not None
        else None
    ) or {}
    note = _note_from_row(module, row, accession, contrast)
    if analysis_id is not None:
        _note_cache[analysis_id] = note
    return note


def _attach_study_notes(module: str, points: list[dict[str, Any]]) -> None:
    ids = []
    for point in points:
        if point.get("analysis_id") is None:
            continue
        aid = int(point["analysis_id"])
        point["analysis_id"] = aid
        if aid not in _note_cache:
            ids.append(aid)
    missing = list(dict.fromkeys(ids))
    if missing:
        marks = ",".join(["?"] * len(missing))
        found = {
            int(row["analysis_id"]): row
            for row in q(f"SELECT * FROM analysis WHERE analysis_id IN ({marks})", missing)
        }
        for aid in missing:
            row = found.get(aid) or {}
            _note_cache[aid] = _note_from_row(
                module,
                row,
                str(row.get("accession") or ""),
                str(row.get("contrast") or ""),
            )
    for point in points:
        aid = point.get("analysis_id")
        point["note"] = _note_cache.get(int(aid), "") if aid is not None else ""


@app.get("/api/meta/select")
def meta_select_gene(
    gene: str = Query(...),
    module: str = Query("Differential expression"),
    treatment: str = Query("Clinical"),
    contrast: str = Query("Sepsis vs control"),
    species: str = Query("All"),
    sample: str = Query("All"),
    route: str = Query("All"),
    time_bin: str = Query("All"),
    min_n: int = Query(3, ge=2, le=50),
) -> dict[str, Any]:
    symbol = gene_key(gene)
    resolved = resolve_meta_gene(symbol)
    try:
        payload = meta_filters.gene_forest(
            _meta_selection(module, treatment, contrast, species, sample, route, time_bin),
            symbol,
            q,
            min_n=min_n,
            resolved=resolved,
            fetch_np=fetch_np,
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(500, f"meta gene failed: {exc}") from exc
    _attach_study_notes(module, payload.get("points") or [])
    return payload


@app.get("/api/meta/run")
def meta_run(
    cohort: str = Query("clinical_sepsis_whole_blood"),
    min_n: int = Query(3, ge=2, le=32),
    sort: str = Query("fdr"),
    dir: str = Query("asc"),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    qstr: str | None = Query(None, alias="q"),
) -> dict[str, Any]:
    if cohort not in meta_analysis.COHORTS:
        raise HTTPException(404, "unknown cohort")
    try:
        payload = meta_analysis.run_cohort_meta(cohort, q, min_n=min_n)
    except Exception as exc:
        raise HTTPException(500, f"meta failed: {exc}") from exc
    genes = list(payload["genes"])
    if qstr and qstr.strip():
        token = qstr.strip().upper()
        genes = [
            g
            for g in genes
            if token in str(g.get("gene_key") or "").upper() or token in str(g.get("gene") or "").upper()
        ]
    allowed = {"gene", "gene_key", "logFC", "p_value", "fdr", "n_studies", "I2", "se"}
    key = sort if sort in allowed else "fdr"
    reverse = dir.lower() == "desc"
    if key in {"gene", "gene_key"}:
        genes.sort(key=lambda g: str(g.get(key) or "").upper(), reverse=reverse)
    else:
        genes.sort(
            key=lambda g: (
                g.get(key) is None,
                float(g[key]) if g.get(key) is not None else 0.0,
            ),
            reverse=reverse,
        )
    total = len(genes)
    page = genes[offset : offset + limit]
    top_up = sorted(
        [g for g in payload["genes"] if g.get("sig") and float(g.get("logFC") or 0) > 0],
        key=lambda g: float(g["logFC"]),
        reverse=True,
    )[:20]
    top_down = sorted(
        [g for g in payload["genes"] if g.get("sig") and float(g.get("logFC") or 0) < 0],
        key=lambda g: float(g["logFC"]),
    )[:20]
    return {
        "cohort": payload["cohort"],
        "studies": payload["studies"],
        "summary": payload["summary"],
        "volcano": _meta_volcano_points(payload["genes"]),
        "forest_up": top_up,
        "forest_down": top_down,
        "table": {
            "rows": page,
            "total": total,
            "limit": limit,
            "offset": offset,
            "sort": key,
            "dir": "desc" if reverse else "asc",
        },
    }


_ask_symbols: set[str] | None = None


def ask_symbols() -> set[str]:
    global _ask_symbols
    if _ask_symbols is not None:
        return _ask_symbols
    if _has_gene_search():
        rows = q("SELECT gene_key FROM gene_search")
    else:
        rows = q("SELECT DISTINCT gene_key FROM v_de")
    _ask_symbols = {str(row["gene_key"]) for row in rows if row.get("gene_key")}
    return _ask_symbols


_ask_index: list[dict[str, Any]] | None = None

SAMPLE_DETAILS = (
    "whole blood",
    "peritoneal macrophage",
    "pbmc",
    "neutrophil",
    "monocyte",
    "lung",
    "liver",
    "kidney",
    "spleen",
    "heart",
    "hippocampus",
    "brain",
    "bone marrow",
    "skeletal muscle",
    "plasma",
)

MODULE_WORDS = (
    ("prognosis", "Prognosis"),
    ("survival", "Prognosis"),
    ("time series", "Time series"),
    ("time-series", "Time series"),
    ("stimulus", "External stimulus"),
    ("stimuli", "External stimulus"),
    ("perturbation", "Genetic perturbation"),
    ("knockout", "Genetic perturbation"),
    ("differential", "Differential expression"),
)


def ask_dataset_index() -> list[dict[str, Any]]:
    global _ask_index
    if _ask_index is not None:
        return _ask_index
    _ask_index = q(
        """
        SELECT
          accession,
          module,
          any_value(species) AS species,
          any_value(sample_type) AS sample_type,
          any_value(sample_detail) AS sample_detail,
          count(*) AS n_analyses,
          string_agg(DISTINCT contrast, ' | ') AS contrasts,
          string_agg(DISTINCT COALESCE(case_group, ''), ' | ') AS cases
        FROM analysis
        GROUP BY accession, module
        ORDER BY accession, module
        """
    )
    return _ask_index


def ask_filters(question: str) -> dict[str, str]:
    text = ask_sql.fold(question)
    filters: dict[str, str] = {}
    human = bool(re.search(r"\bhuman\b", text))
    mouse = bool(re.search(r"\bmouse\b|\bmice\b", text))
    if human and not mouse:
        filters["species"] = "Human"
    elif mouse and not human:
        filters["species"] = "Mouse"
    for phrase in SAMPLE_DETAILS:
        if phrase in text:
            filters["sample_detail"] = phrase
            break
    if "sample_detail" not in filters:
        for phrase, label in (("blood", "Blood"), ("urine", "Urine"), ("tissue", "Tissue")):
            if re.search(rf"\b{phrase}\b", text):
                filters["sample_type"] = label
                break
    for word, module in MODULE_WORDS:
        if word in text:
            filters["module"] = module
            break
    if re.search(r"\bCLP\b", question or ""):
        filters["design"] = "CLP"
    elif re.search(r"\bLPS\b", question or ""):
        filters["design"] = "LPS"
    return filters


def _index_match(row: dict[str, Any], filters: dict[str, str]) -> bool:
    if filters.get("species") and str(row.get("species") or "") != filters["species"]:
        return False
    if filters.get("sample_type") and str(row.get("sample_type") or "") != filters["sample_type"]:
        return False
    if filters.get("sample_detail"):
        if filters["sample_detail"] not in str(row.get("sample_detail") or "").lower():
            return False
    if filters.get("module") and str(row.get("module") or "") != filters["module"]:
        return False
    if filters.get("design"):
        blob = f"{row.get('contrasts') or ''} {row.get('cases') or ''}".upper()
        if filters["design"] not in blob:
            return False
    return True


def _catalog_example(row: dict[str, Any]) -> dict[str, Any]:
    contrasts = [part.strip() for part in str(row.get("contrasts") or "").split("|") if part.strip()]
    return {
        "dataset": row.get("accession"),
        "module": row.get("module"),
        "species": row.get("species"),
        "sample_type": row.get("sample_type"),
        "sample_detail": row.get("sample_detail"),
        "n_analyses": row.get("n_analyses"),
        "contrasts": contrasts[:4],
    }


_DOSE_RE = re.compile(r"浓度|剂量|concentration|\bdose\b", re.IGNORECASE)
_AMOUNT_RE = re.compile(
    r"(\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)\s*"
    r"(ng/mL|ng/ml|µg/mL|µg/ml|μg/mL|μg/ml|ug/mL|ug/ml|mg/mL|mg/ml|mg/kg|µg/kg|μg/kg|ug/kg|ng/kg)",
    re.IGNORECASE,
)
_CONCENTRATION_UNIT = {
    "ng/ml": ("ng/mL", 1.0),
    "µg/ml": ("ng/mL", 1000.0),
    "μg/ml": ("ng/mL", 1000.0),
    "ug/ml": ("ng/mL", 1000.0),
    "mg/ml": ("ng/mL", 1_000_000.0),
}
_BODY_DOSE_UNIT = {
    "mg/kg": ("mg/kg", 1.0),
    "µg/kg": ("mg/kg", 0.001),
    "μg/kg": ("mg/kg", 0.001),
    "ug/kg": ("mg/kg", 0.001),
    "ng/kg": ("mg/kg", 1e-6),
}


def asks_about_dose(question: str) -> bool:
    return bool(_DOSE_RE.search(question or ""))


def _dose_agent(question: str) -> str:
    text = question or ""
    if re.search(r"脂多糖|\bLPS\b", text, re.IGNORECASE):
        return "LPS"
    if re.search(r"\bCLP\b|盲肠结扎", text, re.IGNORECASE):
        return "CLP"
    return ""


def _amount_text(value: float) -> str:
    if abs(value - round(value)) < 1e-9 and abs(value) < 1e7:
        return str(int(round(value)))
    return f"{value:g}"


def _amounts_near(note: str, agent: str) -> list[tuple[float, str]]:
    found: list[tuple[float, str]] = []
    seen: set[tuple[str, str]] = set()
    for match in re.finditer(re.escape(agent), note, flags=re.IGNORECASE):
        start = max(0, match.start() - 50)
        end = min(len(note), match.end() + 90)
        for raw_value, raw_unit in _AMOUNT_RE.findall(note[start:end]):
            key = (raw_value, raw_unit.lower())
            if key in seen:
                continue
            seen.add(key)
            found.append((float(raw_value), raw_unit))
    return found


def ask_dose_facts(question: str) -> dict[str, Any]:
    agent = _dose_agent(question) or "LPS"
    filters = ask_filters(question)
    rows = q(
        """
        SELECT module, accession, species, sample_type, sample_detail, model, note
        FROM analysis
        WHERE note ILIKE ?
          AND (
            note ILIKE '%ng/%' OR note ILIKE '%mg/kg%' OR note ILIKE '%mg/ml%'
            OR note ILIKE '%µg%' OR note ILIKE '%μg%' OR note ILIKE '%ug/%'
          )
        """,
        [f"%{agent}%"],
    )
    grouped: dict[str, list[dict[str, Any]]] = {}
    datasets: set[str] = set()
    for row in rows:
        if filters.get("species") and str(row.get("species") or "") != filters["species"]:
            continue
        if filters.get("sample_type") and str(row.get("sample_type") or "") != filters["sample_type"]:
            continue
        detail = str(row.get("sample_detail") or "")
        if filters.get("sample_detail") and filters["sample_detail"] not in detail.lower():
            continue
        note = str(row.get("note") or "")
        for value, unit in _amounts_near(note, agent):
            canonical = unit.lower().replace("μg/", "µg/")
            if canonical in _CONCENTRATION_UNIT:
                family, scale = _CONCENTRATION_UNIT[canonical]
                kind = "concentration"
            elif canonical in _BODY_DOSE_UNIT:
                family, scale = _BODY_DOSE_UNIT[canonical]
                kind = "body-weight dose"
            else:
                continue
            datasets.add(str(row.get("accession") or ""))
            grouped.setdefault(family, []).append(
                {
                    "kind": kind,
                    "stated": f"{_amount_text(value)} {unit}",
                    "comparable": value * scale,
                    "dataset": row.get("accession"),
                    "module": row.get("module"),
                    "species": row.get("species"),
                    "sample_detail": row.get("sample_detail"),
                    "note": note[:240],
                }
            )
    maxima = []
    for family, items in grouped.items():
        top = max(item["comparable"] for item in items)
        winners = []
        seen_datasets: set[str] = set()
        for item in items:
            if abs(item["comparable"] - top) >= 1e-9:
                continue
            dataset = str(item.get("dataset") or "")
            if dataset in seen_datasets:
                continue
            seen_datasets.add(dataset)
            winners.append(item)
        lead = winners[0]
        maxima.append(
            {
                "kind": lead["kind"],
                "unit": family,
                "maximum": _amount_text(top),
                "n_stated_amounts": len(items),
                "n_datasets": len({str(item.get("dataset") or "") for item in items}),
                "datasets": [
                    {
                        "dataset": item["dataset"],
                        "module": item["module"],
                        "species": item["species"],
                        "sample_detail": item["sample_detail"],
                        "stated": item["stated"],
                        "note": item["note"],
                    }
                    for item in winners[:5]
                ],
            }
        )
    maxima.sort(key=lambda item: 0 if item["kind"] == "concentration" else 1)
    return {
        "dose": {
            "agent": agent,
            "source": "analysis.note, the English sample description",
            "n_datasets_with_stated_amount": len(datasets),
            "maxima": maxima,
            "instruction": (
                "These amounts are copied from sample notes. "
                "A concentration uses ng/mL. A body-weight dose uses mg/kg. "
                "Report the concentration maximum first when the question asks for 浓度 or concentration. "
                "Notes that do not state an amount are excluded."
            ),
        }
    }


_ORGANISM_RE = re.compile(r"菌处理|处理菌|细菌|其他菌|什么菌|哪些菌|菌种")
_MICROBE_GROUPS = (
    ("E. coli", "bacterium", ("e. coli", "e.coli")),
    ("S. aureus", "bacterium", ("s. aureus", "s.aureus", "mrsa")),
    ("S. pneumoniae", "bacterium", ("s. pneumoniae", "s.pneumoniae", "pneumococcal")),
    ("S. suis", "bacterium", ("s. suis", "streptococcus")),
    ("V. vulnificus", "bacterium", ("v. vulnificus", "v.vulnificus")),
    ("Mixed bacteria", "bacterium", ("mixed bacteria",)),
    ("C. albicans", "fungus", ("c. albicans",)),
    ("A. fumigatus", "fungus", ("a. fumigatus",)),
    ("SAHC", "cecal bacterial challenge", ("sahc",)),
    ("Fecal peritonitis", "polymicrobial", ("fecal peritonitis",)),
    ("Cecal slurry", "polymicrobial", ("cecal slurry",)),
    ("CASP", "polymicrobial", ("casp",)),
)


def asks_about_organism(question: str) -> bool:
    return bool(_ORGANISM_RE.search(question or ""))


def ask_organism_facts(question: str) -> dict[str, Any]:
    del question
    rows = q(
        """
        SELECT DISTINCT accession,
               lower(coalesce(model, '')) AS model,
               lower(coalesce(case_group, '')) AS case_group
        FROM analysis
        """
    )
    grouped = {
        name: {"kind": kind, "datasets": []}
        for name, kind, _keys in _MICROBE_GROUPS
    }
    any_dataset: set[str] = set()
    for row in rows:
        blob = f"{row.get('model') or ''} {row.get('case_group') or ''}"
        accession = str(row.get("accession") or "")
        if not accession:
            continue
        for name, _kind, keys in _MICROBE_GROUPS:
            if any(key in blob for key in keys):
                found = grouped[name]["datasets"]
                if accession not in found:
                    found.append(accession)
                any_dataset.add(accession)
                break
    groups = []
    for name, _kind, _keys in _MICROBE_GROUPS:
        datasets = grouped[name]["datasets"]
        if not datasets:
            continue
        groups.append(
            {
                "name": name,
                "kind": grouped[name]["kind"],
                "n_datasets": len(datasets),
            }
        )
    return {
        "organisms": {
            "source": "analysis.model and analysis.case_group",
            "n_datasets": len(any_dataset),
            "groups": groups,
            "instruction": (
                "These microbial challenges are in the atlas. LPS is lipopolysaccharide, not a live bacterium, and is excluded. "
                "CLP is a surgical model and is excluded. "
                "Answer yes if any group is listed. Name the bacteria first, then fungi, then polymicrobial challenges. "
                "Give each name and its n_datasets. Do not name dataset accessions. "
                "Do not say the atlas has no bacterial treatment data."
            ),
        }
    }


_GENE_COUNT_RE = re.compile(r"多少|几个|how many", re.IGNORECASE)
_WHICH_DATASET_RE = re.compile(r"哪个数据集|哪一个数据集|数据集是哪|which dataset|what dataset", re.IGNORECASE)
_THIS_DATASET_RE = re.compile(r"这个数据集|该数据集|上述数据集|此数据集|这个数据|this dataset|that dataset", re.IGNORECASE)
_PERTURB_GENE_RE = re.compile(r"敲除|过表达|基因扰动|遗传扰动|knockout|overexpression")
_LITERATURE_RE = re.compile(r"文献|literature|研究现状", re.IGNORECASE)


def asks_gene_dataset_count(question: str) -> bool:
    return bool(_GENE_COUNT_RE.search(question or ""))


def asks_which_dataset(question: str) -> bool:
    return bool(_WHICH_DATASET_RE.search(question or ""))


def asks_about_literature(question: str) -> bool:
    return bool(_LITERATURE_RE.search(question or ""))


def ask_literature_facts(gene: str) -> dict[str, Any]:
    page = gene_page(gene)
    full = gene_ask.compact(page)
    facts = {
        key: full[key]
        for key in ("gene", "gene_key", "aliases", "literature_summary", "regulators", "drugs")
        if key in full
    }
    facts["literature_only"] = True
    facts["instruction"] = (
        "Answer only from the literature summary, regulators, and drugs. "
        "Do not mention datasets, logFC, FDR, or expression modules."
    )
    if "literature_summary" not in facts and "regulators" not in facts and "drugs" not in facts:
        facts["instruction"] = "The literature module has no records for this gene. Say that and do not use expression results."
    return facts


def asks_perturb_of_gene(question: str) -> bool:
    return bool(_PERTURB_GENE_RE.search(question or ""))


def ask_perturb_for_gene(gene: str, question: str) -> dict[str, Any]:
    del question
    counts = q(
        """
        SELECT count(DISTINCT dataset) AS n_datasets
        FROM v_de
        WHERE gene_key = ? AND module = 'Genetic perturbation' AND fdr < 0.05
        """,
        [gene],
    )[0]
    rows = gene_ask._num(
        q(
            """
            SELECT dataset, case_group, sample_detail, species, logFC, fdr
            FROM v_de
            WHERE gene_key = ? AND module = 'Genetic perturbation' AND fdr < 0.05
              AND case_group IS NOT NULL AND case_group <> ''
            ORDER BY abs(logFC) DESC
            LIMIT 12
            """,
            [gene],
        )
    )
    datasets = [
        str(row.get("dataset") or "")
        for row in q(
            """
            SELECT dataset
            FROM v_de
            WHERE gene_key = ? AND module = 'Genetic perturbation' AND fdr < 0.05
            GROUP BY dataset
            ORDER BY max(abs(logFC)) DESC
            """,
            [gene],
        )
        if row.get("dataset")
    ]
    named_datasets = {str(row.get("dataset") or "") for row in rows if row.get("dataset")}
    n_datasets = int(counts.get("n_datasets") or 0)
    return {
        "gene": gene,
        "gene_key": gene,
        "perturbation": {
            "module": "Genetic perturbation",
            "measured_gene": gene,
            "significance": "fdr < 0.05",
            "n_datasets": n_datasets,
            "n_datasets_with_perturbation_name": len(named_datasets),
            "n_datasets_without_perturbation_name": n_datasets - len(named_datasets),
            "perturbations": rows,
            "datasets": datasets,
            "instruction": (
                "case_group is the knockout or overexpression. "
                "The measured gene is stored under its official symbol. "
                "n_datasets is the total number of significant datasets, not an extra group. "
                "logFC is a log2 fold change. "
                "Name the perturbations that have a case_group, then say how many datasets lack a perturbation name."
            ),
        },
    }


def ask_gene_extreme_dataset(gene: str, question: str, history: list[dict[str, str]]) -> dict[str, Any]:
    prior = " ".join(str(turn.get("question") or "") for turn in history[-2:])
    filters = ask_filters(f"{prior} {question}")
    module = filters.get("module") or "Differential expression"
    species = filters.get("species") or ""
    clauses = ["gene_key = ?", "module = ?", "fdr < 0.05"]
    params: list[Any] = [gene, module]
    if species:
        clauses.append("species = ?")
        params.append(species)
    rows = q(
        f"""
        SELECT dataset, species, sample_detail, case_group, control_group, logFC, fdr
        FROM v_de
        WHERE {" AND ".join(clauses)}
        ORDER BY abs(logFC) DESC
        LIMIT 1
        """,
        params,
    )
    if not rows:
        return {
            "gene": gene,
            "gene_key": gene,
            "extreme": {"found": False, "module": module, "gene": gene},
        }
    row = gene_ask._num(rows[0])
    return {
        "gene": gene,
        "gene_key": gene,
        "extreme": {
            "found": True,
            "gene": gene,
            "module": module,
            "definition": "largest absolute logFC at FDR < 0.05",
            "dataset": row.get("dataset"),
            "species": row.get("species"),
            "sample_detail": row.get("sample_detail"),
            "case": row.get("case_group"),
            "control": row.get("control_group"),
            "logFC": row.get("logFC"),
            "fdr": row.get("fdr"),
            "instruction": "Answer for this gene only. Do not name any other gene.",
        },
    }


def ask_gene_dataset_counts(gene: str, question: str) -> dict[str, Any]:
    filters = ask_filters(question)
    module = filters.get("module") or "Differential expression"
    species = filters.get("species") or ""
    clauses = ["gene_key = ?", "module = ?"]
    params: list[Any] = [gene, module]
    if species:
        clauses.append("species = ?")
        params.append(species)
    where = " AND ".join(clauses)
    tested = q(
        f"SELECT count(DISTINCT dataset) AS n FROM v_de WHERE {where}",
        params,
    )[0]["n"]
    significant = q(
        f"""
        SELECT count(DISTINCT dataset) AS n_datasets,
               count(DISTINCT CASE WHEN logFC > 0 THEN dataset END) AS n_up,
               count(DISTINCT CASE WHEN logFC < 0 THEN dataset END) AS n_down
        FROM v_de
        WHERE {where} AND fdr < 0.05
        """,
        params,
    )[0]
    return {
        "gene": gene,
        "gene_key": gene,
        "gene_datasets": {
            "module": module,
            "species": species,
            "significance": "fdr < 0.05 in at least one comparison",
            "n_datasets_significant": significant.get("n_datasets") or 0,
            "n_datasets_up": significant.get("n_up") or 0,
            "n_datasets_down": significant.get("n_down") or 0,
            "n_datasets_tested": tested or 0,
            "instruction": (
                "n_datasets_significant is the number of datasets in which this gene is differentially expressed. "
                "n_datasets_tested only means the gene was measured. "
                "A dataset may be counted in both up and down when different comparisons disagree. "
                "Do not mention dataset accessions or say that they are missing."
            ),
        },
    }


def ask_catalog_facts(question: str, gene: str | None) -> dict[str, Any]:
    filters = ask_filters(question)
    rows = [row for row in ask_dataset_index() if _index_match(row, filters)]
    if gene:
        present = {
            (str(row.get("dataset") or ""), str(row.get("module") or ""))
            for row in q(
                """
                SELECT DISTINCT dataset, module FROM v_de WHERE gene_key = ?
                UNION
                SELECT DISTINCT dataset, module FROM v_or_hr WHERE gene_key = ?
                UNION
                SELECT DISTINCT dataset, 'Time series' AS module FROM v_ts_slope WHERE gene_key = ?
                """,
                [gene, gene, gene],
            )
        }
        rows = [row for row in rows if (str(row.get("accession") or ""), str(row.get("module") or "")) in present]
    accessions = []
    for row in rows:
        accession = str(row.get("accession") or "")
        if accession and accession not in accessions:
            accessions.append(accession)
    by_module: dict[str, int] = {}
    by_species: dict[str, int] = {}
    for row in rows:
        module = str(row.get("module") or "Unknown")
        species = str(row.get("species") or "Unknown")
        by_module[module] = by_module.get(module, 0) + 1
        by_species[species] = by_species.get(species, 0) + 1
    show_examples = bool(filters or gene)
    facts: dict[str, Any] = {
        "catalog": {
            "matched_dataset_count": len(accessions),
            "matched_dataset_module_rows": len(rows),
            "filters": filters,
            "by_module": by_module,
            "by_species": by_species,
            "examples": [_catalog_example(row) for row in rows[:12]] if show_examples else [],
        }
    }
    if gene:
        facts["gene_key"] = gene
    if not filters and not gene:
        all_accessions = {str(row.get("accession") or "") for row in ask_dataset_index() if row.get("accession")}
        facts["catalog"]["warehouse_dataset_count"] = len(all_accessions)
        facts["catalog"]["note"] = (
            "matched_dataset_module_rows counts a dataset once per module. "
            "warehouse_dataset_count is the number of distinct accessions. "
            "No example list is included for an unfiltered question."
        )
    elif len(rows) > 12:
        facts["catalog"]["note"] = (
            "matched_dataset_count is the full number of distinct accessions. "
            "examples contains 12 rows only so the answer can name a sample. "
            "The atlas has the rest; do not say the list is missing."
        )
    return facts


def _analysis_item(row: dict[str, Any]) -> dict[str, Any]:
    item: dict[str, Any] = {}
    for src, dest in (
        ("module", "module"),
        ("contrast", "contrast"),
        ("species", "species"),
        ("sample_type", "sample_type"),
        ("sample_detail", "sample_detail"),
        ("case_group", "case"),
        ("control_group", "control"),
        ("n_case", "n_case"),
        ("n_control", "n_control"),
        ("model", "model"),
        ("gpl", "platform"),
    ):
        value = row.get(src)
        if value not in (None, ""):
            if dest == "platform" and str(value).isdigit():
                value = f"GPL{value}"
            item[dest] = value
    note = str(row.get("note") or "").strip()
    if note and not _zh(note):
        item["note"] = note[:220]
    return item


def ask_dataset_facts(accession: str) -> dict[str, Any]:
    try:
        detail = dataset_detail(accession)
    except HTTPException:
        return {"dataset": accession, "found": False}
    analyses = [_analysis_item(row) for row in detail.get("analyses") or []]
    payload = {
        "dataset": accession,
        "found": True,
        "meta": detail.get("meta") or {},
        "n_analyses": len(analyses),
        "analyses": analyses[:18],
    }
    if len(analyses) > 18:
        payload["note"] = "analyses lists 18 of the contrasts stored for this dataset."
    return payload


def ask_gene_in_datasets(gene: str, accessions: list[str]) -> list[dict[str, Any]]:
    if not accessions:
        return []
    marks = ",".join("?" * len(accessions))
    rows = q(
        f"""
        SELECT dataset, module, contrast, species, sample_type, sample_detail,
               case_group, control_group, logFC, p_value, fdr
        FROM v_de
        WHERE gene_key = ? AND dataset IN ({marks})
        ORDER BY fdr NULLS LAST
        LIMIT 12
        """,
        [gene, *accessions],
    )
    prognosis = q(
        f"""
        SELECT dataset, module, contrast, species, sample_type, sample_detail,
               effect, ci_low, ci_high, p_value, fdr, result_kind
        FROM v_or_hr
        WHERE gene_key = ? AND dataset IN ({marks})
        ORDER BY p_value NULLS LAST
        LIMIT 6
        """,
        [gene, *accessions],
    )
    return gene_ask._num(rows + prognosis)


def ask_resolve(token: str) -> str | None:
    key = gene_ask.tokens(token)
    if not key:
        return None
    raw = key[0]
    symbol = raw.upper()
    if symbol in ask_symbols():
        return symbol
    official, aliases = _name_groups(symbol)
    for group in (official, aliases):
        present = _present_keys(group)
        if len(present) == 1:
            return present[0]
    return None


@app.post("/api/ask")
def ask_gene(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    question = str(payload.get("question") or "").strip()
    hinted = str(payload.get("gene") or "").strip()
    if not question:
        raise HTTPException(400, "Enter a question")
    if len(question) > 800:
        raise HTTPException(400, "Question is too long")
    history = ask_sql.clean_history(payload.get("history"))
    mentions = gene_ask.resolve_mentions(question, ask_resolve)
    accessions = gene_ask.mentioned_accessions(question)
    datasetish = gene_ask.asks_about_datasets(question)
    ranking = ask_sql.is_ranking(question)
    dose = asks_about_dose(question) and not ranking
    organism = asks_about_organism(question) and not ranking and not dose
    gene_count = bool(mentions) and asks_gene_dataset_count(question) and not ranking and not dose and not organism
    carried = ask_sql.prior_gene(history) if history and not mentions else ""
    which_dataset = bool(carried) and asks_which_dataset(question) and not dose and not organism
    perturb_gene = bool(mentions) and asks_perturb_of_gene(question) and not dose and not organism
    literature_q = asks_about_literature(question) and not dose and not organism
    referred = "" if accessions else ask_sql.prior_dataset(history)
    about_this_dataset = bool(referred) and bool(_THIS_DATASET_RE.search(question)) and not (
        ranking or dose or organism or which_dataset
    )
    module_query = ask_sql.is_module_query(question) and not accessions
    explain = bool(history) and ask_sql.is_explanation(question) and not (
        ranking or module_query or accessions or datasetish
    )
    use_hint = bool(hinted) and not mentions and not ranking and (
        not datasetish or bool(re.search(r"\b(this gene|the gene|its)\b", question, flags=re.IGNORECASE))
    )
    chosen = mentions[0] if mentions else (hinted if use_hint else "")
    focus = "gene"
    facts: dict[str, Any] = {}
    direct: dict[str, Any] | None = None
    if explain:
        focus = history[-1].get("focus") or "query"
        chosen = history[-1].get("gene") or ""
        direct = ask_sql.explain_prior(question, history)
    elif dose:
        focus = "catalog"
        facts = ask_dose_facts(question)
    elif organism:
        focus = "catalog"
        facts = ask_organism_facts(question)
    elif literature_q and (mentions or carried or (hinted and use_hint)):
        focus = "literature"
        chosen = mentions[0] if mentions else (carried or hinted)
        facts = ask_literature_facts(resolve_gene_key(chosen))
        chosen = str(facts.get("gene") or chosen)
    elif literature_q:
        focus = "literature"
        chosen = ""
        direct = {
            "answer": (
                "文献检索按一个基因进行。请在问题里写基因名，例如：CD147在文献里的研究现状是什么？"
                if re.search(r"[\u4e00-\u9fff]", question)
                else "Literature evidence is searched one gene at a time. Include a gene symbol, for example: What does the literature report for TNF?"
            ),
            "datasets": [],
            "model": "local",
            "cached": False,
        }
    elif gene_count:
        focus = "gene"
        facts = ask_gene_dataset_counts(resolve_gene_key(chosen), question)
    elif perturb_gene:
        focus = "gene"
        chosen = mentions[0]
        facts = ask_perturb_for_gene(resolve_gene_key(chosen), question)
    elif which_dataset:
        focus = "gene"
        chosen = carried
        facts = ask_gene_extreme_dataset(resolve_gene_key(carried), question, history)
    elif about_this_dataset:
        focus = "dataset"
        chosen = ""
        facts = {
            "datasets": [ask_dataset_facts(referred)],
            "instruction": (
                "Describe this dataset's species, sample, platform, model, and comparisons. "
                "Do not answer with the catalog size. Do not copy logFC or FDR from the previous turn."
            ),
        }
    elif ranking or module_query or not (accessions or datasetish or chosen):
        focus = "gene" if carried else "query"
        chosen = carried
        try:
            direct = ask_sql.answer(question, q, history, carried)
        except ask_sql.Rejected as exc:
            raise HTTPException(400, str(exc)) from exc
    elif accessions:
        focus = "dataset"
        facts = {"datasets": [ask_dataset_facts(accession) for accession in accessions]}
        if chosen:
            page_gene = resolve_gene_key(chosen)
            facts["gene_key"] = page_gene
            facts["gene_in_datasets"] = ask_gene_in_datasets(page_gene, accessions)
    elif datasetish:
        focus = "catalog"
        facts = ask_catalog_facts(question, resolve_gene_key(chosen) if chosen else None)
    else:
        page = gene_page(chosen)
        facts = gene_ask.compact(page)
        chosen = str(page.get("gene") or chosen)
    try:
        result = direct if direct is not None else gene_ask.complete(question, facts, ask_sql.prior_text(history))
    except gene_ask.ConfigError as exc:
        raise HTTPException(503, str(exc)) from exc
    except gene_ask.ModelError as exc:
        raise HTTPException(502, str(exc)) from exc
    result["focus"] = focus
    result["gene"] = chosen
    result["gene_key"] = str(facts.get("gene_key") or "")
    if focus == "gene" and not result["gene_key"]:
        result["gene_key"] = chosen
    result["question"] = question
    result["also_mentioned"] = [gene for gene in mentions if gene != result["gene_key"]]
    if focus == "literature":
        result["datasets"] = []
    return result


@app.get("/api/meta/gene")
def meta_gene(
    gene: str = Query(...),
    cohort: str = Query("clinical_sepsis_whole_blood"),
    min_n: int = Query(3, ge=2, le=32),
) -> dict[str, Any]:
    if cohort not in meta_analysis.COHORTS:
        raise HTTPException(404, "unknown cohort")
    try:
        return meta_analysis.gene_forest(cohort, gene, q, min_n=min_n)
    except Exception as exc:
        raise HTTPException(500, f"meta gene failed: {exc}") from exc
