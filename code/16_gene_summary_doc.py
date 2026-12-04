#!/usr/bin/env python3
"""Sepsis summaries for every retrieved human and mouse gene.

MiniMax writes two paragraphs in the approved IL1B style.
The JSON is what the gene page matches. The Markdown file is the readable document.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from collections import defaultdict

import duckdb

ROOT = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "web", "backend"))
from textmining import tm_key  # noqa: E402

DB = os.path.join(os.path.dirname(__file__), "..", "sepsis_expr_offline.duckdb")
ALIAS = os.path.join(os.path.dirname(__file__), "..", "data", "gene_alias_hs_mm.tsv")
OUT = os.path.join(os.path.dirname(__file__), "..", "data", "tm_gene_summary.json")
DOC = os.path.join(os.path.dirname(__file__), "..", "data", "gene_sepsis_summaries.md")
ENV = os.path.join(ROOT, "2.code", ".minimax_env")

CLASSIC = {"LPS", "CLP", "LIPOPOLYSACCHARIDE", "ENDOTOXIN", "CECALLIGATION", "CECALLIGATIONANDPUNCTURE"}

SYSTEM = (
    "You write the summary shown on a gene page in a sepsis database. "
    "Use two paragraphs and no title. Separate the paragraphs with one blank line. "
    "Paragraph 1: gene symbol, official name, aliases, mouse symbol when it differs, and the basic function of the protein. "
    "Basic function may use established biology. Do not invent sepsis findings in paragraph 1. "
    "Paragraph 2: current sepsis research, using only the supplied sentences and facts. "
    "Focus on which drugs change the gene. Ignore LPS, CLP, and other classic models; they are not drugs. "
    "Then say which genes regulate it, which genes it regulates, and the downstream effects supported by the sentences. "
    "If it regulates no genes here, say that the papers treat it as a downstream mediator rather than inventing targets. "
    "If a list is empty, say so briefly. Do not invent drugs, genes, pathways, or numbers. "
    "Do not say database, table, records, listed, or extract. "
    "About 130 to 180 words. "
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


def clean(value: str | None) -> str:
    text = (value or "").strip()
    if text.lower() in {"", "na", "none", "n/a", "null"}:
        return ""
    return text


def clip(value: str, n: int = 220) -> str:
    text = " ".join(clean(value).split())
    if len(text) <= n:
        return text
    return text[: n - 1].rstrip() + "…"


def classic_drug(name: str) -> bool:
    key = tm_key(name)
    low = (name or "").lower()
    return key in CLASSIC or "lipopolysaccharide" in low or "cecal ligation" in low


def load_alias() -> dict[str, dict]:
    index: dict[str, dict] = {}
    with open(ALIAS, encoding="utf-8") as handle:
        header = handle.readline().rstrip("\n").split("\t")
        cols = {name: i for i, name in enumerate(header)}
        for line in handle:
            parts = line.rstrip("\n").split("\t")
            if len(parts) <= cols["SYMBOL"]:
                continue
            symbol = parts[cols["SYMBOL"]]
            species = parts[cols["species"]]
            name = clean(parts[cols["GENENAME"]]) if "GENENAME" in cols else ""
            alias = clean(parts[cols["ALIAS"]]) if "ALIAS" in cols else ""
            key = tm_key(symbol)
            if not key:
                continue
            slot = index.setdefault(key, {"human": None, "mouse": None, "aliases": []})
            bucket = slot[species]
            if bucket is None:
                bucket = {"symbol": symbol, "name": name, "aliases": []}
                slot[species] = bucket
            elif symbol.lower() == key.lower() or (bucket["symbol"].lower() != key.lower() and symbol.lower() < bucket["symbol"].lower()):
                if symbol.lower() == key.lower():
                    bucket["symbol"] = symbol
                    if name:
                        bucket["name"] = name
            if alias and alias.lower() not in {symbol.lower(), bucket["symbol"].lower()}:
                bucket["aliases"].append(alias)
    for slot in index.values():
        seen = []
        for species in ("human", "mouse"):
            bucket = slot[species]
            if not bucket:
                continue
            for alias in bucket["aliases"]:
                if alias.lower() not in {x.lower() for x in seen} and alias.lower() != bucket["symbol"].lower():
                    seen.append(alias)
        slot["aliases"] = seen[:8]
    return index


def load_cards(con: duckdb.DuckDBPyConnection, alias: dict[str, dict]) -> list[dict]:
    names: dict[str, list[tuple[str, int]]] = defaultdict(list)
    for key, gene, n in con.execute(
        """
        SELECT gene_key, gene, count(DISTINCT pubmed_id)
        FROM tm_text
        WHERE gene_key IS NOT NULL AND gene_key <> ''
        GROUP BY 1, 2
        """
    ).fetchall():
        names[key].append((gene or key, int(n)))
    papers = {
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

    regulators: dict[str, list[dict]] = defaultdict(list)
    targets: dict[str, list[dict]] = defaultdict(list)
    for src, tgt, src_name, tgt_name, rel, pathway, sentence, n in con.execute(
        """
        SELECT source_key, target_key,
               arg_max(source, confidence), arg_max(target, confidence),
               arg_max(relation, confidence), arg_max(axis, confidence),
               arg_max(sentence, confidence), count(DISTINCT pubmed_id)
        FROM tm_edge
        WHERE source_is_gene AND target_is_gene AND source_key <> target_key
        GROUP BY 1, 2
        """
    ).fetchall():
        item_up = {
            "gene": src_name or src,
            "relation": clean(rel) or "regulates",
            "pathway": clean(pathway),
            "sentence": clip(sentence or ""),
            "n": int(n),
        }
        item_down = {
            "gene": tgt_name or tgt,
            "relation": clean(rel) or "regulates",
            "pathway": clean(pathway),
            "sentence": clip(sentence or ""),
            "n": int(n),
        }
        regulators[tgt].append(item_up)
        targets[src].append(item_down)

    drugs: dict[str, list[dict]] = defaultdict(list)
    for key, drug, rel, sentence, n in con.execute(
        """
        SELECT gene_key, drug, arg_max(relation, confidence), arg_max(evidence, confidence),
               count(DISTINCT pubmed_id)
        FROM tm_drug
        WHERE gene_key IS NOT NULL AND gene_key <> ''
        GROUP BY 1, 2
        """
    ).fetchall():
        if classic_drug(drug or ""):
            continue
        drugs[key].append(
            {"drug": drug, "relation": clean(rel), "sentence": clip(sentence or ""), "n": int(n)}
        )

    effects: dict[str, list[dict]] = defaultdict(list)
    for key, expr, effect, pathway, tissue, species, sentence, n in con.execute(
        """
        SELECT gene_key, expression_direction, effect, pathway, tissue, species,
               arg_max(evidence, confidence), count(DISTINCT pubmed_id)
        FROM tm_context
        WHERE gene_key IS NOT NULL AND gene_key <> ''
        GROUP BY 1, 2, 3, 4, 5, 6
        """
    ).fetchall():
        if not clip(sentence or ""):
            continue
        effects[key].append(
            {
                "expression": clean(expr),
                "effect": clean(effect),
                "pathway": clean(pathway),
                "tissue": clean(tissue),
                "species": clean(species),
                "sentence": clip(sentence or ""),
                "n": int(n),
            }
        )

    def take(rows: list[dict], limit: int) -> list[dict]:
        rows = sorted(rows, key=lambda item: -item.get("n", 0))
        out = []
        seen = set()
        for row in rows:
            label = (row.get("gene") or row.get("drug") or row.get("sentence") or "").lower()
            if label in seen:
                continue
            seen.add(label)
            kept = {k: v for k, v in row.items() if v not in ("", None, "na")}
            out.append(kept)
            if len(out) >= limit:
                break
        return out

    cards = []
    for key, n_papers in sorted(papers.items(), key=lambda item: -item[1]):
        info = alias.get(key, {})
        human = info.get("human") or {}
        mouse = info.get("mouse") or {}
        display = sorted(names.get(key, [(key, 0)]), key=lambda item: -item[1])[0][0]
        cards.append(
            {
                "gene_key": key,
                "display": display,
                "human_symbol": human.get("symbol", ""),
                "human_name": human.get("name", ""),
                "mouse_symbol": mouse.get("symbol", ""),
                "mouse_name": mouse.get("name", ""),
                "aliases": info.get("aliases", []),
                "papers": n_papers,
                "regulated_by": take(regulators.get(key, []), 6),
                "regulates": take(targets.get(key, []), 6),
                "drugs": take(drugs.get(key, []), 8),
                "effects": take(effects.get(key, []), 6),
            }
        )
    return cards


def call_llm(cards: list[dict], api_key: str, base_url: str, model: str) -> list[dict]:
    slim = []
    for card in cards:
        slim.append(
            {
                "gene_key": card["gene_key"],
                "display": card["display"],
                "human_symbol": card["human_symbol"],
                "human_name": card["human_name"],
                "mouse_symbol": card["mouse_symbol"],
                "mouse_name": card["mouse_name"],
                "aliases": card["aliases"],
                "regulated_by": card["regulated_by"],
                "regulates": card["regulates"],
                "drugs": card["drugs"],
                "effects": card["effects"],
            }
        )
        if card.get("do_not_mention"):
            slim[-1]["do_not_mention"] = card["do_not_mention"]
    body = {
        "model": model,
        "temperature": 0.2,
        "max_tokens": 2200,
        "thinking": {"type": "disabled"},
        "messages": [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": "FACTS:\n" + json.dumps(slim, ensure_ascii=False)},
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


def ready(text: str) -> bool:
    return "\n\n" in (text or "") and len(text) > 280


def looks_like_name(token: str) -> bool:
    if len(token) < 3:
        return False
    if any(ch.isdigit() for ch in token):
        return True
    if token.isupper():
        return True
    if any(ch.isupper() for ch in token[1:]):
        return True
    return any(ch in token for ch in "κβγΚΒΓ")


def ungrounded(text: str, card: dict) -> list[str]:
    parts = text.split("\n\n", 1)
    if len(parts) < 2:
        return ["MISSING_PARAGRAPH"]
    blob = json.dumps(
        {
            "regulated_by": card.get("regulated_by"),
            "regulates": card.get("regulates"),
            "drugs": card.get("drugs"),
            "effects": card.get("effects"),
            "display": card.get("display"),
            "symbols": [card.get("human_symbol"), card.get("mouse_symbol"), card.get("gene_key")],
        },
        ensure_ascii=False,
    ).lower()
    blob_flat = blob.replace("-", "").replace(" ", "")
    bad = []
    for token in re.findall(r"[A-Za-z0-9κβγΚΒΓ][A-Za-z0-9κβγΚΒΓ\-]{1,}", parts[1]):
        if not looks_like_name(token):
            continue
        flat = token.lower().replace("-", "")
        if flat in blob_flat or token.lower() in blob:
            continue
        if flat not in bad:
            bad.append(flat)
    return bad


def write_doc(path: str, rows: dict[str, str]) -> None:
    lines = [
        "# Sepsis gene summaries",
        "",
        "Human and mouse genes retrieved in the sepsis text-mining set.",
        "A search matches the gene symbol after removing punctuation and case.",
        "IL-1β, IL1B, and Il1b use the same entry.",
        "Each entry has two paragraphs: identity and function, then the sepsis literature.",
        "LPS and CLP are omitted because they are classic models, not drugs.",
        "",
    ]
    for key in sorted(rows):
        lines.append(f"## {key}")
        lines.append("")
        lines.append(rows[key].strip())
        lines.append("")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines))
    os.replace(tmp, path)


def save(rows: dict[str, str]) -> None:
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    tmp = OUT + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(rows, handle, ensure_ascii=False, indent=1)
    os.replace(tmp, OUT)
    write_doc(DOC, rows)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--batch", type=int, default=3)
    parser.add_argument("--only", default="")
    args = parser.parse_args()
    load_env(ENV)
    api_key = os.environ.get("MINIMAX_API_KEY") or os.environ.get("LLM_API_KEY") or ""
    if not api_key:
        raise SystemExit("MINIMAX_API_KEY not set")
    base_url = os.environ.get("LLM_BASE_URL", "https://api.minimaxi.com/v1")
    model = os.environ.get("LLM_MODEL", "MiniMax-M3")

    alias = load_alias()
    con = duckdb.connect(DB, read_only=True)
    cards = load_cards(con, alias)
    con.close()
    if args.only:
        want = {tm_key(x) for x in args.only.split(",") if x.strip()}
        cards = [c for c in cards if c["gene_key"] in want]
    elif args.limit > 0:
        cards = cards[: args.limit]

    done: dict[str, str] = {}
    if os.path.exists(OUT):
        with open(OUT, encoding="utf-8") as handle:
            done = {str(k): str(v) for k, v in json.load(handle).items() if v}
    pending = [c for c in cards if not ready(done.get(c["gene_key"], ""))]
    print(f"genes={len(cards)} pending={len(pending)}", flush=True)
    batch = max(1, args.batch)
    for i in range(0, len(pending), batch):
        chunk = pending[i : i + batch]
        try:
            items = call_llm(chunk, api_key, base_url, model)
        except RuntimeError as exc:
            print(f"batch failed {chunk[0]['gene_key']}: {exc}", flush=True)
            items = []
        by_key = {
            str(item.get("gene_key") or ""): str(item.get("summary") or "").strip()
            for item in items
        }
        for card in chunk:
            text = by_key.get(card["gene_key"], "").replace("\r\n", "\n")
            extra = ungrounded(text, card) if text else ["MISSING"]
            if extra:
                card = {**card, "do_not_mention": extra[:12]}
                try:
                    retry = call_llm([card], api_key, base_url, model)
                    text = str((retry[0] or {}).get("summary") or "").strip() if retry else text
                except RuntimeError:
                    pass
            if ready(text):
                done[card["gene_key"]] = text
        save(done)
        print(f"saved {min(i + batch, len(pending))}/{len(pending)}", flush=True)
    print(f"ready {sum(1 for c in cards if ready(done.get(c['gene_key'], '')))}", flush=True)


if __name__ == "__main__":
    main()
