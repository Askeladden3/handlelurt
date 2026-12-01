#!/usr/bin/env python3
"""Benchmark the local LLM on real flyer pages.

Sends the same N flyer pages to llama-server under several settings
("presets" x batch sizes) and measures where the time goes:

  prefill   reading the prompt, including encoding the images
  thinking  reasoning tokens generated before the answer
  answer    the JSON with the deals

It also records how many deals each setting extracts and how well they
agree with the first setting, so speed can be weighed against quality.

The request is built exactly like production: same prompts.txt, same
"Image index N, Store S:" labels, same JSON schema, and the same
gemini_contents_to_messages() image encoding from src/flyer_analysis.py.
Prompt caching is turned off, so every setting pays for its own prefill.

Usage (from the repo root, with LLM_BASE_URL set, e.g.
http://llm.lan.fuhr.no:8080/v1):

  uv run python bench/bench_llm.py --images src/temp_output/bilder \
      --store kiwi --pages 8 --presets stock,no-think --batch-sizes 1,4

Writes bench/out/{summary.md,calls.csv,outputs/...}.
"""
import argparse
import csv
import json
import os
import re
import sys
import time
from collections import defaultdict

import requests
from PIL import Image

SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src")
sys.path.insert(0, SRC)
from flyer_analysis import gemini_contents_to_messages  # noqa: E402
from pydantic_models import FlyerBatch  # noqa: E402

# Extra request fields per preset. "stock" sends nothing extra, so the
# server defaults apply: thinking on, temperature 1.0 (what production uses).
PRESETS = {
    "stock": {},
    "think-low": {"reasoning_effort": "low"},
    "no-think": {"chat_template_kwargs": {"enable_thinking": False}},
    "no-think-t07": {
        "chat_template_kwargs": {"enable_thinking": False},
        "temperature": 0.7,
        "top_p": 0.8,
    },
}


def page_no(path):
    return int(os.path.splitext(os.path.basename(path))[0].split("_")[-1])


def pick_pages(images_dir, store, n):
    files = [
        os.path.join(images_dir, f)
        for f in os.listdir(images_dir)
        if f.startswith(store + "_") and f.lower().endswith((".jpg", ".jpeg", ".png"))
    ]
    files.sort(key=page_no)
    if not files:
        sys.exit(f"No images for store '{store}' in {images_dir}")
    return files[:n]


def count_tokens(root, text):
    if not text:
        return 0
    r = requests.post(f"{root}/tokenize", json={"content": text}, timeout=60)
    r.raise_for_status()
    return len(r.json()["tokens"])


def norm(name):
    return re.sub(r"\W+", " ", (name or "").lower()).strip()


