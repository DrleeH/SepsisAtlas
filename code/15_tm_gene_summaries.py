#!/usr/bin/env python3
"""One English paragraph per text-mining gene, written by MiniMax from table facts."""

from __future__ import annotations

import argparse
import json
import os
import time
import urllib.error
import urllib.request
from collections import defaultdict

import duckdb

ROOT = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", ".."))
DB = os.path.join(os.path.dirname(__file__), "..", "sepsis_expr_offline.duckdb")
OUT = os.path.join(os.path.dirname(__file__), "..", "data", "tm_gene_summary.json")
ENV = os.path.join(ROOT, "2.code", ".minimax_env")

SYSTEM = (
    "You write one-paragraph summaries of how a gene is studied in sepsis. "
    "Use only the facts provided. Do not invent papers, drugs, genes, pathways, or mechanisms. "
    "Each summary is a single paragraph of about 70 to 110 words, with no title, no bullets, and no line break. "
    "Write it as a literature summary. Do not say listed, records, database, table, or facts. "
    "Name the gene, how many PubMed papers concern it, how many drugs are linked to it, and how many genes regulate it in both directions. "
    "Use the digits supplied in the facts. "
    "Say which pathways it is mainly tied to, and name a few of the drugs and partner genes when they are supplied. "
    "Close with what this suggests about the gene in sepsis. "
    "If a count is zero, say so in a few words and move on. "
    "Return JSON only: {\"items\":[{\"gene_key\":\"...\",\"summary\":\"...\"}]}"
)


def load_env(path: str) -> None:
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            line = line.strip().removeprefix("export ").strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            value = value.strip().strip("'").strip('"')
            if key.strip() and value and key.strip() not in os.environ:
                os.environ[key.strip()] = value


def clean(value: str) -> str:
    text = (value or "").strip()
    if text.lower() in {"", "na", "none", "n/a", "null"}:
        return ""
    return text


def top_names(rows: list[tuple[str, int]], limit: int) -> list[str]:
    seen: list[str] = []
    for name, _n in sorted(rows, key=lambda item: (-item[1], item[0].lower())):
        label = clean(name)
        if not label or label.lower() in {x.lower() for x in seen}:
            continue
        seen.append(label)
        if len(seen) >= limit:
            break
    return seen


def load_facts(con: duckdb.DuckDBPyConnection) -> list[dict]:
    grouped: dict[str, list[tuple[str, int]]] = defaultdict(list)
    raw = con.execute(
        """
        SELECT gene_key, gene, count(DISTINCT pubmed_id) AS n
        FROM tm_text
        WHERE gene_key IS NOT NULL AND gene_key <> ''
        GROUP BY 1, 2
        """
    ).fetchall()
    for key, name, n in raw:
        grouped[key].append((name or key, int(n)))

    paper_n = {
        key: int(n)
        for key, n in con.execute(
            """
            SELECT gene_key, count(DISTINCT pubmed_id)
            FROM tm_text
            WHERE gene_key IS NOT NULL AND gene_key <> ''
            GROUP BY 1
            """
        ).fetchall()
    }
    display = {key: top_names(rows, 1)[0] for key, rows in grouped.items() if rows}

    drugs: dict[str, list[tuple[str, int]]] = defaultdict(list)
    for key, name, n in con.execute(
        """
        SELECT gene_key, drug, count(DISTINCT pubmed_id) AS n
        FROM tm_drug
        WHERE gene_key IS NOT NULL AND gene_key <> ''
        GROUP BY 1, 2
        """
    ).fetchall():
        drugs[key].append((name or "", int(n)))

    edges = con.execute(
        """
        SELECT source_key, target_key,
               arg_max(source, confidence) AS source_name,
               arg_max(target, confidence) AS target_name,
               count(DISTINCT pubmed_id) AS n
        FROM tm_edge
        WHERE source_is_gene AND target_is_gene
          AND source_key <> target_key
          AND source_key <> '' AND target_key <> ''
        GROUP BY 1, 2
        """
    ).fetchall()
    forward = {(src, tgt): (src_name, tgt_name, int(n)) for src, tgt, src_name, tgt_name, n in edges}
    upstream: dict[str, list[tuple[str, int]]] = defaultdict(list)
    downstream: dict[str, list[tuple[str, int]]] = defaultdict(list)
    mutual: dict[str, list[tuple[str, int]]] = defaultdict(list)
    for src, tgt, src_name, tgt_name, n in edges:
        n = int(n)
        downstream[src].append((tgt_name or tgt, n))
        upstream[tgt].append((src_name or src, n))
        back = forward.get((tgt, src))
        if back:
            mutual[src].append((tgt_name or tgt, n + back[2]))

    pathways: dict[str, list[tuple[str, int]]] = defaultdict(list)
    for key, name, n in con.execute(
        """
        SELECT gene_key, pathway, count(DISTINCT pubmed_id) AS n
        FROM (
          SELECT gene_key, pathway, pubmed_id FROM tm_context
          UNION ALL
          SELECT source_key, axis, pubmed_id FROM tm_edge
          UNION ALL
          SELECT target_key, axis, pubmed_id FROM tm_edge
        )
        WHERE gene_key IS NOT NULL AND gene_key <> ''
          AND pathway IS NOT NULL
          AND lower(trim(pathway)) NOT IN ('', 'na', 'none', 'n/a', 'null')
        GROUP BY 1, 2
        """
    ).fetchall():
        pathways[key].append((name, int(n)))

    expression: dict[str, list[tuple[str, int]]] = defaultdict(list)
    effect: dict[str, list[tuple[str, int]]] = defaultdict(list)
    species: dict[str, list[tuple[str, int]]] = defaultdict(list)
    for key, kind, name, n in con.execute(
        """
        SELECT gene_key, 'expression', expression_direction, count(DISTINCT pubmed_id)
        FROM tm_context
        GROUP BY 1, 3
        UNION ALL
        SELECT gene_key, 'effect', effect, count(DISTINCT pubmed_id)
        FROM tm_context
        GROUP BY 1, 3
        UNION ALL
        SELECT gene_key, 'species', species, count(DISTINCT pubmed_id)
        FROM tm_context
        GROUP BY 1, 3
        """
    ).fetchall():
        bucket = {"expression": expression, "effect": effect, "species": species}[kind]
        bucket[key].append((name or "", int(n)))

    cards = []
    for key, n_papers in sorted(paper_n.items(), key=lambda item: -item[1]):
        drug_names = top_names(drugs.get(key, []), 5)
        cards.append(
            {
                "gene_key": key,
                "gene": display.get(key, key),
                "papers": n_papers,
                "n_drugs": len({clean(name).lower() for name, _n in drugs.get(key, []) if clean(name)}),
                "drugs": drug_names,
                "n_mutual": len({clean(name).lower() for name, _n in mutual.get(key, []) if clean(name)}),
                "mutual_genes": top_names(mutual.get(key, []), 5),
                "upstream": top_names(upstream.get(key, []), 4),
                "downstream": top_names(downstream.get(key, []), 4),
                "pathways": top_names(pathways.get(key, []), 4),
                "expression": top_names(expression.get(key, []), 2),
                "effect": top_names(effect.get(key, []), 2),
                "species": top_names(species.get(key, []), 2),
            }
        )
    return cards


