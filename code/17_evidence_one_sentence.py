#!/usr/bin/env python3
"""Turn each evidence quote into one sentence grounded in the paper abstract."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import time
import urllib.error
import urllib.request
from collections import defaultdict

import duckdb

ROOT = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", ".."))
DB = os.path.join(os.path.dirname(__file__), "..", "sepsis_expr_offline.duckdb")
ABS = os.path.join(ROOT, "TextMining", "update_20261016", "pubmed_abstracts.csv")
OUT = os.path.join(os.path.dirname(__file__), "..", "data", "evidence_one_sentence.json")
ENV = os.path.join(ROOT, "2.code", ".minimax_env")

SYSTEM = (
    "You turn each evidence fragment into one sentence using that paper's title and abstract. "
    "Use only what the title and abstract support. Do not invent genes, drugs, numbers, or effects. "
    "Each sentence should state the relationship named in the item, in plain English. "
    "One sentence only, no title and no line break. "
    "If the title and abstract do not support the fragment, write one sentence that stays inside the fragment and adds nothing. "
    'Return JSON only: {"items":[{"id":"...","sentence":"..."}]}'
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


def row_id(kind: str, pmid: str, left: str, right: str, rel: str, quote: str) -> str:
    raw = "|".join([kind, pmid or "", left or "", right or "", rel or "", quote or ""])
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def load_rows() -> tuple[dict[str, dict], list[dict]]:
    papers: dict[str, dict] = {}
    with open(ABS, newline="", encoding="utf-8", errors="replace") as handle:
        for rec in csv.DictReader(handle):
            papers[rec.get("pubmed_id") or ""] = {
                "title": (rec.get("title") or "").strip(),
                "abstract": (rec.get("abstract") or "").strip(),
            }
    con = duckdb.connect(DB, read_only=True)
    items = []
    for pmid, source, target, rel, quote in con.execute(
        """
        SELECT pubmed_id, source, target, relation, sentence
        FROM tm_edge
        """
    ).fetchall():
        items.append(
            {
                "id": row_id("gene", pmid or "", source or "", target or "", rel or "", quote or ""),
                "kind": "gene",
                "pubmed_id": pmid or "",
                "left": source or "",
                "relation": rel or "",
                "right": target or "",
                "quote": quote or "",
            }
        )
    for pmid, drug, gene, rel, quote in con.execute(
        """
        SELECT pubmed_id, drug, gene, relation, evidence
        FROM tm_drug
        """
    ).fetchall():
        items.append(
            {
                "id": row_id("drug", pmid or "", drug or "", gene or "", rel or "", quote or ""),
                "kind": "drug",
                "pubmed_id": pmid or "",
                "left": drug or "",
                "relation": rel or "",
                "right": gene or "",
                "quote": quote or "",
            }
        )
    con.close()
    return papers, items


def call_llm(payload: list[dict], api_key: str, base_url: str, model: str) -> list[dict]:
    body = {
        "model": model,
        "temperature": 0.1,
        "max_tokens": 2500,
        "thinking": {"type": "disabled"},
        "messages": [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
        ],
    }
    data = json.dumps(body).encode("utf-8")
    url = base_url.rstrip("/") + "/chat/completions"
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
                parsed = json.loads(resp.read().decode("utf-8"))
            content = parsed["choices"][0]["message"]["content"]
            content = content.replace("```json", "").replace("```", "").strip()
            start, end = content.find("{"), content.rfind("}")
            if start < 0 or end < start:
                raise ValueError("no json")
            obj = json.loads(content[start : end + 1])
            items = obj.get("items") if isinstance(obj, dict) else obj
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
    args = parser.parse_args()
    load_env(ENV)
    api_key = os.environ.get("MINIMAX_API_KEY") or os.environ.get("LLM_API_KEY") or ""
    if not api_key:
        raise SystemExit("MINIMAX_API_KEY not set")
    base_url = os.environ.get("LLM_BASE_URL", "https://api.minimaxi.com/v1")
    model = os.environ.get("LLM_MODEL", "MiniMax-M3")
    papers, items = load_rows()
    done: dict[str, str] = {}
    if os.path.exists(OUT):
        with open(OUT, encoding="utf-8") as handle:
            done = {str(k): str(v) for k, v in json.load(handle).items() if v}
    by_paper: dict[str, list[dict]] = defaultdict(list)
    for item in items:
        if item["id"] not in done:
            by_paper[item["pubmed_id"]].append(item)
    queue = []
    for pmid, rows in by_paper.items():
        paper = papers.get(pmid) or {"title": "", "abstract": ""}
        queue.append(
            {
                "pubmed_id": pmid,
                "title": paper["title"],
                "abstract": paper["abstract"][:6000],
                "items": [
                    {
                        "id": row["id"],
                        "kind": row["kind"],
                        "left": row["left"],
                        "relation": row["relation"],
                        "right": row["right"],
                        "quote": row["quote"],
                    }
                    for row in rows
                ],
            }
        )
    if args.limit > 0:
        queue = queue[: args.limit]
    print(f"items={len(items)} papers={len(queue)} done={len(done)}", flush=True)
    batch: list[dict] = []
    batch_n = 0
    sent = 0

    def flush() -> None:
        nonlocal batch, sent
        if not batch:
            return
        wanted = [item["id"] for paper in batch for item in paper["items"]]
        try:
            result = call_llm(batch, api_key, base_url, model)
        except RuntimeError as exc:
            print(f"batch failed: {exc}", flush=True)
            result = []
        got = {str(item.get("id") or ""): " ".join(str(item.get("sentence") or "").split()) for item in result}
        missing = []
        for paper in batch:
            for item in paper["items"]:
                text = got.get(item["id"], "")
                if text:
                    done[item["id"]] = text
                else:
                    missing.append((paper, item))
        for paper, item in missing:
            alone = {**paper, "items": [item]}
            try:
                retry = call_llm([alone], api_key, base_url, model)
                text = " ".join(str((retry[0] or {}).get("sentence") or "").split()) if retry else ""
            except RuntimeError:
                text = ""
            if text:
                done[item["id"]] = text
        save(OUT, done)
        sent += len(wanted)
        print(f"saved {sent}/{len(items) - (len(done) - sent)} pending-marked {len(done)}", flush=True)
        batch = []

    for paper in queue:
        batch.append(paper)
        batch_n += len(paper["items"])
        if batch_n >= 12 or len(batch) >= 2 or len(paper["items"]) >= 10:
            flush()
            batch_n = 0
    flush()
    print(f"ready {len(done)}", flush=True)


if __name__ == "__main__":
    main()
