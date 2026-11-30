"""Timesheet Tidy-up: a small eval harness for demonstrating hillclimbing.

Someone dumps rough notes about their day ("morning on Bluebird bugs, 1:1 with
my manager, rest of the day on Acme"). Claude turns them into timesheet
entries. We grade by adding up hours per project code and comparing with the
expected answer.

    python eval.py prompts/v1_baseline.txt                # practice (train) days
    python eval.py prompts/v3_policy.txt --split test     # held-out days
    python eval.py prompts/v3_policy.txt --reps 3 --no-cache   # measure noise
    python eval.py prompts/v2_project_list.txt --structured    # API-enforced JSON schema
    python eval.py --history                              # leaderboard

Responses are cached in .cache/ so re-running (e.g. live in a presentation)
is instant and gives the same numbers. Use --no-cache to sample fresh.
"""

import argparse
import hashlib
import json
import re
import sys
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import anthropic

ROOT = Path(__file__).parent
DAYS = ROOT / "data" / "days.jsonl"
PROJECTS = json.loads((ROOT / "data" / "projects.json").read_text(encoding="utf-8"))
CACHE = ROOT / ".cache"
RUNS = ROOT / "runs"
HISTORY = RUNS / "history.tsv"
DEFAULT_MODEL = "claude-opus-5-5"