def call_llm(cards: list[dict], api_key: str, base_url: str, model: str) -> list[dict]:
    url = base_url.rstrip("/") + "/chat/completions"
    body = {
        "model": model,
        "temperature": 0.2,
        "max_tokens": 4096,
        "thinking": {"type": "disabled"},
        "messages": [
            {"role": "system", "content": SYSTEM},
            {
                "role": "user",
                "content": "FACTS:\n" + json.dumps(cards, ensure_ascii=False),
            },
        ],
    }
    data = json.dumps(body).encode("utf-8")
    last = ""
    for attempt in range(4):
        req = urllib.request.Request(
            url,
            data=data,
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=180) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            content = payload["choices"][0]["message"]["content"]
            content = content.replace("```json", "").replace("```", "").strip()
            start = content.find("{")
            end = content.rfind("}")
            if start < 0 or end < start:
                raise ValueError("no json object")
            parsed = json.loads(content[start : end + 1])
            items = parsed.get("items") if isinstance(parsed, dict) else parsed
            if not isinstance(items, list):
                raise ValueError("items missing")
            return items
        except (urllib.error.URLError, TimeoutError, ValueError, KeyError, json.JSONDecodeError) as exc:
            last = str(exc)
            time.sleep(min(2 ** attempt, 12))
    raise RuntimeError(last or "llm failed")


def save(path: str, rows: dict[str, str]) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(rows, handle, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--batch", type=int, default=6)
    args = parser.parse_args()
    load_env(ENV)
    api_key = os.environ.get("MINIMAX_API_KEY") or os.environ.get("LLM_API_KEY") or ""
    if not api_key:
        raise SystemExit("MINIMAX_API_KEY not set")
    base_url = os.environ.get("LLM_BASE_URL", "https://api.minimaxi.com/v1")
    model = os.environ.get("LLM_MODEL", "MiniMax-M3")

    con = duckdb.connect(DB, read_only=True)
    cards = load_facts(con)
    con.close()
    if args.limit > 0:
        wanted = {"IL1B", "NLRP3", "TNF", "NRF2"}
        first = [c for c in cards if c["gene_key"] in wanted]
        rest = [c for c in cards if c["gene_key"] not in wanted]
        cards = (first + rest)[: args.limit]

    done: dict[str, str] = {}
    if os.path.exists(OUT):
        with open(OUT, encoding="utf-8") as handle:
            done = {str(k): str(v) for k, v in json.load(handle).items() if v}
    pending = [c for c in cards if c["gene_key"] not in done]
    print(f"genes={len(cards)} pending={len(pending)}", flush=True)
    batch = max(1, args.batch)
    for i in range(0, len(pending), batch):
        chunk = pending[i : i + batch]
        items = call_llm(chunk, api_key, base_url, model)
        by_key = {str(item.get("gene_key") or ""): str(item.get("summary") or "").replace("\n", " ").strip() for item in items}
        missing = []
        for card in chunk:
            text = by_key.get(card["gene_key"], "")
            if text:
                done[card["gene_key"]] = text
            else:
                missing.append(card)
        for card in missing:
            retry = call_llm([card], api_key, base_url, model)
            text = str((retry[0] or {}).get("summary") or "").replace("\n", " ").strip() if retry else ""
            if text:
                done[card["gene_key"]] = text
        save(OUT, done)
        print(f"saved {min(i + batch, len(pending))}/{len(pending)}", flush=True)
    print(f"ready {len(done)}", flush=True)


if __name__ == "__main__":
    main()
