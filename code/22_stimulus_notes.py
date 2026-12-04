#!/usr/bin/env python3
"""Rewrite external-stimulus notes as 1–2 sentences about the two groups and the stimulus."""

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
INP = os.path.join(ROOT, "data", "clinical_info", "stimulus_note_input.json")
OUT = os.path.join(ROOT, "data", "clinical_info", "stimulus_notes.json")
CSV = os.path.join(ROOT, "data", "clinical_info", "stimulus_clinical_info_en.csv")
ENV = os.path.normpath(os.path.join(ROOT, "..", "2.code", ".minimax_env"))

SYSTEM = (
    "You rewrite external-stimulus notes for a public database. "
    "Each item has a current English note, the stimulus name, case and control labels, "
    "and a Chinese remark about the two groups. "
    "Write 1 or 2 fluent English sentences. "
    "State what stimulus effect is being compared, and how the case group differs from the control group "
    "(drug, dose, time, tissue, pretreatment, or diet). "
    "Keep the species and sample from the current note. "
    "Ignore the administrative phrase 由差异表达迁入外部刺激. Do not say the row was moved from another table. "
    "If the remark says the arms are parallel stimuli, or that there is no untreated control, say that. "
    "Translate only facts in the remark, the current note, and the labels. Do not invent doses, times, or sample sizes. "
    "Use the words case group and control group. "
    "Do not mention logFC, p values, or genes. "
    "No title and no line break. "
    'Return JSON only: {"items":[{"id":"...","note":"..."}]}'
)

HAN = re.compile(r"[\u4e00-\u9fff]")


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
    if "logfc" in low or "differential expression" in low:
        return False
    return 1 <= sentences(text) <= 2 and 40 <= len(text) <= 550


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
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(rows, handle, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def clean_note(text: str) -> str:
    text = " ".join(str(text or "").split()).strip().strip('"')
    if text and text[-1] not in ".!?":
        text += "."
    return text


def load_items() -> list[dict]:
    with open(INP, encoding="utf-8") as handle:
        rows = json.load(handle)
    items = []
    for row in rows:
        items.append(
            {
                "id": row["key"],
                "stimulus": row.get("stimulus") or "",
                "current_note": row.get("note") or "",
                "case": row.get("case") or "",
                "control": row.get("control") or "",
                "n_case": row.get("n_case"),
                "n_control": row.get("n_control"),
                "remark": row.get("remark") or "",
            }
        )
    return items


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
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    load_env(ENV)
    items = load_items()
    done: dict[str, str] = {}
    if os.path.exists(OUT):
        with open(OUT, encoding="utf-8") as handle:
            done = {str(k): str(v) for k, v in json.load(handle).items() if v}
    if args.apply:
        missing = [item["id"] for item in items if item["id"] not in done or not acceptable(done[item["id"]])]
        if missing:
            raise SystemExit(f"{len(missing)} notes still missing")
        print(f"applied {apply_csv(done)}", flush=True)
        return
    api_key = os.environ.get("MINIMAX_API_KEY") or os.environ.get("LLM_API_KEY") or ""
    if not api_key:
        raise SystemExit("MINIMAX_API_KEY not set")
    base_url = os.environ.get("LLM_BASE_URL", "https://api.minimaxi.com/v1")
    model = os.environ.get("LLM_MODEL", "MiniMax-M3")
    pending = [item for item in items if not acceptable(done.get(item["id"], ""))]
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
            raw = ""
            if not text:
                try:
                    retry = call_llm([item], api_key, base_url, model)
                    raw = clean_note((retry[0] or {}).get("note") or "") if retry else ""
                    text = raw if acceptable(raw) else ""
                except RuntimeError as exc:
                    print(f"retry failed {item['id']}: {exc}", flush=True)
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
