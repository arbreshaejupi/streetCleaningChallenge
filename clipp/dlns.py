"""Deterministic Large Neighbourhood Search (ruin and recreate). See docs/dlns.md.

A solution is one ordered list of tasks (oriented streets, `dp/tour.py`) per
vehicle, joined by shortest paths. Each iteration removes some tasks (ruin),
re-inserts them together with nearby unserved streets (recreate) and accepts the
result if it is not worse than the current plan by more than a threshold that
shrinks to zero (threshold accepting, Dueck & Scheuer 1990).

Nothing is random and nothing depends on the clock: streets, vehicles and sizes
are visited in fixed cycles, operators are scheduled by their past success, and
streets that were inserted often get a lower priority (long-term memory). The
same instance and parameters therefore always give the same solution. The number
of iterations is fixed and each one is polynomial, so the search is polynomial.

Streets may stay unserved during the search: an unserved mandatory street costs
more than all optional streets together, so the search can cross infeasible
plans but only plans that clean every mandatory street are ever returned.
"""

import math
import time
from array import array
from dataclasses import dataclass, field
from heapq import heappop, heappush

from .dp.assignment import route_from_tasks
from .dp.bounds import upper_bound
from .dp.distances import INF, Oracle
from .dp.improve import Sequencer
from .dp.io import Problem, problem_from_instance
from .dp.objective import Evaluation, Route, to_repo_solution
from .dp.simple import DENSE_LIMIT, finish, solve_simple
from .dp.tour import end, orientations, select_streets, servable, start
from .solver import Solution

EPS = 1e-12


@dataclass(frozen=True)
class Params:
    """All tunable settings. Values are relative, so they need no per-instance tuning."""
    iterations: int = 20_000          # ruin-and-recreate iterations of the main search
    repair_iterations: int = 20_000   # most iterations spent on finding a first valid plan
    variant: int = 0                  # shifts all fixed cycles: another, equally fixed, search path
    warm_start: bool = True           # start from dp-simple; False = from empty routes
    adaptive: bool = True             # False = operators take equal turns
    # Largest accepted loss, in units of the mean street contribution; falls
    # geometrically from start to end, and is zero in the last tenth of the run.
    start_threshold: float = 0.5
    end_threshold: float = 0.01
    # Price of a second of route time, in units of the mean contribution per second.
    time_price: float = 0.3
    mean_removed: int = 10            # average number of tasks removed by string removal
    max_string: int = 10              # longest string removed from one route
    repair_slack: float = 0.3         # first phase: accepted detour, in mean street times
    memory: float = 0.3               # priority lost by the most often inserted street
    nearby_unserved: int = 12         # unserved streets near the ruin tried again
    other_unserved: int = 4           # further unserved streets tried again, in turn
    segment: int = 100                # iterations between operator-weight updates
    reaction: float = 0.2             # speed of the operator-weight updates
    max_junctions: int = 8000         # above this only the start solution is returned
    polish_tasks: int = 150           # longest route given to the final local search
    polish_moves: int = 1000          # most improving moves per route in that local search

    def __post_init__(self) -> None:
        if min(self.iterations, self.repair_iterations, self.variant) < 0:
            raise ValueError("iterations, repair_iterations and variant must not be negative")
        if not 0 < self.end_threshold <= self.start_threshold:
            raise ValueError("need 0 < end_threshold <= start_threshold")
        if not 0 <= self.memory < 1:
            raise ValueError("memory must be in [0, 1)")
        if self.time_price <= 0:
            raise ValueError("time_price must be positive")
        if min(self.mean_removed, self.max_string, self.segment) < 1:
            raise ValueError("mean_removed, max_string and segment must be at least 1")


@dataclass
class Result:
    routes: list[Route]
    evaluation: Evaluation
    start_score: float | None         # None: dp-simple found no valid start
    iterations: int = 0
    seconds: float = 0.0
    status: str = ""                  # why the run stopped
    trace: list[tuple[float, int, float]] = field(default_factory=list)  # s, iteration, score
    weights: dict[str, float] = field(default_factory=dict)


