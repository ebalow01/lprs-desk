# One-off checks

Not part of the site or either scheduled job. These are the scripts behind
specific claims on the page, kept so the claims can be re-run rather than
taken on trust.

| Script | Question it answered |
|---|---|
| `conv.py` | Does the replayed LPRS mode depend on where the replay is seeded? |
| `conv2.py` | How often would that seed have mattered, across 733 historical Fridays? |
| `critique.py` | Like-for-like gate stats on fresh crosses; how often Bull vetoes Rule 1; whether the Apr/Nov relaxation survives a drop-one-year check |

Run from the repo root with the same `requirements.txt`.
