"""Sepsis PubMed text-mining tables (tm_edge, tm_text) in DuckDB."""

from __future__ import annotations

import glob
import hashlib
import json
import os
import re
import sqlite3
import threading
import unicodedata
from typing import Any

import duckdb

NOT_GENE = {
    "LPS",
    "PATHWAY",
    "SIGNALING",
    "SEPSIS",
    "INFLAMMATION",
    "NA",
    "NONE",
    "EC",
    "ECS",
    "MONOCYTES",
    "MACROPHAGES",
    "LUNG",
    "BLOOD",
    "WNT",
    "NFKBPATHWAY",
}

_lock = threading.Lock()
_con: duckdb.DuckDBPyConnection | None = None
_stats: dict[str, Any] = {"ready": False, "n_edges": 0, "n_texts": 0, "n_genes": 0}


def tm_key(symbol: str) -> str:
    s = unicodedata.normalize("NFKD", symbol or "")
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = s.replace("κ", "K").replace("Κ", "K").replace("µ", "U").replace("μ", "U")
    s = s.replace("β", "B").replace("Β", "B").replace("γ", "G").replace("Γ", "G")
    s = re.sub(r"[αβγδεζηθιλμνξοπρστυφχψωΑΒΓΔΕΖΗΘΙΛΜΝΞΟΠΡΣΤΥΦΧΨΩ]", "", s)
    s = re.sub(r"[^A-Za-z0-9]", "", s).upper()
    return s.replace("KAPPA", "K")


def is_gene_token(disp: str, key: str) -> bool:
    if not key or len(key) < 2 or len(key) > 18:
        return False
    if key in NOT_GENE:
        return False
    raw = disp or ""
    if " " in raw or "/" in raw:
        return False
    return True


def _latest(tm_dir: str, pattern: str) -> str | None:
    hits = sorted(glob.glob(os.path.join(tm_dir, pattern)))
    return hits[-1] if hits else None


def _sql_path(path: str) -> str:
    return path.replace("'", "''")


def _install_macros(con: duckdb.DuckDBPyConnection) -> None:
    not_gene_sql = ", ".join(f"'{x}'" for x in sorted(NOT_GENE))
    con.execute("DROP MACRO IF EXISTS tm_key")
    con.execute("DROP MACRO IF EXISTS is_gene_token")
    con.execute(
        """
        CREATE MACRO tm_key(s) AS (
          replace(
            upper(
              regexp_replace(
                regexp_replace(
                  replace(replace(replace(replace(COALESCE(CAST(s AS VARCHAR), ''), 'κ', 'K'), 'Κ', 'K'), 'µ', 'U'), 'μ', 'U'),
                  '[αβγδεζηθιλμνξοπρστυφχψωΑΒΓΔΕΖΗΘΙΛΜΝΞΟΠΡΣΤΥΦΧΨΩ]',
                  ''
                ),
                '[^A-Za-z0-9]',
                ''
              )
            ),
            'KAPPA',
            'K'
          )
        )
        """
    )
    con.execute(
        f"""
        CREATE MACRO is_gene_token(disp, key) AS (
          key IS NOT NULL AND CAST(key AS VARCHAR) <> ''
          AND length(CAST(key AS VARCHAR)) BETWEEN 2 AND 18
          AND CAST(key AS VARCHAR) NOT IN ({not_gene_sql})
          AND NOT contains(COALESCE(CAST(disp AS VARCHAR), ''), ' ')
          AND NOT contains(COALESCE(CAST(disp AS VARCHAR), ''), '/')
        )
        """
    )


def _drop_macros(con: duckdb.DuckDBPyConnection) -> None:
    con.execute("DROP MACRO IF EXISTS tm_key")
    con.execute("DROP MACRO IF EXISTS is_gene_token")


def _read_stats(con: duckdb.DuckDBPyConnection, extra: dict[str, Any] | None = None) -> dict[str, Any]:
    try:
        n_edges = con.execute("SELECT count(*) FROM tm_edge").fetchone()[0]
        n_texts = con.execute("SELECT count(*) FROM tm_text").fetchone()[0]
        n_genes = con.execute("SELECT count(DISTINCT gene_key) FROM tm_text").fetchone()[0]
    except Exception:
        out = {"ready": False, "n_edges": 0, "n_texts": 0, "n_genes": 0}
        if extra:
            out.update(extra)
        return out
    out = {
        "ready": True,
        "n_edges": int(n_edges),
        "n_texts": int(n_texts),
        "n_genes": int(n_genes),
    }
    if extra:
        out.update(extra)
    return out


