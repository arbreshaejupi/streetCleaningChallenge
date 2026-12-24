# DLNS: Deterministic Large Neighbourhood Search

Code: `clipp/dlns.py`. Tests: `tests/test_dlns.py`. Selected with `--algorithm dlns`.

## Idea

Start from the `dp-simple` plan. If its score equals the provable upper bound it is optimal and is
returned at once. Otherwise repeat a fixed number of times:

1. **Ruin**: remove some streets from the routes.
2. **Recreate**: insert them again, together with nearby unserved streets, at the cheapest positions.
3. **Accept** the new plan if it is not worse than the current one by more than a threshold.

If `dp-simple` finds no valid plan, a first phase routes only the mandatory streets. Every street that
stays out gains weight each iteration, and a plan is accepted when the weight of its missing streets
falls, so streets that are hard to place push out easier ones (absence counters of the SISR method).
Optional streets are added afterwards.

The best plan that cleans every mandatory street is kept, polished with the DP solvers' local search
and validated.

## Why this algorithm

The existing solvers never undo a cleaned street, or stop at the first local optimum (see
[repository-analysis.md](repository-analysis.md)). Large neighbourhood search addresses exactly this:
it exchanges ten or more streets between several routes at once, and the threshold lets it leave a
local optimum. It also works directly on ordered street lists, so the existing distance, score,
assignment and validation code is reused.

Considered and not chosen: genetic / memetic and ordinary simulated annealing need randomness;
iterated local search keeps the small moves of dp-memo-ls; exact MILP finds no solution for
instance_D and instance_E within an hour.

## No randomness

| Usual random choice | Fixed rule in DLNS |
|---|---|
| which street to ruin around | every street once per sweep, with a fixed stride coprime to the number of streets |
| how many streets to remove, which vehicle | counters that cycle through all values |
| which operator | smooth weighted round-robin; weights follow each operator's past success |
| noise in the insertion order | streets inserted often get a lower priority (long-term memory) |
| accepting a worse plan with some probability | threshold accepting (Dueck & Scheuer, 1990): a fixed, shrinking threshold |

The clock is only used to report run times, never to decide anything. A test runs the solver in
separate processes with different hash seeds and checks that the solutions are identical.

## Operators

* Ruin: strings of consecutive streets from several neighbouring routes (after the SISR method of
  Christiaens & Vanden Berghe, 2020); the cluster of streets nearest to one street; streets with the
  lowest contribution per second; one long stretch of a route.
* Recreate: one pass in one of four orders; best contribution per second first; largest regret first.
* The search maximises contribution minus a small price per second of driving. An unserved mandatory
  street costs more than all other streets together.

## Complexity: is it "P"?

P and NP classify *problems*. Street cleaning is NP-hard, and DLNS does not change that: it is a
**deterministic polynomial-time heuristic**, not an exact algorithm. It is optimal only when the score
equals the upper bound, which it then reports.

Let `m` be the number of streets, `n` junctions, `k` vehicles, `I` iterations (a constant, 20,000).

* Shortest paths: at most `n` Dijkstra runs, `O(n (m + n) log n)`.
* Neighbour lists: `O(m² log m)` over the whole run.
* One iteration with `p ≤ m` streets to insert: every insertion prices at most `m + k` positions, so a
  recreate step costs `O(p² (m + k + k log k))`. Normally `p` is about 10 to 60.
* Search: `O(I · p² (m + k log k))`, polynomial because `I` is fixed.
* Final local search: at most `polish_moves` moves per route (1,000), each polynomial.

There is no loop without a fixed bound in `dlns.py`.

## Parameters

`clipp.dlns.solve(instance, **options)`; the options are the fields of `Params`.

| Parameter | Default | Meaning |
|---|---:|---|
| `iterations` | 20000 | the only stopping budget; more gives more time to improve |
| `start_threshold`, `end_threshold` | 0.5, 0.01 | accepted loss in mean street contributions; 0 in the last tenth |
| `time_price` | 0.3 | price of driving time |
| `mean_removed`, `max_string` | 10, 10 | size of the ruin step |
| `memory` | 0.3 | priority lost by the most often inserted street |
| `nearby_unserved`, `other_unserved` | 12, 4 | unserved streets tried per iteration |
| `adaptive`, `segment`, `reaction` | True, 100, 0.2 | operator scheduling |
| `warm_start` | True | start from dp-simple |
| `repair_iterations`, `repair_slack` | 20000, 0.3 | limit and accepted detour of the first phase |
| `variant` | 0 | shifts all fixed cycles: another, equally repeatable, search path |
| `max_junctions` | 8000 | above this the start plan is returned unchanged |
| `polish_tasks`, `polish_moves` | 150, 1000 | limits of the final local search |

`time_price` was chosen among 0.03, 0.1 and 0.3 on the original-time-limit instances D and E with an
earlier randomised prototype; all other values are first choices. D and E are also in the comparison
below, so their results are slightly favoured by this choice. The classroom instances were not used.

## Results

All tables: [data/output/benchmark/summary.md](../data/output/benchmark/summary.md).

Official CLIPP instances (`data/input/clipp_instances`), all solutions accepted by the official validator:

| Instance | DLNS | Best of variants 0 to 7 | Best existing algorithm | Upper bound |
|---|---:|---:|---:|---:|
| j | 0.7992 | 0.8254 (variant 5) | none finds a valid plan | 0.9491 |
| k | 0.8178 | 0.8260 (variant 6) | none finds a valid plan | 0.9388 |
| m | 0.7535 | 0.7568 (variant 6) | 0.7282 (dp-memo-ls) | 0.9183 |

The bound ignores the driving between streets, so the true optimum is lower. The first phase and
`repair_slack` were developed on instances i, j and k.

## Limitations

* No quality guarantee when the score is below the upper bound.
* Networks above `max_junctions` get the `dp-simple` plan. That plan is optimal on every large
  instance here, but it would not be improved on a large and tight one.
* On long routes (Ulqini, about 560 streets per vehicle) an iteration is much slower.
* Infeasibility is only proven by simple tests: unreachable streets, or too little fleet time for the
  mandatory streets plus the least driving needed between them (every route is a closed walk, so
  junctions where an odd number of these streets meet must be joined in pairs). Otherwise it reports
  that no plan was found.

## Reproduce

```bash
python scripts/benchmark.py run --group classroom --algorithms dlns
python scripts/benchmark.py run --group open --workers 8 --timeout 600
python scripts/benchmark.py run --group gara --workers 6 --timeout 60
python scripts/benchmark.py run --group clipp
python scripts/benchmark.py run --group clipp --only j --algorithms dlns:5   # variant 5
python scripts/benchmark.py report
```

Delete `data/output/benchmark/` first to repeat runs that are already recorded.
