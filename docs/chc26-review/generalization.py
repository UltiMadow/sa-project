"""Offline, solver-free cross-split analysis. Run only after the frozen review."""
from collections import Counter, defaultdict
import csv
import hashlib
import io
import json
from pathlib import Path
from statistics import mean, median
import sys

ROOT = Path(__file__).resolve().parents[2]/"benchmarks/chc26"
DEV = ROOT/"formal-dev"
FINAL = ROOT/"formal-holdout"
METHODS = ("context-steady","spacer","golem-spacer","eldarica","ice-dt")
MAIN = METHODS[0]
P,V = "PROVED","VIOLATED"
SAFE = {"sat_validated","sat"}
CLOCK = "c340c71ed5cdff7b62c3801875972b79f4c57bd7abfff9af0c9a901f2b11124a"


def rows(path):
    with path.open(encoding="utf-8",newline="") as f:
        return list(csv.DictReader(f))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify(path, need):
    manifest = {}
    for line in (path/"SHA256SUMS").read_text().splitlines():
        h,name = line.split("  ",1)
        if name in manifest:
            raise ValueError("duplicate hash")
        manifest[name] = h
    for name in need:
        if digest(path/name)!=manifest[name]:
            raise ValueError("archive mismatch "+name)


def band(r):
    # Apply the same structural test to both splits, independent of solver outcomes.
    if int(r["relations"])!=1:
        return "other"
    return "mixed" if int(r["bool_state"]) else "integer"


def direction(label):
    return "safe" if label in SAFE else "bug" if label=="unsat" else "weak"


def load():
    state = json.loads((FINAL/"state.json").read_text())
    config = json.loads((FINAL/"config.json").read_text())
    if (state["phase"]!="SEALED" or state["count"]!=1730 or config["kind"]!="official"
            or config["driver"]!=CLOCK or tuple(config["methods"])!=METHODS
            or config["count"]!=346 or config["partition"]["groups"]!=69):
        raise ValueError("requires complete reviewed official archive")
    verify(FINAL,["config.json","state.json","observations.csv","journal.jsonl","scores.csv",
                  "clocks.csv","paired.csv","intervals.csv","warnings.csv","labels.csv"])
    verify(DEV,["comparison.csv","scores.csv"])
    if digest(ROOT/"inventory.csv")!=json.loads((ROOT/"manifest.json").read_text())["files"]["inventory.csv"]:
        raise ValueError("inventory mismatch")
    db = {"dev":{},"holdout":{}}
    for r in rows(ROOT/"inventory.csv"):
        split,h = r["split"],r["sha256"]
        if split not in db or r["duplicate_of"]:
            continue
        db[split][h] = dict(sha256=h,input=r["input"],group=r["group"],source=r["source"],
            family=r["family"],shape=band(r),arity=int(r["max_arity"]),relations=int(r["relations"]))
    if {r["group"] for r in db["dev"].values()} & {r["group"] for r in db["holdout"].values()}:
        raise ValueError("family overlap")

    def add(split,r,m,status,elapsed,dispute):
        meta = db[split][r["sha256"]]
        if (meta["input"]!=r["input"] or meta["group"]!=r["group"] or m in meta
                or m not in METHODS or not (0<float(elapsed)<=10000)
                or meta.setdefault("label",r["label"])!=r["label"]
                or meta.setdefault("dispute",dispute)!=dispute):
            raise ValueError("misaligned observation")
        meta[m] = status
        meta[m+"_ms"] = float(elapsed)

    for r in rows(DEV/"comparison.csv"):
        for m in METHODS:
            add("dev",r,m,r[m],r[m+"_elapsed_ms"],r["review"])
    for r in rows(FINAL/"observations.csv"):
        add("holdout",r,r["method"],r["status"],r["elapsed_ms"],r["dispute"])
    out = {}
    for split,n,g,folder in [("dev",805,162,DEV),("holdout",346,69,FINAL)]:
        items = sorted(db[split].values(),key=lambda r:r["sha256"])
        if len(items)!=n or len({r["group"] for r in items})!=g:
            raise ValueError("wrong cohort")
        for m in METHODS:
            totals = next(r for r in rows(folder/"scores.csv") if r["method"]==m and r.get("scope","all")=="all")
            actual = score(items,m)
            for field in ("solved","proved","violated","weak_hits","safe","errors","timeouts"):
                if actual[field]!=int(totals[field]):
                    raise ValueError(f"{split} {m} {field} differs from frozen totals")
        out[split] = items
    return out