def ingest(con: duckdb.DuckDBPyConnection, tm_dir: str) -> dict[str, Any]:
    """Materialize tm_edge / tm_text on the given DuckDB connection."""
    global _stats
    gg_path = _latest(tm_dir, "All_Extract_GeneGene-*.csv")
    gd_path = _latest(tm_dir, "All_Extract_GeneDisease-*.csv")
    llm_path = _latest(tm_dir, "LLM_Structured-*.csv")
    drug_path = _latest(tm_dir, "All_Extract_GeneDrug-*.csv")
    extra = {"dir": tm_dir}
    if not gg_path:
        _stats = {"ready": False, "n_edges": 0, "n_texts": 0, "n_genes": 0, **extra}
        return _stats

    con.execute("DROP TABLE IF EXISTS tm_text")
    con.execute("DROP TABLE IF EXISTS tm_edge")
    _install_macros(con)
    con.execute(
        f"""
        CREATE TABLE tm_edge AS
        SELECT
          CAST(PubmedID AS VARCHAR) AS pubmed_id,
          Main_gene AS main_gene,
          tm_key(Main_gene) AS main_key,
          Source AS source,
          tm_key(Source) AS source_key,
          is_gene_token(COALESCE(Source, ''), tm_key(Source)) AS source_is_gene,
          Target AS target,
          tm_key(Target) AS target_key,
          is_gene_token(COALESCE(Target, ''), tm_key(Target)) AS target_is_gene,
          Relation AS relation,
          Axis AS axis,
          Expression_in_sepsis AS expression,
          Role_in_sepsis AS role,
          TRY_CAST(Confidence AS DOUBLE) AS confidence,
          Sentence AS sentence
        FROM read_csv_auto('{_sql_path(gg_path)}', header=true, ignore_errors=true)
        """
    )

    parts = [
        """
        SELECT pubmed_id, main_gene AS gene, main_key AS gene_key,
               'regulation' AS kind, relation, role,
               NULL AS tissues, axis AS pathways, NULL AS species,
               confidence, sentence
        FROM tm_edge
        UNION ALL
        SELECT pubmed_id, source, source_key, 'regulation', relation, role, NULL, axis, NULL, confidence, sentence
        FROM tm_edge
        WHERE source_key IS NOT NULL AND source_key <> '' AND source_key <> main_key
        UNION ALL
        SELECT pubmed_id, target, target_key, 'regulation', relation, role, NULL, axis, NULL, confidence, sentence
        FROM tm_edge
        WHERE target_key IS NOT NULL AND target_key <> '' AND target_key <> main_key AND target_key <> source_key
        """
    ]
    if gd_path:
        parts.append(
            f"""
            SELECT CAST(PubmedID AS VARCHAR), Gene, tm_key(Gene), 'sentence', NULL,
                   Role_in_sepsis, Tissues, Pathways, Species,
                   TRY_CAST(Confidence AS DOUBLE), Sentence
            FROM read_csv_auto('{_sql_path(gd_path)}', header=true, ignore_errors=true)
            """
        )
    if llm_path:
        parts.append(
            f"""
            SELECT CAST(PubmedID AS VARCHAR), Gene, tm_key(Gene), 'sentence', Direction,
                   Direction_of, Tissues, Pathways, Species,
                   TRY_CAST(Confidence AS DOUBLE), Sentence
            FROM read_csv_auto('{_sql_path(llm_path)}', header=true, ignore_errors=true)
            """
        )
    if drug_path:
        parts.append(
            f"""
            SELECT CAST(PubmedID AS VARCHAR), Gene, tm_key(Gene), 'sentence', Relation,
                   Role_in_sepsis, NULL, NULL, NULL,
                   TRY_CAST(Confidence AS DOUBLE), Sentence
            FROM read_csv_auto('{_sql_path(drug_path)}', header=true, ignore_errors=true)
            """
        )
    union_sql = " UNION ALL ".join(parts)
    con.execute(
        f"""
        CREATE TABLE tm_text AS
        SELECT pubmed_id, gene, gene_key, kind, relation, role, tissues, pathways, species, confidence, sentence
        FROM (
            {union_sql}
        ) t
        WHERE gene_key IS NOT NULL AND gene_key <> '' AND sentence IS NOT NULL AND sentence <> ''
          AND is_gene_token(COALESCE(gene, ''), gene_key)
        QUALIFY row_number() OVER (
            PARTITION BY pubmed_id, gene_key, sentence
            ORDER BY confidence DESC NULLS LAST
        ) = 1
        """
    )
    con.execute("CREATE INDEX idx_tm_edge_src ON tm_edge(source_key)")
    con.execute("CREATE INDEX idx_tm_edge_tgt ON tm_edge(target_key)")
    con.execute("CREATE INDEX idx_tm_text_g ON tm_text(gene_key)")
    _drop_macros(con)
    _stats = _read_stats(con, extra)
    return _stats


def bind(con: duckdb.DuckDBPyConnection, lock: threading.Lock | None = None) -> dict[str, Any]:
    """Use an already-open warehouse connection (read-only is fine)."""
    global _con, _lock, _stats
    _con = con
    if lock is not None:
        _lock = lock
    with _lock:
        _stats = _read_stats(con)
    return dict(_stats)


RELATIONS_TSV = os.path.normpath(
    os.path.join(
        os.path.dirname(__file__),
        "..",
        "..",
        "..",
        "TextMining",
        "pubtator3_sepsis",
        "extract",
        "verify_gt09",
        "relations_supported.tsv",
    )
)


