"""Benchmark DLNS against the existing algorithms.

    python scripts/benchmark.py run --group classroom --algorithms dlns
    python scripts/benchmark.py run --group open
    python scripts/benchmark.py run --group gara --timeout 60
    python scripts/benchmark.py report

Every run is a separate process on one core, killed after --timeout seconds, and
its solution is checked by both validators. All algorithms are deterministic, so
one run per instance is enough. `run` appends to data/output/benchmark/runs.csv
(and traces.csv, the convergence of DLNS); finished runs are skipped. `report`
writes summary.md and two SVG figures. Groups:

  classroom  the 15 hardened instances of the course spreadsheet
  open       instances where the best existing score is below the upper bound
  gara       Brasilia, Chongqing and Hanoi

For the classroom group the report takes the scores of the other algorithms from
the course's own result files in data/input/hardened_instances.
"""

import argparse
import csv
import json
import math
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from statistics import mean

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

INPUT, OUTPUT = ROOT / "data/input", ROOT / "data/output"
RESULTS = OUTPUT / "benchmark"
CITIES = ["Johannesburg", "Ljubljana", "New-York", "Presheva", "Prishtina", "Shkupi", "Sydney",
          "Tirana", "Ulqini", "Vienna"]
BASELINES = ["greedy", "preprocessing", "recursive", "recursive-enum", "greedy-lookahead",
             "beam-search", "divide-conquer", "bidirectional", "dp-simple", "dp-memo", "dp-memo-ls"]
FIELDS = ["dataset", "instance", "algorithm", "status", "score", "coverage", "efficiency",
          "upper_bound", "seconds", "iterations", "note"]
GROUPS = {
    "classroom": [("hardened-synthetic", f"instance_{x}") for x in "ABCDE"]
                 + [("hardened", c) for c in CITIES],
    "open": [("synthetic-original", f"instance_{x}") for x in "ABCDE"]
            + [("hardened-synthetic", "instance_E"), ("realistic", "Presheva"), ("realistic", "Ulqini")],
    "gara": [("gara", c) for c in ("Brasilia", "Chongqing", "Hanoi")],
    "clipp": [("clipp", x) for x in "jkm"],
    "test": [("test", c) for c in ("Dortmund", "Gimhae", "Pretoria")],
}


def load(dataset: str, name: str):
    """The instance; `synthetic-original` is A-E with the time limit they had before
    commit 6949c15 halved it (the published A-E solutions use that limit)."""
    from clipp.parser import parse_instance
    folders = {"synthetic-original": "syntetic_generated", "synthetic-halved": "syntetic_generated",
               "hardened-synthetic": "hardened_instances/synthetic", "clipp": "clipp_instances"}
    if dataset in folders:
        instance = parse_instance(INPUT / folders[dataset] / f"{name}.txt")
        if dataset == "synthetic-original":   # the hardened copies kept the original limit
            hard = parse_instance(INPUT / "hardened_instances/synthetic" / f"{name}.txt")
            instance = replace(instance, max_time=hard.max_time)
        return instance
    folder = {"gara": "gara_instances"}.get(dataset, f"{dataset}_instances")
    return parse_instance(INPUT / folder / name / "instance.txt")


