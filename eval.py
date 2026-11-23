"""Emoji Movie Night: a tiny eval harness for demonstrating hillclimbing.

Claude sees a string of emoji and must name the movie. We grade with a
normalized exact match against the answer + aliases.

    python eval.py prompts/v1_baseline.txt              # score on the train split
    python eval.py prompts/v2_title_only.txt --split test
    python eval.py prompts/v3_hints.txt --reps 3        # repeat to see the noise
    python eval.py --history                            # leaderboard of every run so far

Responses are cached in .cache/ so re-running a prompt (e.g. live during a
presentation) is instant and gives identical numbers. Use --no-cache to resample.
"""

import argparse
import hashlib
import json
import re
import sys
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import anthropic

ROOT = Path(__file__).parent
DATA = ROOT / "data" / "movies.jsonl"
CACHE = ROOT / ".cache"
RUNS = ROOT / "runs"
HISTORY = RUNS / "history.tsv"
DEFAULT_MODEL = "claude-opus-5-5"


# ---------------------------------------------------------------- grading

def normalize(title: str) -> str:
    """Make 'The Lion King!' and 'lion king' compare equal."""
    t = unicodedata.normalize("NFKD", title)
    t = "".join(c for c in t if not unicodedata.combining(c)).lower()
    t = t.replace("&", " and ")
    t = re.sub(r"\(\d{4}\)", " ", t)          # drop "(1994)"
    t = re.sub(r"[^a-z0-9 ]+", " ", t)        # drop punctuation
    t = re.sub(r"\s+", " ", t).strip()
    t = re.sub(r"^the ", "", t)
    return t


def grade(output: str, case: dict) -> bool:
    """Pass only if the WHOLE output is the title. Chatty answers fail on purpose."""
    accepted = {normalize(a) for a in [case["answer"], *case["aliases"]]}
    return normalize(output) in accepted


# ---------------------------------------------------------------- model call

def ask_claude(client, prompt: str, model: str, effort: str | None) -> dict:
    kwargs = dict(
        model=model,
        max_tokens=16000,
        messages=[{"role": "user", "content": prompt}],
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",  # if the model declines, the API retries on a fallback model
    )
    if effort:
        kwargs["output_config"] = {"effort": effort}
    resp = client.beta.messages.create(**kwargs)
    if resp.stop_reason == "refusal":
        return {"output": "", "model": resp.model, "error": "refusal"}
    text = "".join(b.text for b in resp.content if b.type == "text").strip()
    return {"output": text, "model": resp.model, "error": None,
            "usage": {"input": resp.usage.input_tokens, "output": resp.usage.output_tokens}}


def run_case(client, template, case, rep, model, effort, use_cache):
    prompt = template.replace("{emoji}", case["emoji"])
    key = hashlib.sha256(json.dumps([model, effort, prompt, rep]).encode()).hexdigest()[:24]
    cached = CACHE / f"{key}.json"
    if use_cache and cached.exists():
        result = json.loads(cached.read_text())
    else:
        try:
            result = ask_claude(client, prompt, model, effort)
        except anthropic.APIError as e:
            result = {"output": "", "model": model, "error": f"{type(e).__name__}: {e}"}
        if not result["error"]:
            CACHE.mkdir(exist_ok=True)
            cached.write_text(json.dumps(result, ensure_ascii=False))
    return {**case, "rep": rep, **result, "passed": grade(result["output"], case)}


# ---------------------------------------------------------------- reporting

def short(s: str, n: int = 60) -> str:
    s = s.replace("\n", " ⏎ ")
    return s if len(s) <= n else s[: n - 1] + "…"


def print_history():
    if not HISTORY.exists():
        print("No runs yet.")
        return
    rows = [line.split("\t") for line in HISTORY.read_text().splitlines()[1:]]
    latest = {}
    for when, prompt, split, model, effort, reps, score, n in rows:
        latest[(prompt, split, model, effort)] = (score, n, reps)
    configs = sorted({(p, model, effort) for (p, _, model, effort) in latest})
    print(f"\n{'prompt':<28}{'train':>14}{'test':>14}   model/effort")
    print("-" * 80)
    for p, model, effort in configs:
        cells = []
        for split in ("train", "test"):
            v = latest.get((p, split, model, effort))
            cells.append(f"{float(v[0]):.0%} (n={v[1]})" if v else "—")
        print(f"{p:<28}{cells[0]:>14}{cells[1]:>14}   {model}/{effort}")
    print()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("prompt", nargs="?", help="prompt template file containing {emoji}")
    ap.add_argument("--split", choices=["train", "test", "all"], default="train")
    ap.add_argument("--reps", type=int, default=1, help="samples per case (to measure noise)")
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--effort", choices=["low", "medium", "high", "xhigh", "max"], default=None)
    ap.add_argument("--no-cache", action="store_true", help="ignore cached responses")
    ap.add_argument("--history", action="store_true", help="print the leaderboard and exit")
    args = ap.parse_args()

    if args.history or not args.prompt:
        print_history()
        return

    template = Path(args.prompt).read_text()
    if "{emoji}" not in template:
        sys.exit("Prompt template must contain {emoji}")
    cases = [json.loads(l) for l in DATA.read_text().splitlines() if l.strip()]
    cases = [c for c in cases if args.split == "all" or c["split"] == args.split]

    client = anthropic.Anthropic()
    jobs = [(c, r) for c in cases for r in range(args.reps)]
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(
            lambda j: run_case(client, template, j[0], j[1], args.model, args.effort, not args.no_cache), jobs))

    # Per-case table
    name = Path(args.prompt).stem
    print(f"\n🎬  {name}  ·  split={args.split}  ·  {args.model}  ·  effort={args.effort or 'default'}  ·  reps={args.reps}\n")
    for c in cases:
        rs = [r for r in results if r["id"] == c["id"]]
        k = sum(r["passed"] for r in rs)
        mark = "✅" if k == len(rs) else ("❌" if k == 0 else "🟡")
        reps = f" {k}/{len(rs)}" if args.reps > 1 else ""
        guess = rs[0]["error"] and f"⚠️ {rs[0]['error']}" or rs[0]["output"]
        print(f"  {mark}{reps} {c['emoji']:<14} {c['answer'][:34]:<36} got: {short(guess)}")

    passed = sum(r["passed"] for r in results)
    errors = sum(bool(r["error"]) for r in results)
    score = passed / len(results)
    print(f"\n  SCORE: {passed}/{len(results)} = {score:.0%}" + (f"   ({errors} API errors counted as fails)" if errors else ""))

    # Save raw results and append to the history
    RUNS.mkdir(exist_ok=True)
    (RUNS / f"{name}__{args.split}.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in results))
    if not HISTORY.exists():
        HISTORY.write_text("when\tprompt\tsplit\tmodel\teffort\treps\tscore\tn\n")
    with HISTORY.open("a") as f:
        f.write(f"{datetime.now():%Y-%m-%d %H:%M}\t{name}\t{args.split}\t{args.model}\t"
                f"{args.effort or 'default'}\t{args.reps}\t{score:.4f}\t{len(results)}\n")
    print_history()


if __name__ == "__main__":
    main()
