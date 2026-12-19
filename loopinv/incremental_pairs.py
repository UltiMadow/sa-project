"""Append-only single-relation ICE disjunctions, preserving the original choice order."""

from .disjunctions import Separators,indices
from .incremental_local import IncrementalRepair


class IncrementalPairs(IncrementalRepair,Separators):
    def __init__(self,bank,arithmetic,budget):
        super().__init__(bank,arithmetic,budget)
        self.init_repair()
        self.impossible = set()
        # Only Boolean rows and the singleton mask can contain guarded columns.
        self.row_limit = max(8,(16 << 20)//(64+(bank.block+bank.prefix+6)//7))

    def viable(self,left):
        # A single large repair can itself touch more rows than we retain.
        # Reconstruct evicted rows against the current positive closure.
        if left not in self.rows and len(self.rows)>=self.row_limit:
            self.rows = {k:v for k,v in self.rows.items() if k<self.bank.prefix}
            if len(self.rows)>=self.row_limit:
                self.rows.clear()
        return Separators.viable(self,left)

    def options(self,target):
        if target in self.impossible:
            return -1,0
        choices = self.viable(-1)&target
        if choices:
            return -1,choices
        for left in indices(self.bits&target):
            choices = self.viable(left)&target
            if choices:
                return left,choices
        if self.arithmetic:
            # All thresholds on an axis have the same eligible right axes.
            # A point rejects a prefix. As the left bound grows, fewer
            # positives need a right disjunct. Find the first working row.
            n = len(self.bank.constants)
            mask = (1<<n)-1
            rejected = (self.numbers&target)>>self.bank.prefix
            for start in range(self.bank.prefix,self.bank.prefix+self.bank.block,n):
                if not rejected:
                    break
                length = (rejected&mask).bit_length()
                rejected >>= n
                if not length:
                    continue
                lo,hi = start,start+length-1
                if not self.viable(hi)&target:
                    continue
                while lo<hi:
                    mid = (lo+hi)//2
                    if self.viable(mid)&target:
                        hi = mid
                    else:
                        lo = mid+1
                return lo,self.viable(lo)&target
        # No later positive or implication can make a row more permissive.
        self.impossible.add(target)
        return -1,0
