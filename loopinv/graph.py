"""Index concrete ICE examples in both directions. Edges always join complete states."""

from __future__ import annotations

from collections import defaultdict, deque
from typing import Iterable

from .depth import SCHEDULED_MODES
from .ice import Counterexample
from .model import Loop

State = tuple[int, ...]


def _bfs(roots, edges):
    links = dict.fromkeys(roots)
    distance = dict.fromkeys(roots, 0)
    queue = deque(links)
    while queue:
        point = queue.popleft()
        for other in edges.get(point, ()):
            if other not in links:
                links[other] = point
                distance[other] = distance[point] + 1
                queue.append(other)
    return links, distance


def _path(point, links):
    path = []
    while point is not None:
        path.append(point)
        point = links[point]
    return path


class CounterexampleGraph:
    def __init__(self, history: Iterable[Counterexample]):
        self.positive, self.negative = {}, {}
        self.successors, self.predecessors = defaultdict(dict), defaultdict(dict)
        for e in history:
            if e.phase == "initialization":
                self.positive[e.state] = None
            elif e.phase == "exit":
                self.negative[e.state] = None
            elif e.phase == "preservation" and e.next_state is not None:
                self.successors[e.state][e.next_state] = None
                self.predecessors[e.next_state][e.state] = None
        self.parent, self.forward = _bfs(self.positive, self.successors)
        self.following, self.backward = _bfs(self.negative, self.predecessors)

    def prefix(self, point: State) -> list[State]:
        return _path(point, self.parent)[::-1]

    def suffix(self, point: State) -> list[State]:
        return _path(point, self.following)

    def complete(self) -> list[State] | None:
        # The first exit reached by multi-source BFS is shortest in this graph.
        for point in self.forward:
            if point in self.negative:
                return self.prefix(point)
        return None

    def statistics(self):
        return dict(positive=len(self.positive), negative=len(self.negative),
                    edges=sum(map(len, self.successors.values())),
                    forward=len(self.forward), backward=len(self.backward),
                    longest_prefix=max(self.forward.values(), default=0),
                    longest_suffix=max(self.backward.values(), default=0))

    def endpoints(self, loop: Loop, strategy: str, limit: int, max_depth: int):
        """Prefer longer reusable paths. The bounds only restrict the guided attempt."""
        if strategy in SCHEDULED_MODES:
            strategy = "bidirectional"
        left = self.forward if strategy in ("prefix", "bidirectional") else {}
        right = self.backward if strategy in ("suffix", "bidirectional") else {}

        def frontier(candidates, links):
            # Consecutive points along the same known chain create a large redundant OR.
            # Keep leaves of the BFS forest, including all ties on different branches.
            interior = {links[p] for p in candidates}
            return [p for p in candidates if p not in interior]

        starts = sorted((p for p in left if left[p] <= max_depth), key=left.get, reverse=True)
        ends = sorted((p for p in right if right[p] <= max_depth), key=right.get, reverse=True)
        if strategy == "bidirectional":
            # Filter by unchanged coordinates only when every affine branch is known.
            updates = loop.syntax.updates if loop.syntax else ()
            fixed = [i for i in range(len(loop.names)) if updates and all(
                row[i].constant == 0 and row[i].coefficients == tuple(
                    int(i == j) for j in range(len(loop.names))) for row in updates)]

            def key(p):
                return tuple(p[i] for i in fixed)

            # Distances are ordered longest first, so the last entry is the minimum.
            cheapest = {key(t): right[t] for t in ends}
            starts = frontier([s for s in starts if key(s) in cheapest and
                               left[s] + cheapest[key(s)] <= max_depth], self.parent)[:limit]
            cheapest = {key(s): left[s] for s in starts}
            ends = [t for t in ends if key(t) in cheapest and
                    right[t] + cheapest[key(t)] <= max_depth]
        else:
            starts = frontier(starts, self.parent)
        return starts[:limit], frontier(ends, self.following)[:limit]
