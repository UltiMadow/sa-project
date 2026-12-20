"""Time-aware continuation for productive Boolean contexts, with shared guards."""

from collections import Counter
from statistics import median
from time import monotonic

import z3

from .elastic import ElasticRefinement
from .reserve import CHECK, TAIL, WINDOW
from .relational import conjuncts


class ContextFlow(ElasticRefinement):
    """Increase width and iterations only while the hypotheses keep changing."""

    extra_limit = 1664
    capacity = 48

    @classmethod
    def start(cls, budget, parent, wall, stats):
        ceiling = min(parent.deadline-.45, wall.deadline-TAIL)
        result = cls(budget, ceiling, stats, "context")
        result.parent, result.wall = parent, wall
        return result

    def expand(self):
        # A changing bound only counts once per witness. Keep time for checking.
        now = monotonic()
        if (self.capacity < 192 and now < self.budget.deadline and len(self.recent)==WINDOW
                and sum(f for f,_ in self.recent)>=6 and len(set(self.candidates))>=6):
            cost = median(t for _,t in self.recent)
            if self.ceiling-now > CHECK+16*cost:
                self.capacity += 32
                self.stats["capacity"] = self.capacity
        return self.capacity

    def record(self, witness, rounds, cap):
        if rounds >= 512 and rounds % 32 == 0 and len(set(self.candidates))>=6:
            # Borrow only at live checkpoints, accounting against the parent's
            # original tail. An exhausted guard learner or BMC is never revived.
            now = monotonic()
            if (now < min(self.parent.deadline, self.budget.deadline)
                    and self.ceiling-now < .9):
                end = min(self.wall.deadline-TAIL, self.parent.deadline+.65)
                if end > self.parent.deadline:
                    self.parent.deadline = end
                    self.ceiling = end-.45
                    self.stats["borrow_at"] = rounds
        if not super().record(witness, rounds, cap):
            return False
        if rounds >= 512 and rounds % 32 == 0:
            cost = median(t for _,t in self.recent)
            if self.ceiling-monotonic() < .32+32*cost:
                self.stats["refinement_stop"] = "next block exceeds reserve"
                return False
            self.stats["continuation"] = rounds
        return True

    def checking(self):
        self._ensure(monotonic(), .65 if self.capacity <= 48 else 1.1)


def factored(regions, budget, stats):
    """Factor repeated atoms out of the DNF. No absorption by sampled implication."""
    atoms, rows = {}, []
    for region in regions:
        budget.remaining_ms()
        row = set()
        for atom in conjuncts(region):
            atoms[atom.get_id()] = atom
            row.add(atom.get_id())
        rows.append(row)
    stats["raw_atoms"] = sum(map(len, rows))
    stats["printed_atoms"] = 0

    def build(group, depth):
        budget.remaining_ms()
        if not group:
            return z3.BoolVal(False)
        if any(not r for r in group):
            return z3.BoolVal(True)
        common = set.intersection(*group)
        parts = [atoms[k] for k in sorted(common)]
        stats["printed_atoms"] += len(parts)
        rest = [r-common for r in group]
        if all(rest):
            counts = Counter(i for r in rest for i in sorted(r))
            best, count = counts.most_common(1)[0]
            if depth < 14 and count >= 3:
                terms = [build([r for r in rest if (best in r)==yes], depth+1)
                         for yes in (True, False)]
            else:
                stats["printed_atoms"] += sum(map(len, rest))
                terms = [z3.And(*(atoms[k] for k in sorted(r))) for r in rest]
            parts.append(z3.Or(*terms))
        return z3.And(*parts)
    return build(rows, 0)
