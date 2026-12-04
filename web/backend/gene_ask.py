"""Grounded answers for the local Sepsis Atlas preview.

The model only sees a compact extract from the local warehouse. Numbers stay in that extract.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import sqlite3
import time
import urllib.error
import urllib.request
from typing import Any, Callable

ENV_PATH = os.path.normpath(
    os.path.join(os.path.dirname(__file__), "..", "..", "..", "2.code", ".qwen_env")
)
CACHE_PATH = os.path.normpath(
    os.path.join(os.path.dirname(__file__), "..", "data", "ask_cache.sqlite")
)

TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z0-9]{1,14}(?:-[A-Za-z0-9]{1,10})?")
GSE_RE = re.compile(r"GSE\d+")
ACCESSION_RE = re.compile(r"GSE\d+", re.IGNORECASE)
DATASET_RE = re.compile(
    r"\b(dataset|datasets|accession|accessions|cohort|cohorts|series)\b|数据集",
    re.IGNORECASE,
)

STOP = {
    "ABOUT",
    "AFTER",
    "ALSO",
    "AND",
    "ARE",
    "ATLAS",
    "BEFORE",
    "BEEN",
    "BLOOD",
    "CASE",
    "CELL",
    "CELLS",
    "CONTROL",
    "DATA",
    "DATASET",
    "DATASETS",
    "DECREASE",
    "DECREASED",
    "DOES",
    "DOWN",
    "DURING",
    "EXPRESSION",
    "FOR",
    "FROM",
    "GENE",
    "GENES",
    "GROUP",
    "HAVE",
    "HIGHER",
    "HOW",
    "HUMAN",
    "INCREASE",
    "INCREASED",
    "LEVEL",
    "LEVELS",
    "LITERATURE",
    "LOCAL",
    "LOWER",
    "LUNG",
    "MODEL",
    "MODELS",
    "MOUSE",
    "NOT",
    "PAPER",
    "PAPERS",
    "PATHWAY",
    "PLASMA",
    "PREVIEW",
    "PROGNOSIS",
    "SAMPLE",
    "SAMPLES",
    "SEPSIS",
    "SERUM",
    "SHOW",
    "SHOWS",
    "STIMULUS",
    "STUDY",
    "STUDIES",
    "THAT",
    "THE",
    "THEIR",
    "THERE",
    "THIS",
    "TISSUE",
    "VERSUS",
    "WHAT",
    "WHEN",
    "WHERE",
    "WHICH",
    "WHY",
    "WITH",
}

SYSTEM = (
    "You answer questions about Sepsis Atlas. "
    "A question may concern one gene, one GEO dataset, or which datasets match a description. "
    "Use only the FACTS object. Do not add numbers, directions, sample sizes, tissues, species, drugs, or accessions from outside FACTS. "
    "The literature summary may be quoted. "
    "If literature_only is true, answer only from the literature summary, regulators, and drugs. "
    "Do not mention datasets, logFC, FDR, or expression modules, and do not name a dataset accession. "
    "If FACTS do not support a claim, say that Sepsis Atlas does not contain that evidence. "
    "Do not mention the word FACTS. "
    "If gene_datasets is present, n_datasets_significant is how many datasets show differential expression. "
    "Do not answer that question with n_datasets_tested. "
    "If extreme is present, answer for that gene only. Name its dataset, comparison, logFC, and FDR. "
    "If perturbation is present, case_group is the knockout or overexpression and the official symbol is the measured gene. "
    "List those perturbations and datasets. Do not say that no records were found. "
    "If a dataset record has found true, describe that dataset only. Do not replace it with the full catalog. "
    "Do not copy logFC or FDR from PRIOR TURNS onto that dataset. "
    "If PRIOR TURNS are present, answer the new question in that conversation. FACTS still override earlier answers. "
    "If the question is Chinese, answer in Chinese. Otherwise answer in English. "
    "Use two short paragraphs and no title. Do not use markdown, asterisks, or a title. "
    "When you state a result, name the dataset accession from FACTS. "
    "If a catalog count is larger than the example list, give the count and call the accessions examples. "
    "If FACTS contain dose, answer from those stated amounts. "
    "ng/mL is a concentration and mg/kg is a body-weight dose; do not treat them as one ranking. "
    "When the question asks for the largest concentration, lead with the concentration maximum. "
    "If FACTS contain organisms, those are microbial challenges stored in the atlas. "
    "List each name with its dataset count. Do not say bacterial treatment data are absent. "
    "Do not give medical advice."
)


class ConfigError(RuntimeError):
    pass


class ModelError(RuntimeError):
    pass


def tokens(question: str) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()
    for match in TOKEN_RE.finditer(question or ""):
        raw = match.group(0)
        key = raw.upper()
        if ACCESSION_RE.fullmatch(raw) or key in STOP or key in seen:
            continue
        if len(key) <= 2 and not (raw.isupper() or any(ch.isdigit() for ch in raw)):
            continue
        seen.add(key)
        found.append(raw)
    return found


def _num(value: Any) -> Any:
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return None
        return float(f"{value:.4g}")
    if isinstance(value, dict):
        return {str(k): _num(v) for k, v in value.items() if v is not None}
    if isinstance(value, list):
        return [_num(v) for v in value]
    return value


def _top_edges(edges: list[dict[str, Any]], limit: int) -> list[dict[str, Any]]:
    rows = []
    for edge in edges or []:
        rows.append(
            {
                "source": edge.get("source"),
                "relation": edge.get("relation"),
                "target": edge.get("target"),
                "n": edge.get("n"),
            }
        )
    rows.sort(key=lambda row: int(row.get("n") or 0), reverse=True)
    return rows[:limit]


def _pick(points: list[dict[str, Any]], fields: list[str], limit: int) -> list[dict[str, Any]]:
    ranked = sorted(
        points or [],
        key=lambda row: abs(float(row.get("logFC") or row.get("effect") or 0)),
        reverse=True,
    )
    out = []
    for row in ranked[:limit]:
        item = {}
        for field in fields:
            value = row.get(field)
            if value not in (None, ""):
                item[field] = _num(value)
        if item:
            out.append(item)
    return out


def compact(page: dict[str, Any]) -> dict[str, Any]:
    literature = page.get("literature") or {}
    summary = str(literature.get("summary") or "").strip()
    if len(summary) > 1600:
        summary = summary[:1600].rsplit(" ", 1)[0] + "…"
    differential = page.get("differential") or {}
    de_summary = differential.get("summary") or {}
    if isinstance(de_summary, dict):
        places = list(de_summary.get("sig_places") or [])[:8]
        de_summary = {
            key: de_summary.get(key)
            for key in (
                "n_contrasts",
                "n_datasets",
                "n_up_datasets",
                "n_down_datasets",
                "n_up_contrasts",
                "n_down_contrasts",
                "n_ns_contrasts",
                "top",
                "largest_abs",
                "smallest_abs",
                "by_sample_type",
                "by_model",
            )
            if de_summary.get(key) not in (None, [], {})
        }
        if places:
            de_summary["sig_places"] = places
    prognosis = _pick(
        [
            row
            for row in (page.get("prognosis") or {}).get("points") or []
            if row.get("p_value") is None or float(row.get("p_value") or 1) < 0.05
        ]
        or (page.get("prognosis") or {}).get("points")
        or [],
        ["dataset", "result_kind", "sample_detail", "effect", "ci_low", "ci_high", "p_value", "fdr"],
        6,
    )
    facts: dict[str, Any] = {
        "gene": page.get("gene"),
        "gene_key": page.get("gene_key"),
        "aliases": page.get("aliases") or {},
    }
    if summary:
        facts["literature_summary"] = summary
    regulators = _top_edges(literature.get("edges") or [], 8)
    drugs = _top_edges(literature.get("drug_edges") or [], 8)
    if regulators:
        facts["regulators"] = regulators
    if drugs:
        facts["drugs"] = drugs
    if de_summary:
        facts["differential_expression"] = _num(de_summary)
    stimulus = _pick(
        (page.get("stimulus") or {}).get("points") or [],
        ["dataset", "stimulus", "sample_detail", "species", "logFC", "fdr"],
        8,
    )
    perturbation = _pick(
        (page.get("perturbation") or {}).get("points") or [],
        ["dataset", "perturbation", "sample_detail", "species", "logFC", "fdr"],
        8,
    )
    series = _pick(
        (page.get("time_series") or {}).get("points") or [],
        ["dataset", "series", "sample_detail", "species", "logFC", "fdr", "time_points"],
        6,
    )
    if stimulus:
        facts["external_stimulus"] = stimulus
    if perturbation:
        facts["genetic_perturbation"] = perturbation
    if prognosis:
        facts["prognosis"] = prognosis
    if series:
        facts["time_series"] = series
    return facts


def datasets_in(facts: dict[str, Any]) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()

    def add(value: str) -> None:
        for token in GSE_RE.findall(value or ""):
            if token not in seen:
                seen.add(token)
                found.append(token)

    def walk(value: Any) -> None:
        if isinstance(value, dict):
            for key, item in value.items():
                if key == "dataset" and isinstance(item, str):
                    add(item)
                else:
                    walk(item)
        elif isinstance(value, list):
            for item in value:
                walk(item)
        elif isinstance(value, str):
            add(value)

    walk(facts)
    return found[:20]


def _file_env(path: str) -> dict[str, str]:
    out: dict[str, str] = {}
    if not os.path.exists(path):
        return out
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line.startswith("export "):
                line = line[7:].strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            value = value.strip().strip("'").strip('"')
            if key.strip() and value:
                out[key.strip()] = value
    return out


def settings() -> tuple[str, str, str]:
    file_env = _file_env(ENV_PATH)
    api_key = file_env.get("QWEN_API_KEY") or ""
    if not api_key.startswith("sk-"):
        raise ConfigError("Qwen key was not found in 2.code/.qwen_env")
    base_url = (file_env.get("LLM_BASE_URL") or "https://maas.qianwenaiapi.com/compatible-mode/v1").rstrip("/")
    model = file_env.get("LLM_MODEL") or "qwen-flash"
    return api_key, base_url, model


def _cache() -> sqlite3.Connection:
    os.makedirs(os.path.dirname(CACHE_PATH), exist_ok=True)
    con = sqlite3.connect(CACHE_PATH)
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS ask_cache (
          digest TEXT PRIMARY KEY,
          answer TEXT NOT NULL,
          model TEXT NOT NULL,
          created_at TEXT NOT NULL
        )
        """
    )
    return con