def _matching_bound(nodes: list[int], adjacency) -> float:
    """Lower bound on the cost of joining `nodes` in pairs by paths (any feasible dual
    solution y with y_u + y_v <= distance(u, v) is one, by weak LP duality)."""
    if len(nodes) < 2:
        return 0.0
    wanted, distance = set(nodes), {}
    for source in nodes:
        found, heap = {source: 0}, [(0, source)]
        while heap:
            d, u = heappop(heap)
            if d > found[u]:
                continue
            for v, t in adjacency[u]:
                if d + t < found.get(v, INF):
                    found[v] = d + t
                    heappush(heap, (d + t, v))
        distance[source] = [(v, found.get(v, INF)) for v in nodes if v != source]
    y = {u: min(d for _, d in distance[u]) / 2 for u in nodes}
    for _ in range(20):   # raise each value as far as its tightest pair allows
        for u in nodes:
            y[u] = max(y[u], min(d - y[v] for v, d in distance[u]))
    return sum(y[u] for u in wanted)


def infeasibility_proof(problem: Problem, unreachable: list[int]) -> str | None:
    """A reason why no valid solution can exist, or None if none is found.

    The mandatory streets with requirement >= r must all be driven by the vehicles with
    capacity >= r. Every route returns to its start, so in the union of these routes each
    junction has an even degree: the junctions where an odd number of these streets meet
    must be joined in pairs by extra driving. The bound lets every street be driven both
    ways, which can only make it smaller.
    """
    if unreachable:
        return f"mandatory streets unreachable within T: {unreachable[:10]}"
    mandatory = [j for j in range(problem.num_streets) if problem.category[j] == "M"]
    adjacency = None
    for need in sorted({problem.requirement[j] for j in mandatory}):
        streets = [j for j in mandatory if problem.requirement[j] >= need]
        work = sum(problem.time[j] for j in streets)
        fleet = problem.time_limit * sum(q >= need for q in problem.capacities)
        extra = 0.0
        if work <= fleet and problem.num_junctions <= DENSE_LIMIT:
            if adjacency is None:
                adjacency = [[] for _ in range(problem.num_junctions)]
                for j in range(problem.num_streets):
                    adjacency[problem.a[j]].append((problem.b[j], problem.time[j]))
                    adjacency[problem.b[j]].append((problem.a[j], problem.time[j]))
            degree = [0] * problem.num_junctions
            for j in streets:
                degree[problem.a[j]] += 1
                degree[problem.b[j]] += 1
            extra = _matching_bound([u for u, d in enumerate(degree) if d % 2], adjacency)
        if work + extra > fleet:
            return (f"proven infeasible: mandatory streets with requirement >= {need} need at least "
                    f"{math.ceil(work + extra)} s ({work} s on the streets, {math.ceil(extra)} s "
                    f"between them), the vehicles able to clean them have {fleet} s")
    return None


class _Plan:
    """One vehicle's task sequence with the data needed to price insertions in O(1).

    Position k lies between task k-1 and task k (the depot at both ends):
    rows[k] = distances from the junction before it, starts[k] = junction after
    it, legs[k] = travel time between them.
    """
    __slots__ = ("vehicle", "seq", "rows", "starts", "legs", "time", "prices")

    def __init__(self, vehicle, seq, rows, starts, legs, total) -> None:
        self.vehicle, self.seq, self.rows = vehicle, seq, rows
        self.starts, self.legs, self.time = starts, legs, total
        self.prices: dict[int, tuple | None] = {}   # street -> best_position, until it changes

    def copy(self) -> "_Plan":
        return _Plan(self.vehicle, self.seq[:], self.rows[:], self.starts[:],
                     self.legs[:], self.time)