# -- one run (child process) ---------------------------------------------------
def run_one(dataset, name, algorithm) -> dict:
    from clipp import bidirectional_search, divide_conquer, dlns
    from clipp.dp.bounds import upper_bound
    from clipp.dp.distances import Oracle
    from clipp.dp.io import problem_from_instance
    from clipp.dp.objective import Route, evaluate
    from clipp.output import write_solution
    from clipp.scoring import calculate_score
    from main import ALGORITHMS
    instance = load(dataset, name)
    row = {"trace": []}
    started = time.perf_counter()
    try:
        if algorithm == "bidirectional":   # not registered in main.py
            if sys.platform == "darwin":
                # memory_mb() reads macOS bytes as KiB (28 MB looks like 27 GB), so the
                # solver would always stop with MEMOUT; ignore that reading here.
                bidirectional_search.memory_mb = lambda: (None, None)
            solution = bidirectional_search.solve(instance)
        elif algorithm == "divide-conquer":  # not registered in main.py either
            solution = divide_conquer.solve(instance)
        elif algorithm.startswith("dlns:"):   # dlns:5 = the fixed search path with variant=5
            solution = dlns.solve(instance, variant=int(algorithm[5:]))
        else:
            solution = ALGORITHMS[algorithm](instance)
    except (ValueError, RuntimeError, TypeError) as exc:
        row.update(status="FAILED", seconds=time.perf_counter() - started,
                   note=f"{type(exc).__name__}: {exc}"[:200])
        return row
    row["seconds"] = time.perf_counter() - started
    problem = problem_from_instance(instance, name)
    routes = [Route(r.vehicle_id, r.capacity, r.junctions, r.street_ids, r.cleaned_street_ids)
              for r in solution.routes]
    check = evaluate(problem, routes)
    try:
        score = calculate_score(instance, solution)
    except ValueError as exc:
        row.update(status="INVALID", note=str(exc)[:200])
        return row
    if not check.valid or abs(check.score - score.score) > 1e-9:
        row.update(status="INVALID", note="the two validators disagree")
        return row
    row.update(status="VALID", score=score.score, coverage=score.coverage,
               efficiency=score.efficiency, upper_bound=upper_bound(problem, Oracle(problem)))
    if algorithm.startswith("dlns"):
        result = dlns.last_result
        row.update(iterations=result.iterations, note=result.status)
        suffix = "" if name.startswith("instance_") or dataset == "clipp" else "_instance"
        if algorithm == "dlns":
            row["trace"] = result.trace
        else:
            suffix += "_variant" + algorithm[5:]
        write_solution(solution, OUTPUT / "dlns" / dataset / f"{name}{suffix}_solution.txt")
    return row


def launch(job, timeout) -> dict:
    base = dict(zip(("dataset", "instance", "algorithm"), job))
    command = [sys.executable, __file__, "one", json.dumps(job)]
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return {**base, "status": "TIMEOUT", "seconds": timeout, "trace": []}
    if done.returncode:
        return {**base, "status": "ERROR", "note": done.stderr.strip()[-200:], "trace": []}
    return {**base, **json.loads(done.stdout.splitlines()[-1])}


def append(path: Path, fields, rows) -> None:
    new = not path.exists()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", newline="") as handle:
        writer = csv.DictWriter(handle, fields, extrasaction="ignore")
        if new:
            writer.writeheader()
        writer.writerows(rows)


