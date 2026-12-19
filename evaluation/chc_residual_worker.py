"""Phase diagnostics in a fresh process on an explicitly pinned solver package."""
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys
from time import monotonic


def emit(name,**values):
    print(json.dumps(dict(event=name,**values),separators=(",",":")),flush=True)


class ProofEnd(Exception):
    pass


def instrument(program,mode,wall,detail):
    from loopinv import locations as loc, disjunctions as pairs, contexts
    from loopinv import verify, incremental_local, local_or, scheduling
    from loopinv.ice import Budget

    if mode!="E5":
        from loopinv import component_summary as scc, zone_refinement
    extended = mode=="long"
    measures = Counter()
    stack = ["ice"]
    samples,choices = [],[]
    results = {}

    def timed(owner,name,tag,phase=False):
        fn = getattr(owner,name)

        def wrap(*a,**kw):
            key = stack[-1]+"_smt" if tag=="smt" else tag
            if phase:
                stack.append(tag)
            start = monotonic()
            try:
                return fn(*a,**kw)
            finally:
                measures[key] += monotonic()-start
                if phase:
                    stack.pop()
        setattr(owner,name,wrap)

    def observe(cls,tag):
        close,select = cls.close,cls.select

        def check(self):
            ok = close(self)
            results[tag] = "closed" if ok else "conflict"
            return ok

        def choose(self,*a,**kw):
            results[tag] = "scanning"
            answer = select(self,*a,**kw)
            if answer is not None:
                results[tag] = "selected"
            elif results[tag]=="closed":
                results[tag] = "repair"
            if detail and tag=="local":
                choices.append([len(samples),len(answer) if answer else 0,results[tag]])
            return answer

        cls.close,cls.select = check,choose
        timed(cls,"select",tag+"_select")

    def phase(owner,name,tag):
        fn = getattr(owner,name)

        def wrap(*a,**kw):
            if tag=="location" and mode in ("no-scc","legacy-no-scc"):
                kw["summaries"] = False
            result = fn(*a,**kw)
            if result[1]:
                emit(tag,stats=result[1],last=results.get("local" if tag=="location" else "pair"),
                     at_ms=elapsed())
            return result
        setattr(owner,name,wrap)

    def elapsed():
        return round((monotonic()-wall.started)*1000,3)

    def dump():
        emit("cost",ms={k:round(1000*v,3) for k,v in measures.items()},at_ms=elapsed())
        if detail:
            emit("trajectory",samples=samples,choices=choices,
                 digest=hashlib.sha256(json.dumps(samples).encode()).hexdigest())

    def finish(*args,**kwargs):
        # This phase can no longer return a proof. Do not count an omitted
        # refutation search as a timeout or as end-to-end time saved.
        raise ProofEnd

    synth = verify.synthesize
    def start(*a,**kw):
        r = synth(*a,**kw)
        emit("ice",reason=r.reason,rounds=r.rounds,queries=sum(r.queries.values()),samples=len(r.history),
             ms=round(r.elapsed_ms,3),selection_ms=round(r.selection_ms,3),at_ms=elapsed(),
             history=hashlib.sha256(repr(r.history).encode()).hexdigest() if detail else "")
        return r

    original = verify._live_search
    def live(loop,strategy,*a,**kw):
        if mode in ("legacy-ice","legacy-no-scc"):
            strategy = verify.INCREMENTAL_QUERIES
        return original(loop,strategy,*a,**kw)

    def limit(owner,name,index,tag):
        fn = getattr(owner,name)
        def wrap(*a,**kw):
            budget = a[index]
            if extended and (tag!="mask" or len(program.loop.relation_arities)>1):
                # Extra time only. Keep the atom pool, iteration limits and column order.
                budget.deadline = min(wall.deadline-.6,monotonic()+12.)
            emit("budget",name_of_phase=tag,left_ms=round((budget.deadline-monotonic())*1000,3),
                 at_ms=elapsed())
            return fn(*a,**kw)
        setattr(owner,name,wrap)

    original_refine = loc.LocationMasks.refine
    def sample(self,before,after):
        samples.append([before,after])
        return original_refine(self,before,after)

    def trace_summary(owner,name):
        fn = getattr(owner,name)
        def wrap(graph,budget,stats):
            try:
                r = fn(graph,budget,stats)
                results["scc"] = "candidate" if r else ("overapprox" if "summary_joins" in stats else "size")
                return r
            except Exception as exc:
                results["scc"] = str(exc)[:100]
                raise
            finally:
                emit("scc",result=results["scc"],joins=stats.get("summary_joins",0))
        setattr(owner,name,wrap)

    observe(pairs.Separators,"pair")
    observe(incremental_local.IncrementalLocal,"local")
    if detail:
        loc.LocationMasks.refine = sample
    if mode!="E5":
        trace_summary(scc,"learn")
        timed(scc,"learn","scc",True)
        timed(zone_refinement,"attempt","partition",True)
    limit(loc.LocationMasks,"learn",1,"mask")
    limit(pairs,"learn",4,"pairs")
    timed(Budget,"check","smt")
    for owner,name,label in (
            (loc.Graph,"compress","compress"),(loc.Graph,"backward","backward"),
            (loc.Graph,"certificate","certificate"),(loc.LocationMasks,"select","mask_select"),
            (loc,"violation","edge"),(local_or,"select_local","local_total"),
            (pairs.GuardedSearch,"select","guard_select")):
        timed(owner,name,label)
    for owner,name,label in (
            (scheduling.Interleaver,"before_pool","early"),
            (contexts,"attempt","context"),
            (loc,"attempt","location"),(pairs,"attempt","pairs")):
        timed(owner,name,label,True)
    phase(loc,"attempt","location")
    phase(pairs,"attempt","pairs")
    verify._live_search,verify.synthesize,verify.accelerated_bmc = live,start,finish
    return dump


def worker(package,path,limit,mode,detail):
    sys.path.insert(0,str(package.parent))
    from loopinv import verify,chc,ice
    if Path(verify.__file__).parent!=package:
        raise ValueError("wrong package")
    wall = ice.Budget(limit)
    try:
        p = chc.load_chc(path,budget=wall)
        emit("loaded",ms=round(1000*(monotonic()-wall.started),3),slots=len(p.loop.state),
             bits=len(p.loop.bool_slots),relations=len(p.loop.relation_arities),rules=len(p.rules))
        dump = instrument(p,mode,wall,detail)
        method = verify.INCREMENTAL_QUERIES if mode=="E5" else "deep-chc"
        try:
            r = verify.solve(p.loop,method,timeout_ms=wall.remaining_ms())
        except ProofEnd:
            dump()
            emit("end",status="EXHAUSTED")
            return
        dump()
        if r["status"]=="PROVED":
            p.check_invariant(r["invariant"],wall)
        if r["status"]=="VIOLATED":
            raise ValueError("unexpected refutation of a reference-safe input")
        wall.remaining_ms()
        emit("end",status=r["status"],phase=r["phase"],reason=r["reason"],certificate=r["invariant"])
    except ice.SearchStopped as stop:
        emit("end",status="UNKNOWN",reason=str(stop))


if __name__=="__main__":
    worker(Path(sys.argv[1]),Path(sys.argv[2]),int(sys.argv[3]),sys.argv[4],sys.argv[5]=="detail")