def solved(r,m):
    return not r["dispute"] and r[m] in (P,V)


def pct(n,d):
    return round(100*n/d,4) if d else ""


def score(items,m):
    hits = [r for r in items if solved(r,m)]
    groups = Counter(r["group"] for r in items)
    by_group = Counter(r["group"] for r in hits)
    wall = sum(r[m+"_ms"] for r in items)
    spent = sum(r[m+"_ms"] for r in hits)
    safe = sum(r["label"] in SAFE for r in items)
    bug = sum(r["label"]=="unsat" for r in items)
    proofs = sum(r[m]==P and r["label"] in SAFE for r in hits)
    errors = sum(r[m]==V and r["label"]=="unsat" for r in hits)
    return dict(method=m,n=len(items),groups=len(groups),safe=safe,errors=bug,
        weak=len(items)-safe-bug,proved=proofs,violated=errors,weak_hits=len(hits)-proofs-errors,
        solved=len(hits),rate=pct(len(hits),len(items)),proof_pct=pct(proofs,safe),
        detection_pct="" if m=="ice-dt" else pct(errors,bug),
        family_pct=round(100*mean(by_group[k]/size for k,size in groups.items()),4),
        full_groups=sum(by_group[k]==n for k,n in groups.items()),zero_groups=len(groups)-len(by_group),
        timeouts=sum(r[m]=="TIMEOUT" for r in items),wall_s=round(wall/1000,5),
        unsolved_share_pct=pct(wall-spent,wall),solved_wall_s=round(spent/1000,5),
        par2_s=round((spent+20000*(len(items)-len(hits)))/(1000*len(items)),5))


def breakdown(db):
    for split,items in db.items():
        subsets = {"all":items}
        for r in items:
            for key in ("source","shape","label"):
                subsets.setdefault(key+":"+r[key],[]).append(r)
            subsets.setdefault("direction:"+direction(r["label"]),[]).append(r)
        for name,subset in sorted(subsets.items()):
            for m in METHODS:
                yield dict(split=split,scope=name,**score(subset,m))


def standardize(db):
    """Direct standardization on shared strata. Never impute a missing stratum."""
    for axis in ("label","shape","source","label+shape"):
        groups = {}
        fields = axis.split("+")
        for split,items in db.items():
            groups[split] = defaultdict(list)
            for r in items:
                groups[split][tuple(r[k] for k in fields)].append(r)
        a,b = groups["dev"],groups["holdout"]
        common = sorted(a.keys() & b.keys())
        na,nb = sum(len(a[k]) for k in common),sum(len(b[k]) for k in common)
        for m in METHODS:
            def rate(rows):
                return mean(int(solved(r,m)) for r in rows)
            old = sum(len(a[k])*rate(a[k]) for k in common)/na
            mix = sum(len(b[k])*rate(a[k]) for k in common)/nb
            new = sum(len(b[k])*rate(b[k]) for k in common)/nb
            yield dict(axis=axis,method=m,shared_strata=len(common),dev_n=na,final_n=nb,
                dev_pct=round(100*old,4),dev_at_final_mix_pct=round(100*mix,4),
                final_pct=round(100*new,4),mix_pp=round(100*(mix-old),4),
                within_pp=round(100*(new-mix),4))


def pairs(items):
    for other in METHODS[1:]:
        these = [r for r in items if other!="ice-dt" or r["label"] in SAFE]
        for scope in ("all","safe","bug"):
            part = [r for r in these if scope=="all" or direction(r["label"])==scope]
            if not part:
                continue
            both = [r for r in part if solved(r,MAIN) and solved(r,other)]
            ms = [r[MAIN+"_ms"] for r in both]
            theirs = [r[other+"_ms"] for r in both]
            yield dict(other=other,scope=scope,n=len(part),common=len(both),
                main_only=sum(solved(r,MAIN) and not solved(r,other) for r in part),
                other_only=sum(solved(r,other) and not solved(r,MAIN) for r in part),
                neither=sum(not solved(r,MAIN) and not solved(r,other) and not r["dispute"] for r in part),
                disputed=sum(bool(r["dispute"]) for r in part),
                main_faster=sum(x<y for x,y in zip(ms,theirs)),
                main_median_ms=round(median(ms),3) if both else "",
                other_median_ms=round(median(theirs),3) if both else "",
                main_s=round(sum(ms)/1000,5),other_s=round(sum(theirs)/1000,5),
                joint_time_ratio=round(sum(ms)/sum(theirs),4) if both else "")


