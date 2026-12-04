#!/usr/bin/env python3
"""Summaries for every human and mouse gene.

Genes already summarized from the sepsis literature are kept.
Protein-coding genes with no sepsis study get a basic-function paragraph
and a statement that sepsis research is absent.
Other gene types use the official name and gene type, without an invented function.
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import time
import urllib.error
import urllib.request

import duckdb

ROOT = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", ".."))
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "web", "backend"))
from textmining import tm_key  # noqa: E402

CATALOG = os.path.join(os.path.dirname(__file__), "..", "data", "gene_catalog_hs_mm.tsv")
JSON_IN = os.path.join(os.path.dirname(__file__), "..", "data", "tm_gene_summary.json")
SQLITE = os.path.join(os.path.dirname(__file__), "..", "data", "gene_summary.sqlite")
DOC = os.path.join(os.path.dirname(__file__), "..", "data", "gene_sepsis_summaries.md")
EXPR = os.path.join(os.path.dirname(__file__), "..", "sepsis_expr_offline.duckdb")
ENV = os.path.join(ROOT, "2.code", ".minimax_env")

SYSTEM = (
    "You write the summary shown on a gene page. "
    "Use two paragraphs and no title. Separate the paragraphs with one blank line. "
    "Paragraph 1: gene symbol, official name, aliases, mouse symbol when it differs, and the basic function. "
    "Basic function may use established biology. If a specific function is not established, say so. "
    "Do not invent sepsis findings in paragraph 1. "
    "Paragraph 2: state that this gene has not been studied in sepsis. "
    "Use one or two sentences. Do not invent drugs, regulators, pathways, tissues, or disease results. "
    "Do not say database, table, records, listed, or extract. "
    "About 90 to 140 words. "
    'Return JSON only: {"items":[{"gene_key":"...","summary":"..."}]}'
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


def connect() -> sqlite3.Connection:
    os.makedirs(os.path.dirname(SQLITE), exist_ok=True)
    con = sqlite3.connect(SQLITE)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS summary (
          gene_key TEXT PRIMARY KEY,
          text TEXT NOT NULL,
          kind TEXT NOT NULL
        )
        """
    )
    return con


def seed_existing(con: sqlite3.Connection) -> int:
    if not os.path.exists(JSON_IN):
        return 0
    with open(JSON_IN, encoding="utf-8") as handle:
        rows = json.load(handle)
    payload = [(str(k), str(v).strip(), "sepsis") for k, v in rows.items() if v and str(v).strip()]
    con.executemany(
        "INSERT INTO summary(gene_key, text, kind) VALUES (?, ?, ?) "
        "ON CONFLICT(gene_key) DO UPDATE SET text=excluded.text, kind=excluded.kind "
        "WHERE summary.kind != 'sepsis'",
        payload,
    )
    # Keep an existing sepsis summary if the insert was ignored. Fill missing keys.
    con.executemany(
        "INSERT OR IGNORE INTO summary(gene_key, text, kind) VALUES (?, ?, ?)",
        payload,
    )
    con.commit()
    return len(payload)


def load_catalog() -> dict[str, dict]:
    cards: dict[str, dict] = {}
    with open(CATALOG, encoding="utf-8") as handle:
        header = handle.readline().rstrip("\n").split("\t")
        cols = {name: i for i, name in enumerate(header)}
        for line in handle:
            parts = line.rstrip("\n").split("\t")
            if len(parts) <= cols["symbol"]:
                continue
            species = parts[cols["species"]]
            symbol = parts[cols["symbol"]].strip()
            name = parts[cols["genename"]].strip() if "genename" in cols else ""
            genetype = parts[cols["genetype"]].strip() if "genetype" in cols else ""
            aliases = [a for a in parts[cols["aliases"]].split("|") if a] if "aliases" in cols else []
            key = tm_key(symbol)
            if not key or species not in {"human", "mouse"}:
                continue
            card = cards.setdefault(
                key,
                {
                    "gene_key": key,
                    "human_symbol": "",
                    "human_name": "",
                    "human_type": "",
                    "mouse_symbol": "",
                    "mouse_name": "",
                    "mouse_type": "",
                    "aliases": [],
                },
            )
            prefix = "human" if species == "human" else "mouse"
            current = card[f"{prefix}_symbol"]
            replace = not current
            if current and genetype == "protein-coding" and card[f"{prefix}_type"] != "protein-coding":
                replace = True
            if current and symbol.lower() == key.lower() and current.lower() != key.lower():
                replace = True
            if replace:
                card[f"{prefix}_symbol"] = symbol
                card[f"{prefix}_name"] = name
                card[f"{prefix}_type"] = genetype
            for alias in aliases:
                if alias.lower() not in {symbol.lower(), card[f"{prefix}_symbol"].lower()}:
                    card["aliases"].append(alias)
    for card in cards.values():
        seen = []
        for alias in card["aliases"]:
            if alias.lower() not in {x.lower() for x in seen}:
                seen.append(alias)
        card["aliases"] = seen[:8]
    return cards


