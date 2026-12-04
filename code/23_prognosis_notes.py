#!/usr/bin/env python3
"""Rewrite prognosis OR/HR notes as 1–2 sentences with sample size and the remark."""

from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request

ROOT = os.path.normpath(os.path.join(os.path.dirname(__file__), ".."))
INP = os.path.join(ROOT, "data", "clinical_info", "prognosis_note_input.json")
OUT = os.path.join(ROOT, "data", "clinical_info", "prognosis_notes.json")
ENV = os.path.normpath(os.path.join(ROOT, "..", "2.code", ".minimax_env"))

SYSTEM = (
    "You rewrite prognosis notes for a public database. "
    "Each item is one logistic odds ratio or one Cox hazard ratio for death versus survival. "
    "Write 1 or 2 fluent English sentences. "
    "The note must begin with the given kind and a period, exactly \"Odds ratio.\" or \"Hazard ratio.\" "
    "Keep the species and sample. "
    "State how the case group differs from the control group, and give both sample sizes "
    "as plain numbers in the sentence, such as \"a case group of 52 patients who died and a control group of 293 who survived\". "
    "Use n_case and n_control as those counts. Do not write the words n_case or n_control. "
    "Do not replace those counts with any other number. "
    "Use the words case group and control group. "
    "After the kind, continue with the species and sample, such as \"Human whole blood\". "
    "Translate the endpoint, age group, septic shock, sampling day, and every exclusion stated "
    "in the remark or the comparison, including healthy controls, SIRS, later time points, and samples left out. "
    "Ignore reanalysis dates, the phrase 纯化后重分析, and any count of significant genes. "
    "If pooled is true, this is one combined model: use only n_case and n_control, "
    "and do not quote a site-specific count. "
    "Do not mention logFC, p values, FDR, or genes. Do not invent doses, times, or sample sizes. "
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


def has_count(text: str, n: int, times: int = 1) -> bool:
    return len(re.findall(rf"\b{int(n)}\b", text)) >= times


def acceptable(text: str, item: dict) -> bool:
    if not text or HAN.search(text):
        return False
    kind = str(item.get("kind") or "")
    if not text.startswith(kind + "."):
        return False
    low = text.lower()
    if "case group" not in low or "control group" not in low:
        return False
    if "logfc" in low or "n_case" in low or "n_control" in low or "fdr" in low or re.search(r"\bp\s*[<=>]", low):
        return False
    n_case = int(item["n_case"])
    n_control = int(item["n_control"])
    if n_case == n_control:
        if not has_count(text, n_case, 2):
            return False
    elif not (has_count(text, n_case) and has_count(text, n_control)):
        return False
    return 1 <= sentences(text) <= 2 and 40 <= len(text) <= 700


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
        return json.load(handle)


def main() -> None:
    load_env(ENV)
    items = load_items()
    by_id = {item["id"]: item for item in items}
    done: dict[str, str] = {}
    if os.path.exists(OUT):
        with open(OUT, encoding="utf-8") as handle:
            done = {str(k): str(v) for k, v in json.load(handle).items() if v}
    api_key = os.environ.get("MINIMAX_API_KEY") or os.environ.get("LLM_API_KEY") or ""
    if not api_key:
        raise SystemExit("MINIMAX_API_KEY not set")
    base_url = os.environ.get("LLM_BASE_URL", "https://api.minimaxi.com/v1")
    model = os.environ.get("LLM_MODEL", "MiniMax-M3")
    pending = [item for item in items if not acceptable(done.get(item["id"], ""), item)]
    print(f"rows={len(items)} pending={len(pending)} done={len(done)}", flush=True)
    batch: list[dict] = []

    def take(result: list[dict]) -> dict[str, str]:
        got = {}
        for item in result:
            text = clean_note(item.get("note") or "")
            src = by_id.get(str(item.get("id") or ""))
            if src and acceptable(text, src):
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
                    text = raw if acceptable(raw, item) else ""
                except RuntimeError as exc:
                    print(f"retry failed {item['id']}: {exc}", flush=True)
            if text:
                done[item["id"]] = text
            else:
                print(f"dropped {item['id']} :: {raw[:240]}", flush=True)
        save(OUT, done)
        print(f"saved {len(done)}/{len(items)}", flush=True)
        batch = []

    for item in pending:
        batch.append(item)
        if len(batch) >= 6:
            flush()
    flush()
    missing = [item["id"] for item in items if item["id"] not in done]
    if missing:
        raise SystemExit("missing " + ", ".join(missing))


if __name__ == "__main__":
    main()
