# 🎬 Emoji Movie Night — a tiny eval + hillclimb demo

Claude gets a string of emoji and has to name the movie:

```
🦈🏖️🩸  →  Jaws
⏰🚗⚡   →  Back to the Future
🦢⚫     →  Black Swan
```

It's a toy task, but it has every part of a real eval: a **dataset**, a **system under test** (a prompt + model), a **grader**, a **score**, and a **held-out test set**. It's small enough to explain on one slide and run live.

## Setup

```bash
pip install -r requirements.txt
export ANTHROPIC_API_KEY=sk-ant-...
```

## The pieces

| File | Role |
|---|---|
| `data/movies.jsonl` | 30 cases: `emoji`, `answer`, accepted `aliases`, and `split` (20 **train** / 10 **test**) |
| `prompts/v*.txt` | The thing we're improving. Each is a template with `{emoji}` |
| `eval.py` | Runs every case through Claude, grades it, prints a ✅/❌ table, the score and a leaderboard |

**The grader** (`grade()` in `eval.py`) is a normalized exact match. Case, punctuation, accents, a leading "The" and a trailing year are ignored, so `lion king!` matches `The Lion King`. But the *whole reply* has to be the title. That strictness is deliberate (see round 1).

```bash
python eval.py prompts/v1_baseline.txt                 # train split (default)
python eval.py prompts/v3_hints.txt --split test       # held-out split
python eval.py prompts/v3_hints.txt --reps 5 --no-cache  # resample to see the noise
python eval.py --history                               # leaderboard
```

Responses are cached in `.cache/`. **Run everything once before you present.** Live re-runs are then instant and give the same numbers. Delete `.cache/` (or pass `--no-cache`) to sample fresh.

## Presentation walkthrough

Hillclimbing is a loop: **run the eval → read the failures → make one change → re-run → keep it if the score goes up.** Each prompt file is one step of that loop, and each step teaches one lesson.

### Round 1 — `v1_baseline`: "What movie do these emoji describe?"

```bash
python eval.py prompts/v1_baseline.txt
```

Expect a very low score. **Read the failures before guessing why.** Claude usually *knew* the answer, but replied "These emoji describe *The Lion King*! 🦁…", and the grader wants just the title.

> **Lesson: read the transcripts, not just the number.** The low score was about format, not knowledge. Also: your eval measures what the grader checks, which isn't always what you meant.

### Round 2 — `v2_title_only`: add "Reply with only the title"

```bash
python eval.py prompts/v2_title_only.txt
```

One sentence, big jump. In real projects the first round often looks like this: an output-format fix, not a smarter model.

> **Lesson: one change per round, so you know what caused the gain.**

### Round 3 — `v3_hints`: explain how the puzzles work

Read the remaining failures. Are they puns (🦢⚫ = *Black Swan*)? Series ambiguity (which *Lord of the Rings*)? v3 tells Claude clues can be literal, puns or iconic scenes, and to pick the first film of a series.

```bash
python eval.py prompts/v3_hints.txt
python eval.py prompts/v3_hints.txt --split test
```

Now check the **test** split for the first time. Did the improvement carry over to puzzles we never looked at?

> **Lesson: some failures are grader problems, not model problems.** If Claude says "The Fellowship of the Ring" for 🧙‍♂️💍🌋, is it wrong? Deciding whether to fix the prompt or the aliases is part of the work.

### Round 4 — `v4_memorize`: the trap 🪤

v4 pastes every train puzzle *with its answer* into the prompt.

```bash
python eval.py prompts/v4_memorize.txt                 # train: ~100% 🎉
python eval.py prompts/v4_memorize.txt --split test    # test: …no better than v3
```

Train goes to (near) 100%. Test doesn't move. We didn't make Claude better at emoji puzzles. We made it better at *these 20* puzzles.

> **Lesson: overfitting.** If you climb on the same examples you score on, you'll eventually game them. Keep a held-out test set, look at it rarely, and treat it as the real score.

### Bonus rounds

- **Noise:** `--reps 5 --no-cache` on one prompt. If the score moves ±5% with *no change at all*, a 5% "improvement" proves nothing. With only 10 test cases, each case is 10 points.
- **Other knobs:** `--effort low` vs `--effort high`, or `--model claude-haiku-5-5`. A smaller model has more room to improve, so the climb is easier to see.
- **Add your own puzzles:** put new lines in `data/movies.jsonl`. Hard ones (puns, obscure films) make the eval more useful. An eval everyone aces can't tell you anything.

## Final leaderboard

```bash
python eval.py --history
```

```
prompt                               train          test
v1_baseline                          low             —
v2_title_only                        high            —
v3_hints                             higher        good
v4_memorize                          100%          ≈ v3   ← overfit!
```

(Your real numbers will differ. Run it and put them on the slide.)