def ingest_relations(con: duckdb.DuckDBPyConnection, path: str | None = None) -> dict[str, Any]:
    """Rebuild text-mining tables from the supported PubTator relations."""
    global _stats
    src = path or RELATIONS_TSV
    if not os.path.exists(src):
        raise FileNotFoundError(src)
    _install_macros(con)
    for name in ("tm_record", "tm_text", "tm_edge", "tm_drug", "tm_context"):
        con.execute(f"DROP TABLE IF EXISTS {name}")
    file_sql = _sql_path(src)
    con.execute(
        f"""
        CREATE TABLE tm_record AS
        WITH raw AS (
          SELECT
            CAST(pmid AS VARCHAR) AS pubmed_id,
            TRY_CAST(year AS INTEGER) AS year,
            NULLIF(journal, '') AS journal,
            term,
            source,
            tm_key(source) AS source_key,
            NULLIF(source_species, '') AS source_species,
            NULLIF(relation, '') AS relation,
            target,
            tm_key(target) AS target_key_raw,
            NULLIF(target_species, '') AS target_species,
            NULLIF(tissue, '') AS tissue,
            NULLIF(system, '') AS system,
            TRY_CAST(confidence AS DOUBLE) AS confidence,
            COALESCE(NULLIF(evidence, ''), NULLIF(support, '')) AS evidence
          FROM read_csv(
            '{file_sql}',
            delim = '\\t',
            header = true,
            quote = '',
            strict_mode = false
          )
          WHERE TRY_CAST(confidence AS DOUBLE) > 0.9
        )
        SELECT
          pubmed_id, year, journal, term,
          source, source_key, source_species,
          relation, target,
          CASE
            WHEN term = 'Gene-Gene' AND is_gene_token(target, target_key_raw) THEN target_key_raw
            WHEN term = 'Gene-Drug' AND target_key_raw IS NOT NULL AND target_key_raw <> '' THEN target_key_raw
            ELSE NULL
          END AS target_key,
          target_species, tissue, system, confidence, evidence
        FROM raw
        WHERE is_gene_token(source, source_key)
          AND evidence IS NOT NULL AND evidence <> ''
          AND term IN ('Gene-Gene', 'Gene-Drug', 'Gene-Expression', 'Gene-Effect', 'Gene-Pathway')
          AND (term <> 'Gene-Gene' OR (is_gene_token(target, target_key_raw) AND target_key_raw <> source_key))
          AND (term <> 'Gene-Drug' OR (target_key_raw IS NOT NULL AND target_key_raw <> ''))
        QUALIFY row_number() OVER (
          PARTITION BY pubmed_id, term, source_key, relation, lower(COALESCE(target, '')), evidence
          ORDER BY confidence DESC
        ) = 1
        """
    )
    con.execute(
        """
        CREATE TABLE tm_edge AS
        SELECT
          pubmed_id,
          source AS main_gene,
          source_key AS main_key,
          source,
          source_key,
          TRUE AS source_is_gene,
          target,
          target_key,
          TRUE AS target_is_gene,
          relation,
          NULL::VARCHAR AS axis,
          NULL::VARCHAR AS expression,
          NULL::VARCHAR AS role,
          confidence,
          evidence AS sentence
        FROM tm_record
        WHERE term = 'Gene-Gene'
        """
    )
    con.execute(
        """
        CREATE TABLE tm_drug AS
        SELECT
          pubmed_id,
          target AS drug,
          target_key AS drug_key,
          source AS gene,
          source_key AS gene_key,
          relation,
          'drug_to_gene' AS direction,
          confidence,
          evidence
        FROM tm_record
        WHERE term = 'Gene-Drug'
        """
    )
    con.execute(
        """
        CREATE TABLE tm_context AS
        SELECT
          pubmed_id,
          source AS gene,
          source_key AS gene_key,
          CASE WHEN term = 'Gene-Expression' THEN relation ELSE NULL END AS expression_direction,
          COALESCE(tissue, CASE WHEN term = 'Gene-Expression' THEN target ELSE NULL END) AS tissue,
          CASE WHEN term = 'Gene-Effect' THEN relation ELSE NULL END AS effect,
          CASE WHEN term = 'Gene-Effect' THEN target ELSE NULL END AS effect_of,
          CASE WHEN term = 'Gene-Pathway' THEN target ELSE NULL END AS pathway,
          source_species AS species,
          confidence,
          evidence
        FROM tm_record
        WHERE term IN ('Gene-Expression', 'Gene-Effect', 'Gene-Pathway')
        """
    )
    con.execute(
        """
        CREATE TABLE tm_text AS
        SELECT pubmed_id, gene, gene_key, kind, relation, role, tissues, pathways, species, confidence, sentence
        FROM (
          SELECT
            pubmed_id,
            source AS gene,
            source_key AS gene_key,
            term AS kind,
            relation,
            system AS role,
            tissue AS tissues,
            CASE WHEN term = 'Gene-Pathway' THEN target ELSE NULL END AS pathways,
            source_species AS species,
            confidence,
            evidence AS sentence
          FROM tm_record
          UNION ALL
          SELECT
            pubmed_id,
            target,
            target_key,
            term,
            relation,
            system,
            tissue,
            NULL,
            target_species,
            confidence,
            evidence
          FROM tm_record
          WHERE term = 'Gene-Gene'
        ) t
        QUALIFY row_number() OVER (
          PARTITION BY pubmed_id, gene_key, sentence
          ORDER BY confidence DESC NULLS LAST
        ) = 1
        """
    )
    con.execute("CREATE INDEX idx_tm_record_src ON tm_record(source_key)")
    con.execute("CREATE INDEX idx_tm_record_tgt ON tm_record(target_key)")
    con.execute("CREATE INDEX idx_tm_record_term ON tm_record(term)")
    con.execute("CREATE INDEX idx_tm_edge_src ON tm_edge(source_key)")
    con.execute("CREATE INDEX idx_tm_edge_tgt ON tm_edge(target_key)")
    con.execute("CREATE INDEX idx_tm_text_g ON tm_text(gene_key)")
    con.execute("CREATE INDEX idx_tm_drug_g ON tm_drug(gene_key)")
    con.execute("CREATE INDEX idx_tm_context_g ON tm_context(gene_key)")
    _drop_macros(con)
    counts = {
        term: int(n)
        for term, n in con.execute("SELECT term, count(*) FROM tm_record GROUP BY 1").fetchall()
    }
    _stats = _read_stats(con, {"path": src, "confidence_min": 0.9, "terms": counts, "n_records": sum(counts.values())})
    return _stats


