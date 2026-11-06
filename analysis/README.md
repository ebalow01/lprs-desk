# One-off checks

Not part of the site or either scheduled job. These are the scripts behind
specific claims on the page, kept so the claims can be re-run rather than
taken on trust.

| Script | Question it answered |
|---|---|
| `conv.py` | Does the replayed LPRS mode depend on where the replay is seeded? |
| `conv2.py` | How often would that seed have mattered, across 733 historical Fridays? |
| `critique.py` | Like-for-like gate stats on fresh crosses; how often Bull vetoes Rule 1; whether the Apr/Nov relaxation survives a drop-one-year check |
| `critique2.py` | The Apr/Nov placebo run through the real strategy: seasonal on, off, strict, and the same relaxation handed to every other month pair |
| `critique4.py` | Whether the covered-call edge survives an overpriced pricing model; where the rotation edge actually comes from; how often both rules are live at once |
| `critique3.py` | Whether the -1x proxy can express the 2018 tail at all; variance drag on SPXL; whether the Fear & Greed scrape is one continuous series |

The findings from `critique2.py` and `critique3.py` are now generated on
every run by `lprs_evidence.py` and `research.py` respectively, so these two
are kept as the readable standalone version of each test.

Run from the repo root with the same `requirements.txt`.
