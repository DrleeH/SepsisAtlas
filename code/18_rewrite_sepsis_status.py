#!/usr/bin/env python3
"""Rewrite only the sepsis-research paragraph, keeping the stored function text.

Facts come from the confidence > 0.9 PubTator relations. MiniMax writes the
second paragraph. The first paragraph is copied from the existing summary.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import time
import urllib.error
import urllib.request
from collections import defaultdict

import duckdb

ROOT = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", ".."))
DB = os.path.join(os.path.dirname(__file__), "..", "sepsis_expr_offline.duckdb")
SQLITE = os.path.join(os.path.dirname(__file__), "..", "data", "gene_summary.sqlite")
JSON_OUT = os.path.join(os.path.dirname(__file__), "..", "data", "tm_gene_summary.json")
ALIAS = os.path.join(os.path.dirname(__file__), "..", "data", "gene_alias_hs_mm.tsv")
ENV = os.path.join(ROOT, "2.code", ".minimax_env")
PROGRESS = os.path.join(os.path.dirname(__file__), "..", "data", "tm_sepsis_status_progress.json")

CLASSIC = {"LPS", "CLP", "LIPOPOLYSACCHARIDE", "ENDOTOXIN", "CECALLIGATION", "CECALLIGATIONANDPUNCTURE"}

SYSTEM = (
    "You write only the sepsis-research paragraph. The general function is already written elsewhere and must not be repeated. "
    "Use the spelling in the gene field. "
    "Write one paragraph of about 90 to 140 words, with no title and no line break. "
    "Open with the gene and the PubMed paper count. "
    "Then write connected sentences, in this order: expression, reported effects, drugs, genes that act on it, genes it acts on, and pathways. "
    "Skip any category whose list is empty. Do not print those category names as labels. "
    "Use only names written in the lists. Do not add a drug, gene, tissue, phenotype, or pathway. "
    "Turn a phrase such as 'inhibited by anakinra' into a normal sentence. "
    "Do not give a count for an individual item, and do not add an interpretation such as complex, detrimental, beneficial, or therapeutic target. "
    "Do not say database, table, records, listed, extract, or facts. "
    'Return JSON only: {"items":[{"gene_key":"...","sepsis":"..."}]}'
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


def tm_key(symbol: str) -> str:
    return "".join(ch for ch in (symbol or "").upper() if ch.isalnum())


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
            elif symbol.lower() == key.lower():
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
                if alias.lower() not in {x.lower() for x in seen}:
                    seen.append(alias)
        slot["aliases"] = seen[:6]
    return index


def function_text(stored: str) -> str:
    first = (stored or "").split("\n\n", 1)[0].strip()
    if not first or first.lower().endswith("has not been studied in sepsis."):
        return ""
    return first


def identity_paragraph(key: str, display: str, info: dict) -> str:
    human = info.get("human") or {}
    mouse = info.get("mouse") or {}
    symbol = human.get("symbol") or mouse.get("symbol") or display or key
    name = human.get("name") or mouse.get("name") or ""
    aliases = [a for a in info.get("aliases") or [] if a.lower() != symbol.lower()][:4]
    alias_bit = f", aliases {', '.join(aliases)}," if aliases else ""
    if human and mouse and human.get("symbol", "").lower() != mouse.get("symbol", "").lower():
        mouse_bit = f" The mouse gene is {mouse.get('symbol')}."
    else:
        mouse_bit = ""
    if name:
        return f"{symbol} ({name}){alias_bit} is the official name in the gene annotation.{mouse_bit}"
    return (
        f"{symbol}{alias_bit} is a gene symbol in the human or mouse annotation."
        " A specific biological function has not been established in the stored gene record."
    )


def top_rows(rows: list[tuple], limit: int) -> list[str]:
    bucket: dict[str, list] = {}
    for label, n in rows:
        text = clean(label)
        if not text:
            continue
        slot = bucket.setdefault(text.lower(), [text, 0])
        slot[1] += int(n)
    ranked = sorted(bucket.values(), key=lambda item: (-item[1], len(item[0]), item[0].lower()))
    return [text for text, _n in ranked[:limit]]


def phrase(relation: str, target: str) -> str:
    return f"{clean(relation).replace('_', ' ')} {clean(target)}".strip()


def pick_effects(rows: list[tuple], limit: int = 4) -> list[str]:
    grouped: dict[str, list[tuple[str, int]]] = defaultdict(list)
    for label, n in rows:
        text = clean(label)
        if not text:
            continue
        grouped[text.split(" ", 1)[0].lower()].append((text, int(n)))
    groups = []
    for items in grouped.values():
        ranked = []
        bucket: dict[str, list] = {}
        for label, n in items:
            slot = bucket.setdefault(label.lower(), [label, 0])
            slot[1] += n
        ranked = sorted(bucket.values(), key=lambda item: (-item[1], len(item[0]), item[0].lower()))
        groups.append((sum(n for _, n in ranked), ranked))
    groups.sort(key=lambda item: -item[0])
    if not groups:
        return []
    slots = [0] * len(groups)
    slots[0] = limit
    if len(groups) > 1 and limit >= 3:
        slots[0] = limit - 1
        slots[1] = 1
    out = []
    for take, (_total, ranked) in zip(slots, groups):
        out.extend(text for text, _n in ranked[:take])
    return out[:limit]


def pathway_family(label: str) -> str:
    text = label.lower().replace("κ", "k").replace("kappa", "k")
    text = text.replace("-", "").replace(" ", "")
    if "nfkb" in text:
        return "nfkb"
    if "inflammasome" in text or "nlrp3" in text:
        return "inflammasome"
    if "mapk" in text or "p38" in text:
        return "mapk"
    return text


def split_phrase(text: str) -> tuple[str, str]:
    lower = text.lower()
    for prefix in ("inhibited by ", "activated by ", "treated with ", "upregulates ", "downregulates ", "activates ", "inhibits ", "binds ", "worsens ", "attenuates "):
        if lower.startswith(prefix):
            return prefix.strip(), text[len(prefix) :].strip()
    parts = text.split(" ", 1)
    return parts[0], parts[1] if len(parts) > 1 else ""


def pick_drugs(rows: list[tuple], limit: int = 5) -> list[str]:
    by_name: dict[str, list] = {}
    for label, n in rows:
        text = clean(label)
        if not text:
            continue
        rel, name = split_phrase(text)
        if not name:
            continue
        slot = by_name.setdefault(name.lower(), {})
        prev = slot.get(rel.lower())
        if prev is None:
            slot[rel.lower()] = [f"{rel} {name}", int(n)]
        else:
            prev[1] += int(n)
    ranked = []
    for slot in by_name.values():
        best = max(slot.values(), key=lambda item: item[1])
        ranked.append((best[0], best[1]))
    ranked.sort(key=lambda item: (-item[1], len(item[0]), item[0].lower()))
    return [text for text, _n in ranked[:limit]]


def pick_pathways(rows: list[tuple], limit: int = 3) -> list[str]:
    families: dict[str, list[tuple[str, int]]] = defaultdict(list)
    for label, n in rows:
        text = clean(label)
        if not text:
            continue
        families[pathway_family(text)].append((text, int(n)))
    chosen = []
    for items in families.values():
        by_rel: dict[str, list] = defaultdict(lambda: [0, ""])
        for text, n in items:
            rel, _name = split_phrase(text)
            slot = by_rel[rel.lower()]
            slot[0] += n
            if not slot[1] or n > 0 and (len(text) < len(slot[1])):
                slot[1] = text
        rel, (total, label) = max(by_rel.items(), key=lambda item: (item[1][0], -len(item[1][1])))
        family_n = sum(n for _t, n in items)
        chosen.append((family_n, total, label or rel))
    chosen.sort(key=lambda item: (-item[0], -item[1], item[2].lower()))
    return [label for _family_n, _rel_n, label in chosen[:limit]]


def load_cards(con: duckdb.DuckDBPyConnection, alias: dict[str, dict], stored: dict[str, str]) -> list[dict]:
    papers = {
        key: (int(n), name or key)
        for key, n, name in con.execute(
            """
            SELECT gene_key, count(DISTINCT pubmed_id), arg_max(gene, confidence)
            FROM tm_text
            WHERE gene_key IS NOT NULL AND gene_key <> ''
            GROUP BY 1
            """
        ).fetchall()
    }
    expression: dict[str, list[tuple[str, int]]] = defaultdict(list)
    effects: dict[str, list[tuple[str, int]]] = defaultdict(list)
    pathways: dict[str, list[tuple[str, int]]] = defaultdict(list)
    for key, relation, target, n in con.execute(
        """
        SELECT source_key, relation, COALESCE(NULLIF(tissue, ''), target), count(DISTINCT pubmed_id)
        FROM tm_record
        WHERE term = 'Gene-Expression' AND source_key <> ''
        GROUP BY 1, 2, 3
        """
    ).fetchall():
        target_name = clean(target)
        label = f"{clean(relation)} in {target_name}".strip() if target_name else clean(relation)
        expression[key].append((label, int(n)))
    for key, relation, target, n in con.execute(
        """
        SELECT source_key, relation, target, count(DISTINCT pubmed_id)
        FROM tm_record
        WHERE term = 'Gene-Effect' AND source_key <> ''
        GROUP BY 1, 2, 3
        """
    ).fetchall():
        effects[key].append((phrase(relation, target), int(n)))
    for key, relation, target, n in con.execute(
        """
        SELECT source_key, relation, target, count(DISTINCT pubmed_id)
        FROM tm_record
        WHERE term = 'Gene-Pathway' AND source_key <> ''
        GROUP BY 1, 2, 3
        """
    ).fetchall():
        pathways[key].append((phrase(relation, target), int(n)))

    drugs: dict[str, list[tuple[str, int]]] = defaultdict(list)
    for key, relation, drug, n in con.execute(
        """
        SELECT gene_key, relation, drug, count(DISTINCT pubmed_id)
        FROM tm_drug
        WHERE gene_key <> ''
        GROUP BY 1, 2, 3
        """
    ).fetchall():
        if classic_drug(drug or ""):
            continue
        drugs[key].append((phrase(relation, drug), int(n)))

    upstream: dict[str, list[tuple[str, int]]] = defaultdict(list)
    downstream: dict[str, list[tuple[str, int]]] = defaultdict(list)
    best_up: dict[tuple[str, str], tuple[str, int]] = {}
    best_down: dict[tuple[str, str], tuple[str, int]] = {}
    for src_key, tgt_key, src_name, tgt_name, rel, n in con.execute(
        """
        SELECT lower(source_key), lower(target_key),
               arg_max(source, confidence), arg_max(target, confidence),
               relation, count(DISTINCT pubmed_id)
        FROM tm_edge
        WHERE source_key <> target_key AND source_key <> '' AND target_key <> ''
        GROUP BY 1, 2, 5
        """
    ).fetchall():
        n = int(n)
        up_label = f"{clean(src_name) or src_key} {clean(rel).replace('_', ' ')}".strip()
        down_label = f"{clean(rel).replace('_', ' ')} {clean(tgt_name) or tgt_key}".strip()
        prev = best_up.get((tgt_key, src_key))
        if prev is None or n > prev[1]:
            best_up[(tgt_key, src_key)] = (up_label, n)
        prev = best_down.get((src_key, tgt_key))
        if prev is None or n > prev[1]:
            best_down[(src_key, tgt_key)] = (down_label, n)
    for (gene_key, _partner), (label, n) in best_up.items():
        upstream[gene_key.upper()].append((label, n))
    for (gene_key, _partner), (label, n) in best_down.items():
        downstream[gene_key.upper()].append((label, n))

    cards = []
    for key, (n_papers, display) in papers.items():
        info = alias.get(key, {})
        human = info.get("human") or {}
        mouse = info.get("mouse") or {}
        display = human.get("symbol") or mouse.get("symbol") or display
        function = function_text(stored.get(key, "")) or identity_paragraph(key, display, info)
        cards.append(
            {
                "gene_key": key,
                "gene": display,
                "papers": n_papers,
                "function": function,
                "expression": top_rows(expression.get(key, []), 4),
                "effects": pick_effects(effects.get(key, []), 4),
                "drugs": pick_drugs(drugs.get(key, []), 5),
                "regulated_by": top_rows(upstream.get(key, []), 4),
                "regulates": top_rows(downstream.get(key, []), 4),
                "pathways": pick_pathways(pathways.get(key, []), 3),
            }
        )
    cards.sort(key=lambda item: -item["papers"])
    return cards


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


def ungrounded(sepsis: str, card: dict) -> list[str]:
    blob = json.dumps(
        {
            **{k: card.get(k) for k in ("gene", "gene_key", "expression", "effects", "drugs", "regulated_by", "regulates", "pathways")},
            "papers": card.get("papers"),
            "allowed": ["PubMed", "sepsis"],
        },
        ensure_ascii=False,
    ).lower()
    flat = blob.replace("-", "").replace(" ", "")
    bad = []
    for token in re.findall(r"[A-Za-z0-9κβγΚΒΓ][A-Za-z0-9κβγΚΒΓ\-]{1,}", sepsis):
        if not looks_like_name(token):
            continue
        token_flat = token.lower().replace("-", "")
        if token.lower() in blob or token_flat in flat:
            continue
        if token_flat not in bad:
            bad.append(token_flat)
    return bad


def call_llm(cards: list[dict], api_key: str, base_url: str, model: str, extra: str = "") -> list[dict]:
    slim = [
        {k: card[k] for k in ("gene_key", "gene", "papers", "expression", "effects", "drugs", "regulated_by", "regulates", "pathways")}
        for card in cards
    ]
    body = {
        "model": model,
        "temperature": 0.2,
        "max_tokens": 2800,
        "thinking": {"type": "disabled"},
        "messages": [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": "FACTS:\n" + json.dumps(slim, ensure_ascii=False) + extra},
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


def load_json(path: str) -> dict[str, str]:
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as handle:
        raw = json.load(handle)
    return {str(k): str(v) for k, v in raw.items() if v}


def save_json(path: str, rows: dict[str, str]) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(rows, handle, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def upsert(con: sqlite3.Connection, key: str, text: str) -> None:
    found = con.execute("SELECT 1 FROM summary WHERE gene_key = ?", [key]).fetchone()
    if found:
        con.execute("UPDATE summary SET text = ?, kind = 'sepsis' WHERE gene_key = ?", [text, key])
    else:
        con.execute(
            "INSERT INTO summary (gene_key, text, kind) VALUES (?, ?, 'sepsis')",
            [key, text],
        )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", default="")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--batch", type=int, default=4)
    args = parser.parse_args()
    load_env(ENV)
    api_key = os.environ.get("MINIMAX_API_KEY") or os.environ.get("LLM_API_KEY") or ""
    if not api_key:
        raise SystemExit("MINIMAX_API_KEY not set")
    base_url = os.environ.get("LLM_BASE_URL", "https://api.minimaxi.com/v1")
    model = os.environ.get("LLM_MODEL", "MiniMax-M3")

    alias = load_alias()
    sql = sqlite3.connect(SQLITE)
    stored = {key: text for key, text in sql.execute("SELECT gene_key, text FROM summary")}
    con = duckdb.connect(DB, read_only=True)
    cards = load_cards(con, alias, stored)
    con.close()
    if args.only:
        want = {tm_key(x) for x in args.only.split(",") if x.strip()}
        cards = [card for card in cards if card["gene_key"] in want]
    elif args.limit > 0:
        cards = cards[: args.limit]

    progress = load_json(PROGRESS)
    summaries = load_json(JSON_OUT)
    if args.only:
        pending = cards
    else:
        pending = [card for card in cards if card["gene_key"] not in progress]
    print(f"genes={len(cards)} pending={len(pending)} model={model}", flush=True)
    batch = max(1, args.batch)
    for i in range(0, len(pending), batch):
        chunk = pending[i : i + batch]
        try:
            items = call_llm(chunk, api_key, base_url, model)
        except RuntimeError as exc:
            print(f"batch failed {chunk[0]['gene_key']}: {exc}", flush=True)
            items = []
        by_key = {
            tm_key(str(item.get("gene_key") or "")): " ".join(str(item.get("sepsis") or "").split())
            for item in items
        }
        for card in chunk:
            sepsis = by_key.get(card["gene_key"], "")
            bad = ungrounded(sepsis, card) if sepsis else ["short"]
            if len(sepsis) < 40 or bad:
                note = "\nThis gene has few facts. Write at least two sentences using only those facts."
                if bad and bad != ["short"]:
                    note = "\nRewrite this gene without these unsupported names: " + ", ".join(bad)
                try:
                    retry = call_llm([card], api_key, base_url, model, extra=note)
                    alt = ""
                    if retry:
                        alt = " ".join(str((retry[0] or {}).get("sepsis") or "").split())
                    alt_bad = ungrounded(alt, card) if alt else ["short"]
                    if len(alt) >= 40 and (not alt_bad or len(alt_bad) < len(bad)):
                        sepsis, bad = alt, alt_bad
                except RuntimeError:
                    pass
            if len(sepsis) < 40:
                print(f"skip {card['gene_key']}", flush=True)
                continue
            if bad:
                print(f"warn {card['gene_key']} {bad}", flush=True)
            text = card["function"].strip() + "\n\n" + sepsis
            progress[card["gene_key"]] = sepsis
            summaries[card["gene_key"]] = text
            upsert(sql, card["gene_key"], text)
        sql.commit()
        save_json(PROGRESS, progress)
        save_json(JSON_OUT, summaries)
        print(f"saved {min(i + batch, len(pending))}/{len(pending)}", flush=True)
    sql.close()
    print(f"ready {len(progress)}", flush=True)


if __name__ == "__main__":
    main()