def load(tm_dir: str) -> dict[str, Any]:
    """In-memory ingest, used only for isolated tests."""
    global _con
    con = duckdb.connect(":memory:")
    ingest(con, tm_dir)
    _con = con
    return dict(_stats)


def stats() -> dict[str, Any]:
    return dict(_stats)


def present_keys(keys: list[str]) -> set[str]:
    if not keys or _con is None or not _stats.get("ready"):
        return set()
    marks = ",".join("?" * len(keys))
    rows = _q(
        f"SELECT DISTINCT gene_key FROM tm_text WHERE gene_key IN ({marks})",
        keys,
    )
    return {str(r["gene_key"]) for r in rows if r.get("gene_key")}


def has_gene(key: str) -> bool:
    if not key or _con is None or not _stats.get("ready"):
        return False
    return bool(_q("SELECT 1 AS n FROM tm_text WHERE gene_key = ? LIMIT 1", [key]))


def prefix_keys(like: str, limit: int) -> list[str]:
    if not like or _con is None or not _stats.get("ready"):
        return []
    rows = _q(
        """
        SELECT DISTINCT gene_key
        FROM tm_text
        WHERE gene_key LIKE ? ESCAPE '\\'
        ORDER BY length(gene_key), gene_key
        LIMIT ?
        """,
        [like, limit],
    )
    return [str(r["gene_key"]) for r in rows if r.get("gene_key")]


def paper_counts(keys: list[str]) -> dict[str, int]:
    if not keys or _con is None or not _stats.get("ready"):
        return {}
    marks = ",".join("?" * len(keys))
    rows = _q(
        f"""
        SELECT gene_key, count(DISTINCT pubmed_id) AS n
        FROM tm_text
        WHERE gene_key IN ({marks})
          AND pubmed_id IS NOT NULL
          AND pubmed_id <> ''
        GROUP BY 1
        """,
        keys,
    )
    return {str(r["gene_key"]): int(r["n"] or 0) for r in rows}


_SUMMARY_PATH = os.path.normpath(
    os.path.join(os.path.dirname(__file__), "..", "..", "data", "tm_gene_summary.json")
)
_SUMMARY_SQLITE = os.path.normpath(
    os.path.join(os.path.dirname(__file__), "..", "..", "data", "gene_summary.sqlite")
)
_summary_mtime = -1.0
_summaries: dict[str, str] = {}


def _gene_summary(gene_key: str) -> str:
    if gene_key and os.path.exists(_SUMMARY_SQLITE):
        try:
            con = sqlite3.connect(f"file:{_SUMMARY_SQLITE}?mode=ro", uri=True)
            row = con.execute("SELECT text FROM summary WHERE gene_key = ?", [gene_key]).fetchone()
            con.close()
            if row and row[0]:
                return str(row[0])
        except sqlite3.Error:
            pass
    global _summary_mtime, _summaries
    try:
        mtime = os.path.getmtime(_SUMMARY_PATH)
    except OSError:
        return ""
    if mtime != _summary_mtime:
        try:
            with open(_SUMMARY_PATH, encoding="utf-8") as handle:
                raw = json.load(handle)
            _summaries = {str(k): str(v) for k, v in raw.items() if v}
            _summary_mtime = mtime
        except (OSError, json.JSONDecodeError):
            return ""
    return _summaries.get(gene_key, "")


def _q(sql: str, params: list[Any] | None = None) -> list[dict[str, Any]]:
    if _con is None:
        return []
    with _lock:
        cur = _con.execute(sql, params or [])
        cols = [d[0] for d in cur.description]
        out = []
        for rec in cur.fetchall():
            row = {}
            for c, v in zip(cols, rec):
                if isinstance(v, float) and v == v:
                    row[c] = float(v)
                else:
                    row[c] = v
            out.append(row)
        return out


def _effect_kind(rel: str) -> str:
    r = (rel or "").lower()
    if "up" in r or "activ" in r or "promot" in r:
        return "up"
    if "down" in r or "inhibit" in r or "repress" in r or "suppres" in r:
        return "down"
    return "other"


def _new_link(source: str, source_key: str, target: str, target_key: str, rel: str) -> dict[str, Any]:
    return {
        "source": source,
        "source_key": source_key,
        "target": target,
        "target_key": target_key,
        "relation": rel or "regulates",
        "n": 0,
        "confidence": 0.0,
        "_pmids": set(),
        "_anon": 0,
        "_rel_n": {},
    }