def read(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(newline="") as handle:
        return list(csv.DictReader(handle))


def command_run(args) -> None:
    algorithms = BASELINES + ["dlns"] if args.algorithms == ["all"] else args.algorithms
    finished = {(r["dataset"], r["instance"], r["algorithm"]) for r in read(RESULTS / "runs.csv")
                if r["status"] != "ERROR"}
    jobs = [(*key, a) for key in GROUPS[args.group] if not args.only or key[1] in args.only
            for a in algorithms if (*key, a) not in finished]
    print(f"{len(jobs)} runs on {args.workers} workers", flush=True)
    with ThreadPoolExecutor(args.workers) as pool:
        for row in pool.map(lambda job: launch(job, args.timeout), jobs):
            append(RESULTS / "runs.csv", FIELDS, [row])
            append(RESULTS / "traces.csv", ["dataset", "instance", "seconds", "iteration", "score"],
                   [dict(dataset=row["dataset"], instance=row["instance"], seconds=f"{t:.3f}",
                         iteration=i, score=s) for t, i, s in row["trace"]])
            print(row["dataset"], row["instance"], row["algorithm"], row["status"],
                  row.get("score", ""), f"{row.get('seconds', 0):.1f}s", row.get("note", ""), flush=True)


# -- report ----------------------------------------------------------------------
def signed_rank_p(differences: list[float]) -> float:
    """Exact one-sided Wilcoxon signed-rank test, H1: differences > 0."""
    values = [d for d in differences if abs(d) > 1e-12]
    if not values:
        return 1.0
    order = sorted(range(len(values)), key=lambda i: abs(values[i]))
    ranks = [0.0] * len(values)
    i = 0
    while i < len(order):
        k = i
        while k + 1 < len(order) and abs(abs(values[order[k + 1]]) - abs(values[order[i]])) < 1e-12:
            k += 1
        for h in range(i, k + 1):
            ranks[order[h]] = (i + k) / 2 + 1
        i = k + 1
    observed = round(2 * sum(r for r, v in zip(ranks, values) if v > 0))
    counts = {0: 1}                         # distribution of twice the rank sum
    for r in ranks:
        step = round(2 * r)
        for total, ways in list(counts.items()):
            counts[total + step] = counts.get(total + step, 0) + ways
    return sum(w for total, w in counts.items() if total >= observed) / 2 ** len(values)


def label(dataset, name) -> str:
    return {"synthetic-original": "{} (original T)", "hardened-synthetic": "{} (hardened)",
            "realistic": "{} (realistic)"}.get(dataset, "{} (" + dataset + ")").format(
                name.replace("instance_", ""))


def table(head, rows) -> str:
    return "\n".join(["| " + " | ".join(head) + " |", "|---|" + "---:|" * (len(head) - 1)]
                     + ["| " + " | ".join(map(str, r)) + " |" for r in rows])


def course_scores() -> dict:
    """(instance, algorithm) -> score, from the course's result files (hardened set)."""
    folder, found = INPUT / "hardened_instances", {}
    for path in (folder / "results_hardened.csv", folder / "synthetic/results_synthetic_hardened.csv"):
        for r in read(path):
            name = (r.get("instance") or r["city"]).replace("/instance.txt", "").split("/")[-1]
            found[name, r["algorithm"]] = float(r["score"]) if r["score"] else r["status"].lower()
    return found


def command_report(args) -> None:
    runs, traces = read(RESULTS / "runs.csv"), read(RESULTS / "traces.csv")
    cell = {((r["dataset"], r["instance"]), r["algorithm"]): r for r in runs}
    scores = {k: [(float(r["score"]), float(r["seconds"]))] for k, r in cell.items()
              if r["status"] == "VALID"}
    bounds = {(r["dataset"], r["instance"]): float(r["upper_bound"]) for r in runs if r["upper_bound"]}
    course = course_scores()
    out = ["# Benchmark summary", "", "Generated by `python scripts/benchmark.py report`.", ""]

    rows, averages = [], {}
    keys = [k for k in GROUPS["classroom"] if (k, "dlns") in scores]
    for k in keys:
        new, seconds = scores[k, "dlns"][0]
        values = {a: course.get((k[1], a)) for a in BASELINES}
        old = max(v for v in values.values() if isinstance(v, float))
        verdict = "better" if new > old + 1e-9 else "equal" if new > old - 1e-9 else "worse"
        optimal = "yes" if new >= bounds[k] - 1e-9 else f"gap {100 * (1 - new / bounds[k]):.2f}%"
        rows.append([k[1], f"{old:.10f}", f"{new:.10f}", verdict, f"{bounds[k]:.10f}", optimal, f"{seconds:.1f}"])
    out += ["## Classroom instances (hardened)", "", table(
        ["Instance", "Best existing", "DLNS", "DLNS is", "Upper bound", "Proven optimal", "Seconds"], rows), ""]
    for a in BASELINES + ["dlns"]:
        v = [scores[k, a][0][0] if a == "dlns" else course.get((k[1], a)) for k in keys]
        good = [x for x in v if isinstance(x, float)]
        averages[a] = (len(good) == len(v), mean(good) if good else 0.0, len(good))
    order = sorted(averages, key=lambda a: averages[a][:2], reverse=True)
    out += ["Average over the classroom instances (only comparable when all are solved):", "", table(
        ["Algorithm", "Solved", "Average"], [[a, f"{averages[a][2]}/{len(keys)}", f"{averages[a][1]:.10f}"]
                                             for a in order]), ""]

    def show(k, a, i):
        if (k, a) not in scores:
            return cell[k, a]["status"].lower() if (k, a) in cell else ""
        return f"{scores[k, a][0][i]:.4f}" if i == 0 else f"{scores[k, a][0][i]:.1f}"
    keys = [k for k in GROUPS["open"] if (k, "dlns") in scores]
    best_old = {k: max(((scores[k, a][0][0], a) for a in BASELINES if (k, a) in scores), default=(0, "-"))
                for k in keys}
    for i, title in ((0, "Instances with room for improvement: score"), (1, "The same: seconds")):
        out += [f"## {title}", "", table(["Algorithm"] + [label(*k) for k in keys],
                [[a] + [show(k, a, i) for k in keys] for a in BASELINES + ["dlns"]]), ""]
    lines = []
    for k in keys:
        passed = min((float(t["seconds"]) for t in traces if (t["dataset"], t["instance"]) == k
                      and float(t["score"]) > best_old[k][0] + 1e-12), default=math.inf)
        lines.append([label(*k), f"{best_old[k][0]:.4f}", best_old[k][1],
                      show(k, best_old[k][1], 1), f"{scores[k, 'dlns'][0][0]:.4f}", f"{passed:.2f}"])
    out += ["## Seconds until DLNS passes the best existing score", "", table(
        ["Instance", "Best existing", "by", "its seconds", "DLNS", "DLNS passes it after"], lines), ""]
    pairs = []
    for a in BASELINES:
        d = [scores[k, "dlns"][0][0] - scores[k, a][0][0] for k in keys if (k, a) in scores]
        if d:
            pairs.append([a, len(d), sum(x > 0 for x in d), f"{mean(d):+.4f}", f"{signed_rank_p(d):.4f}"])
    out += ["## Across these instances (exact one-sided Wilcoxon signed-rank test)", "", table(
        ["Algorithm", "Instances", "DLNS better", "Mean difference", "p"], pairs), ""]
    shown = [k for k in GROUPS["gara"] if (k, "dlns") in cell]
    out += ["## New cities: score (seconds)", "", table(["Algorithm"] + [k[1] for k in shown], [
        [a] + [f"{show(k, a, 0)} ({show(k, a, 1)})" if (k, a) in scores else show(k, a, 0) for k in shown]
        for a in BASELINES + ["dlns"]]), ""]
    (RESULTS / "summary.md").write_text("\n".join(out), encoding="utf-8")
    (RESULTS / "scores.svg").write_text(score_chart(keys, scores, bounds), encoding="utf-8")
    (RESULTS / "convergence.svg").write_text(convergence_chart(keys, traces, best_old), encoding="utf-8")
    print(f"Wrote {RESULTS}/summary.md, scores.svg and convergence.svg")


INK, MUTED, OLD, NEW = "#222222", "#777777", "#9aa5b1", "#0b6fb8"


def _text(x, y, value, size=12, anchor="start", fill=INK) -> str:
    return (f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" text-anchor="{anchor}" '
            f'fill="{fill}">{value}</text>')


def _svg(width, height, parts) -> str:
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
            f'font-family="Helvetica, Arial, sans-serif"><rect width="100%" height="100%" fill="#fff"/>'
            + "".join(parts) + "</svg>\n")