def coding(card: dict) -> bool:
    return card["human_type"] == "protein-coding" or card["mouse_type"] == "protein-coding"


def template(card: dict) -> str:
    symbol = card["human_symbol"] or card["mouse_symbol"] or card["gene_key"]
    name = card["human_name"] or card["mouse_name"] or "official gene record"
    raw_type = card["human_type"] or card["mouse_type"] or "annotated"
    kind = {
        "pseudo": "pseudogene",
        "biological-region": "biological region",
        "ncRNA": "noncoding RNA",
        "unknown": "gene of unknown type",
        "other": "annotated gene",
        "snoRNA": "snoRNA",
        "snRNA": "snRNA",
        "scRNA": "scRNA",
        "tRNA": "tRNA",
        "rRNA": "rRNA",
    }.get(raw_type, f"{raw_type} gene")
    aliases = ", ".join(card["aliases"][:8])
    human = card["human_symbol"]
    mouse = card["mouse_symbol"]
    first = f"{symbol} ({name})"
    if aliases:
        first += f", aliases {aliases},"
    first += f" is a {kind}"
    if human and mouse and human.lower() != mouse.lower():
        first += f". The human symbol is {human} and the mouse symbol is {mouse}"
    elif mouse and not human:
        first += " in the mouse"
    elif human and not mouse:
        first += " in human"
    first += ". The gene record gives this official description and does not establish a more specific molecular function."
    second = f"{symbol} has not been studied in sepsis."
    return first + "\n\n" + second


def write_doc(con: sqlite3.Connection) -> None:
    os.makedirs(os.path.dirname(DOC), exist_ok=True)
    tmp = DOC + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        handle.write("# Gene summaries\n\n")
        handle.write("Official human genes from org.Hs.eg.db and mouse genes from org.Mm.eg.db.\n")
        handle.write("A search matches the gene symbol after removing punctuation and case.\n")
        handle.write("IL-1β, IL1B, and Il1b use the same entry.\n")
        handle.write("Paragraph 1 is the name, aliases, and basic function.\n")
        handle.write("Paragraph 2 describes sepsis research when the literature contains the gene.\n")
        handle.write("Otherwise it states that the gene has not been studied in sepsis.\n\n")
        for key, text in con.execute("SELECT gene_key, text FROM summary ORDER BY gene_key"):
            handle.write(f"## {key}\n\n{text.strip()}\n\n")
    os.replace(tmp, DOC)