def _add_link(slot: dict[str, Any], rel: str, pmid: Any, confidence: Any) -> None:
    rel = rel or "regulates"
    if pmid:
        slot["_pmids"].add(str(pmid))
    else:
        slot["_anon"] += 1
    slot["n"] = len(slot["_pmids"]) + slot["_anon"]
    slot["_rel_n"][rel] = slot["_rel_n"].get(rel, 0) + 1
    conf = confidence or 0
    if conf > slot["confidence"]:
        slot["confidence"] = conf


def _finish_link(slot: dict[str, Any]) -> dict[str, Any]:
    counts = slot.pop("_rel_n")
    slot.pop("_pmids")
    slot.pop("_anon")
    if counts:
        slot["relation"] = max(counts, key=counts.get)
    return slot


def _filled(value: Any) -> str:
    text = str(value or "").strip()
    if text.lower() in {"", "na", "none", "n/a", "null"}:
        return ""
    return text


def context_row_id(term: str, pmid: str, source: str, relation: str, target: str, quote: str) -> str:
    raw = "|".join([term, pmid or "", source or "", relation or "", target or "", quote or ""])
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


_CONTEXT_EVIDENCE = os.path.normpath(
    os.path.join(os.path.dirname(__file__), "..", "..", "data", "context_evidence.json")
)
_context_ev_mtime = -1.0
_context_ev: dict[str, str] = {}


def _context_sentence(row_id: str, quote: str) -> str:
    global _context_ev_mtime, _context_ev
    try:
        mtime = os.path.getmtime(_CONTEXT_EVIDENCE)
    except OSError:
        return quote
    if mtime != _context_ev_mtime:
        try:
            with open(_CONTEXT_EVIDENCE, encoding="utf-8") as handle:
                raw = json.load(handle)
            _context_ev = {str(k): str(v) for k, v in raw.items() if v}
            _context_ev_mtime = mtime
        except (OSError, json.JSONDecodeError):
            return quote
    return _context_ev.get(row_id) or quote


def context_facts(row: dict[str, Any]) -> list[dict[str, Any]]:
    """Gene–pathway and gene–effect rows from one context record."""
    gene = _filled(row.get("gene"))
    if not gene:
        return []
    pmid = str(row.get("pubmed_id") or "")
    quote = _filled(row.get("evidence"))
    confidence = row.get("confidence")
    direction = _filled(row.get("expression_direction"))
    out = []
    pathway = _filled(row.get("pathway"))
    if pathway:
        relation = direction or "associated"
        out.append(
            {
                "id": context_row_id("Gene-Pathway", pmid, gene, relation, pathway, quote),
                "pubmed_id": pmid,
                "source": gene,
                "relation": relation,
                "target": pathway,
                "term": "Gene-Pathway",
                "confidence": confidence,
                "quote": quote,
            }
        )
    effect = _filled(row.get("effect"))
    effect_of = _filled(row.get("effect_of"))
    tissue = _filled(row.get("tissue"))
    if effect or effect_of:
        relation = effect or direction or "associated"
        target = effect_of or tissue
        if target:
            out.append(
                {
                    "id": context_row_id("Gene-effect", pmid, gene, relation, target, quote),
                    "pubmed_id": pmid,
                    "source": gene,
                    "relation": relation,
                    "target": target,
                    "term": "Gene-effect",
                    "confidence": confidence,
                    "quote": quote,
                }
            )
    return out