def budgets(items):
    # Empirical time to answer within the original runs, not a rerun with changed limits.
    for scope in ("all","safe","bug"):
        subset = [r for r in items if scope=="all" or direction(r["label"])==scope]
        for ms in (100,250,500,1000,2000,3000,5000,7500,10000):
            row = dict(scope=scope,by_ms=ms,n=len(subset))
            for m in METHODS:
                row[m] = ("" if scope=="bug" and m=="ice-dt" else
                    sum(solved(r,m) and r[m+"_ms"]<=ms for r in subset))
            yield row


def complement(items):
    for r in items:
        hits = [m for m in METHODS if solved(r,m)]
        native = [m for m in METHODS[1:4] if m in hits]
        if r["dispute"]:
            key = "dispute"
        elif MAIN in hits:
            key = "shared" if native else "main_only"
        else:
            key = "native_only" if native else "neither"
        yield dict(comparison_to_three=key,solvers=" ".join(hits),**r)


def families(items):
    groups = defaultdict(list)
    for r in items:
        groups[r["group"]].append(r)
    for group,part in sorted(groups.items(),key=lambda x:(-len(x[1]),x[0])):
        row = dict(group=group,n=len(part),family=" ".join(sorted({r["family"] for r in part})),
            safe=sum(r["label"] in SAFE for r in part),errors=sum(r["label"]=="unsat" for r in part))
        row.update({m:sum(solved(r,m) for r in part) for m in METHODS})
        yield row


def clock_effect(items):
    # Diagnostic only. Exclude every method for any affected program.
    warnings = rows(FINAL/"warnings.csv")
    marked = {int(w["completed"]) for w in warnings if w["warning"]=="monotonic-slew"}
    active = set()
    touched = set()
    index = steps = 0
    previous = None
    with (FINAL/"journal.jsonl").open() as f:
        for line in f:
            e = json.loads(line)
            now = e["clock"]
            if previous and e["op"]!="resume":
                change = (now[1]-previous[1])-(now[0]-previous[0])
                if abs(change)>=500_000_000:
                    steps += 1
                    touched.update(active)
            if e["op"]=="launch":
                active.add(e["job"][0])
            elif e["op"]=="result":
                h = e["row"]["sha256"]
                if index in marked:
                    touched.add(h)
                active.remove(h)
                index += 1
            previous = now
    if index!=1730 or active or steps+len(marked)!=len(warnings):
        raise ValueError("unaccounted clock warning")
    for scope,subset in [("unflagged",[r for r in items if r["sha256"] not in touched]),
                         ("flagged",[r for r in items if r["sha256"] in touched])]:
        if subset:
            for m in METHODS:
                yield dict(scope=scope,**score(subset,m))


def family_influence(items):
    """Differences paired within cases, omitting each family in turn."""
    for other in METHODS[1:]:
        delta = defaultdict(list)
        for r in items:
            if other!="ice-dt" or r["label"] in SAFE:
                delta[r["group"]].append(int(solved(r,MAIN))-int(solved(r,other)))
        n = sum(map(len,delta.values()))
        if len(delta)<2:
            continue
        net = sum(sum(v) for v in delta.values())
        for group,v in sorted(delta.items()):
            yield dict(other=other,group=group,group_n=len(v),main_only=v.count(1),other_only=v.count(-1),
                       net=sum(v),remaining_n=n-len(v),remaining_delta_pp=pct(net-sum(v),n-len(v)))


def evidence():
    tally = Counter()
    for r in rows(FINAL/"observations.csv"):
        k = r["method"],r["status"],r["evidence"],int(r["replayed"])
        tally[k] += 1
    for (method,status,grade,checked),n in sorted(tally.items()):
        yield dict(method=method,status=status,evidence=grade,independent_replay=checked,n=n)


