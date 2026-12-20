"""Post-hoc certificate ablation. Never used to choose a solver or award a result."""
import argparse
import ast
import csv
import json
import math
from pathlib import Path
import sys

from .formal_dev import frozen, MAIN, CPUS, P, run
from . import formal_report as report, pinned


def direction(node):
    """Canonical integer normal, ignoring bound and sign, for a sparse linear cut."""
    if (not isinstance(node,ast.Compare) or len(node.ops)!=1
            or not isinstance(node.ops[0],(ast.LtE,ast.GtE))):
        return ()
    coeff = {}
    def collect(n,scale):
        if isinstance(n,ast.Name):
            coeff[n.id] = coeff.get(n.id,0)+scale
        elif isinstance(n,ast.Constant) and type(n.value) is int:
            return
        elif isinstance(n,ast.UnaryOp) and isinstance(n.op,ast.USub):
            collect(n.operand,-scale)
        elif isinstance(n,ast.BinOp) and isinstance(n.op,(ast.Add,ast.Sub)):
            collect(n.left,scale)
            collect(n.right,-scale if isinstance(n.op,ast.Sub) else scale)
        elif isinstance(n,ast.BinOp) and isinstance(n.op,ast.Mult):
            for a,b in ((n.left,n.right),(n.right,n.left)):
                try:
                    k = ast.literal_eval(a)
                except ValueError:
                    continue
                if type(k) is int:
                    collect(b,scale*k)
                    return
            raise ValueError
        else:
            raise ValueError
    try:
        collect(node.left,1)
        collect(node.comparators[0],-1)
    except ValueError:
        return ()
    parts = sorted((v,k) for v,k in coeff.items() if k)
    if len(parts)<3:
        return ()
    divisor = math.gcd(*(k for _,k in parts)) * (1 if parts[0][1]>0 else -1)
    return tuple((v,k//divisor) for v,k in parts)


def weakenings(text, *, together=False):
    """Only remove positive conjuncts in a disjunction of regions."""
    tree = ast.parse(text,mode="eval").body
    def parts(n,op):
        return n.values if isinstance(n,ast.BoolOp) and isinstance(n.op,op) else [n]
    regions = [[(direction(n),ast.unparse(n)) for n in parts(r,ast.And)]
               for r in parts(tree,ast.Or)]
    keys = sorted({k for clauses in regions for k,_ in clauses if k})
    for key in ([()] if together and keys else keys):
        removed = set(keys) if together else {key}
        dropped = [term for clauses in regions for k,term in clauses if k in removed]
        remaining = [" and ".join("("+term+")" for k,term in clauses if k not in removed) or "True"
                     for clauses in regions]
        yield key,dropped," or ".join("("+r+")" for r in remaining)


def check(h,raw,cert,package):
    sys.path.insert(0,str(package.parent))
    from loopinv import chc
    from loopinv.ice import Budget, SearchStopped
    if Path(chc.__file__).parent!=package:
        raise ValueError("wrong checker source")
    p = chc.parse_chc(raw.decode(),timeout_ms=30000)
    p.check_invariant(cert,Budget(30000))
    results = []
    for key,terms,formula in [*weakenings(cert),*weakenings(cert,together=True)]:
        status = "valid"
        try:
            p.check_invariant(formula,Budget(30000))
        except SearchStopped:
            status = "unknown"
        except ValueError as exc:
            if not str(exc).startswith("invariant violates "):
                raise
            status = str(exc)
        results.append(dict(sha256=h,direction=json.dumps(dict(key),sort_keys=True),
                            occurrences=len(terms),first_removed=terms[0],without=status))
    return results


def diagnostics(info,data):
    old = frozen.ROOT/"benchmarks/chc26/paths/paths.csv"
    frozen.digest(old,"974f1ed1f39aa4f4c871d3af07d451543c934e3994f4bf3619e7d48dbf838630")
    with old.open() as f:
        spurious = [r for r in csv.DictReader(f) if r["mode"]=="natural" and r["result"]=="spurious"]
    examples = []
    for r in spurious:
        h = r["sha256"]
        now = data[h][MAIN]
        examples.append(dict(sha256=h,input=info[h]["input"],historical_depth=r["depth"],
                             historical_blocked=r["blocked"],blocked_at=r["blocked_at"],
                             historical_loss=r["loss_op"],now=now["status"],phase=now.get("phase",""),
                             reason=now["reason"]))
    return examples


def main(folder, write):
    info, rounds = report.load(folder)
    data = rounds[0]
    candidates = {h:block[MAIN]["certificate"] for h,block in data.items()
                  if block[MAIN]["status"]==P and block[MAIN]["reason"]==MAIN+" verified all three conditions"}
    tasks = [(h,b,candidates[h]) for h,b in run.chc26.load_dev() if h in candidates]
    if len(tasks)!=len(candidates):
        raise ValueError("incomplete certificate sample")
    with pinned.package(commit=run.COMMIT,source_sha256=run.SOURCE) as pkg:
        results = list(run.blocks(tasks,[[c] for c in CPUS],check,pkg))
    rows = sorted((dict(input=info[r["sha256"]]["input"],**r) for rs in results for r in rs),
                  key=lambda r:(r["sha256"],r["direction"]))
    collective = [r for r in rows if r["direction"]=="{}"]
    rows = [r for r in rows if r["direction"]!="{}"]
    report.emit(folder/"collective.csv", report.csv_text(collective) if collective else "",write)
    report.emit(folder/"directions.csv",report.csv_text(rows) if rows else "",write)
    report.emit(folder/"historical-paths.csv",report.csv_text(diagnostics(info,data)),write)
    print(len(candidates),"repaired certificates,",len(rows),"direction deletions,",
          sum(r["without"].startswith("invariant violates ") for r in rows),"violations")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder",type=Path)
    p.add_argument("--write",action="store_true")
    args = p.parse_args()
    main(args.folder,args.write)