def score_chart(keys, scores, bounds) -> str:
    """Dot plot: every existing algorithm in grey, DLNS in blue."""
    left, right, top, step = 170, 700, 60, 42
    low = 0.3
    x = lambda v: left + (v - low) / (1 - low) * (right - left)  # noqa: E731
    parts = [_text(20, 26, "Score per instance: each existing algorithm (grey) and DLNS (blue)", 15)]
    bottom = top + step * len(keys)
    for tick in (0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0):
        parts.append(f'<line x1="{x(tick):.1f}" x2="{x(tick):.1f}" y1="{top - 10}" y2="{bottom - 10}" stroke="#e5e5e5"/>')
        parts.append(_text(x(tick), bottom + 8, f"{tick:.1f}", 11, "middle", MUTED))
    for i, k in enumerate(keys):
        y = top + 10 + step * i
        parts.append(_text(left - 14, y + 4, label(*k), 12, "end"))
        parts.append(f'<line x1="{x(bounds[k]):.1f}" x2="{x(bounds[k]):.1f}" y1="{y - 11}" y2="{y + 11}" stroke="{INK}" stroke-width="2"/>')
        for a in BASELINES:
            if (k, a) in scores:
                parts.append(f'<circle cx="{x(scores[k, a][0][0]):.1f}" cy="{y}" r="5" fill="{OLD}" fill-opacity="0.75"><title>{a} {scores[k, a][0][0]:.4f}</title></circle>')
        for s, _ in scores[k, "dlns"]:
            parts.append(f'<circle cx="{x(s):.1f}" cy="{y}" r="5" fill="{NEW}" fill-opacity="0.9"><title>dlns {s:.4f}</title></circle>')
    parts.append(_text(left, bottom + 32, "Black mark: provable upper bound (it ignores driving between streets, so it may be unreachable).", 11, fill=MUTED))
    return _svg(740, bottom + 48, parts)


