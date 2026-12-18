"""Context-only timing hooks for one isolated frozen-D process."""

from hashlib import sha256
import json
from pathlib import Path
import sys
from time import monotonic, process_time


def digest(value):
    return sha256(repr(value).encode()).hexdigest()[:16]


def ms(seconds):
    return round(1000*seconds, 4)


class Recorder:
    def __init__(self, budget, progress, mode):
        self.budget = budget
        self.progress = progress
        self.mode = mode
        self.steps = []
        self.cert = {}
        self.text = None
        self.meta = {}
        self.error = ""
        self.smt = 0.
        self.changes = []
        self.samples = []
        self.patch = []

    def bind(self, obj, key, handler):
        fn = getattr(obj,key)
        self.patch.append((obj,key,fn))
        setattr(obj,key,lambda *a,**kw: handler(fn,*a,**kw))

    def restore(self):
        for obj,key,fn in reversed(self.patch):
            setattr(obj,key,fn)

    def left(self):
        return ms(self.budget.deadline-monotonic())

    def timed(self, target, key, fn, *args, **kwargs):
        start = monotonic()
        try:
            return fn(*args,**kwargs)
        except Exception:
            if not self.error:
                self.error = key
            raise
        finally:
            target[key] = ms(monotonic()-start)

    def seed(self, fn, regions, *args):
        result = self.timed(self.meta,"seed_ms",fn,regions,*args)
        self.seed_data = list(regions.levels.items())
        self.meta.update(seed_regions=len(regions.levels),bits=regions.bits,
                         axes=len(regions.axes),cuts=regions.cuts)
        return result

    def formulas(self, fn, regions, budget):
        step = dict(regions=len(regions.levels),left=self.left(),queries=[])
        self.steps.append(step)
        return self.timed(step,"encode",fn,regions,budget)

    def check(self, fn, *args, **kw):
        # Solver.check is nested inside its witness or certificate query.
        start = monotonic()
        try:
            return fn(*args,**kw)
        finally:
            self.smt += monotonic()-start

    def query(self, target, kind, fn, *args):
        q = dict(kind=kind,left=self.left(),answer="interrupted")
        target["queries"].append(q)
        self.smt = 0.
        start = monotonic()
        try:
            found = fn(*args)
            q["answer"] = "unsat" if found is None else "sat"
            return found
        except Exception:
            self.error = kind
            raise
        finally:
            q.update(ms=ms(monotonic()-start),smt=ms(self.smt))

    def witness(self, fn, solver, budget, *constraints):
        # Init uses Not(now), bad uses now, step uses now and Not(later).
        import z3
        kind = "step" if len(constraints)==2 else ("init" if z3.is_not(constraints[0]) else "bad")
        return self.query(self.steps[-1],kind,fn,solver,budget,*constraints)

    def values(self, fn, *args):
        return self.timed(self.steps[-1],"extract",fn,*args)

    def admit(self, fn, regions, point):
        if not self.steps:  # The seed phase has its own inclusive timer.
            return fn(regions,point)
        self.samples.append(point)
        return self.timed(self.steps[-1],"join",fn,regions,point)

    def grant(self, name, fn, *args):
        before = self.budget.deadline
        result = fn(*args)
        if before != self.budget.deadline:
            self.changes.append([len(self.steps),name,ms(self.budget.deadline-before),self.left()])
        return result

    def record(self, fn, progress, *args):
        return self.grant("record",fn,progress,*args)

    def checking(self, fn, progress):
        self.meta["before_check_ms"] = self.left()
        self.grant("checking",fn,progress)
        if self.mode == "certificate":
            self.grant("certificate",progress._ensure,monotonic(),1.0)

    def cert_query(self, fn, *args):
        index = len(self.cert["queries"])
        return self.query(self.cert,("cert_init","cert_step","cert_exit")[index],fn,*args)

    def certificate(self, fn, *args):
        self.cert.update(left=self.left(),queries=[])
        start = monotonic()
        try:
            result = fn(*args)
            self.cert["chars"] = len(result[1])
            return result
        except Exception:
            if not self.error:
                self.error = "certificate"
            raise
        finally:
            self.cert.update(ms=ms(monotonic()-start),remaining=self.left())

    def syntax(self, fn, expr, variables):
        if self.mode != "memo":
            return self.timed(self.cert,"syntax",fn,expr,variables)
        # Diagnostic intervention only. The root keeps all child ASTs live;
        # cache entries are valid only for this one expression and symbol set.
        from loopinv import relational
        original = relational._syntax
        cache = {}
        hits = 0

        def cached(node, names, *, congruences=False):
            nonlocal hits
            key = (node.get_id(),congruences)
            if key in cache:
                hits += 1
                return cache[key]
            value = original(node,names,congruences=congruences)
            cache[key] = value
            return value

        relational._syntax = cached
        try:
            return self.timed(self.cert,"syntax",cached,expr,variables)
        finally:
            relational._syntax = original
            self.cert.update(hits=hits,misses=len(cache))

    def hooks(self):
        import z3
        from loopinv import contexts, ranked
        rec = self

        class Parser:
            def __init__(self, *args):
                self.parser = original(*args)

            def parse(self, *args):
                rec.text = args[0]
                rec.cert["chars"] = len(args[0])
                return rec.timed(rec.cert,"parse",self.parser.parse,*args)

            def boolean(self, *args):
                return rec.timed(rec.cert,"rebuild",self.parser.boolean,*args)

        original = ranked.InvariantParser
        self.bind(ranked,"InvariantParser",lambda fn,*a:Parser(*a))
        self.bind(ranked,"_syntax",self.syntax)
        self.bind(ranked,"rename",lambda fn,*a:self.timed(self.cert,"rename",fn,*a))
        self.bind(ranked,"sat_model",self.cert_query)
        self.bind(contexts,"certificate",self.certificate)
        self.bind(contexts,"witness",self.witness)
        self.bind(contexts,"state_values",self.values)
        self.bind(contexts.Regions,"seed",self.seed)
        self.bind(contexts.Regions,"formulas",self.formulas)
        self.bind(contexts.Regions,"admit",self.admit)
        self.bind(type(self.progress),"record",self.record)
        self.bind(type(self.progress),"checking",self.checking)
        self.bind(z3.Solver,"check",self.check)


