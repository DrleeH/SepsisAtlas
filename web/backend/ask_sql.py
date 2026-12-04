"""Turn a custom question into one checked SELECT, then narrate the rows.

The model may read the module map and four views: v_de, v_or_hr, v_ts_slope,
and analysis. The database connection stays read-only, and the statement is
wrapped with a row limit.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Callable

import gene_ask

RANK_RE = re.compile(
    r"哪些基因|哪个基因|差异最大|变化最大|上调最|下调最|差异表达最大|效应最大|"
    r"which genes|top genes|largest|most upregulated|most downregulated|change most",
    re.IGNORECASE,
)
MODULE_RE = re.compile(
    r"外部刺激|遗传扰动|基因扰动|敲除|过表达|预后|时间序列|"
    r"external stimulus|genetic perturbation|knockout|overexpression|prognosis|"
    r"time series|time-series",
    re.IGNORECASE,
)
ALLOWED_TABLES = {"v_de", "v_or_hr", "v_ts_slope", "analysis"}
MAP_PATH = Path(__file__).resolve().parents[2] / "data" / "ask_module_map.json"
FORBIDDEN_RE = re.compile(
    r"\b(insert|update|delete|drop|alter|create|attach|copy|pragma|install|export|"
    r"import|call|execute|grant|revoke|truncate|replace|merge|read_csv|read_parquet|"
    r"read_json|parquet_scan|sqlite_scan|postgres_scan|iceberg_scan)\b|\bglob\s*\(",
    re.IGNORECASE,
)
FOLD = (
    ("人全血", " human whole blood "),
    ("人类", " human "),
    ("小鼠", " mouse "),
    ("老鼠", " mouse "),
    ("全血", " whole blood "),
    ("脾脏", " spleen "),
    ("肝脏", " liver "),
    ("肾脏", " kidney "),
    ("肺脏", " lung "),
    ("肺部", " lung "),
    ("肺", " lung "),
    ("心脏", " heart "),
    ("海马", " hippocampus "),
    ("骨髓", " bone marrow "),
    ("中性粒细胞", " neutrophil "),
    ("单核细胞", " monocyte "),
    ("尿液", " urine "),
    ("大脑", " brain "),
    ("脑组织", " brain "),
    ("差异表达", " differential "),
    ("外部刺激", " external stimulus "),
    ("遗传扰动", " genetic perturbation "),
    ("基因扰动", " genetic perturbation "),
    ("时间序列", " time series "),
    ("敲除", " knockout "),
    ("过表达", " overexpression "),
    ("预后", " prognosis "),
    ("地塞米松", " dexamethasone "),
    ("脂多糖", " LPS "),
    ("上调", " upregulated "),
    ("下调", " downregulated "),
    ("哪些基因", " which genes "),
    ("最大", " largest "),
)

SQL_SYSTEM = (
    "You write one DuckDB SELECT for Sepsis Atlas. "
    'Return JSON only: {"sql":"SELECT ..."}. '
    "Read only v_de, v_or_hr, v_ts_slope, or analysis. "
    "Do not use WITH, SELECT *, or more than one statement. "
    "Always include WHERE. Use LIMIT 15 unless the question asks for a count. "
    "Choose the module and table from MODULE MAP. "
    "v_de columns: gene, dataset, module, species, sample_type, sample_detail, "
    "case_group, control_group, logFC, fdr, p_value, n_case, n_control, contrast. "
    "v_or_hr columns: gene, dataset, module, species, sample_type, sample_detail, "
    "case_group, control_group, result_kind, effect, ci_low, ci_high, p_value, fdr. "
    "v_ts_slope columns: gene, dataset, species, sample_type, sample_detail, "
    "mean_slope, slope_p, slope_fdr, n_patients. "
    "analysis columns: accession, module, species, sample_type, sample_detail, "
    "case_group, control_group, model. analysis has no gene or logFC. "
    "For a v_de gene ranking, GROUP BY gene and use arg_max(column, abs(logFC)), "
    "then ORDER BY max(abs(logFC)) DESC. "
    "Upregulated means logFC > 0 ordered by max(logFC) DESC. "
    "Downregulated means logFC < 0 ordered by min(logFC) ASC. "
    "If the question does not name a module, use Differential expression. "
    "If PRIOR TURNS include a SQL statement, this question changes that statement. "
    "Keep its table, module, grouping, and filters, and change only the tissue, species, "
    "condition, gene, or module named in the new question. "
    "If REQUIRED GENE is set, the WHERE clause must filter that gene. Do not rank other genes."
)

NARRATE_SYSTEM = (
    "You answer from rows returned by a read-only Sepsis Atlas query. "
    "Use only ROWS. Do not invent genes, datasets, or numbers. "
    "If the question is Chinese, answer in Chinese. Otherwise answer in English. "
    "Give the result in one or two short sentences and no title. "
    "State the count, gene, dataset, comparison, and number the question asks for. "
    "For a count, state the number and what was counted. "
    "For logFC rows, name the gene, dataset, comparison, logFC, and FDR. "
    "For prognosis rows, name the gene, dataset, and effect, and call it an odds ratio "
    "when result_kind is OR or a hazard ratio when result_kind is HR. "
    "For slope rows, name the gene, dataset, and mean_slope. "
    "Do not describe the SQL, the module, the filters, which conditions were not limited, "
    "or that the number comes from the current rows. "
    "Do not use markdown, asterisks, or a title. "
    "Do not give medical advice."
)

EXAMPLES: list[tuple[str, str]] = [
    (
        "在脾脏的样本当中，哪些基因差异表达最大？",
        """
        SELECT gene,
               arg_max(dataset, abs(logFC)) AS dataset,
               arg_max(species, abs(logFC)) AS species,
               arg_max(sample_detail, abs(logFC)) AS sample_detail,
               arg_max(case_group, abs(logFC)) AS case_group,
               arg_max(control_group, abs(logFC)) AS control_group,
               arg_max(logFC, abs(logFC)) AS logFC,
               arg_max(fdr, abs(logFC)) AS fdr
        FROM v_de
        WHERE module = 'Differential expression' AND fdr < 0.05
          AND sample_detail ILIKE '%Spleen%'
        GROUP BY gene
        ORDER BY max(abs(logFC)) DESC
        LIMIT 15
        """,
    ),
    (
        "Which genes change most in spleen?",
        """
        SELECT gene,
               arg_max(dataset, abs(logFC)) AS dataset,
               arg_max(species, abs(logFC)) AS species,
               arg_max(case_group, abs(logFC)) AS case_group,
               arg_max(control_group, abs(logFC)) AS control_group,
               arg_max(logFC, abs(logFC)) AS logFC,
               arg_max(fdr, abs(logFC)) AS fdr
        FROM v_de
        WHERE module = 'Differential expression' AND fdr < 0.05
          AND sample_detail ILIKE '%Spleen%'
        GROUP BY gene
        ORDER BY max(abs(logFC)) DESC
        LIMIT 15
        """,
    ),
    (
        "Which genes are most upregulated in human whole blood?",
        """
        SELECT gene,
               arg_max(dataset, logFC) AS dataset,
               arg_max(sample_detail, logFC) AS sample_detail,
               arg_max(case_group, logFC) AS case_group,
               arg_max(control_group, logFC) AS control_group,
               max(logFC) AS logFC,
               arg_max(fdr, logFC) AS fdr
        FROM v_de
        WHERE module = 'Differential expression' AND fdr < 0.05 AND logFC > 0
          AND species = 'Human' AND sample_detail ILIKE '%Whole blood%'
        GROUP BY gene
        ORDER BY logFC DESC
        LIMIT 15
        """,
    ),
    (
        "小鼠肺里下调最明显的基因有哪些？",
        """
        SELECT gene,
               arg_max(dataset, -logFC) AS dataset,
               arg_max(case_group, -logFC) AS case_group,
               arg_max(control_group, -logFC) AS control_group,
               min(logFC) AS logFC,
               arg_max(fdr, -logFC) AS fdr
        FROM v_de
        WHERE module = 'Differential expression' AND fdr < 0.05 AND logFC < 0
          AND species = 'Mouse' AND sample_detail ILIKE '%Lung%'
        GROUP BY gene
        ORDER BY logFC ASC
        LIMIT 15
        """,
    ),
    (
        "Which genes change most in the liver?",
        """
        SELECT gene,
               arg_max(dataset, abs(logFC)) AS dataset,
               arg_max(species, abs(logFC)) AS species,
               arg_max(logFC, abs(logFC)) AS logFC,
               arg_max(fdr, abs(logFC)) AS fdr
        FROM v_de
        WHERE module = 'Differential expression' AND fdr < 0.05
          AND sample_detail ILIKE '%Liver%'
        GROUP BY gene
        ORDER BY max(abs(logFC)) DESC
        LIMIT 15
        """,
    ),
    (
        "肾脏里差异表达最大的基因",
        """
        SELECT gene,
               arg_max(dataset, abs(logFC)) AS dataset,
               arg_max(species, abs(logFC)) AS species,
               arg_max(logFC, abs(logFC)) AS logFC,
               arg_max(fdr, abs(logFC)) AS fdr
        FROM v_de
        WHERE module = 'Differential expression' AND fdr < 0.05
          AND sample_detail ILIKE '%Kidney%'
        GROUP BY gene
        ORDER BY max(abs(logFC)) DESC
        LIMIT 15
        """,
    ),
    (
        "Top differentially expressed genes in the heart",
        """
        SELECT gene,
               arg_max(dataset, abs(logFC)) AS dataset,
               arg_max(species, abs(logFC)) AS species,
               arg_max(logFC, abs(logFC)) AS logFC,
               arg_max(fdr, abs(logFC)) AS fdr
        FROM v_de
        WHERE module = 'Differential expression' AND fdr < 0.05
          AND sample_detail ILIKE '%Heart%'
        GROUP BY gene
        ORDER BY max(abs(logFC)) DESC
        LIMIT 15
        """,
    ),
    (
        "PBMC里上调最大的基因",
        """
        SELECT gene,
               arg_max(dataset, logFC) AS dataset,
               arg_max(species, logFC) AS species,
               max(logFC) AS logFC,
               arg_max(fdr, logFC) AS fdr
        FROM v_de
        WHERE module = 'Differential expression' AND fdr < 0.05 AND logFC > 0
          AND sample_detail ILIKE '%PBMC%'
        GROUP BY gene
        ORDER BY logFC DESC
        LIMIT 15
        """,
    ),
    (
        "How many significant genes are in spleen differential expression?",
        """
        SELECT count(DISTINCT gene) AS n_genes,
               count(*) AS n_rows,
               count(DISTINCT dataset) AS n_datasets
        FROM v_de
        WHERE module = 'Differential expression' AND fdr < 0.05
          AND sample_detail ILIKE '%Spleen%'
        """,
    ),
    (
        "脾脏的显著差异表达来自哪些数据集？",
        """
        SELECT dataset,
               any_value(species) AS species,
               count(DISTINCT gene) AS n_genes,
               max(abs(logFC)) AS max_abs_logfc
        FROM v_de
        WHERE module = 'Differential expression' AND fdr < 0.05
          AND sample_detail ILIKE '%Spleen%'
        GROUP BY dataset
        ORDER BY max_abs_logfc DESC
        LIMIT 15
        """,
    ),
    (
        "Which genes are most downregulated in human PBMC?",
        """
        SELECT gene,
               arg_max(dataset, -logFC) AS dataset,
               min(logFC) AS logFC,
               arg_max(fdr, -logFC) AS fdr
        FROM v_de
        WHERE module = 'Differential expression' AND fdr < 0.05 AND logFC < 0
          AND species = 'Human' AND sample_detail ILIKE '%PBMC%'
        GROUP BY gene
        ORDER BY logFC ASC
        LIMIT 15
        """,
    ),
    (
        "中性粒细胞里上调最明显的基因",
        """
        SELECT gene,
               arg_max(dataset, logFC) AS dataset,
               arg_max(species, logFC) AS species,
               max(logFC) AS logFC,
               arg_max(fdr, logFC) AS fdr
        FROM v_de
        WHERE module = 'Differential expression' AND fdr < 0.05 AND logFC > 0
          AND sample_detail ILIKE '%Neutrophil%'
        GROUP BY gene
        ORDER BY logFC DESC
        LIMIT 15
        """,
    ),
    (
        "Top genes in bone marrow",
        """
        SELECT gene,
               arg_max(dataset, abs(logFC)) AS dataset,
               arg_max(species, abs(logFC)) AS species,
               arg_max(logFC, abs(logFC)) AS logFC,
               arg_max(fdr, abs(logFC)) AS fdr
        FROM v_de
        WHERE module = 'Differential expression' AND fdr < 0.05
          AND sample_detail ILIKE '%Bone marrow%'
        GROUP BY gene
        ORDER BY max(abs(logFC)) DESC
        LIMIT 15
        """,
    ),
    (
        "大脑里差异表达最大的基因有哪些？",
        """
        SELECT gene,
               arg_max(dataset, abs(logFC)) AS dataset,
               arg_max(species, abs(logFC)) AS species,
               arg_max(logFC, abs(logFC)) AS logFC,
               arg_max(fdr, abs(logFC)) AS fdr
        FROM v_de
        WHERE module = 'Differential expression' AND fdr < 0.05
          AND sample_detail ILIKE '%Brain%'
        GROUP BY gene
        ORDER BY max(abs(logFC)) DESC
        LIMIT 15
        """,
    ),
    (
        "Which genes change most in urine?",
        """
        SELECT gene,
               arg_max(dataset, abs(logFC)) AS dataset,
               arg_max(species, abs(logFC)) AS species,
               arg_max(logFC, abs(logFC)) AS logFC,
               arg_max(fdr, abs(logFC)) AS fdr
        FROM v_de
        WHERE module = 'Differential expression' AND fdr < 0.05
          AND (sample_detail ILIKE '%Urine%' OR sample_type = 'Urine')
        GROUP BY gene
        ORDER BY max(abs(logFC)) DESC
        LIMIT 15
        """,
    ),
    (
        "Mouse kidney genes with the largest absolute logFC",
        """
        SELECT gene,
               arg_max(dataset, abs(logFC)) AS dataset,
               arg_max(logFC, abs(logFC)) AS logFC,
               arg_max(fdr, abs(logFC)) AS fdr
        FROM v_de
        WHERE module = 'Differential expression' AND fdr < 0.05
          AND species = 'Mouse' AND sample_detail ILIKE '%Kidney%'
        GROUP BY gene
        ORDER BY max(abs(logFC)) DESC
        LIMIT 15
        """,
    ),
    (
        "海马里哪些基因差异最大",
        """
        SELECT gene,
               arg_max(dataset, abs(logFC)) AS dataset,
               arg_max(species, abs(logFC)) AS species,
               arg_max(logFC, abs(logFC)) AS logFC,
               arg_max(fdr, abs(logFC)) AS fdr
        FROM v_de
        WHERE module = 'Differential expression' AND fdr < 0.05
          AND sample_detail ILIKE '%Hippocampus%'
        GROUP BY gene
        ORDER BY max(abs(logFC)) DESC
        LIMIT 15
        """,
    ),
    (
        "人全血里上调最强的基因",
        """
        SELECT gene,
               arg_max(dataset, logFC) AS dataset,
               arg_max(case_group, logFC) AS case_group,
               arg_max(control_group, logFC) AS control_group,
               max(logFC) AS logFC,
               arg_max(fdr, logFC) AS fdr
        FROM v_de
        WHERE module = 'Differential expression' AND fdr < 0.05 AND logFC > 0
          AND species = 'Human' AND sample_detail ILIKE '%Whole blood%'
        GROUP BY gene
        ORDER BY logFC DESC
        LIMIT 15
        """,
    ),
    (
        "Which datasets show the largest logFC changes in the lung?",
        """
        SELECT dataset,
               any_value(species) AS species,
               count(DISTINCT gene) AS n_genes,
               max(abs(logFC)) AS max_abs_logfc
        FROM v_de
        WHERE module = 'Differential expression' AND fdr < 0.05
          AND sample_detail ILIKE '%Lung%'
        GROUP BY dataset
        ORDER BY max_abs_logfc DESC
        LIMIT 15
        """,
    ),
    (
        "脾脏样本里有多少个显著差异基因",
        """
        SELECT count(DISTINCT gene) AS n_genes,
               count(DISTINCT dataset) AS n_datasets
        FROM v_de
        WHERE module = 'Differential expression' AND fdr < 0.05
          AND sample_detail ILIKE '%Spleen%'
        """,
    ),
    (
        "地塞米松处理的肺里，哪些基因变化最大？",
        """
        SELECT gene,
               arg_max(dataset, abs(logFC)) AS dataset,
               arg_max(case_group, abs(logFC)) AS case_group,
               arg_max(control_group, abs(logFC)) AS control_group,
               arg_max(sample_detail, abs(logFC)) AS sample_detail,
               arg_max(logFC, abs(logFC)) AS logFC,
               arg_max(fdr, abs(logFC)) AS fdr
        FROM v_de
        WHERE module = 'External stimulus' AND fdr < 0.05
          AND sample_detail ILIKE '%Lung%'
          AND case_group ILIKE '%Dexamethasone%'
        GROUP BY gene
        ORDER BY max(abs(logFC)) DESC
        LIMIT 15
        """,
    ),
    (
        "肝脏敲除后哪些基因变化最大？",
        """
        SELECT gene,
               arg_max(dataset, abs(logFC)) AS dataset,
               arg_max(case_group, abs(logFC)) AS case_group,
               arg_max(control_group, abs(logFC)) AS control_group,
               arg_max(logFC, abs(logFC)) AS logFC,
               arg_max(fdr, abs(logFC)) AS fdr
        FROM v_de
        WHERE module = 'Genetic perturbation' AND fdr < 0.05
          AND sample_detail ILIKE '%Liver%'
          AND case_group ILIKE '%knockout%'
        GROUP BY gene
        ORDER BY max(abs(logFC)) DESC
        LIMIT 15
        """,
    ),
    (
        "全血预后里哪些基因和死亡最相关？",
        """
        SELECT gene, dataset, result_kind, effect, p_value, fdr,
               sample_detail, case_group, control_group
        FROM v_or_hr
        WHERE module = 'Prognosis' AND p_value < 0.05
          AND sample_detail ILIKE '%Whole blood%'
        ORDER BY p_value ASC
        LIMIT 15
        """,
    ),
    (
        "脾脏时间序列里哪些基因变化最大？",
        """
        SELECT gene,
               arg_max(dataset, abs(logFC)) AS dataset,
               arg_max(contrast, abs(logFC)) AS contrast,
               arg_max(logFC, abs(logFC)) AS logFC,
               arg_max(fdr, abs(logFC)) AS fdr
        FROM v_de
        WHERE module = 'Time series' AND contrast = 'TimeTrend' AND fdr < 0.05
          AND dataset IN ('GSE140637', 'GSE23767', 'GSE224127')
        GROUP BY gene
        ORDER BY max(abs(logFC)) DESC
        LIMIT 15
        """,
    ),
    (
        "外部刺激模块里肺有多少个数据集？",
        """
        SELECT count(DISTINCT accession) AS n_datasets
        FROM analysis
        WHERE module = 'External stimulus'
          AND sample_detail ILIKE '%Lung%'
        """,
    ),
]


class Rejected(Exception):
    pass


def is_ranking(question: str) -> bool:
    return bool(RANK_RE.search(question or ""))


def is_module_query(question: str) -> bool:
    return bool(MODULE_RE.search(question or ""))


EXPLAIN_RE = re.compile(
    r"什么意思|解释一下|怎么理解|详细说|再解释|explain|what does that mean",
    re.IGNORECASE,
)


def is_explanation(question: str) -> bool:
    return bool(EXPLAIN_RE.search(question or ""))


def prior_gene(history: list[dict[str, str]] | None) -> str:
    for turn in reversed(history or []):
        gene = str(turn.get("gene") or "").strip()
        if gene:
            return gene
    return ""


def prior_dataset(history: list[dict[str, str]] | None) -> str:
    for turn in reversed(history or []):
        stored = gene_ask.mentioned_accessions(str(turn.get("datasets") or ""))
        if stored:
            return stored[0]
        mentioned = gene_ask.mentioned_accessions(
            f"{turn.get('answer') or ''} {turn.get('sql') or ''}"
        )
        if mentioned:
            return mentioned[0]
    return ""


def clean_history(raw: Any) -> list[dict[str, str]]:
    if not isinstance(raw, list):
        return []
    turns: list[dict[str, str]] = []
    for item in raw[-6:]:
        if not isinstance(item, dict):
            continue
        question = str(item.get("question") or "").strip()[:800]
        answer_text = str(item.get("answer") or "").strip()[:900]
        if not question or not answer_text:
            continue
        raw_sets = item.get("datasets") or ""
        if isinstance(raw_sets, list):
            raw_sets = " ".join(str(value) for value in raw_sets[:12])
        turns.append(
            {
                "question": question,
                "answer": answer_text,
                "sql": str(item.get("sql") or "").strip()[:800],
                "focus": str(item.get("focus") or "").strip()[:20],
                "gene": str(item.get("gene") or "").strip()[:40],
                "datasets": str(raw_sets).strip()[:240],
            }
        )
    return turns


def prior_text(history: list[dict[str, str]] | None) -> str:
    lines = []
    for turn in history or []:
        lines.append(
            "User: {question}\nFocus: {focus} {gene}\nDatasets: {datasets}\nSQL: {sql}\nAnswer: {answer}".format(
                question=turn.get("question") or "",
                focus=turn.get("focus") or "",
                gene=turn.get("gene") or "",
                datasets=turn.get("datasets") or "",
                sql=turn.get("sql") or "",
                answer=turn.get("answer") or "",
            )
        )
    return "\n\n".join(lines)


def module_map_text() -> str:
    payload = json.loads(MAP_PATH.read_text(encoding="utf-8"))
    lines = [str(payload.get("rule") or "")]
    for module in payload.get("modules") or []:
        tissues = ", ".join(
            f"{item['value']} ({item['n_datasets']})" for item in module.get("sample_detail") or []
        )
        conditions = ", ".join(
            f"{item['value']} ({item['n_datasets']})" for item in module.get("conditions") or []
        )
        species = ", ".join(
            f"{item['value']} {item['n_datasets']}" for item in module.get("species") or []
        )
        classes = ", ".join(item["value"] for item in module.get("sample_type") or [])
        lines.append(
            f"{module['module']}: {module['n_datasets']} datasets; table {module['table']}; "
            f"effect {module['effect']}; filter {module['significance']}. {module['condition']} "
            f"Species: {species}. sample_type: {classes}. "
            f"sample_detail: {tissues}. case_group: {conditions}."
        )
    lines.append("Time series tissues are absent from sample_detail. Use these dataset lists:")
    for item in payload.get("time_series_by_sample") or []:
        ids = ", ".join(row["dataset"] for row in item.get("datasets") or [])
        lines.append(f"{item['sample']}: {ids}")
    return "\n".join(lines)


_MODULE_MAP = module_map_text()


def fold(question: str) -> str:
    text = question or ""
    for src, dest in FOLD:
        text = text.replace(src, dest)
    return text.lower().replace("-", " ")


def _compact_sql(sql: str) -> str:
    return re.sub(r"\s+", " ", sql).strip()


def _tokens(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", fold(text)))


def closest_examples(question: str, limit: int = 4) -> list[tuple[str, str]]:
    scored = []
    asked = _tokens(question)
    for example_q, example_sql in EXAMPLES:
        shared = asked & _tokens(example_q + " " + example_sql)
        scored.append((len(shared), example_q, example_sql))
    scored.sort(key=lambda item: item[0], reverse=True)
    picked = [(q, sql) for score, q, sql in scored if score > 0][:limit]
    if picked:
        return picked
    return EXAMPLES[:2]


def _parse_sql(text: str) -> str:
    start = text.find("{")
    end = text.rfind("}")
    if start >= 0 and end > start:
        try:
            payload = json.loads(text[start : end + 1])
        except json.JSONDecodeError as exc:
            raise Rejected("The query was not valid JSON") from exc
        sql = str(payload.get("sql") or "").strip()
        if sql:
            return sql
    if text.lower().startswith("select"):
        return text
    raise Rejected("No SQL was returned")


def validate(sql: str) -> str:
    text = re.sub(r"/\*.*?\*/", " ", sql or "", flags=re.DOTALL)
    text = re.sub(r"--.*?$", " ", text, flags=re.MULTILINE).strip().rstrip(";").strip()
    if not text or ";" in text:
        raise Rejected("Only one SELECT is allowed")
    if not re.match(r"(?is)select\b", text):
        raise Rejected("Only SELECT is allowed")
    if FORBIDDEN_RE.search(text) or re.search(r"(?is)\bwith\b", text):
        raise Rejected("That query is not allowed")
    if re.search(r"(?is)select\s+\*", text):
        raise Rejected("List the columns instead of SELECT *")
    if not re.search(r"(?is)\bwhere\b", text):
        raise Rejected("The query needs a WHERE clause")
    tables = re.findall(r"(?is)\b(?:from|join)\s+([a-zA-Z_][\w.]*)", text)
    if not tables or any(name.split(".")[-1].lower() not in ALLOWED_TABLES for name in tables):
        raise Rejected("Queries can only read v_de, v_or_hr, v_ts_slope, or analysis")
    return text


def _generate(
    question: str,
    error: str = "",
    history: list[dict[str, str]] | None = None,
    gene: str = "",
) -> str:
    prior_questions = " ".join(turn.get("question") or "" for turn in (history or [])[-2:])
    examples = "\n\n".join(
        f"Question: {example_q}\nSQL: {_compact_sql(example_sql)}"
        for example_q, example_sql in closest_examples(f"{prior_questions} {question}")
    )
    repair = f"\nThe previous SQL failed: {error}\nWrite a corrected SELECT.\n" if error else ""
    prior = prior_text(history)
    prior_block = f"PRIOR TURNS:\n{prior}\n\n" if prior else ""
    required = f"REQUIRED GENE: {gene}\n\n" if gene else ""
    text = gene_ask.chat(
        SQL_SYSTEM,
        f"MODULE MAP:\n{_MODULE_MAP}\n\nExamples:\n{examples}\n\n{prior_block}{required}Question: {question.strip()}{repair}",
        max_tokens=500,
        temperature=0,
    )
    return validate(_parse_sql(text))


def _rows(query: Callable[[str], list[dict[str, Any]]], sql: str) -> list[dict[str, Any]]:
    wrapped = f"SELECT * FROM ({sql}) AS ask_sub LIMIT 20"
    rows = query(wrapped)
    return gene_ask._num(rows)


def _plain(text: str) -> str:
    return (text or "").replace("**", "").replace("__", "").strip()


def answer(
    question: str,
    query: Callable[[str], list[dict[str, Any]]],
    history: list[dict[str, str]] | None = None,
    gene: str = "",
) -> dict[str, Any]:
    _key, _url, model = gene_ask.settings()
    prior = prior_text(history)
    digest = hashlib.sha256(
        f"sql-v5\n{model}\n{gene}\n{question.strip()}\n{prior}".encode("utf-8")
    ).hexdigest()
    cached = gene_ask._cache_get(digest)
    if cached:
        payload = json.loads(cached)
        payload["answer"] = _plain(str(payload.get("answer") or ""))
        payload["cached"] = True
        payload["model"] = model
        return payload
    sql = ""
    error = ""
    rows: list[dict[str, Any]] = []
    for attempt in range(2):
        try:
            sql = _generate(question, error, history, gene)
            rows = _rows(query, sql)
            break
        except Rejected:
            raise
        except gene_ask.ModelError:
            raise
        except Exception as exc:
            error = str(exc).split("\n", 1)[0][:240]
            if attempt == 1:
                raise Rejected("This question could not be turned into a safe query") from exc
    datasets = []
    for row in rows:
        dataset = str(row.get("dataset") or "")
        if dataset.startswith("GSE") and dataset not in datasets:
            datasets.append(dataset)
    if rows:
        blob = json.dumps({"sql": _compact_sql(sql), "rows": rows}, ensure_ascii=False)
        prior_block = f"PRIOR TURNS:\n{prior}\n\n" if prior else ""
        language = "请用中文回答。\n" if re.search(r"[\u4e00-\u9fff]", question) else ""
        text = _plain(
            gene_ask.chat(
                NARRATE_SYSTEM,
                language + prior_block + "QUESTION:\n" + question.strip() + "\n\nSQL AND ROWS:\n" + blob,
                max_tokens=700,
            )
        )
    elif re.search(r"[\u4e00-\u9fff]", question):
        text = "没有找到符合条件的记录。查询只使用了本地库中该模块对应的结果表。"
    else:
        text = "No rows matched. The query used only the local table for that module."
    payload = {
        "answer": text,
        "sql": _compact_sql(sql),
        "datasets": datasets[:12],
        "model": model,
        "cached": False,
        "focus": "query",
        "gene": "",
        "gene_key": "",
    }
    gene_ask._cache_put(digest, json.dumps(payload, ensure_ascii=False), model)
    return payload


EXPLAIN_SYSTEM = (
    "You explain the previous Sepsis Atlas answer. "
    "Use only PRIOR TURNS. Do not invent genes, datasets, or numbers. "
    "If the question is Chinese, answer in Chinese. Otherwise answer in English. "
    "Two short paragraphs and no title. Do not use markdown. "
    "Do not give medical advice."
)


def explain_prior(question: str, history: list[dict[str, str]]) -> dict[str, Any]:
    _key, _url, model = gene_ask.settings()
    prior = prior_text(history)
    digest = hashlib.sha256(
        f"explain-v1\n{model}\n{question.strip()}\n{prior}".encode("utf-8")
    ).hexdigest()
    cached = gene_ask._cache_get(digest)
    last = history[-1]
    if cached:
        payload = json.loads(cached)
        payload["answer"] = _plain(str(payload.get("answer") or ""))
        payload["cached"] = True
        payload["model"] = model
        return payload
    text = _plain(
        gene_ask.chat(
            EXPLAIN_SYSTEM,
            ("请用中文回答。\n" if re.search(r"[\u4e00-\u9fff]", question) else "")
            + f"PRIOR TURNS:\n{prior}\n\nQUESTION:\n{question.strip()}",
            max_tokens=500,
        )
    )
    payload = {
        "answer": text,
        "sql": last.get("sql") or "",
        "datasets": [],
        "model": model,
        "cached": False,
        "focus": last.get("focus") or "query",
        "gene": last.get("gene") or "",
        "gene_key": "",
    }
    gene_ask._cache_put(digest, json.dumps(payload, ensure_ascii=False), model)
    return payload