SCHEMA = {
    "type": "object",
    "properties": {
        "entries": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "project": {"type": "string", "enum": list(PROJECTS)},
                    "hours": {"type": "number"},
                    "description": {"type": "string"},
                },
                "required": ["project", "hours", "description"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["entries"],
    "additionalProperties": False,
}


# ---------------------------------------------------------------- grading

def parse_entries(output: str):
    """Pull the JSON object out of the reply. Returns None if it isn't valid."""
    m = re.search(r"\{.*\}", output, re.DOTALL)
    if not m:
        return None
    try:
        data = json.loads(m.group(0))
        return [(str(e["project"]), float(e["hours"])) for e in data["entries"]]
    except (ValueError, KeyError, TypeError):
        return None


def grade(output: str, expected: dict) -> dict:
    """Sum hours per project code and compare with the expected totals.

    passed:   every project and every total matches (the headline metric)
    hours_ok: share of hours allocated to the right project (partial credit)
    """
    entries = parse_entries(output)
    if entries is None:
        return {"passed": False, "hours_ok": 0.0, "diff": ["could not parse JSON"]}
    got = defaultdict(float)
    for project, hours in entries:
        got[project] += hours
    diff = []
    for p in sorted(set(expected) | set(got)):
        e, g = expected.get(p, 0), round(got.get(p, 0), 2)
        if abs(e - g) > 0.01:
            diff.append(f"{p}: want {e:g}h got {g:g}h")
    overlap = sum(min(expected.get(p, 0), got.get(p, 0)) for p in set(expected) | set(got))
    total = max(sum(expected.values()), sum(got.values())) or 1
    return {"passed": not diff, "hours_ok": overlap / total, "diff": diff}


# ---------------------------------------------------------------- model call

def ask_claude(client, prompt: str, model: str, effort, structured: bool) -> dict:
    output_config = {}
    if effort:
        output_config["effort"] = effort
    if structured:
        output_config["format"] = {"type": "json_schema", "schema": SCHEMA}
    kwargs = dict(
        model=model,
        max_tokens=16000,
        messages=[{"role": "user", "content": prompt}],
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",  # if the model declines, the API retries on a fallback model
    )
    if output_config:
        kwargs["output_config"] = output_config
    resp = client.beta.messages.create(**kwargs)
    if resp.stop_reason == "refusal":
        return {"output": "", "model": resp.model, "error": "refusal"}
    text = "".join(b.text for b in resp.content if b.type == "text").strip()
    return {"output": text, "model": resp.model, "error": None,
            "usage": {"input": resp.usage.input_tokens, "output": resp.usage.output_tokens}}


def render(template: str, case: dict) -> str:
    projects = "\n".join(f"- {code}: {desc}" for code, desc in PROJECTS.items())
    return (template.replace("{date}", case["date"])
                    .replace("{notes}", case["notes"])
                    .replace("{projects}", projects))


def run_case(client, template, case, rep, args):
    prompt = render(template, case)
    key = hashlib.sha256(json.dumps(
        [args.model, args.effort, args.structured, prompt, rep]).encode()).hexdigest()[:24]
    cached = CACHE / f"{key}.json"
    if not args.no_cache and cached.exists():
        result = json.loads(cached.read_text(encoding="utf-8"))
    else:
        try:
            result = ask_claude(client, prompt, args.model, args.effort, args.structured)
        except anthropic.APIError as e:
            result = {"output": "", "model": args.model, "error": f"{type(e).__name__}: {e}"}
        if not result["error"]:
            CACHE.mkdir(exist_ok=True)
            cached.write_text(json.dumps(result), encoding="utf-8")
    g = grade(result["output"], case["expected"])
    if result["error"]:
        g["diff"] = [f"API error: {result['error']}"]
    return {**case, "rep": rep, **result, **g}


# ---------------------------------------------------------------- reporting

def print_history():
    if not HISTORY.exists():
        print("No runs yet.")
        return
    latest = {}
    for line in HISTORY.read_text(encoding="utf-8").splitlines()[1:]:
        when, config, split, score, hours_ok, n = line.split("\t")
        latest[(config, split)] = f"{float(score):.0%} days · {float(hours_ok):.0%} hrs"
    print(f"\n{'config':<44}{'train':<24}{'test':<24}")
    print("-" * 92)
    for config in sorted({c for c, _ in latest}):
        print(f"{config:<44}{latest.get((config, 'train'), '—'):<24}{latest.get((config, 'test'), '—'):<24}")
    print()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("prompt", nargs="?", help="prompt template with {date}, {notes} and optionally {projects}")
    ap.add_argument("--split", choices=["train", "test", "all"], default="train")
    ap.add_argument("--reps", type=int, default=1, help="samples per day (to measure noise)")
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--effort", choices=["low", "medium", "high", "xhigh", "max"], default=None)
    ap.add_argument("--structured", action="store_true", help="enforce the JSON schema via the API")
    ap.add_argument("--no-cache", action="store_true", help="ignore cached responses")
    ap.add_argument("--history", action="store_true", help="print the leaderboard and exit")
    args = ap.parse_args()
    # The report uses emoji and "·"/"—"; Windows consoles and pipes default to cp1252.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    if args.history or not args.prompt:
        print_history()
        return

    template = Path(args.prompt).read_text(encoding="utf-8")
    if "{notes}" not in template:
        sys.exit("Prompt template must contain {notes}")
    cases = [json.loads(l) for l in DAYS.read_text(encoding="utf-8").splitlines() if l.strip()]
    cases = [c for c in cases if args.split == "all" or c["split"] == args.split]

    client = anthropic.Anthropic()
    jobs = [(c, r) for c in cases for r in range(args.reps)]
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda j: run_case(client, template, j[0], j[1], args), jobs))

    name = Path(args.prompt).stem
    config = name + (" +structured" if args.structured else "") + \
        (f" [{args.model}" + (f"/{args.effort}" if args.effort else "") + "]" if args.model != DEFAULT_MODEL or args.effort else "")
    print(f"\n🕒  {config}  ·  split={args.split}  ·  reps={args.reps}\n")
    for c in cases:
        rs = [r for r in results if r["id"] == c["id"]]
        k = sum(r["passed"] for r in rs)
        mark = "✅" if k == len(rs) else ("❌" if k == 0 else "🟡")
        reps = f" {k}/{len(rs)}" if args.reps > 1 else ""
        print(f"  {mark}{reps} {c['id']}  {c['notes']}")
        failed = next((r for r in rs if not r["passed"]), None)
        if failed:
            for d in failed["diff"]:
                print(f"         ↳ {d}")

    passed = sum(r["passed"] for r in results)
    score = passed / len(results)
    hours_ok = sum(r["hours_ok"] for r in results) / len(results)
    errors = sum(bool(r["error"]) for r in results)
    print(f"\n  DAYS FULLY CORRECT: {passed}/{len(results)} = {score:.0%}")
    print(f"  HOURS ON THE RIGHT PROJECT: {hours_ok:.0%}"
          + (f"\n  ({errors} API errors counted as fails)" if errors else ""))

    RUNS.mkdir(exist_ok=True)
    slug = re.sub(r"[^\w.-]+", "_", config).strip("_")
    (RUNS / f"{slug}__{args.split}.jsonl").write_text(
        "".join(json.dumps(r) + "\n" for r in results), encoding="utf-8")
    if not HISTORY.exists():
        HISTORY.write_text("when\tconfig\tsplit\tscore\thours_ok\tn\n", encoding="utf-8")
    with HISTORY.open("a", encoding="utf-8") as f:
        f.write(f"{datetime.now():%Y-%m-%d %H:%M}\t{config}\t{args.split}\t{score:.4f}\t{hours_ok:.4f}\t{len(results)}\n")
    print_history()


if __name__ == "__main__":
    main()