def _cache_get(digest: str) -> str | None:
    con = _cache()
    try:
        row = con.execute("SELECT answer FROM ask_cache WHERE digest = ?", [digest]).fetchone()
    finally:
        con.close()
    return str(row[0]) if row and row[0] else None


def _cache_put(digest: str, answer: str, model: str) -> None:
    con = _cache()
    try:
        con.execute(
            "INSERT OR REPLACE INTO ask_cache (digest, answer, model, created_at) VALUES (?, ?, ?, ?)",
            [digest, answer, model, time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())],
        )
        con.commit()
    finally:
        con.close()


def _message_text(content: Any) -> str:
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                parts.append(str(item.get("text") or item.get("content") or ""))
        return "".join(parts).strip()
    return ""


def chat(system: str, user: str, max_tokens: int = 700, temperature: float = 0.2) -> str:
    api_key, base_url, _model = settings()
    body: dict[str, Any] = {
        "model": _model,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
    }
    if _model.lower().startswith("qwen"):
        body["enable_thinking"] = False
    else:
        body["thinking"] = {"type": "disabled"}
    data = json.dumps(body).encode("utf-8")
    url = base_url + "/chat/completions"
    last = "MiniMax request failed"
    for attempt in range(2):
        req = urllib.request.Request(
            url,
            data=data,
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=90) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            text = _message_text((payload.get("choices") or [{}])[0].get("message", {}).get("content"))
            text = text.replace("```json", "").replace("```sql", "").replace("```", "").strip()
            if not text:
                raise ModelError("MiniMax returned an empty answer")
            return text
        except ModelError:
            raise
        except urllib.error.HTTPError as exc:
            last = f"MiniMax returned HTTP {exc.code}"
            if exc.code < 500 and exc.code != 429:
                break
        except (urllib.error.URLError, TimeoutError, KeyError, json.JSONDecodeError, ValueError):
            last = "MiniMax request failed"
        time.sleep(1 + attempt)
    raise ModelError(last)


