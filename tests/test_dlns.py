"""Tests for the deterministic large neighbourhood search (clipp/dlns.py)."""

import ast
import os
import subprocess
import sys
import unittest
from dataclasses import replace
from pathlib import Path

from clipp import dlns
from clipp.dp.io import problem_from_instance
from clipp.dp.objective import evaluate
from clipp.dp.simple import solve_simple
from clipp.dp.tour import select_streets
from clipp.parser import Instance, Street, parse_instance
from clipp.scoring import calculate_score
from clipp.validator import validate_solution

DATA = Path(__file__).resolve().parents[1] / "data/input"


def original(name):
    """Synthetic instance with its original time limit (the committed files halve it)."""
    instance = parse_instance(DATA / f"syntetic_generated/instance_{name}.txt")
    hard = parse_instance(DATA / f"hardened_instances/synthetic/instance_{name}.txt")
    return replace(instance, max_time=hard.max_time)


class DlnsTests(unittest.TestCase):
    def test_valid_and_never_below_the_start(self):
        for name in "ACD":
            instance = original(name)
            solution = dlns.solve(instance, iterations=150)
            self.assertEqual(validate_solution(instance, solution), [])
            score = calculate_score(instance, solution).score
            start = solve_simple(problem_from_instance(instance)).evaluation.score
            self.assertGreaterEqual(score, start)
            self.assertAlmostEqual(score, dlns.last_result.evaluation.score, places=9)

    def test_every_run_gives_the_same_solution(self):
        """Also in new processes with different hash seeds."""
        code = ("import sys; sys.path.insert(0, sys.argv[1]);"
                "from tests.test_dlns import original; from clipp import dlns; import hashlib;"
                "print(hashlib.sha256(repr(dlns.solve(original('C'), iterations=300))"
                ".encode()).hexdigest())")
        root = str(DATA.parents[1])
        results = {subprocess.run([sys.executable, "-c", code, root], check=True, text=True,
                                  capture_output=True,
                                  env={**os.environ, "PYTHONHASHSEED": seed}).stdout
                   for seed in ("0", "1", "12345")}
        self.assertEqual(len(results), 1)

    def test_no_random_source_is_imported(self):
        tree = ast.parse(Path(dlns.__file__).read_text(encoding="utf-8"))
        names = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        names |= {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        self.assertFalse(names & {"random", "secrets", "uuid", "numpy"})

    def test_number_of_iterations_is_bounded(self):
        dlns.solve(original("D"), iterations=50)
        self.assertEqual(dlns.last_result.iterations, 50)

    def test_better_than_the_published_best_on_hardened_e(self):
        instance = parse_instance(DATA / "hardened_instances/synthetic/instance_E.txt")
        solution = dlns.solve(instance, iterations=5000)
        self.assertEqual(validate_solution(instance, solution), [])
        self.assertGreater(calculate_score(instance, solution).score, 0.4403424983)

    def test_works_without_a_warm_start(self):
        instance = original("B")
        solution = dlns.solve(instance, iterations=300, warm_start=False)
        self.assertEqual(validate_solution(instance, solution), [])
        self.assertIsNone(dlns.last_result.start_score)

    def test_stops_when_the_start_is_proven_optimal(self):
        instance = parse_instance(DATA / "hardened_instances/Presheva/instance.txt")
        dlns.solve(instance)
        self.assertEqual(dlns.last_result.iterations, 0)
        self.assertIn("optimal", dlns.last_result.status)

    def test_infeasible_instances_are_reported_with_a_proof(self):
        for name, reason in (("A", "unreachable"), ("D", "proven infeasible"),
                             ("E", "proven infeasible")):
            instance = parse_instance(DATA / f"syntetic_generated/instance_{name}.txt")
            with self.assertRaisesRegex(ValueError, reason):
                dlns.solve(instance, iterations=1)

    def test_driving_between_streets_is_part_of_the_proof(self):
        """The streets alone fit into the fleet time, but not with the unavoidable detours."""
        instance = parse_instance(DATA / "syntetic_generated/instance_C.txt")
        with self.assertRaisesRegex(ValueError, "proven infeasible: .* between them"):
            dlns.solve(instance, iterations=1)

    def test_finds_a_valid_plan_when_the_start_solver_fails(self):
        instance = parse_instance(DATA / "clipp_instances/j.txt")
        with self.assertRaises(ValueError):
            solve_simple(problem_from_instance(instance))
        for variant in (0, 1):
            solution = dlns.solve(instance, iterations=100, variant=variant)
            self.assertEqual(validate_solution(instance, solution), [])

    def test_mandatory_streets_are_kept_when_only_waste_counts(self):
        """With alpha = 0 no street adds to the score; they must be cleaned anyway."""
        instance = replace(parse_instance(DATA / "clipp_instances/j.txt"), water_waste_penalty=0.0)
        solution = dlns.solve(instance, iterations=100)
        self.assertEqual(validate_solution(instance, solution), [])

    def test_street_too_heavy_for_the_fleet(self):
        instance = Instance(2, 1, 100, 1, 0, 1.0, [Street(0, 0, 1, 2, 5, 100, "M", 30)], ["S"])
        with self.assertRaisesRegex(ValueError, "proven infeasible"):
            dlns.solve(instance, iterations=1)

    def test_parameters_are_checked(self):
        for wrong in ({"iterations": -1}, {"time_price": 0}, {"end_threshold": 2.0},
                      {"segment": 0}, {"variant": -1}, {"repair_iterations": -1}):
            with self.assertRaises(ValueError):
                dlns.Params(**wrong)

    def test_incremental_data_matches_a_rebuild(self):
        """After many operator calls the cached route data equals data built from scratch."""
        problem = problem_from_instance(original("C"))
        oracle = dlns.Oracle(problem)
        chosen = select_streets(problem, oracle)
        search = dlns._Search(problem, oracle, sorted(chosen.mandatory + chosen.optional),
                              dlns.Params(iterations=1))
        search.load([[] for _ in problem.fleet])
        ruins = [search.ruin_strings, search.ruin_cluster, search.ruin_worst, search.ruin_segment]
        recreates = [search.recreate_ordered, search.recreate_ratio, search.recreate_regret]
        search.accept(search.plans, set(),
                      search.recreate_ordered(search.plans, set(), set(search.missing)))
        for i in range(200):
            plans, _, gone, placed = search.neighbour(ruins[i % 4], recreates[i % 3])
            search.accept(plans, gone, placed)
            served = [o >> 1 for plan in search.plans for o in plan.seq]
            self.assertEqual(len(served), len(set(served)))
            self.assertEqual(set(served), set(search.where))
            self.assertEqual(set(search.streets) - set(served), search.missing)
            for v, plan in enumerate(search.plans):
                fresh = search.plan(v, plan.seq)
                self.assertEqual((plan.time, plan.legs, plan.starts),
                                 (fresh.time, fresh.legs, fresh.starts))
                self.assertLessEqual(plan.time, problem.time_limit)
        routes, evaluation = dlns._materialise(problem, oracle, [p.seq for p in search.plans])
        self.assertEqual(evaluate(problem, routes).score, evaluation.score)


if __name__ == "__main__":
    unittest.main()