def call_llm(cards: list[dict], api_key: str, base_url: str, model: str) -> list[dict]:
    slim = []
    for card in cards:
        slim.append(
            {
                "gene_key": card["gene_key"],
                "human_symbol": card["human_symbol"],
                "human_name": card["human_name"],
                "mouse_symbol": card["mouse_symbol"],
                "mouse_name": card["mouse_name"],
                "aliases": card["aliases"],
                "sepsis": "none",
            }
        )
    body = {
        "model": model,
        "temperature": 0.2,
        "max_tokens": 4000,
        "thinking": {"type": "disabled"},
        "messages": [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": json.dumps(slim, ensure_ascii=False)},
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
                payload = json.loads(resp.read().decode("utf-8"))
            content = payload["choices"][0]["message"]["content"]
            content = content.replace("```json", "").replace("```", "").strip()
            start, end = content.find("{"), content.rfind("}")
            if start < 0 or end < start:
                raise ValueError("no json")
            parsed = json.loads(content[start : end + 1])
            items = parsed.get("items") if isinstance(parsed, dict) else parsed
            if not isinstance(items, list):
                raise ValueError("items missing")
            return items
        except (urllib.error.URLError, TimeoutError, ValueError, KeyError, json.JSONDecodeError) as exc:
            last = str(exc)
            time.sleep(min(2 ** attempt, 12))
    raise RuntimeError(last or "llm failed")


def acceptable(text: str) -> bool:
    body = (text or "").strip()
    if "\n\n" not in body or len(body) < 180:
        return False
    second = body.split("\n\n", 1)[1].lower()
    return "not been studied in sepsis" in second or "has not been studied in sepsis" in second


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--batch", type=int, default=6)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--skip-doc", action="store_true")
    args = parser.parse_args()
    load_env(ENV)
    api_key = os.environ.get("MINIMAX_API_KEY") or os.environ.get("LLM_API_KEY") or ""
    if not api_key:
        raise SystemExit("MINIMAX_API_KEY not set")
    base_url = os.environ.get("LLM_BASE_URL", "https://api.minimaxi.com/v1")
    model = os.environ.get("LLM_MODEL", "MiniMax-M3")

    con = connect()
    n_seed = seed_existing(con)
    cards = load_catalog()
    have = {row[0] for row in con.execute("SELECT gene_key FROM summary")}
    templated = 0
    batch_rows = []
    for key, card in cards.items():
        if key in have or coding(card):
            continue
        batch_rows.append((key, template(card), "record"))
        if len(batch_rows) >= 2000:
            con.executemany("INSERT OR IGNORE INTO summary(gene_key, text, kind) VALUES (?, ?, ?)", batch_rows)
            templated += len(batch_rows)
            batch_rows = []
    if batch_rows:
        con.executemany("INSERT OR IGNORE INTO summary(gene_key, text, kind) VALUES (?, ?, ?)", batch_rows)
        templated += len(batch_rows)
    con.commit()
    have = {row[0] for row in con.execute("SELECT gene_key FROM summary")}
    pending = [cards[key] for key in sorted(cards) if coding(cards[key]) and key not in have]
    if args.limit > 0:
        pending = pending[: args.limit]
    print(
        f"catalog={len(cards)} seeded={n_seed} templated={templated} coding_pending={len(pending)}",
        flush=True,
    )
    if not args.skip_doc:
        write_doc(con)
        print("doc written", flush=True)

    batch = max(1, args.batch)
    done = 0
    for i in range(0, len(pending), batch):
        chunk = pending[i : i + batch]
        try:
            items = call_llm(chunk, api_key, base_url, model)
        except RuntimeError as exc:
            print(f"batch failed {chunk[0]['gene_key']}: {exc}", flush=True)
            items = []
        by_key = {str(item.get("gene_key") or ""): str(item.get("summary") or "").strip() for item in items}
        for card in chunk:
            text = by_key.get(card["gene_key"], "").replace("\r\n", "\n")
            if not acceptable(text):
                try:
                    retry = call_llm([card], api_key, base_url, model)
                    text = str((retry[0] or {}).get("summary") or "").strip().replace("\r\n", "\n") if retry else text
                except RuntimeError:
                    pass
            if acceptable(text):
                con.execute(
                    "INSERT OR REPLACE INTO summary(gene_key, text, kind) VALUES (?, ?, 'function')",
                    (card["gene_key"], text),
                )
        con.commit()
        done += len(chunk)
        print(f"saved {done}/{len(pending)}", flush=True)
        if done % 300 == 0 and not args.skip_doc:
            write_doc(con)
    if not args.skip_doc:
        write_doc(con)
    total = con.execute("SELECT count(*) FROM summary").fetchone()[0]
    print(f"ready {total}", flush=True)
    con.close()


if __name__ == "__main__":
    main()