def convergence_chart(keys, traces, best_old) -> str:
    """Small multiples: best score over time, best existing score dashed."""
    width, height, columns = 230, 150, 4
    parts = [_text(20, 26, "Convergence of DLNS: best score against seconds", 15),
             _text(20, 45, "Dashed line: best score of the existing algorithms. Vertical scales differ.", 11, fill=MUTED)]
    for i, k in enumerate(keys):
        ox, oy = 50 + (i % columns) * (width + 10), 85 + (i // columns) * (height + 60)
        curves: dict = {}
        for t in traces:
            if (t["dataset"], t["instance"]) == k:
                curves.setdefault("", []).append((float(t["seconds"]), float(t["score"])))
        values = [s for c in curves.values() for _, s in c] + [best_old[k][0]]
        end = max(t for c in curves.values() for t, _ in c)
        low, high = min(values), max(values)
        X = lambda t: ox + t / end * (width - 45)  # noqa: E731
        Y = lambda s: oy + height - (s - low) / ((high - low) or 1) * height  # noqa: E731
        parts.append(_text(ox, oy - 8, label(*k), 12))
        parts.append(f'<path d="M{ox} {oy}V{oy + height}H{ox + width - 45}" fill="none" stroke="#bbb"/>')
        for value in (low, high):
            parts.append(_text(ox - 4, Y(value) + 4, f"{value:.3f}", 10, "end", MUTED))
        parts.append(_text(ox + width - 45, oy + height + 14, f"{end:.3g} s", 10, "end", MUTED))
        for curve in curves.values():
            path = f"M{X(curve[0][0]):.1f} {Y(curve[0][1]):.1f}" + "".join(
                f"H{X(t):.1f}V{Y(s):.1f}" for t, s in curve[1:])
            parts.append(f'<path d="{path}" fill="none" stroke="{NEW}" stroke-width="2"/>')
        y = Y(best_old[k][0])
        parts.append(f'<line x1="{ox}" x2="{ox + width - 45}" y1="{y:.1f}" y2="{y:.1f}" stroke="{INK}" stroke-dasharray="4 3"/>')
    rows = math.ceil(len(keys) / columns)
    return _svg(50 + columns * (width + 10), 85 + rows * (height + 60), parts)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run")
    run.add_argument("--group", choices=GROUPS, default="classroom")
    run.add_argument("--only", nargs="*", help="instance names within the group")
    run.add_argument("--algorithms", nargs="+", default=["all"], help="names or 'all'")
    run.add_argument("--timeout", type=float, default=900.0, help="kill any run after this many seconds")
    run.add_argument("--workers", type=int, default=6)
    commands.add_parser("report")
    commands.add_parser("one").add_argument("job")
    args = parser.parse_args()
    if args.command == "one":
        print(json.dumps(run_one(*json.loads(args.job))))
    elif args.command == "run":
        command_run(args)
    else:
        command_report(args)
    return 0


if __name__ == "__main__":
    sys.exit(main())