def run_call(base, root, prompt, store, paths, preset, max_tokens):
    contents = [prompt, []]
    for p in paths:
        contents[1].append(f"Image index {page_no(p)}, Store {store}:")
        contents[1].append(Image.open(p))
    body = {
        "model": "local",
        "messages": gemini_contents_to_messages(contents),
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "FlyerBatch", "schema": FlyerBatch.model_json_schema()},
        },
        "max_tokens": max_tokens,
        "cache_prompt": False,
        **PRESETS[preset],
    }
    t0 = time.monotonic()
    r = requests.post(f"{base}/chat/completions", json=body, timeout=3 * 3600)
    wall = time.monotonic() - t0
    r.raise_for_status()
    d = r.json()
    choice = d["choices"][0]
    msg = choice["message"]
    content = msg.get("content") or ""
    reasoning = msg.get("reasoning_content") or ""
    t = d.get("timings", {})
    deals, valid = [], False
    try:
        deals = [x.model_dump(mode="json") for x in FlyerBatch.model_validate_json(content).deals]
        valid = True
    except Exception:
        pass
    reasoning_tok = count_tokens(root, reasoning)
    return {
        "wall_s": wall,
        "prompt_tok": t.get("prompt_n", d.get("usage", {}).get("prompt_tokens", 0)),
        "prefill_s": t.get("prompt_ms", 0) / 1000,
        "gen_tok": t.get("predicted_n", d.get("usage", {}).get("completion_tokens", 0)),
        "gen_s": t.get("predicted_ms", 0) / 1000,
        "reasoning_tok": reasoning_tok,
        "finish": choice.get("finish_reason"),
        "valid_json": valid,
        "deals": deals,
        "content": content,
        "reasoning": reasoning,
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--images", default="src/temp_output/bilder")
    ap.add_argument("--store", required=True)
    ap.add_argument("--pages", type=int, default=8)
    ap.add_argument("--presets", default="stock,no-think,think-low")
    ap.add_argument("--batch-sizes", default="1,4")
    ap.add_argument("--max-tokens", type=int, default=24000,
                    help="cap on generated tokens per call (thinking + answer)")
    ap.add_argument("--prompt", default=os.path.join(SRC, "prompts.txt"))
    ap.add_argument("--out", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "out"))
    a = ap.parse_args()

    base = os.environ.get("LLM_BASE_URL", "").rstrip("/")
    if not base:
        sys.exit("LLM_BASE_URL is not set (e.g. http://llm.lan.fuhr.no:8080/v1)")
    root = re.sub(r"/v1$", "", base)
    presets = [p.strip() for p in a.presets.split(",") if p.strip()]
    for p in presets:
        if p not in PRESETS:
            sys.exit(f"Unknown preset '{p}'. Known: {', '.join(PRESETS)}")
    sizes = [int(s) for s in a.batch_sizes.split(",")]
    with open(a.prompt, encoding="utf-8") as f:
        prompt = f.read()
    pages = pick_pages(a.images, a.store, a.pages)
    n = len(pages)
    sizes_px = [Image.open(p).size for p in pages]
    print(f"{n} pages of {a.store}: {[os.path.basename(p) for p in pages]}")
    print(f"image sizes (px): {sizes_px}\n")

    os.makedirs(os.path.join(a.out, "outputs"), exist_ok=True)
    rows, cells = [], []
    for preset in presets:
        for bs in sizes:
            cell = f"{preset}/b{bs}"
            cell_deals = []
            calls = []
            for i in range(0, n, bs):
                chunk = pages[i:i + bs]
                label = f"{cell} pages {page_no(chunk[0])}-{page_no(chunk[-1])}"
                print(f"[{time.strftime('%H:%M:%S')}] {label} ...", flush=True)
                try:
                    c = run_call(base, root, prompt, a.store, chunk, preset, a.max_tokens)
                except Exception as e:
                    print(f"    FAILED: {e}", flush=True)
                    c = {"wall_s": 0, "prompt_tok": 0, "prefill_s": 0, "gen_tok": 0, "gen_s": 0,
                         "reasoning_tok": 0, "finish": f"error: {e}"[:80], "valid_json": False,
                         "deals": [], "content": "", "reasoning": ""}
                c["pages"] = len(chunk)
                print(f"    {c['wall_s']:.0f}s wall | prefill {c['prompt_tok']} tok {c['prefill_s']:.0f}s"
                      f" | gen {c['gen_tok']} tok ({c['reasoning_tok']} thinking) {c['gen_s']:.0f}s"
                      f" | {len(c['deals'])} deals | finish={c['finish']} valid={c['valid_json']}", flush=True)
                fn = os.path.join(a.out, "outputs", f"{preset}_b{bs}_p{page_no(chunk[0])}.json")
                with open(fn, "w", encoding="utf-8") as f:
                    json.dump({"reasoning": c["reasoning"], "content": c["content"]}, f, ensure_ascii=False, indent=1)
                rows.append({"preset": preset, "batch": bs, "first_page": page_no(chunk[0]), "pages": len(chunk),
                             **{k: (round(v, 1) if isinstance(v, float) else v) for k, v in c.items()
                                if k not in ("deals", "content", "reasoning")},
                             "deals": len(c["deals"])})
                calls.append(c)
                cell_deals += c["deals"]
            cells.append((cell, calls, cell_deals))

    with open(os.path.join(a.out, "calls.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)

    def keyset(deals):
        return {(str(d.get("image_index")), norm(d.get("name"))) for d in deals}

    ref_name, _, ref_deals = cells[0]
    ref = keyset(ref_deals)
    hdr = ("| setting | wall total | s/page | prefill s/page | thinking tok/page | answer tok/page "
           f"| decode tok/s | deals/page | bad calls | overlap w/ {ref_name} |")
    lines = [f"# LLM benchmark: {n} pages of {a.store}", "",
             f"Pages: {', '.join(os.path.basename(p) for p in pages)}  ",
             f"max_tokens={a.max_tokens}, cache_prompt=false", "", hdr, "|" + "---|" * 10]
    for cell, calls, deals in cells:
        wall = sum(c["wall_s"] for c in calls)
        pre = sum(c["prefill_s"] for c in calls)
        gen_tok = sum(c["gen_tok"] for c in calls)
        gen_s = sum(c["gen_s"] for c in calls)
        think = sum(c["reasoning_tok"] for c in calls)
        bad = sum(1 for c in calls if not c["valid_json"] or c["finish"] != "stop")
        ks = keyset(deals)
        overlap = len(ks & ref) / max(1, len(ks | ref))
        lines.append(
            f"| {cell} | {wall/60:.1f} min | {wall/n:.0f} | {pre/n:.0f} | {think/n:.0f} | {(gen_tok-think)/n:.0f} "
            f"| {gen_tok/gen_s if gen_s else 0:.0f} | {len(deals)/n:.1f} | {bad}/{len(calls)} | {overlap:.0%} |")
    lines += ["", "- **prefill**: prompt processing incl. image encoding (llama-server `timings.prompt_ms`).",
              "- **thinking/answer tok**: generated tokens split into reasoning and JSON.",
              "- **bad calls**: invalid JSON or not finished (`length` = hit max_tokens).",
              "- **overlap**: Jaccard of (page, normalized name) vs the first setting. Rough agreement, not accuracy.",
              "- Raw reasoning + JSON per call: `outputs/`. Per-call numbers: `calls.csv`."]
    summary = "\n".join(lines)
    with open(os.path.join(a.out, "summary.md"), "w") as f:
        f.write(summary + "\n")
    print("\n" + summary)


if __name__ == "__main__":
    main()
