# Analysis of the existing project

## Problem

A city is a directed or mixed graph. Every vehicle starts and ends at the depot and drives at
most `T` seconds. Vehicles have capacity 10 (S), 20 (M) or 30 (L); a street can be cleaned only
by a vehicle whose capacity is at least its requirement, and only if that vehicle drives over it.
Category `M` streets are mandatory, `O` optional, `C` connectors that cannot be cleaned.

    score = alpha * cleaned length / total length + (1 - alpha) * (1 - water waste / maximum waste)

With every street cleaned at most once the score is a sum of independent street contributions
`delta(j, q) = alpha * L_j / L_max - (1 - alpha) * (q - R_j) * L_j / (1000 * W_max)`. Cleaning an
optional street with an oversized vehicle can therefore lower the score.

The problem is NP-hard: with one vehicle, `alpha = 1` and only optional streets it contains the
orienteering problem.

## Existing algorithms

All use the same solution form: one junction walk per vehicle plus the streets it cleans. All are
deterministic.

| Algorithm | Method | Moves / operators | Parameters and stopping |
|---|---|---|---|
| greedy | Nearest feasible mandatory street, hardest requirement first; then optional detours | append one street | up to 3 strategies below 1,500 streets |
| preprocessing | `preprocessing_solver.py` is byte-identical to `solver.py` | same | same |
| recursive | Nearest street, recursion with rollback | append | one pass |
| recursive-enum | Enumerates the `width` nearest targets `lookahead` levels deep | append | up to (5, 3) |
| greedy-lookahead | Greedy rollout before each decision | append | width 1–6, depth 1–4 |
| beam-search | Keeps the `width` best partial plans for the whole fleet | append | width up to 128, 3 rho scales |
| divide-conquer | Recursive graph bisection into zones, then nearest street per zone | append, repair | every depth below 5,000 streets |
| bidirectional | Forward and backward label search that must meet | append / prepend | width 32, 300–900 s |
| dp-simple | Giant tour cut into routes by a Split DP, knapsack DP for spare time | Split, knapsack | 4 tours |
| dp-memo | Hundreds of tours with memoised Split, windowed Held–Karp | Split, reorder 6 tasks | all class orders |
| dp-memo-ls | dp-memo plus local search on every plan | Or-opt, 2-opt, flip, insert, relocate | until no move improves |
| MILP (`tools/milp` in the course repository) | CP-SAT model | exact | 1 hour |

## Strengths and weaknesses

Evidence: the course's result files and `data/output/benchmark/`.

* **Cities.** The DP solvers use one tour per requirement class, so no water is wasted, and reach the
  provable upper bound on all 10 hardened cities in seconds. No algorithm can score higher there.
* **Tight instances** (small networks, little spare time) are where algorithms differ. The order is
  dp-memo-ls, dp-memo, beam search, then the constructive methods.
* **Robustness.** `bidirectional` often finds no meeting point; `greedy-lookahead`, `beam-search` and
  `divide-conquer` hit the 15-minute limit on some large cities.
* **Shared weakness.** Construction methods never undo a decision. `dp-memo-ls` stops at the first
  local optimum: no move removes a cleaned street to make room for better ones, and no worse
  plan is ever accepted.

The upper bound (`clipp/dp/bounds.py`) charges only the cleaning time of streets, not the driving
between them, so on tight instances it may be unreachable.

## Issues found (existing code was not changed)

1. `preprocessing_solver.py` is an exact copy of `solver.py`, so "preprocessing" and "greedy" are one
   algorithm. The spreadsheet lists them as two.
2. `bidirectional_search.memory_mb` divides `ru_maxrss` by 1024. macOS reports bytes, so a 28 MB
   process looks like 27 GB and the solver always stops with `MEMOUT` on a Mac. The benchmark script
   ignores that reading, so the solver gets a fair run.
3. The time limits of `syntetic_generated/instance_A–E` were halved after the solutions in
   `data/output/` were published, so those files are invalid for the current instances. With the
   halved limits A, D and E are provably infeasible: in A four mandatory streets cannot be reached and
   returned from in time; in D and E mandatory cleaning alone needs 122% and 174% of the fleet's time.
   For B and C feasibility is unknown.
4. Because of (2), (3) and Git LFS files that were not downloaded, 18 of the course repository's 106
   tests fail on this machine without any change of ours.
5. `main.py` imports `divide_conquer` but does not register it, so `--algorithm divide-conquer`, which
   its documentation uses, is rejected. The benchmark calls the solver directly.
6. `docs/beam-search.md` in the course repository contains pasted chat text and refers to an
   "evolutionary algorithm" that is on none of the branches.