def install(path, mode):
    from loopinv import chc, contexts, ranked, verify

    def emit(name, **data):
        with path.open("a") as stream:
            print(json.dumps(dict(stage=name,**data),separators=(",",":")),file=stream)

    synth, focus = verify.synthesize, ranked.attempt
    refine, attempt = contexts.refine, contexts.attempt
    check = chc.Program.check_invariant
    probe = None

    def early(*a,**kw):
        result = synth(*a,**kw)
        emit("ice",rounds=result.rounds,samples=len(result.history),queries=sum(result.queries.values()))
        return result

    def rank(*a,**kw):
        result = focus(*a,**kw)
        emit("ranked",**a[-1])
        return result

    def inside(loop,history,budget,stats,progress):
        nonlocal probe
        probe = Recorder(budget,progress,mode)
        probe.meta.update(start_ms=probe.left(),ceiling_ms=ms(progress.ceiling-monotonic()))
        probe.hooks()
        cpu = process_time()
        try:
            return refine(loop,history,budget,stats,progress)
        finally:
            probe.meta.update(cpu_ms=ms(process_time()-cpu),end_ms=probe.left(),
                              unused_ms=ms(progress.ceiling-budget.deadline))
            probe.restore()

    def context(loop,history,parent,stats,**kw):
        result = attempt(loop,history,parent,stats,**kw)
        if probe is None:
            raise RuntimeError("missing context probe")
        emit("context",stats=stats,meta=probe.meta,steps=probe.steps,cert=probe.cert,
             changes=probe.changes,error=probe.error,history=digest(history),
             seed=digest(probe.seed_data),path=digest(probe.samples),
             candidate=digest(probe.text) if probe.text else "")
        return result

    def final(*a,**kw):
        start = monotonic()
        try:
            return check(*a,**kw)
        finally:
            emit("rules",ms=ms(monotonic()-start))

    verify.synthesize = early
    ranked.attempt = rank
    contexts.refine = inside
    contexts.attempt = context
    chc.Program.check_invariant = final


if __name__ == "__main__":
    _, mode, pkg, path, limit = sys.argv
    sys.path[:0] = [str(Path(pkg).parent),str(Path(__file__).resolve().parent)]
    import chc_layers
    install(Path(path).with_suffix(".jsonl"),mode)
    print(json.dumps(chc_layers.worker("elastic-refinement",Path(pkg),Path(path),int(limit))))
