"""Per-conflict memoization for repeated local refinements of the same loop."""
from .zone_refinement import Partitioned


class DeltaPartitioned(Partitioned):
    """Rebuild reachability, reusing only functions of immutable input values."""

    def __init__(self, loop, bits, splits, stats):
        super().__init__(loop, bits, splits)
        self.stats = stats
        self.vectors = {}
        self.encodings = {}
        self.blocked = {}
        stats.update(vector_hits=0, term_hits=0, term_builds=0, skipped_sources=0)

    def reset(self):
        # An old implication can become disabled after splitting its source.
        self.levels.clear()
        self.terms.clear()
        self.blocked.clear()
        return self

    def vector(self, point):
        point = tuple(point)
        if point in self.vectors:
            self.stats["vector_hits"] += 1
            return self.vectors[point]
        values = super().vector(point)
        if len(self.vectors) < 4096:
            self.vectors[point] = values
        return values

    def _encode(self, frame, key, vector):
        # Both clause identity and versioned bounds matter. Keys alone can
        # alias across branch changes or widening within the same restart.
        guards = tuple(self.splits.get(key[:len(self.bits)], ()))
        tag = frame, self.bits, key, guards, vector
        if tag in self.encodings:
            self.stats["term_hits"] += 1
            return self.encodings[tag]
        term = super()._encode(frame, key, vector)
        if len(self.encodings) >= 2048:
            self.encodings.clear()
        self.encodings[tag] = term
        self.stats["term_builds"] += 1
        return term

    def includes(self, point):
        # During implication closure only reconsider a previously disabled
        # source if the particular region containing it has changed.
        key = self.key(point)
        bound = self.levels.get(key)
        point = tuple(point)
        if point in self.blocked and self.blocked[point] == bound:
            self.stats["skipped_sources"] += 1
            return False
        if bound is not None and all(v <= k for v, k in zip(self.vector(point), bound, strict=True)):
            return True
        if len(self.blocked) < 4096:
            self.blocked[point] = bound
        return False
