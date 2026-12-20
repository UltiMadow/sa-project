"""Exact-depth BMC prefixes for local ICE refits. No global proof facts."""
import z3

from .synthesis import state_values


class PrefixFilter:
    def __init__(self,loop,stats):
        self.loop = loop
        self.frames = [loop.state]
        self.enabled = [z3.BoolVal(True,ctx=loop.guard.ctx)]
        self.solver = z3.Solver(ctx=loop.guard.ctx)
        self.solver.add(loop.precondition)
        self.step = z3.And(loop.guard,loop.transition)
        self.points = {}
        self.through = {}
        self.stats = stats
        stats.update(extensions=0,reused_points=0,skipped_depths=0)

    def extend(self):
        loop = self.loop
        nxt = tuple(z3.FreshInt("reach",ctx=loop.guard.ctx) for _ in loop.state)
        on = z3.FreshBool("active",ctx=loop.guard.ctx)
        step = z3.substitute(self.step,*zip(loop.state+loop.next_state,self.frames[-1]+nxt))
        # A shorter prefix never has to be extendible. In particular the
        # inactive suffix cannot rule out a dead end at an earlier depth.
        self.solver.add(z3.Implies(on,z3.And(self.enabled[-1],step)))
        self.frames.append(nxt)
        self.enabled.append(on)
        self.stats["extensions"] += 1

    def probe(self,depth,target,budget):
        if depth<0:
            raise ValueError("negative prefix depth")
        budget.remaining_ms()
        while len(self.frames)<=depth:
            budget.remaining_ms()
            self.extend()
        frame = self.frames[depth]
        self.solver.push()
        try:
            self.solver.add(self.enabled[depth],z3.substitute(target,*zip(self.loop.state,frame)))
            if budget.check(self.solver,"verification")==z3.sat:
                return state_values(self.solver.model(),frame)
        finally:
            self.solver.pop()
        return None

    def choose(self,guard,options,depth,budget,metrics):
        # Keys include the entire projected guard and all current split sides.
        # Hold a reference to the guard, since Z3 can recycle node IDs.
        metrics.update(rejected=0,refutations=0,probes=0)
        points = self.points.setdefault(guard,{})
        active = list(options)
        for p,k in points.items():
            budget.remaining_ms()
            if k<=depth:
                previous = len(active)
                active = [c for c in active if c.holds(p)]
                self.stats["reused_points"] += previous-len(active)
                metrics["rejected"] += previous-len(active)
        for _ in range(64):
            if not active:
                break
            budget.remaining_ms()
            first = active[0]
            key = (guard,first)
            start = self.through.get(key,-1)+1
            self.stats["skipped_depths"] += min(start,depth+1)
            target = z3.And(guard,z3.Not(first.encode(self.loop.state)))
            for i in range(start,depth+1):
                metrics["probes"] += 1
                point = self.probe(i,target,budget)
                if point is None:
                    self.through[key] = i
                    continue
                points[point] = min(i,points.get(point,i))
                kept = [c for c in active if c.holds(point)]
                if len(kept)==len(active):
                    raise ValueError("inconsistent separator")
                metrics["refutations"] += 1
                metrics["rejected"] += len(active)-len(kept)
                active = kept
                break
            else:
                return first
        return None