def complete(question: str, facts: dict[str, Any], prior: str = "") -> dict[str, Any]:
    _key, _url, model = settings()
    blob = json.dumps(facts, ensure_ascii=False, separators=(",", ":"))
    digest = hashlib.sha256(
        f"zh1\n{model}\n{facts.get('gene_key')}\n{question.strip()}\n{prior}\n{blob}".encode("utf-8")
    ).hexdigest()
    cached = _cache_get(digest)
    if cached:
        return {
            "answer": cached.replace("**", "").replace("__", "").strip(),
            "datasets": datasets_in(facts),
            "model": model,
            "cached": True,
        }
    prior_block = f"PRIOR TURNS:\n{prior}\n\n" if prior else ""
    language = "请用中文回答。\n" if re.search(r"[\u4e00-\u9fff]", question) else ""
    text = chat(
        SYSTEM,
        language + prior_block + "QUESTION:\n" + question.strip() + "\n\nFACTS:\n" + blob,
        max_tokens=700,
    ).replace("**", "").replace("__", "").strip()
    _cache_put(digest, text, model)
    return {
        "answer": text,
        "datasets": datasets_in(facts),
        "model": model,
        "cached": False,
    }


def mentioned_accessions(question: str) -> list[str]:
    found: list[str] = []
    for token in ACCESSION_RE.findall(question or ""):
        accession = token.upper()
        if accession not in found:
            found.append(accession)
    return found[:3]


def asks_about_datasets(question: str) -> bool:
    return bool(DATASET_RE.search(question or "") or mentioned_accessions(question))


def resolve_mentions(question: str, resolve: Callable[[str], str | None]) -> list[str]:
    found: list[str] = []
    for raw in tokens(question):
        key = resolve(raw)
        if key and key not in found:
            found.append(key)
    return found