class _Search:
    def __init__(self, problem: Problem, oracle: Oracle, streets: list[int],
                 params: Params) -> None:
        self.p, self.oracle, self.params = problem, oracle, params
        self.turns: dict[str, int] = {}   # position of every fixed cycle
        self.inserted = dict.fromkeys(streets, 0)
        self.most_inserted = 1
        self.T, self.depot = problem.time_limit, problem.depot
        self.row_cache: dict[int, object] = {}
        self.near_cache: dict[int, list[int]] = {}
        self.streets = streets
        self.mandatory = {j for j in streets if problem.category[j] == "M"}
        self.time = problem.time
        self.options = {
            j: [(o, start(problem, o), end(problem, o)) for o in orientations(problem, j)
                if servable(problem, oracle, o)] for j in streets}
        # contribution of street j per vehicle; None = this vehicle must not serve it
        by_capacity = {}
        for q in problem.fleet_capacities():
            column = {}
            for j in streets:
                d = problem.delta(j, q)
                column[j] = d if d is not None and (j in self.mandatory or d > 0) else None
            by_capacity[q] = column
        self.delta = [by_capacity[q] for q in problem.capacities]
        # Scale of the objective: contribution of the useful streets or, when no street can
        # add to the score (alpha = 0), the loss from cleaning with a larger vehicle.
        worth = {j: max(0.0, problem.best_delta(j)) for j in streets}
        if not any(worth.values()):
            worth = {j: max(abs(c[j]) for c in by_capacity.values() if c[j] is not None)
                     for j in streets}
        useful = [j for j in streets if worth[j] > 0]
        total = sum(worth[j] for j in useful)
        self.mean_value = total / len(useful) if useful else 1.0
        self.price = params.time_price * (total / sum(problem.time[j] for j in useful)
                                          if useful else 1.0)
        # more than everything else in the objective together
        self.penalty = (self.mean_value + self.price * self.T * len(problem.capacities)
                        + 2.0 * sum(max(abs(c[j]) for c in by_capacity.values() if c[j] is not None)
                                    for j in streets))
        self.plans: list[_Plan] = []
        self.where: dict[int, int] = {}   # served street -> vehicle
        self.missing = set(streets)       # unserved streets
        self.weight: dict[int, int] | None = None   # set while a first valid plan is sought
        self.stride = max(1, round(0.618 * len(streets)))
        for step in range(params.variant + 1):   # the variant-th next stride without a common factor
            self.stride += step > 0
            while math.gcd(self.stride, len(streets)) > 1:
                self.stride += 1

    # -- fixed cycles instead of random numbers -------------------------------
    def turn(self, name: str, low: int, high: int) -> int:
        """Next value of a cycle; repeated calls walk through low..high."""
        count = self.turns.get(name, self.params.variant)
        self.turns[name] = count + 1
        return low + count % (high - low + 1)

    def next_street(self, name: str) -> int:
        """Visits every street once per sweep. The stride is coprime with the number
        of streets and spreads consecutive visits over the whole list."""
        n = len(self.streets)
        count = self.turns.get(name, self.params.variant)
        self.turns[name] = count + 1
        return self.streets[count * self.stride % n]

    def next_plan(self, name: str) -> _Plan:
        return self.plans[self.turn(name, 0, len(self.plans) - 1)]

    def priority(self, j: int) -> float:
        """Between 1 - memory and 1; low for streets that were inserted very often."""
        return 1.0 - self.params.memory * self.inserted[j] / self.most_inserted

    # -- plans --------------------------------------------------------------
    def row(self, u: int):
        r = self.row_cache.get(u)
        if r is None:
            if u == self.depot:
                r = self.oracle.from_depot[0]
            elif self.p.num_junctions <= DENSE_LIMIT:
                r = self.oracle.dist_row(u)
            else:   # compact copy: a list of ints needs about nine times the memory
                r = array("q", self.oracle.net.tree(u)[0])
            self.row_cache[u] = r
        return r

    def plan(self, vehicle: int, seq: list[int]) -> _Plan:
        p = self.p
        rows = [self.row(self.depot)] + [self.row(end(p, o)) for o in seq]
        starts = [start(p, o) for o in seq] + [self.depot]
        legs = [r[s] for r, s in zip(rows, starts)]
        return _Plan(vehicle, list(seq), rows, starts, legs,
                     sum(legs) + sum(self.time[o >> 1] for o in seq))

    def load(self, seqs: list[list[int]]) -> None:
        self.plans = [self.plan(v, s) for v, s in enumerate(seqs)]
        self.where = {o >> 1: v for v, s in enumerate(seqs) for o in s}
        self.missing = set(self.streets) - self.where.keys()

    def best_position(self, plan: _Plan, j: int):
        """Cheapest feasible (added time, position, task, start, end) in one route."""
        if j in plan.prices:
            return plan.prices[j]
        t = self.time[j]
        room = self.T - plan.time - t
        best = None
        for o, s, e in self.options[j]:
            back = self.row(e)
            extra = [r[s] + back[x] - leg
                     for r, x, leg in zip(plan.rows, plan.starts, plan.legs)]
            low = min(extra)
            if low <= room and (best is None or low + t < best[0]):
                best = (low + t, extra.index(low), o, s, e)
        plan.prices[j] = best
        return best

    def insert(self, plan: _Plan, move) -> None:
        added, k, o, s, e = move
        back = self.row(e)
        plan.seq.insert(k, o)
        plan.legs[k:k + 1] = [plan.rows[k][s], back[plan.starts[k]]]
        plan.rows.insert(k + 1, back)
        plan.starts.insert(k, s)
        plan.time += added
        plan.prices = {}

    def near(self, j: int) -> list[int]:
        """The streets closest to street j (including j), nearest first."""
        found = self.near_cache.get(j)
        if found is None:
            row = self.row(self.options[j][0][2])
            found = sorted((x for x in self.streets if x != j),
                           key=lambda x: (min(row[s] for _, s, _ in self.options[x]), x))[:150]
            found.insert(0, j)
            self.near_cache[j] = found
        return found

    # -- ruin: each returns (seed street, streets to remove) ------------------
    def ruin_strings(self):
        """Slack induction by string removals (Christiaens & Vanden Berghe, 2020):
        consecutive tasks from several routes that pass near one street."""
        params = self.params
        seed = self.next_street("strings")
        served = [pl for pl in self.plans if pl.seq]
        average = sum(len(pl.seq) for pl in served) / max(1, len(served))
        longest = max(1, int(min(params.max_string, average)))
        routes = self.turn("routes", 1, max(1, 4 * params.mean_removed // (1 + longest)))
        removed: list[int] = []
        used = set()
        for j in self.near(seed):
            v = self.where.get(j)
            if v is None or v in used:
                continue
            seq = self.plans[v].seq
            size = min(self.turn("string size", 1, longest), len(seq))
            at = next(k for k, o in enumerate(seq) if o >> 1 == j)
            first = self.turn("string start", max(0, at - size + 1), min(at, len(seq) - size))
            removed += [o >> 1 for o in seq[first:first + size]]
            used.add(v)
            if len(used) >= routes:
                break
        return seed, removed

    def ruin_cluster(self):
        """The served streets nearest to one street, whatever their route."""
        seed = self.next_street("cluster")
        count = self.turn("cluster size", 2, 2 * self.params.mean_removed)
        return seed, [j for j in self.near(seed) if j in self.where][:count]

    def ruin_worst(self):
        """Streets that add little score per second in their current position."""
        plan = self.next_plan("worst")
        if not plan.seq:
            return self.ruin_strings()
        ranked = []
        for k, o in enumerate(plan.seq):
            j = o >> 1
            saved = (plan.legs[k] + self.time[j] + plan.legs[k + 1]
                     - plan.rows[k][plan.starts[k + 1]])
            ranked.append((self.delta[plan.vehicle][j] / (saved + 1), j))
        ranked.sort()
        # every step-th street of the ranking, starting near the worst one
        size = self.turn("worst size", 1, self.params.mean_removed)
        step = self.turn("worst step", 1, 3)
        skip = min(self.turn("worst skip", 0, 6), len(ranked) - 1)
        removed = [j for _, j in ranked[skip::step][:size]]
        return removed[0], removed

    def ruin_segment(self):
        """One long stretch (up to half) of a single route."""
        plan = self.next_plan("segment")
        n = len(plan.seq)
        if n < 2:
            return self.ruin_strings()
        size = self.turn("segment size", 1, max(1, min(n // 2, 4 * self.params.mean_removed)))
        first = self.next_street("segment start") % (n - size + 1)
        removed = [o >> 1 for o in plan.seq[first:first + size]]
        return removed[size // 2], removed

    # -- recreate: insert `pool` into `plans` (already private copies if open) --
    def _targets(self, plans, opened, j):
        """Routes worth trying: the ruined ones, and others with enough spare time."""
        t = self.time[j]
        return [v for v, plan in enumerate(plans) if self.delta[v][j] is not None
                and (v in opened or self.T - plan.time >= t)]

    def _commit(self, plans, opened, v, move):
        if v not in opened:
            plans[v] = plans[v].copy()
            opened.add(v)
        self.insert(plans[v], move)

    def recreate_ordered(self, plans, opened, pool):
        """One pass in one of several orders, which take turns."""
        time_of, price = self.time, self.price
        kind = self.turn("order", 0, 3)
        if self.weight is not None and kind < 2:   # first phase: hardest to place first
            key = {j: (-self.weight[j] if kind == 0 else -self.p.requirement[j], -time_of[j])
                   for j in pool}
        elif kind == 0:   # least often inserted first
            key = {j: self.inserted[j] for j in pool}
        elif kind == 1:   # best contribution per second first
            key = {j: -self.p.best_delta(j) / max(1, time_of[j]) for j in pool}
        elif kind == 2:   # longest street first
            key = {j: -time_of[j] for j in pool}
        else:             # farthest from the depot first
            far = self.row(self.depot)
            key = {j: -far[self.options[j][0][1]] for j in pool}
        placed = []
        for j in sorted(pool, key=lambda j: (j not in self.mandatory, key[j], j)):
            best = None
            for v in self._targets(plans, opened, j):
                move = self.best_position(plans[v], j)
                if move is not None:
                    gain = self.delta[v][j] - price * move[0]
                    if best is None or gain > best[0]:
                        best = (gain, v, move)
            if best is not None and (best[0] > 0 or j in self.mandatory):
                self._commit(plans, opened, best[1], best[2])
                placed.append((j, best[1]))
        return placed

    def _recreate_by(self, plans, opened, pool, regret):
        """Repeatedly insert the best street; only the changed route is re-priced."""
        price, mandatory = self.price, self.mandatory
        weight = {j: self.priority(j) for j in sorted(pool)}
        table: dict[int, dict[int, tuple]] = {}
        for j in weight:
            moves = {}
            for v in self._targets(plans, opened, j):
                move = self.best_position(plans[v], j)
                if move is not None:
                    moves[v] = move
            table[j] = moves
        placed = []
        while True:
            best = None
            for j, moves in table.items():
                if not moves:
                    continue
                gains = sorted(((self.delta[v][j] - price * m[0], -v) for v, m in moves.items()),
                               reverse=True)
                gain, v = gains[0][0], -gains[0][1]
                if gain <= 0 and j not in mandatory:
                    continue
                if regret:
                    second = gains[1][0] if len(gains) > 1 else gain - 10 * self.mean_value
                    rank = (gain - second) * weight[j]
                else:
                    rank = self.delta[v][j] / (moves[v][0] + 1) * weight[j]
                key = (j in mandatory, rank)
                if best is None or key > best[0]:
                    best = (key, j, v)
            if best is None:
                return placed
            _, j, v = best
            self._commit(plans, opened, v, table.pop(j)[v])
            placed.append((j, v))
            for x, moves in table.items():
                if self.delta[v][x] is None:
                    continue
                move = self.best_position(plans[v], x)
                if move is None:
                    moves.pop(v, None)
                else:
                    moves[v] = move

    def recreate_ratio(self, plans, opened, pool):
        return self._recreate_by(plans, opened, pool, regret=False)

    def recreate_regret(self, plans, opened, pool):
        return self._recreate_by(plans, opened, pool, regret=True)

    # -- one iteration --------------------------------------------------------
    def cost_of(self, plans, vehicles) -> float:
        """Contribution minus priced route time of the given routes."""
        return sum(sum(self.delta[v][o >> 1] for o in plans[v].seq)
                   - self.price * plans[v].time for v in vehicles)

    def neighbour(self, ruin, recreate, mandatory_only=False):
        """Apply one ruin and one recreate operator without touching the current state.

        Returns (new plans, changed vehicles, removed streets, placed (street, vehicle)).
        """
        seed, removed = ruin()
        gone = set(removed)
        plans = self.plans[:]
        opened = set()
        for v in sorted({self.where[j] for j in gone}):
            plans[v] = self.plan(v, [o for o in plans[v].seq if o >> 1 not in gone])
            opened.add(v)
        pool = set(gone)
        pool.update(self.missing & self.mandatory)
        if not mandatory_only:
            nearby = [j for j in self.near(seed) if j in self.missing]
            pool.update(nearby[:self.params.nearby_unserved])
            for _ in range(self.params.other_unserved):
                j = self.next_street("unserved")
                if j in self.missing:
                    pool.add(j)
        placed = recreate(plans, opened, pool)
        for j, _ in placed:
            self.inserted[j] += 1
            self.most_inserted = max(self.most_inserted, self.inserted[j])
        return plans, opened, gone, placed

    def repair(self, limit: int) -> int:
        """First phase: serve every mandatory street, ignoring the optional ones.

        Each unserved street gains weight for every iteration it stays out, and a plan is
        accepted if the weight of its unserved streets is smaller, or equal without
        taking much longer. Streets that are hard to place thereby push out easier ones
        (absence counters of Christiaens & Vanden Berghe, 2020). Returns the iterations used.
        """
        weight = dict.fromkeys(sorted(self.mandatory), 1)
        lacking = self.missing & self.mandatory
        self.weight, normal, self.price = weight, self.price, 10 * self.price
        slower = self.params.repair_slack * sum(self.time[j] for j in weight) / max(1, len(weight))
        ruins = [self.ruin_strings, self.ruin_cluster, self.ruin_segment]
        recreates = [self.recreate_ordered, self.recreate_regret]
        count = 0
        while lacking and count < limit:
            plans, changed, gone, placed = self.neighbour(
                ruins[count % 3], recreates[count // 3 % 2], mandatory_only=True)
            count += 1
            left = (lacking | gone) - {j for j, _ in placed}
            before, after = sum(weight[j] for j in lacking), sum(weight[j] for j in left)
            extra = sum(plans[v].time - self.plans[v].time for v in changed)
            if after < before or after == before and extra <= slower:
                self.accept(plans, gone, placed)
                lacking = left
            for j in lacking:
                weight[j] += 1
        self.price, self.weight = normal, None
        return count

    def accept(self, plans, gone, placed) -> None:
        self.plans = plans
        for j in gone:
            del self.where[j]
        self.missing |= gone
        for j, v in placed:
            self.where[j] = v
            self.missing.discard(j)


def _schedule(credit: list[float], weights: list[float]) -> int:
    """Smooth weighted round-robin: operator i is used in proportion to weights[i],
    with its turns spread as evenly as possible."""
    for i, w in enumerate(weights):
        credit[i] += w
    chosen = max(range(len(weights)), key=lambda i: (credit[i], -i))
    credit[chosen] -= sum(weights)
    return chosen


def _materialise(problem: Problem, oracle: Oracle, seqs: list[list[int]]):
    """Exact routes, optimal cleaning assignment and independent validation."""
    routes = [route_from_tasks(problem, oracle, v, s) for v, s in enumerate(seqs)]
    dense = problem.num_junctions <= DENSE_LIMIT
    return routes, finish(problem, oracle, routes, dense, [])


def _polish(search: _Search, seqs: list[list[int]]) -> list[list[int]]:
    """Deterministic local search and cheapest insertion of the DP solvers."""
    p = search.p
    if max(map(len, seqs)) > search.params.polish_tasks:
        return seqs
    sequencer = Sequencer(p, search.oracle)
    limit = search.params.polish_moves
    seqs = [list(s) for s in seqs]
    for s in seqs:   # Sequencer.improve with a cap, which keeps the step polynomial
        for _ in range(limit):
            if not (sequencer._flip(s) or sequencer._or_opt(s) or sequencer._two_opt(s, 40)):
                break
    candidates = set(search.streets) - {o >> 1 for s in seqs for o in s}
    for v in sorted(range(len(seqs)), key=lambda v: (p.capacities[v], v)):
        seqs[v] = sequencer.insert(seqs[v], p.capacities[v], candidates)
    return seqs


def solve_dlns(problem: Problem, params: Params = Params()) -> Result:
    started = time.perf_counter()
    clock = lambda: time.perf_counter() - started  # noqa: E731
    oracle = Oracle(problem)
    selection = select_streets(problem, oracle)
    proof = infeasibility_proof(problem, selection.unreachable_mandatory)
    if proof:
        raise ValueError(proof)
    bound = upper_bound(problem, oracle)

    seqs: list[list[int]] = [[] for _ in range(problem.num_vehicles)]
    best = None                                  # (routes, evaluation)
    if params.warm_start or problem.num_junctions > params.max_junctions:
        try:
            first = solve_simple(problem, oracle)
            best, seqs = (first.routes, first.evaluation), first.services
        except ValueError:
            pass                                 # no valid start: build one below
    start_score = best[1].score if best else None
    trace = [(clock(), 0, start_score)] if best else []
    if best and best[1].score >= bound - 1e-9:
        return Result(*best, start_score, 0, clock(), "optimal: score equals upper bound", trace)
    if problem.num_junctions > params.max_junctions:
        if best is None:
            raise ValueError("no valid start solution and the network exceeds max_junctions")
        return Result(*best, start_score, 0, clock(), "start solution: above max_junctions", trace)

    streets = sorted(selection.mandatory + selection.optional)
    search = _Search(problem, oracle, streets, params)
    # keep only tasks the search itself would allow in that vehicle
    search.load([[o for o in s if search.delta[v].get(o >> 1) is not None]
                 for v, s in enumerate(seqs)])
    repairs = search.repair(params.repair_iterations)
    search.accept(search.plans, set(), search.recreate_ordered(search.plans, set(), set(search.missing)))

    ruins = [search.ruin_strings, search.ruin_cluster, search.ruin_worst, search.ruin_segment]
    recreates = [search.recreate_ordered, search.recreate_ratio, search.recreate_regret]
    credit = [[0.0] * len(ruins), [0.0] * len(recreates)]
    weights = [[1.0] * len(ruins), [1.0] * len(recreates)]
    rewards = [[0.0] * len(w) for w in weights]
    uses = [[0] * len(w) for w in weights]

    def snapshot():
        return [plan.seq for plan in search.plans]   # plans are replaced, never edited

    base = 1.0 - problem.alpha
    vehicles = range(problem.num_vehicles)
    value = sum(search.delta[v][o >> 1] for v in vehicles for o in search.plans[v].seq)
    lacking = len(search.missing & search.mandatory)
    best_value = value if not lacking else -math.inf
    best_seqs = snapshot()
    if not lacking and (not trace or base + value > trace[-1][2]):
        trace.append((clock(), 0, base + value))
    loosest = params.start_threshold * search.mean_value
    shrink = params.end_threshold / params.start_threshold
    last_tenth = params.iterations - params.iterations // 10
    iteration, status = 0, "iteration limit"
    while iteration < params.iterations:
        if base + best_value >= bound - 1e-9:
            status = "optimal: score equals upper bound"
            break
        iteration += 1
        r, c = _schedule(credit[0], weights[0]), _schedule(credit[1], weights[1])
        plans, changed, gone, placed = search.neighbour(ruins[r], recreates[c])
        new_lacking = lacking + (len(gone & search.mandatory)
                                 - sum(j in search.mandatory for j, _ in placed))
        change = (search.cost_of(plans, changed) - search.cost_of(search.plans, changed)
                  - search.penalty * (new_lacking - lacking))
        reward = 0.0
        threshold = (0.0 if iteration > last_tenth
                     else loosest * shrink ** (iteration / max(1, last_tenth)))
        if change >= -threshold:
            search.accept(plans, gone, placed)
            lacking = new_lacking
            reward = 3.0 if change > EPS else 1.0 if change < -EPS else 0.0
            if not lacking:
                value = sum(search.delta[v][o >> 1] for v in vehicles
                            for o in search.plans[v].seq)
                if value > best_value + EPS:
                    best_value, best_seqs, reward = value, snapshot(), 10.0
                    if not trace or base + value > trace[-1][2]:
                        trace.append((clock(), iteration, base + value))
        for kind, chosen in ((0, r), (1, c)):
            rewards[kind][chosen] += reward
            uses[kind][chosen] += 1
        if params.adaptive and iteration % params.segment == 0:
            for kind, row in enumerate(weights):
                average = sum(rewards[kind]) / sum(uses[kind])
                for i, used in enumerate(uses[kind]):
                    if used and average > 0:   # relative reward, so late phases still adapt
                        row[i] = max(0.1, (1 - params.reaction) * row[i]
                                     + params.reaction * rewards[kind][i] / used / average)
                    uses[kind][i], rewards[kind][i] = 0, 0.0

    if best_value > -math.inf:
        for candidate in (best_seqs, _polish(search, best_seqs)):
            routes, evaluation = _materialise(problem, oracle, candidate)
            if evaluation.valid and (best is None or evaluation.score > best[1].score + EPS):
                best = (routes, evaluation)
    if best is None:
        raise ValueError(f"DLNS found no solution cleaning every mandatory street "
                         f"({iteration} iterations, {clock():.1f} s, {lacking} missing at the end); "
                         "this does not prove that none exists")
    trace.append((clock(), iteration, best[1].score))
    names = [f.__name__ for f in ruins + recreates]
    return Result(*best, start_score, iteration, clock(), status, trace,
                  dict(zip(names, weights[0] + weights[1])))


last_result: Result | None = None


def solve(instance, **options) -> Solution:
    """`main.py --algorithm dlns`; `options` are fields of `Params`."""
    global last_result
    problem = problem_from_instance(instance)
    last_result = solve_dlns(problem, Params(**options))
    return to_repo_solution(problem, last_result.routes)
