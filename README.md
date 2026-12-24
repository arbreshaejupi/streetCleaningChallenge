# streetCleaningChallenge

Street cleaning optimisation: plan the routes of a fleet of cleaning vehicles so that
every mandatory street is cleaned within the time limit and the score (street coverage
and water efficiency) is as high as possible.

This repository adds **DLNS** (Deterministic Large Neighbourhood Search) to the solvers of
the course project `street-cleaning-optimization`, from which `clipp/`, `main.py` and the
instances were copied. The existing solvers are unchanged and serve as baselines.

* [docs/dlns.md](docs/dlns.md): the algorithm, why it was chosen, complexity, results
* [docs/repository-analysis.md](docs/repository-analysis.md): the problem, all existing algorithms, issues found
* [data/output/benchmark/summary.md](data/output/benchmark/summary.md): all result tables

## Run

Python 3.10 or newer, no other packages.

```bash
python main.py data/input/hardened_instances/synthetic/instance_E.txt --algorithm dlns
python -m unittest tests.test_dlns
python scripts/benchmark.py run --group classroom --algorithms dlns
python scripts/benchmark.py report
```

`main.py` validates the solution and writes it to `data/output/dlns/`.

## Data

| Folder in `data/input/` | Content |
|---|---|
| `hardened_instances/` | the 15 classroom instances (5 synthetic, 10 cities) and the course's result files |
| `gara_instances/` | Brasilia, Chongqing, Hanoi |
| `syntetic_generated/` | A–E with the mixed fleet; the committed time limits are halved (see the analysis) |
| `realistic_instances/` | Presheva and Ulqini, the only realistic cities not solved to optimality before |

© OpenStreetMap contributors, ODbL 1.0 (city networks).
