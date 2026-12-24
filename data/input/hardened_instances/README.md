# Model evaluation and hardened instances

Date: 2026-12-01. Repo state: `main` at 31e99e5 (Nov 26 merge of divide-and-conquer). Nothing was committed or pushed.

## What was run

All 11 solvers that exist on `main`, each on every instance, with a 15-minute cap per run:
greedy, preprocessing, recursive, recursive-enum, dp-simple, dp-memo, dp-memo-ls, greedy-lookahead,
beam-search, divide-conquer, bidirectional. Each run was checked with the repo's own validator
(`clipp/validator.py`) and scored with `clipp/scoring.py`. The official CLIPP validator was not run.

Raw results: `results_original_instances.csv` (275 runs: A–E, the 10 `real_instances`, the 10 `realistic_instances`)
and `results_hardened.csv` (110 runs on the final instances).

## Evaluation of the models on the original instances

| Model | Valid / 25 | Notes |
|---|---:|---|
| greedy, preprocessing | 25 | Identical scores. Weakest: 0.39–0.76, about 0.6–0.7 on cities. |
| recursive, recursive-enum | 25 | 0.54–0.76. Enumeration adds under 0.01. |
| dp-simple | 25 | 1.0 on every city that fits its budget; 0.545 on A. |
| dp-memo, dp-memo-ls | 25 | Best overall. A: 0.712, B: 0.949 (ls), C: 0.906, D: 0.837, E: 0.708. Equal to dp-simple on the cities. |
| greedy-lookahead | 17 | 8 timeouts on large cities (15 min cap). |
| beam-search | 22 | 3 timeouts (Sydney, New York). Close to 1.0 elsewhere. |
| divide-conquer | 21 | 4 timeouts. 0.99+ on the cities it finishes. |
| bidirectional | 12 | 7 failures ("no meeting" between the forward and backward searches), 6 timeouts. |

On the original instances the best model reaches 1.0 on 16 of 20 real/realistic cities. The exceptions are
realistic Presheva (0.901) and Ulqini (0.806). A–E were already harder: best 0.71–0.95.

Note: dp-simple scores 0.545 on instance A here, while `docs/dynamic-programming.md` reports 0.9096.
I did not investigate; the docs' DP numbers may come from the 8-hour variant (`data/output/dp_simple_8h/`).

## Hardened instances (`<City>/instance.txt`, 10 cities)

Goal: no model scores above 0.5. Result: the best score on every city is 0.479–0.485.

What changed relative to `data/input/realistic_instances/`:

1. **75% of street length is mandatory** (was about 20%). Existing mandatory streets stay. Others are promoted by OSM
   road class from the top (motorway, trunk, primary, secondary, tertiary, unclassified), then residential ways
   in a fixed hashed order, until 75% of length is mandatory. By street count this is 66–72%.
2. **Fleet re-sized** with scaling policy v3 (`C = ceil(sqrt(W))`). The time limit T is unchanged
   (it depends only on junction count). Fleets grew, for example Ulqini 9 to 12, Prishtina 12 to 17, Sydney 107 to 169.
3. **Every vehicle is a large truck (L) and alpha is 0.4** (was 0.5 with a mixed S/M/L fleet).

Why (3): with 75% mandatory, coverage alone already gives about 0.78, so shrinking time or vehicles made models
fail outright before their scores fell to 0.5. With all-L trucks, any street that has a water requirement below 30
wastes water, so efficiency is capped. I computed the highest score any valid solution could reach (clean every
mandatory street plus every street whose cleaning improves the score): 0.479–0.485 on all 10 cities. So the cap
holds for any solver, not only these 11.

| City | Vehicles | T (s) | alpha | Best score |
|---|---:|---:|---:|---:|
| Presheva | 5 | 8,805 | 0.4 | 0.479 |
| Ulqini | 12 | 30,714 | 0.4 | 0.484 |
| Prishtina | 17 | 42,474 | 0.4 | 0.482 |
| Shkupi | 25 | 64,997 | 0.4 | 0.482 |
| Tirana | 24 | 74,938 | 0.4 | 0.481 |
| Ljubljana | 30 | 111,500 | 0.4 | 0.485 |
| Vienna | 57 | 146,378 | 0.4 | 0.484 |
| New-York | 147 | 306,174 | 0.4 | 0.483 |
| Johannesburg | 129 | 345,145 | 0.4 | 0.484 |
| Sydney | 169 | 480,484 | 0.4 | 0.483 |

Scores per model on the hardened instances:

| City | greedy | preproc. | recursive | rec.-enum | dp-simple | dp-memo | dp-memo-ls | lookahead | beam | div.-conq. | bidir. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Johannesburg | 0.430 | 0.430 | 0.461 | 0.462 | 0.484 | 0.484 | 0.484 | timeout | 0.484 | timeout | timeout |
| Ljubljana | 0.439 | 0.439 | 0.460 | 0.460 | 0.485 | 0.485 | 0.485 | 0.485 | 0.485 | 0.485 | fail |
| New-York | 0.425 | 0.425 | 0.461 | 0.462 | 0.483 | 0.483 | 0.483 | timeout | 0.483 | 0.483 | timeout |
| Presheva | 0.434 | 0.434 | 0.455 | 0.458 | 0.479 | 0.479 | 0.479 | 0.479 | 0.473 | 0.479 | fail |
| Prishtina | 0.435 | 0.435 | 0.456 | 0.458 | 0.482 | 0.482 | 0.482 | 0.482 | 0.482 | 0.482 | fail |
| Shkupi | 0.430 | 0.430 | 0.455 | 0.456 | 0.482 | 0.482 | 0.482 | 0.482 | 0.482 | 0.482 | fail |
| Sydney | 0.430 | 0.430 | 0.461 | 0.461 | 0.483 | 0.483 | 0.483 | timeout | timeout | timeout | timeout |
| Tirana | 0.439 | 0.439 | 0.453 | 0.454 | 0.481 | 0.481 | 0.481 | 0.481 | 0.481 | 0.481 | fail |
| Ulqini | 0.438 | 0.438 | 0.457 | 0.458 | 0.484 | 0.484 | 0.484 | 0.479 | fail | 0.484 | fail |
| Vienna | 0.428 | 0.428 | 0.464 | 0.465 | 0.484 | 0.484 | 0.484 | timeout | 0.484 | 0.484 | fail |

## Caveats

- The hardening comes from the design (75% mandatory, all-L fleet, alpha 0.4), with the bound computed analytically. Because the cap is
  structural, the best models sit right below it (0.48), so the instances now separate models only
  by whether they find a valid solution and by how fast, not by score.
- Alpha 0.4 and an all-large-truck fleet are a departure from the earlier instances (alpha 0.5, mixed fleet).
  Say so if you want alpha back at 0.5; the cap would then be about 0.5 to 0.54 and would need a tighter fleet.
- Only `instance.txt` is provided per city. `instance.json`, `roads.geojson` and `manifest.json` were not regenerated.
- The whole-city instances exceed the official validator's limits for the large cities, as noted in the project memory.
- `A–E` and `real_instances` were evaluated but not changed.