def diagnostics():
    """Audit the status, not the contents of raw answers, for cost breakdowns."""
    buckets = defaultdict(list)
    with (FINAL/"journal.jsonl").open() as f:
        for line in f:
            e = json.loads(line)
            if e["op"]!="result":
                continue
            r = e["row"]
            title = r["status"]
            if title=="ERROR":
                text = " ".join(str(r.get(k,"")).lower() for k in ("reason","diagnostic","output"))
                if any(p in text for p in ("out of memory","memoryerror","bad_alloc","cannot allocate")):
                    title = "ERROR (memory)"
            buckets[r["method"],title].append(r)
    for (m,v),block in sorted(buckets.items()):
        yield dict(method=m,status=v,n=len(block),wall_s=round(sum(r["elapsed_ms"] for r in block)/1000,5),
            median_ms=round(median(r["elapsed_ms"] for r in block),4),cpu_s=round(sum(r["cpu_ms"] for r in block)/1000,5),
            max_raw_ms=max(r["raw_ms"] for r in block),
            max_abs_cpu_gap_ms=round(max(abs(r["cpu_ms"]-r["raw_ms"]) for r in block),3))


def loop_phases():
    groups = defaultdict(list)
    for line in (FINAL/"journal.jsonl").read_text().splitlines():
        event = json.loads(line)
        if event["op"]!="result" or event["row"]["method"]!=MAIN:
            continue
        r = event["row"]
        key = (r["status"],r.get("phase") or r.get("reason",""))
        groups[key].append(r)
    for (v,phase),part in sorted(groups.items()):
        yield dict(status=v,phase_or_reason=phase,n=len(part),
            min_ms=min(r["raw_ms"] for r in part),max_ms=max(r["raw_ms"] for r in part),
            median_ms=round(median(r["raw_ms"] for r in part),4),
            elapsed_s=round(sum(r["elapsed_ms"] for r in part)/1000,5))


def slots():
    data = defaultdict(list)
    assignment = {}
    for r in rows(FINAL/"observations.csv"):
        c,h = int(r["cpu"]),r["sha256"]
        if assignment.setdefault(h,c)!=c:
            raise ValueError("CPU migration across methods")
        data[c].append(r)
    for i,h in enumerate(sorted(assignment)):
        if assignment[h]!=i%8:
            raise ValueError("wrong placement")
    for c,part in sorted(data.items()):
        t = {m:round(sum(float(r["elapsed_ms"]) for r in part if r["method"]==m)/1000,5)
             for m in METHODS}
        yield dict(cpu=c,programs=len(part)//5,runs=len(part),wall_s=round(sum(t.values()),5),
                   cpu_s=round(sum(float(r["cpu_ms"]) for r in part)/1000,5),**t)


def encode(records):
    records = list(records)
    buf = io.StringIO()
    w = csv.DictWriter(buf,fieldnames=list(records[0]),lineterminator="\n")
    w.writeheader()
    w.writerows(records)
    return buf.getvalue().encode()


def main():
    if sys.argv[1:] not in ([],["--write"]):
        raise SystemExit("use --write to fill missing analysis files, no args to check")
    db = load()
    items = db["holdout"]
    outputs = {"breakdown.csv":encode(breakdown(db)),"mix.csv":encode(standardize(db)),
               "common.csv":encode(pairs(items)),"times.csv":encode(budgets(items)),
               "cases.csv":encode(complement(items)),"groups.csv":encode(families(items)),
               "phases.csv":encode(loop_phases()),
               "slots.csv":encode(slots()),"influence.csv":encode(family_influence(items)),
               "evidence.csv":encode(evidence()),"costs.csv":encode(diagnostics()),
               "clock-sensitivity.csv":encode(clock_effect(items))}
    template = Path(__file__).with_name("dashboard.html").read_text(encoding="utf-8")
    payload = json.dumps(items,ensure_ascii=False,separators=(",",":")).replace("<","\\u003c")
    if template.count("__CASES__")!=1:
        raise ValueError("unexpected HTML template")
    outputs["explore.html"] = template.replace("__CASES__",payload).encode()
    dest = FINAL/"analysis"
    if sys.argv[1:]:
        dest.mkdir(exist_ok=True)
        for name,data in outputs.items():
            if not (dest/name).exists():
                with (dest/name).open("xb") as f:
                    f.write(data)
    for name,data in outputs.items():
        if (dest/name).read_bytes()!=data:
            raise ValueError("difference in "+name)
    print("Verified",len(outputs),"outputs against sealed observations and development scores")


if __name__=="__main__":
    main()
