# 🕒 Timesheet Tidy-up: an eval + hillclimb demo

Nobody likes filling in timesheets. What if you could type rough notes about your day and get tidy entries back?

```
"Bluebird standup (15 min) then Bluebird login screen till lunch. Afternoon was
 the all-hands (1h) and then writing a proposal for a new prospect, Fabrikam."

        ↓  Claude

BLUE-APP   3.5h   standup + login screen
INT-MEET   1.0h   all-hands
INT-SALES  3.5h   Fabrikam proposal
```

This repo is a small **eval** for that feature, plus a ladder of prompts showing how to **hillclimb** it. The clients and projects are made up (Acme, Bluebird, Contoso, Northwind), so it's safe to put on slides.

## Setup

```bash
pip install -r requirements.txt
export ANTHROPIC_API_KEY=sk-ant-...
```

## The pieces

| File | Role |
|---|---|
| `data/days.jsonl` | 24 days of notes, each with the **correct** hours per project. 16 are **train** (we look at these while improving), 8 are **test** (held out) |
| `data/projects.json` | The project codes people can book time to |
| `prompts/v*.txt` | The thing we're improving. Templates with `{date}`, `{notes}`, `{projects}` |
| `eval.py` | Runs each day through Claude, grades it, prints ✅/❌ with what went wrong, and keeps a leaderboard |

**The grader** adds up Claude's hours per project code and compares them with the correct answer. It reports two numbers:
- **Days fully correct**, the headline: every project and every total must match exactly.
- **Hours on the right project**, partial credit, so you can see progress before whole days start passing.

Descriptions aren't graded. That's a good "what would you add next?" question; see the end.

```bash
python eval.py prompts/v1_baseline.txt                  # train split (default)
python eval.py prompts/v3_policy.txt --split test       # held-out split
python eval.py prompts/v3_policy.txt --reps 5 --no-cache  # resample to see the noise
python eval.py --history                                # leaderboard
```

Responses are cached in `.cache/`. **Run everything once before you present.** Live re-runs are then instant and give the same numbers.

## Presentation walkthrough

Hillclimbing is a loop: **run the eval → read the failures → change one thing → re-run → keep it if the score goes up.** Each prompt file is one round, and each round teaches one lesson.

### Round 1: `v1_baseline`, "turn my notes into timesheet entries"

```bash
python eval.py prompts/v1_baseline.txt
```

Expect close to 0%. Read the failures: Claude books time to "Acme API work" and "Internal meetings", which sound sensible but aren't real project codes. Claude can't know your project list.

> **Lesson: read the failures, not just the number.** Most early failures are missing context, not a lack of intelligence.

### Round 2: `v2_project_list`, give it the project codes

```bash
python eval.py prompts/v2_project_list.txt
```

Partial credit should jump. Now read the remaining failures. They're mostly **hours**: how long is "the morning"? Is lunch logged? Where do pitches go? Those are *company conventions*, and nothing in the notes says what they are.

> **Bonus knob:** `--structured` makes the API itself enforce the JSON shape and the list of valid codes, so a broken reply or made-up project becomes impossible rather than just unlikely.

### Round 3: `v3_policy`, write down the timesheet policy

v3 adds the rules a new starter would be told: a day is 9:00–17:30 with a 30-minute lunch, "the morning" is 3.5h, standups go to the client, estimates for new work go to sales, and so on.

```bash
python eval.py prompts/v3_policy.txt
python eval.py prompts/v3_policy.txt --split test      # first look at the held-out days
```

> **Lesson: the eval made us write the policy down.** Half the failures were really "we never decided what this means". That's useful whether or not AI is involved. If you're building this for real, that policy belongs with the product.

### Round 4: `v4_overfit`, the trap 🪤

Some train days may still fail. The quick fix is to write a rule for each one: "if the notes mention Sam, it's Northwind", "a dentist appointment means you left at 3pm", "Fabrikam is always sales"…

```bash
python eval.py prompts/v4_overfit.txt                  # train goes up 🎉
python eval.py prompts/v4_overfit.txt --split test     # …test doesn't
```

Those rules describe *these 16 days*, not how people actually write notes. Next week Sam moves to Contoso, and the rule quietly books their time to the wrong client.

> **Lesson: overfitting.** If you keep tuning on the days you score on, you end up memorising them. Keep a held-out test set, look at it rarely, and treat it as the real score.

### Bonus rounds

- **Noise:** run `--reps 5 --no-cache` on one prompt. If the score moves with *no change at all*, a small "improvement" proves nothing. With 8 test days, each day is 12.5 points.
- **Is the answer key right?** Look at `test-04`. Travel plus 30 minutes of email in the evening gives 7.5h. Should evening email count? Sometimes the eval is wrong, not the model, and you fix the data.
- **Grading descriptions:** add a second Claude call that checks each description matches the notes. That's "model as judge" grading, for things exact matching can't check.
- **Other knobs:** `--effort low|high`, `--model claude-haiku-5-5`. Can a cheaper, faster model with the v3 policy match the expensive one?

## Making it real

To grow this into the real feature:
1. Swap `data/projects.json` for the real project list, and `v3_policy` for the real timesheet rules.
2. Collect 50–100 real notes, with the hours people actually submitted as the answer key. Remove personal details first.
3. Keep this eval running every time the prompt or model changes, so you know you haven't broken anything.
