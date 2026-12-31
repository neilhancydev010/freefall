# Freefall's safety rules in Blood (optional)

Small models of three safety rules, checked with random cases, and a script that runs the same cases through
Freefall's own Python functions. Nothing in Freefall needs this folder: no build, install, `make` target or CI job uses it.

| File | Rule | Checked against Freefall's code |
|---|---|---|
| `stale.blood` | A click planned on an old screen is refused | yes, `stale` in `server/dispatch.py` |
| `secret.blood` | A password field's text is dropped | yes, `parse_element` in `elements.py` |
| `limits.blood` | The turn limit | `turns_for` in `config.py`: yes. The run loop: model only |
| `approval.blood` | An approval fits one exact action, once | no, a design model: Freefall has no such approval |

## Run it

Needs [Blood](https://github.com/anomalyco/blood) v0.0.26 (144 MB download) and Clang 16 or later. From this folder:

```sh
blood test                          # 8 random cases per property
blood test --fuzz 20000             # more
blood run -- 2000 1 > cases.jsonl   # 2,000 cases per rule, seed 1
python replay.py cases.jsonl        # with Freefall installed; exits 1 on a difference
```

A difference means that the model or Freefall is wrong: read both before changing either.

## Limits

- Blood is pre-alpha, with no compatibility before 1.0 and known gaps in its ownership checker. Never put it in the
  path that decides or sends an action.
- The models are copies. When a rule changes, its model has to change too; `replay.py` shows when they disagree.
- Random cases find mistakes; they do not prove that there are none.
