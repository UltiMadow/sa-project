"""Direct ablation on the original 22 multi-relation misses; check which models need products."""
import argparse
from pathlib import Path

from . import chc_stage as stage, chc_stage_report as report
from .chc_deep_gap import cohort
from .chc_deep_gap_report import ENGINES,write_csv,PORT

METHODS = ["finite-moves","quadratic-chc"]
REASON = "quadratic summaries verified on original edges"


def nonlinear(term):
    import z3
    from loopinv.relational import nodes
    # The generated feature language uses sums and products of integer variables.
    return any(z3.is_mul(a) and sum(bool(z3.z3util.get_vars(c)) for c in a.children())>=2
               for a in nodes([term]))


def remove_products(term):
    import z3
    atoms = term.children() if z3.is_and(term) else [term]
    keep = [a for a in atoms if not nonlinear(a)]
    return (z3.And(*keep) if keep else z3.BoolVal(True)),len(atoms)-len(keep)


def inspect(raw,text):
    from loopinv.chc import parse_chc
    from loopinv.ice import Budget
    from loopinv.relation_model import encode,decode

    p = parse_chc(raw.decode())
    p.check_invariant(text)
    count = len(p.layout.relations)
    model = decode(text,p.loop.state[1:],count,Budget(10000))
    reduced = {}
    removed = 0
    for i,term in enumerate(model):
        reduced[i],n = remove_products(term)
        removed += n
    stripped = encode(reduced,count,Budget(10000))
    try:
        p.check_invariant(stripped)
    except ValueError as exc:
        if not str(exc).startswith("invariant violates "):
            raise
        return removed,str(exc)
    return removed,"still valid"


def unique(info,records):
    """Which answers remain unmatched by the six archived single-core configurations?"""
    for h in sorted(records):
        row = records[h]
        ref = info[h]
        if row["status"] not in (report.P,report.V):
            continue
        if any(ref[m]==row["status"] for m in ENGINES):
            continue
        yield dict(sha256=h,input=ref["input"],label=ref["label"],shape=ref["shape"],
                   verdict=row["status"],reason=row["reason"],ms=row["elapsed_ms"],
                   **{m:ref[m] for m in (*ENGINES,"golem-portfolio","ice-dt")})


def reference_table(info,results):
    from statistics import mean
    from collections import defaultdict

    for m in (*results,*ENGINES,PORT):
        verified = voted = errors = weak = 0
        groups = defaultdict(list)
        for h,row in info.items():
            status = results[m][h]["status"] if m in results else row[m]
            hit = status in (report.P,report.V)
            groups[row["group"]].append(hit)
            if not hit:
                continue
            if ((row["label"] in ("sat_validated","sat") and status!=report.P) or
                    (row["label"]=="unsat" and status!=report.V)):
                raise ValueError("verdict conflicts with reference")
            if row["label"]=="sat_validated":
                verified += 1
            elif row["label"]=="sat":
                voted += 1
            elif row["label"]=="unsat":
                errors += 1
            else:
                weak += 1
        yield dict(method=m,cores=4 if m==PORT else 1,validated=verified,voted_safe=voted,
                   proved=verified+voted,violated=errors,weak=weak,solved=verified+voted+errors+weak,
                   group_rate=round(100*mean(mean(g) for g in groups.values()),2))


def study(root,workers,run):
    info,_,missing,_ = cohort()
    ids = sorted(h for h in missing if info[h]["shape"]=="multi")
    if len(ids)!=22:
        raise ValueError("different development selection")
    main,results = report.read(root,info)
    if main["ids"]!="dev" or main["limit_ms"]!=10000 or METHODS[1] not in results:
        raise ValueError("expected the full quadratic candidate run")
    write_csv(root,"reference.csv",list(reference_table(info,results)),run)
    exclusive = list(unique(info,results[METHODS[1]]))
    if exclusive:
        write_csv(root,"exclusive.csv",exclusive,run)
    folder = root/"ablation"
    if run:
        stage.evaluate(folder,METHODS,workers,ids=ids)
    cfg,data = report.read(folder,info)
    if (cfg["ids"]!=ids or cfg["methods"]!=METHODS or cfg["limit_ms"]!=10000
            or any(v!=main["source"][METHODS[1]] for v in cfg["source"].values())):
        raise ValueError("expected a matched configuration toggle")
    report.summarize(folder,workers=workers,write=run)
    raw = dict(stage.chc26.load_dev())
    rows = []
    for scope,batch in (("full",results),("ablation",data)):
        for h,r in sorted(batch[METHODS[1]].items()):
            if r["reason"]!=REASON:
                continue
            if r["status"]!="PROVED":
                raise ValueError("bad proof status")
            count,result = inspect(raw[h],r["certificate"])
            rows.append(dict(scope=scope,sha256=h,input=info[h]["input"],
                             external_single_proofs=sum(info[h][m]=="PROVED" for m in ENGINES),
                             ms=r["elapsed_ms"],removed=count,without_products=result))
            print(rows[-1])
    if rows:
        write_csv(folder,"products.csv",rows,run)


if __name__=="__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder",type=Path)
    p.add_argument("--workers",type=int,default=0)
    p.add_argument("--run",action="store_true")
    a = p.parse_args()
    if a.workers<0 or (a.run and not a.workers):
        p.error("expected positive worker count to run")
    study(a.folder,a.workers,a.run)