def _mining_records(interactions: list[dict[str, Any]], drugs: list[dict[str, Any]], contexts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    records = []
    for row in interactions:
        records.append(
            {
                "pubmed_id": row.get("pubmed_id"),
                "source": row.get("source") or "",
                "relation": row.get("relation") or "",
                "target": row.get("target") or "",
                "term": "Gene-Gene",
                "confidence": row.get("confidence"),
                "evidence": row.get("evidence") or "",
            }
        )
    for row in drugs:
        to_gene = (row.get("direction") or "") != "gene_to_drug_response"
        drug = row.get("drug") or ""
        gene = row.get("gene") or ""
        source, target = (drug, gene) if to_gene else (gene, drug)
        records.append(
            {
                "pubmed_id": row.get("pubmed_id"),
                "source": source,
                "relation": row.get("relation") or "",
                "target": target,
                "term": "Gene-Drug",
                "confidence": row.get("confidence"),
                "evidence": row.get("evidence") or "",
            }
        )
    for row in contexts:
        for fact in context_facts(row):
            records.append(
                {
                    "pubmed_id": fact["pubmed_id"],
                    "source": fact["source"],
                    "relation": fact["relation"],
                    "target": fact["target"],
                    "term": fact["term"],
                    "confidence": fact["confidence"],
                    "evidence": _context_sentence(fact["id"], fact["quote"]),
                }
            )
    records.sort(key=lambda item: (-(item.get("confidence") or 0), str(item.get("pubmed_id") or ""), item.get("term") or ""))
    return records


def query_gene(symbol: str, max_nodes: int = 22) -> dict[str, Any]:
    g = tm_key(symbol)
    if not g:
        return {"gene": symbol, "gene_key": "", "nodes": [], "edges": [], "texts": [], "n_texts": 0, "n_edges": 0}
    if _con is None or not _stats.get("ready"):
        return {
            "gene": symbol,
            "gene_key": g,
            "nodes": [],
            "edges": [],
            "texts": [],
            "n_texts": 0,
            "n_edges": 0,
            "error": "text-mining tables are not loaded",
        }

    raw_edges = _q(
        """
        SELECT pubmed_id, main_gene, source, source_key, target, target_key,
               relation, axis, expression, role, confidence, sentence
        FROM tm_edge
        WHERE (source_key = ? AND target_is_gene)
           OR (target_key = ? AND source_is_gene)
        """,
        [g, g],
    )

    pair: dict[tuple[str, str, str], dict[str, Any]] = {}
    for e in raw_edges:
        sk, tk = e["source_key"], e["target_key"]
        if not sk or not tk or sk == tk:
            continue
        rel = e.get("relation") or "regulates"
        key = (sk, tk, _effect_kind(rel))
        slot = pair.setdefault(key, _new_link(e["source"], sk, e["target"], tk, rel))
        _add_link(slot, rel, e.get("pubmed_id"), e.get("confidence"))

    ranked = sorted((_finish_link(x) for x in pair.values()), key=lambda x: (x["n"], x["confidence"]), reverse=True)

    partners: dict[str, dict[str, Any]] = {}
    for e in ranked:
        other = e["target_key"] if e["source_key"] == g else e["source_key"]
        label = e["target"] if e["source_key"] == g else e["source"]
        if other == g:
            continue
        slot = partners.setdefault(other, {"id": other, "label": label, "n": 0})
        slot["n"] += e["n"]
    top_ids = [
        p["id"] for p in sorted(partners.values(), key=lambda x: x["n"], reverse=True)[: max(1, max_nodes - 1)]
    ]
    keep = set(top_ids)
    keep.add(g)
    edges = [e for e in ranked if e["source_key"] in keep and e["target_key"] in keep][:80]

    display = symbol.strip() or g
    for e in edges:
        if e["source_key"] == g:
            display = e["source"]
        elif e["target_key"] == g:
            display = e["target"]

    nodes = [{"id": g, "label": display, "query": True, "n": sum(e["n"] for e in edges)}]
    for k in top_ids:
        if k == g:
            continue
        nodes.append({"id": k, "label": partners[k]["label"], "query": False, "n": partners[k]["n"]})

    texts = _q(
        """
        SELECT pubmed_id, gene, kind, relation, role, tissues, pathways, species,
               confidence, sentence
        FROM tm_text
        WHERE gene_key = ?
        ORDER BY confidence DESC NULLS LAST, pubmed_id
        """,
        [g],
    )
    interactions = _q(
        """
        SELECT pubmed_id, source, target, relation, confidence, sentence AS evidence
        FROM tm_edge
        WHERE (source_key = ? AND target_is_gene)
           OR (target_key = ? AND source_is_gene)
        ORDER BY confidence DESC NULLS LAST, pubmed_id
        """,
        [g, g],
    )
    drug_rows = _q(
        """
        SELECT pubmed_id, drug, drug_key, gene, relation, direction, confidence, evidence
        FROM tm_drug
        WHERE gene_key = ?
        ORDER BY confidence DESC NULLS LAST, pubmed_id
        """,
        [g],
    )
    drug_edges, drug_nodes = _drug_graph(g, display, drug_rows)
    contexts = _q(
        """
        SELECT pubmed_id, gene, expression_direction, tissue, effect, effect_of,
               pathway, species, confidence, evidence
        FROM tm_context
        WHERE gene_key = ?
        ORDER BY confidence DESC NULLS LAST, pubmed_id
        """,
        [g],
    )
    records = _relation_records(g)
    if records is None:
        records = _mining_records(interactions, drug_rows, contexts)
    return {
        "gene": display,
        "gene_key": g,
        "n_edges": len(raw_edges),
        "n_texts": len(texts),
        "n_partners": len(nodes) - 1,
        "nodes": nodes,
        "edges": edges,
        "interactions": interactions,
        "n_drugs": len(drug_rows),
        "drugs": drug_rows,
        "drug_nodes": drug_nodes,
        "drug_edges": drug_edges,
        "n_context": len(contexts),
        "contexts": contexts,
        "n_records": len(records),
        "records": records,
        "texts": texts,
        "summary": _gene_summary(g) or _relation_summary(display, records),
    }


def _relation_records(gene_key: str) -> list[dict[str, Any]] | None:
    try:
        present = _q(
            """
            SELECT 1 AS n
            FROM information_schema.tables
            WHERE table_name = 'tm_record'
            LIMIT 1
            """
        )
    except Exception:
        return None
    if not present:
        return None
    return _q(
        """
        SELECT pubmed_id, source, relation, target, term, confidence, evidence,
               tissue, system, source_species AS species
        FROM tm_record
        WHERE source_key = ?
           OR (term = 'Gene-Gene' AND target_key = ?)
        ORDER BY confidence DESC NULLS LAST, pubmed_id, term
        """,
        [gene_key, gene_key],
    )


def _relation_summary(display: str, records: list[dict[str, Any]]) -> str:
    if not records:
        return ""
    papers = {str(row.get("pubmed_id")) for row in records if row.get("pubmed_id")}
    labels = (
        ("Gene-Gene", "gene-gene"),
        ("Gene-Drug", "gene-drug"),
        ("Gene-Expression", "gene-expression"),
        ("Gene-Effect", "gene-effect"),
        ("Gene-Pathway", "gene-pathway"),
    )
    counts: dict[str, int] = {}
    for row in records:
        term = str(row.get("term") or "")
        counts[term] = counts.get(term, 0) + 1
    parts = [f"{counts[key]} {label}" for key, label in labels if counts.get(key)]
    paper_noun = "paper" if len(papers) == 1 else "papers"
    relation_noun = "relation" if len(records) == 1 else "relations"
    sentence = (
        f"{display} appears in {len(papers)} PubMed {paper_noun} and {len(records)} {relation_noun} "
        "with confidence above 0.9"
    )
    if parts:
        sentence += f": {', '.join(parts)}"
    return sentence + "."


def _drug_graph(gene_key: str, display: str, rows: list[dict[str, Any]], max_nodes: int = 22) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    if not rows:
        return [], []
    pair: dict[tuple[str, str, str], dict[str, Any]] = {}
    weight: dict[str, dict[str, Any]] = {}
    for row in rows:
        drug_key = row.get("drug_key") or ""
        drug = row.get("drug") or drug_key
        if not drug_key or drug_key == gene_key:
            continue
        rel = row.get("relation") or "other"
        to_gene = (row.get("direction") or "") != "gene_to_drug_response"
        source_key, target_key = (drug_key, gene_key) if to_gene else (gene_key, drug_key)
        source, target = (drug, display) if to_gene else (display, drug)
        key = (source_key, target_key, _effect_kind(rel))
        slot = pair.setdefault(key, _new_link(source, source_key, target, target_key, rel))
        _add_link(slot, rel, row.get("pubmed_id"), row.get("confidence"))
        info = weight.setdefault(drug_key, {"id": drug_key, "label": drug, "n": 0, "_pmids": set()})
        if row.get("pubmed_id"):
            info["_pmids"].add(str(row["pubmed_id"]))
        info["n"] = len(info["_pmids"]) or info["n"] + 1
        if len(drug) < len(info["label"]):
            info["label"] = drug
    for info in weight.values():
        info.pop("_pmids", None)
    pair = {key: _finish_link(slot) for key, slot in pair.items()}
    ranked = sorted(weight.values(), key=lambda x: x["n"], reverse=True)[: max(1, max_nodes - 1)]
    keep = {item["id"] for item in ranked}
    edges = [e for e in pair.values() if e["source_key"] in keep or e["target_key"] in keep]
    edges = [e for e in edges if e["source_key"] in keep | {gene_key} and e["target_key"] in keep | {gene_key}]
    edges = sorted(edges, key=lambda e: (e["n"], e["confidence"]), reverse=True)[:80]
    nodes = [{"id": gene_key, "label": display, "query": True, "n": sum(e["n"] for e in edges)}]
    for item in ranked:
        nodes.append({"id": item["id"], "label": item["label"], "query": False, "n": item["n"]})
    return edges, nodes


def ingest_update(con: duckdb.DuckDBPyConnection, update_dir: str) -> dict[str, Any]:
    """Replace text-mining tables with the 2026-10-16 gene, drug, and context extracts."""
    import csv

    global _stats
    gg_path = os.path.join(update_dir, "gene_gene.csv")
    drug_path = os.path.join(update_dir, "gene_drug.csv")
    ctx_path = os.path.join(update_dir, "gene_context.csv")
    for path in (gg_path, drug_path, ctx_path):
        if not os.path.exists(path):
            raise FileNotFoundError(path)

    def keep(name: str) -> str | None:
        key = tm_key(name)
        if not key or len(key) < 2 or len(key) > 32 or key in NOT_GENE:
            return None
        # A spaced phrase is a gene only when every word is a symbol fragment.
        # "NF-κB p65" stays; "neuronal injury" and "PI3K-Akt signaling" do not.
        words = re.findall(r"[A-Za-z0-9κΚβΒγΓαΑ]+", name)
        if " " in name and any(len(w) > 4 and w.isalpha() and w.lower() == w for w in words):
            return None
        return key

    def num(value: str) -> float | None:
        try:
            return float(value)
        except (TypeError, ValueError):
            return None

    edges: list[tuple] = []
    drugs: list[tuple] = []
    contexts: list[tuple] = []
    texts: dict[tuple[str, str, str], tuple] = {}

    def add_text(row: tuple) -> None:
        pubmed_id, gene, gene_key, kind, relation, role, tissues, pathways, species, confidence, sentence = row
        if not sentence:
            return
        key = (pubmed_id or "", gene_key, sentence)
        prev = texts.get(key)
        if prev is None or (confidence or -1) > (prev[9] or -1):
            texts[key] = row

    with open(gg_path, newline="", encoding="utf-8", errors="replace") as handle:
        for rec in csv.DictReader(handle):
            source = (rec.get("source_gene") or "").strip()
            target = (rec.get("target_gene") or "").strip()
            sk, tk = keep(source), keep(target)
            if not sk or not tk or sk == tk:
                continue
            sentence = (rec.get("evidence") or "").strip()
            conf = num(rec.get("confidence") or "")
            relation = (rec.get("relation") or "").strip()
            pathway = (rec.get("pathway") or "").strip()
            pubmed_id = (rec.get("pubmed_id") or "").strip()
            edges.append((pubmed_id, source, sk, True, target, tk, True, relation, pathway, None, None, conf, sentence))
            add_text((pubmed_id, source, sk, "gene_gene", relation, None, None, pathway, None, conf, sentence))
            add_text((pubmed_id, target, tk, "gene_gene", relation, None, None, pathway, None, conf, sentence))

    with open(drug_path, newline="", encoding="utf-8", errors="replace") as handle:
        for rec in csv.DictReader(handle):
            gene = (rec.get("gene") or "").strip()
            drug = (rec.get("drug") or "").strip()
            gk, dk = keep(gene), tm_key(drug)
            if not gk or not dk:
                continue
            sentence = (rec.get("evidence") or "").strip()
            conf = num(rec.get("confidence") or "")
            relation = (rec.get("relation") or "").strip()
            direction = (rec.get("direction") or "").strip()
            pubmed_id = (rec.get("pubmed_id") or "").strip()
            drugs.append((pubmed_id, drug, dk, gene, gk, relation, direction, conf, sentence))
            add_text((pubmed_id, gene, gk, "gene_drug", relation, direction, None, None, None, conf, sentence))

    with open(ctx_path, newline="", encoding="utf-8", errors="replace") as handle:
        for rec in csv.DictReader(handle):
            gene = (rec.get("gene") or "").strip()
            gk = keep(gene)
            if not gk:
                continue
            sentence = (rec.get("evidence") or "").strip()
            conf = num(rec.get("confidence") or "")
            expression = (rec.get("expression_direction") or "").strip()
            tissue = (rec.get("tissue") or "").strip()
            effect = (rec.get("effect") or "").strip()
            effect_of = (rec.get("effect_of") or "").strip()
            pathway = (rec.get("pathway") or "").strip()
            species = (rec.get("species") or "").strip()
            pubmed_id = (rec.get("pubmed_id") or "").strip()
            contexts.append((pubmed_id, gene, gk, expression, tissue, effect, effect_of, pathway, species, conf, sentence))
            add_text((pubmed_id, gene, gk, "gene_context", effect, expression, tissue, pathway, species, conf, sentence))

    con.execute("DROP TABLE IF EXISTS tm_text")
    con.execute("DROP TABLE IF EXISTS tm_edge")
    con.execute("DROP TABLE IF EXISTS tm_drug")
    con.execute("DROP TABLE IF EXISTS tm_context")
    con.execute(
        """
        CREATE TABLE tm_edge (
          pubmed_id VARCHAR, main_gene VARCHAR, main_key VARCHAR,
          source VARCHAR, source_key VARCHAR, source_is_gene BOOLEAN,
          target VARCHAR, target_key VARCHAR, target_is_gene BOOLEAN,
          relation VARCHAR, axis VARCHAR, expression VARCHAR, role VARCHAR,
          confidence DOUBLE, sentence VARCHAR
        )
        """
    )
    con.execute(
        """
        CREATE TABLE tm_drug (
          pubmed_id VARCHAR, drug VARCHAR, drug_key VARCHAR,
          gene VARCHAR, gene_key VARCHAR, relation VARCHAR, direction VARCHAR,
          confidence DOUBLE, evidence VARCHAR
        )
        """
    )
    con.execute(
        """
        CREATE TABLE tm_context (
          pubmed_id VARCHAR, gene VARCHAR, gene_key VARCHAR,
          expression_direction VARCHAR, tissue VARCHAR, effect VARCHAR, effect_of VARCHAR,
          pathway VARCHAR, species VARCHAR, confidence DOUBLE, evidence VARCHAR
        )
        """
    )
    con.execute(
        """
        CREATE TABLE tm_text (
          pubmed_id VARCHAR, gene VARCHAR, gene_key VARCHAR, kind VARCHAR,
          relation VARCHAR, role VARCHAR, tissues VARCHAR, pathways VARCHAR,
          species VARCHAR, confidence DOUBLE, sentence VARCHAR
        )
        """
    )
    edge_sql = """
      INSERT INTO tm_edge
      SELECT ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
    """
    # main_gene/main_key are filled from source so older readers still see a gene name
    edge_rows = [(e[0], e[1], e[2], e[1], e[2], e[3], e[4], e[5], e[6], e[7], e[8], e[9], e[10], e[11], e[12]) for e in edges]
    con.executemany(edge_sql, edge_rows)
    con.executemany(
        "INSERT INTO tm_drug SELECT ?, ?, ?, ?, ?, ?, ?, ?, ?",
        drugs,
    )
    con.executemany(
        "INSERT INTO tm_context SELECT ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?",
        contexts,
    )
    con.executemany(
        "INSERT INTO tm_text SELECT ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?",
        list(texts.values()),
    )
    con.execute("CREATE INDEX idx_tm_edge_src ON tm_edge(source_key)")
    con.execute("CREATE INDEX idx_tm_edge_tgt ON tm_edge(target_key)")
    con.execute("CREATE INDEX idx_tm_text_g ON tm_text(gene_key)")
    con.execute("CREATE INDEX idx_tm_drug_g ON tm_drug(gene_key)")
    con.execute("CREATE INDEX idx_tm_context_g ON tm_context(gene_key)")
    _stats = _read_stats(con, {"dir": update_dir, "n_drug": len(drugs), "n_context": len(contexts)})
    return _stats
