"""Append-only ICE learning for disjunctions within one location."""

from .disjunctions import REPAIR_LIMIT, compact_selection, indices
from .guarded import MAX_CLAUSES
from .local_or import OrderedSeparators


class IncrementalRepair:
    """Reuse the positive closure and lazily transpose only selected clauses.

    Each rejection vector indexes examples (not predicate columns). Appending
    samples leaves its old bits valid even when fewer clauses are viable.
    """

    def init_repair(self):
        self.seen = set(self.required)
        self.positives = len(self.bank.positives)
        self.closed = 0
        self.hits = {}
        self.reused = self.scans = 0
        self.touched = set()

    def _require(self, point):
        if point in self.seen:
            return False
        self.seen.add(point)
        self.required.append(point)
        for left, live in self.rows.items():
            if live and (left == -1 or point >> left & 1):
                self.rows[left] = live & ~point
        return True

    def close(self):
        # New edges can force an old point's successor. Revisit earlier edges
        # whenever the required set grows, including on a new positive.
        start = self.closed
        for p in self.bank.positives[self.positives:]:
            if self._require(p):
                start = 0
        self.positives = len(self.bank.positives)
        while True:
            self.budget.remaining_ms()
            changed = False
            for p,q in self.bank.edges[start:]:
                self.scans += 1
                if q not in self.seen and not self.options(p)[1]:
                    self._require(q)
                    changed = True
            if not changed:
                self.closed = len(self.bank.edges)
                return all(self.options(p)[1] for p in self.bank.negatives)
            start = 0

    def rejected(self, left, right):
        key = left,right
        n,e,neg,src,dst = self.hits.get(key,(0,0,0,0,0))
        self.reused += n + 2*e

        def excludes(point):
            return point >> right & 1 and (left == -1 or point >> left & 1)

        for i in range(n,len(self.bank.negatives)):
            if excludes(self.bank.negatives[i]):
                neg |= 1 << i
        for i in range(e,len(self.bank.edges)):
            p,q = self.bank.edges[i]
            if excludes(p):
                src |= 1 << i
            if excludes(q):
                dst |= 1 << i
        # Bound memory independently of the virtual pair matrix.
        if len(self.hits) >= 2048:
            self.hits.clear()
        self.hits[key] = len(self.bank.negatives),len(self.bank.edges),neg,src,dst
        return neg,src,dst

    def choose(self, missing, incoming, src):
        neg,edges = self.bank.negatives,self.bank.edges
        target = neg[(missing & -missing).bit_length()-1] if missing else (
            edges[(incoming & -incoming).bit_length()-1][0])
        left,choices = self.options(target)
        if not choices:
            return left,0
        # Keep the E3 order. A nonempty greedy intersection never removes
        # the last bit, so a singleton already fixes the answer.
        for negative,mask in ((True,missing),(False,incoming)):
            for i in indices(mask):
                if not choices & (choices-1):
                    return left,choices
                p = neg[i] if negative else edges[i][0]
                if left == -1 or p >> left & 1:
                    choices = choices & p or choices
        for i,(p,q) in enumerate(edges):
            if not choices & (choices-1):
                break
            if not (src >> i & 1) and (left == -1 or q >> left & 1):
                before = p if left == -1 or p >> left & 1 else 0
                choices = choices & (before | ~q) or choices
        return left,choices & -choices

    def select(self, *, repair_stats=None):
        self.budget.remaining_ms()
        self.visited = 0
        # Do not charge rows retained from past rounds to the new round's
        # cache limit. Evict cold rows lazily if the cache fills up.
        self.touched.clear()
        if not self.close():
            return None
        selected = {}
        missing = (1 << len(self.bank.negatives))-1
        src = dst = 0
        limit = MAX_CLAUSES if repair_stats is None else REPAIR_LIMIT
        for count in range(limit+1):
            self.budget.remaining_ms()
            incoming = dst & ~src
            if not (missing or incoming):
                result = [(a,b) for a,mask in selected.items() for b in indices(mask)]
                if count <= MAX_CLAUSES:
                    return result
                kept = compact_selection(self.bank,result,self.budget)
                repair_stats["compact_rounds"] = repair_stats.get("compact_rounds",0)+1
                repair_stats["removed"] = repair_stats.get("removed",0)+count-len(kept)
                repair_stats["max_kept"] = max(repair_stats.get("max_kept",0),len(kept))
                return kept
            if count == limit:
                return None
            left,bit = self.choose(missing,incoming,src)
            if not bit:
                return None
            selected[left] = selected.get(left,0) | bit
            neg,p,q = self.rejected(left,bit.bit_length()-1)
            missing &= ~neg
            src |= p
            dst |= q

    def viable(self, left):
        if left not in self.rows and len(self.rows) >= self.row_limit:
            self.rows = {i:v for i,v in self.rows.items() if i in self.touched}
        self.touched.add(left)
        return super().viable(left)


class IncrementalLocal(IncrementalRepair,OrderedSeparators):
    def __init__(self,masks,budget):
        super().__init__(masks,budget)
        self.init_repair()
