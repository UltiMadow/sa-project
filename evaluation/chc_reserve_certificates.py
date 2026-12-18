"""Distinguish exhausted mask refinement from loss in CHC certificate serialization."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path
from time import monotonic


def observe(package,path,limit):
    import traceback
    sys.path.insert(0,str(package.parent))
    from loopinv import chc, locations, reserve, verify
    from loopinv.ice import Budget, SearchStopped
    if Path(verify.__file__).parent != package:
        raise ValueError("wrong snapshot")
    budget = Budget(limit)
    program = chc.load_chc(path,budget=budget)
    original = locations.Graph.certificate
    learn = locations.LocationMasks.learn
    record = reserve.ReservedRefinement.record

    def emit(**kw):
        print(json.dumps(kw,separators=(",",":")),flush=True)

    def track(self,point,rounds,cap):
        result = record(self,point,rounds,cap)
        if not result:
            remaining = round((self.budget.deadline-monotonic())*1000,3)
            fresh = sum(int(new) for new,_ in self.recent)
            why = ("expired" if remaining<=0 else "rounds" if rounds>=2*cap else
                   "repeated" if fresh<6 else "reserve")
            emit(checkpoint=why,remaining_ms=remaining,fresh=fresh,rounds=rounds)
        return result

    def masks(self,clock,stats,**kw):
        try:
            return learn(self,clock,stats,**kw)
        finally:
            emit(mask_rounds=stats["mask_rounds"],mask_samples=stats["mask_samples"],
                 mask_left_ms=round(1000*(clock.deadline-monotonic()),3))

    def capture(self,*args,**kw):
        try:
            return original(self,*args,**kw)
        except Exception as exc:
            # Copy the fully restored expressions only. Partial graph restoration
            # cannot be a witness. Do not alter the result of the failed call.
            frames = [frame for frame,_ in traceback.walk_tb(exc.__traceback__)]
            inv = next(f.f_locals["inv"] for f in frames if f.f_code is original.__code__)
            bad = [f.f_locals["expr"] for f in frames if f.f_code.co_name=="_syntax"]
            op = str(bad[-1].decl().name()) if bad else ""
            terms = []
            if set(inv)==set(range(len(program.layout.relations))):
                terms = [inv[i].sexpr() for i in range(len(inv))]
            emit(failure=dict(reason=str(exc)[:160],op=op,terms=terms))
            raise

    reserve.ReservedRefinement.record = track
    locations.LocationMasks.learn = masks
    locations.Graph.certificate = capture
    try:
        answer = verify.solve(program.loop,"reserved-or",timeout_ms=budget.remaining_ms())
        if answer["status"]=="VIOLATED":
            raise ValueError("contradictory refutation")
        # Timed observations are only used for checkpoints. No new solving score.
        emit(returned=answer["status"])
    except SearchStopped:
        emit(returned="UNKNOWN")


def collect(item,*,package):
    from .chc_baseline import LIMIT_AS,LIMIT_MS
    h,raw = item
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder)/"input.smt2"
        path.write_bytes(raw)
        cmd = ["prlimit","--core=0",f"--as={LIMIT_AS}","--",sys.executable,"-I","-B",
               Path(__file__).resolve(),"--worker",package,path,str(LIMIT_MS)]
        try:
            proc = subprocess.run(cmd,cwd=folder,timeout=LIMIT_MS/1000,capture_output=True,check=True)
            output = proc.stdout
        except subprocess.TimeoutExpired as exc:
            output = exc.stdout or b""
    row = dict(sha256=h,failures=[])
    for line in output.splitlines():
        if line.endswith(b"}"):
            event = json.loads(line)
            if "failure" in event:
                row["failures"].append(event.pop("failure"))
            row.update(event)
    if not row["failures"] and not row.get("mask_rounds") and not row.get("returned"):
        raise ValueError("no checkpoint "+h)
    return row


def verify_one(job,*,package):
    h,raw,failures = job
    sys.path.insert(0,str(package.parent))
    import z3
    from loopinv import chc,ice
    from loopinv.relational import symbols
    if Path(chc.__file__).parent!=package:
        raise ValueError("wrong checker")
    program = chc.parse_chc(raw.decode(),timeout_ms=30000)
    slots = program.loop.state[1:]
    declarations = {str(x):x for x in slots}
    answers = []
    for failure in failures:
        terms = failure["terms"]
        if not terms:
            answers.append("partial")
            continue
        if not program.layout.tagged or len(terms)!=len(program.layout.relations):
            raise ValueError("invalid relation layout")
        inv = []
        for term in terms:
            text = "(assert "+term+")"
            depth = 0
            for token in chc._TOKEN.finditer(text):
                word = token.group()
                depth += (word=="(")-(word==")")
                if depth<1 and token.end()!=len(text):
                    raise ValueError("unexpected model command")
            if depth:
                raise ValueError("unclosed model")
            values = z3.parse_smt2_string(text,decls=declarations)
            if len(values)!=1 or symbols(values[0])-set(slots):
                raise ValueError("foreign term")
            inv.append(values[0])

        def at(atom):
            pc,*args = program.layout.vector(atom)
            return z3.substitute(inv[pc.as_long()],*zip(slots,map(chc._encode,args),strict=True))

        budget = ice.Budget(30000)
        result = "valid"
        for rule in program.rules:
            solver = z3.Solver()
            solver.add(rule.condition)
            if rule.source is not None:
                solver.add(at(rule.source))
            if rule.target is not None:
                solver.add(z3.Not(at(rule.target)))
            try:
                if budget.check(solver,"verification")!=z3.unsat:
                    result = rule.kind
                    break
            except ice.SearchStopped:
                result = "unknown"
                break
        answers.append(result)
    return h,answers


def verify(package,inputs,rows,workers):
    from multiprocessing import get_context
    tasks = [(r["sha256"],inputs[r["sha256"]],r["failures"]) for r in rows if r["failures"]]
    with get_context("spawn").Pool(workers,maxtasksperchild=1) as pool:
        return dict(pool.map(partial(verify_one,package=package),tasks,chunksize=1))


def metadata(workers):
    from . import chc_reserve_gap as run,chc_baseline as base
    return dict(run.config("certificates",workers),probe_sha256=base.sha(Path(__file__)))


def execute(folder,workers):
    from . import chc_reserve_gap as run,chc_native_gap as native,pinned
    gap,info,*_ = run.cohort()
    inputs = native.inputs_for({h:True for h in gap if info[h]["shape"]=="multi"})
    with pinned.package(commit=run.COMMIT,source_sha256=run.SOURCE) as package:
        with ThreadPoolExecutor(workers) as pool:
            rows = list(pool.map(partial(collect,package=package),sorted(inputs.items())))
        results = verify(package,inputs,rows,workers)
    with (folder/"certificates.json").open("x") as f:
        json.dump(dict(config=metadata(workers),rows=rows,checks=results),f,indent=2)
        f.write("\n")
    print("Checked original rules for",len(results),"inputs with certificate exceptions")


if __name__=="__main__":
    if sys.argv[1:2]==["--worker"]:
        observe(Path(sys.argv[2]),Path(sys.argv[3]),int(sys.argv[4]))
    else:
        from . import chc_reserve_gap
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("--output",type=Path,default=chc_reserve_gap.OUT)
        parser.add_argument("--workers",type=int,default=8)
        args = parser.parse_args()
        execute(args.output,args.workers)
