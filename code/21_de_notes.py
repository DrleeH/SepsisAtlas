#!/usr/bin/env python3
"""Rewrite differential-expression notes as 1–2 sentences that add case and control."""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import time
import urllib.error
import urllib.request

ROOT = os.path.normpath(os.path.join(os.path.dirname(__file__), ".."))
INP = os.path.join(ROOT, "data", "clinical_info", "de_note_input.json")
OUT = os.path.join(ROOT, "data", "clinical_info", "de_notes.json")
CSV = os.path.join(ROOT, "data", "clinical_info", "de_clinical_info_en.csv")
ENV = os.path.normpath(os.path.join(ROOT, "..", "2.code", ".minimax_env"))

SYSTEM = (
    "You rewrite differential-expression notes for a public database. "
    "Each item has a current English note about the sample and treatment, "
    "English case and control labels, and a Chinese remark that says what the case and control groups are. "
    "Write 1 or 2 fluent English sentences. "
    "Keep the species, sample, tissue, cell type, stimulus, route, dose, and collection time from the current note. "
    "Write that time the same way, such as 12 h or 24 h, and do not replace it with a different time from the remark. "
    "Add a concrete description of the case group and the control group, using only the remark and the supplied labels. "
    "The remark may list several groups from the same dataset. Use only the part that matches this row's case and control. "
    "Translate the remark. Do not invent patients, times, doses, diseases, or sample sizes. "
    "If a sample size is already in the case or control label, you may repeat it. "
    "Use the words case group and control group. "
    "Do not mention logFC, p values, genes, or that positive logFC means higher expression in the case group. "
    "No title and no line break. "
    'Return JSON only: {"items":[{"id":"...","note":"..."}]}'
)

TIME_TOKEN = re.compile(r"\b\d+(?:\.\d+)?\s*(?:h|d)\b", re.I)
HAN = re.compile(r"[\u4e00-\u9fff]")


def keeps_time(current: str, text: str) -> bool:
    low = text.lower()
    compact = low.replace(" ", "")
    for token in TIME_TOKEN.findall(current):
        n = token.lower().replace(" ", "")
        matched = re.match(r"(\d+(?:\.\d+)?)(h|d)$", n)
        if not matched:
            continue
        num, unit = matched.group(1), matched.group(2)
        word = "hour" if unit == "h" else "day"
        forms = (
            f"{num}{unit}",
            f"{num} {word}",
            f"{num} {word}s",
            f"day {num}",
            f"{num} hours" if unit == "h" else f"{num} days",
        )
        if not any(form in low or form.replace(" ", "") in compact for form in forms):
            return False
    return True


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


def sentences(text: str) -> int:
    masked = re.sub(r"\b[A-Z]\.", lambda m: m.group(0)[:-1], text)
    masked = re.sub(r"\b(?:vs|etc|al)\.", lambda m: m.group(0)[:-1], masked)
    parts = [p for p in re.split(r"(?<=[.!?])\s+", masked.strip()) if p.strip()]
    return len(parts)


def acceptable(text: str) -> bool:
    if not text or HAN.search(text):
        return False
    low = text.lower()
    if "case group" not in low or "control group" not in low:
        return False
    if "logfc" in low or low.startswith("note:"):
        return False
    n = sentences(text)
    return 1 <= n <= 2 and 40 <= len(text) <= 500


def call_llm(payload: list[dict], api_key: str, base_url: str, model: str) -> list[dict]:
    body = {
        "model": model,
        "temperature": 0.2,
        "max_tokens": 2200,
        "thinking": {"type": "disabled"},
        "messages": [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": json.dumps({"items": payload}, ensure_ascii=False)},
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


def load_items() -> list[dict]:
    with open(INP, encoding="utf-8") as handle:
        rows = json.load(handle)
    items = []
    for row in rows:
        items.append(
            {
                "id": row["key"],
                "current_note": row.get("note") or "",
                "case": row.get("case") or "",
                "control": row.get("control") or "",
                "remark": row.get("remark") or "",
            }
        )
    return items


def clean_note(text: str) -> str:
    text = " ".join(str(text or "").split())
    text = text.strip().strip('"')
    if text and text[-1] not in ".!?":
        text += "."
    return text


def apply_csv(notes: dict[str, str]) -> int:
    with open(CSV, newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        fieldnames = reader.fieldnames or []
        rows = list(reader)
    changed = 0
    for row in rows:
        key = f"{(row.get('GSE ID') or '').strip()}|{(row.get('Contrast') or '').strip()}"
        text = notes.get(key) or ""
        if text and row.get("Note") != text:
            row["Note"] = text
            changed += 1
    tmp = CSV + ".tmp"
    with open(tmp, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    os.replace(tmp, CSV)
    return changed


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    load_env(ENV)
    items = load_items()
    done: dict[str, str] = {}
    if os.path.exists(OUT):
        with open(OUT, encoding="utf-8") as handle:
            done = {str(k): str(v) for k, v in json.load(handle).items() if v}
    if args.apply:
        missing = [item["id"] for item in items if item["id"] not in done]
        if missing:
            raise SystemExit(f"{len(missing)} notes still missing")
        changed = apply_csv(done)
        print(f"applied {changed}", flush=True)
        return
    api_key = os.environ.get("MINIMAX_API_KEY") or os.environ.get("LLM_API_KEY") or ""
    if not api_key:
        raise SystemExit("MINIMAX_API_KEY not set")
    base_url = os.environ.get("LLM_BASE_URL", "https://api.minimaxi.com/v1")
    model = os.environ.get("LLM_MODEL", "MiniMax-M3")
    pending = [item for item in items if not (acceptable(done.get(item["id"], "")) and keeps_time(item["current_note"], done.get(item["id"], "")))]
    if args.limit > 0:
        pending = pending[: args.limit]
    print(f"rows={len(items)} pending={len(pending)} done={len(done)}", flush=True)
    batch: list[dict] = []

    def take(result: list[dict]) -> dict[str, str]:
        got = {}
        for item in result:
            text = clean_note(item.get("note") or "")
            if acceptable(text):
                got[str(item.get("id") or "")] = text
        return got

    def flush() -> None:
        nonlocal batch
        if not batch:
            return
        try:
            got = take(call_llm(batch, api_key, base_url, model))
        except RuntimeError as exc:
            print(f"batch failed: {exc}", flush=True)
            got = {}
        for item in batch:
            text = got.get(item["id"], "")
            if text and not keeps_time(item["current_note"], text):
                text = ""
            raw = ""
            if not text:
                try:
                    retry = call_llm([item], api_key, base_url, model)
                    raw = clean_note((retry[0] or {}).get("note") or "") if retry else ""
                    text = raw if acceptable(raw) and keeps_time(item["current_note"], raw) else ""
                except RuntimeError as exc:
                    print(f"retry failed {item['id']}: {exc}", flush=True)
                    text = ""
            if text:
                done[item["id"]] = text
            else:
                print(f"dropped {item['id']} :: {raw[:180]}", flush=True)
        save(OUT, done)
        print(f"saved {len(done)}/{len(items)}", flush=True)
        batch = []

    for item in pending:
        batch.append(item)
        if len(batch) >= 6:
            flush()
    flush()


if __name__ == "__main__":
    main()
