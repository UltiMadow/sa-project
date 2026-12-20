"""Pure statistics for the fixed CHC development comparison."""
from collections import Counter, defaultdict
from itertools import pairwise
import json
import random
from statistics import mean, median

from .formal_dev import BMC, INTERNAL, MAIN, P, V

SAFE = {"sat_validated", "sat"}
BUG = {"unsat"}
DECISIONS = {P, V}
EXTERNAL = ["spacer", "golem-spacer", "eldarica", "ice-dt"]
ORDER = [MAIN, *INTERNAL[:-1], BMC, *EXTERNAL]
PAIRS = list(dict.fromkeys([*pairwise(INTERNAL), *((m, MAIN) for m in ORDER[1:])]))
NAMES = dict(zip(INTERNAL, ["二次摘要", "采样分区摘要", "提前调度摘要", "自适应上下文",
                            "局部切分", "坐标与阈值精化", "稀疏仿射精化", "LoopInv"], strict=True))
NAMES.update({BMC:"增量 BMC", "spacer":"Z3 Spacer", "golem-spacer":"Golem Spacer",
              "eldarica":"Eldarica", "ice-dt":"ICE-DT"})
SHAPES = {"mixed":"单关系布尔混合", "integer":"单关系纯整数", "multi":"多关系"}
BASE = "early-hull"


def reference(label):
    return P if label in SAFE else V if label in BUG else None


def verdicts(blocks, expected):
    """No majority voting. Keep unresolved contradictions out of conservative scores."""
    observed = {r["status"] for block in blocks for r in block.values()} & DECISIONS
    problems = []
    if len(observed) > 1:
        problems.append("contradiction")
    if expected and observed - {expected}:
        problems.append("reference-conflict")
    return problems


def rnd(value):
    return round(value, 5)


def pct(x, n):
    return rnd(100*x/n) if n else ""


def med(values):
    return rnd(median(values)) if values else ""


def score(info, data, ids, m, disputes=frozenset()):
    rows = [data[h][m] for h in ids]
    groups = defaultdict(list)
    matched = Counter()
    n = len(ids)
    counts = Counter(r["status"] for r in rows)
    times = [r["elapsed_ms"] for r in rows]
    valid = []
    for h, r in zip(ids, rows, strict=True):
        label = info[h]["label"]
        v = r["status"]
        success = v in DECISIONS and h not in disputes
        groups[info[h]["group"]].append(int(success))
        valid.append(success)
        if success:
            matched[label] += 1
    labels = Counter(info[h]["label"] for h in ids)
    safe = sum(labels[k] for k in SAFE)
    errors = sum(labels[k] for k in BUG)
    proved = sum(matched[k] for k in SAFE)
    violated = sum(matched[k] for k in BUG)
    known = safe + errors
    raw = counts[P]+counts[V]
    return dict(method=m, n=n, safe=safe, errors=errors, weak=n-known,
                proved=proved, validated=matched["sat_validated"], voted=matched["sat"],
                violated=violated, weak_hits=sum(valid)-proved-violated,
                proof_pct="" if m==BMC else pct(proved,safe),
                detection_pct="" if m=="ice-dt" else pct(violated,errors),
                raw_solved=raw, raw_pct=pct(raw,n), solved=sum(valid), rate=pct(sum(valid),n),
                referenced_pct=pct(proved+violated,known),
                groups=len(groups), group_pct=rnd(100*mean(mean(g) for g in groups.values())),
                timeouts=counts["TIMEOUT"], unknown=counts["UNKNOWN"],
                unsupported=counts["UNSUPPORTED"], failures=counts["ERROR"],
                fast=sum(ms<=1000 and hit for ms,hit in zip(times,valid,strict=True)),
                wall_s=rnd(sum(times)/1000), cpu_s=rnd(sum(r["cpu_ms"] for r in rows)/1000),
                peak_mib=rnd(max(r["peak_kib"] for r in rows)/1024), median_ms=med(times),
                proof_ms=med([t for t,r,v in zip(times,rows,valid,strict=True) if v and r["status"]==P]),
                error_ms=med([t for t,r,v in zip(times,rows,valid,strict=True) if v and r["status"]==V]),
                par2_s=rnd(mean(t if solved else 20000 for t,solved in zip(times,valid,strict=True))/1000))


def pair(info, data, keys, before, after, disputes=frozenset()):
    kinds = ("proof", "error", "gain_proof", "loss_proof", "gain_error", "loss_error", "neither", "dispute")
    buckets = {k:[] for k in kinds}
    changes = []
    for h in keys:
        a, b = data[h][before], data[h][after]
        x, y = a["status"], b["status"]
        if h in disputes or ({x,y}==DECISIONS):
            kind = "dispute"
        elif x == y and x in DECISIONS:
            kind = "proof" if x==P else "error"
        elif y in DECISIONS:
            kind = "gain_proof" if y==P else "gain_error"
        elif x in DECISIONS:
            kind = "loss_proof" if x==P else "loss_error"
        else:
            kind = "neither"
        buckets[kind].append((a["elapsed_ms"], b["elapsed_ms"]))
        if kind.startswith(("gain", "loss")) or kind=="dispute":
            changes.append(dict(before=before,after=after,change=kind,sha256=h,**info[h],
                                old=x,new=y,before_ms=a["elapsed_ms"],after_ms=b["elapsed_ms"]))
    all_times = sum(buckets.values(), [])
    common = buckets["proof"] + buckets["error"]
    row = dict(before=before,after=after,n=len(keys),**{k:len(v) for k,v in buckets.items()})
    for tag, pairs in (("all",all_times),("common",common),("proof",buckets["proof"]),("error",buckets["error"])):
        x, y = sum(t[0] for t in pairs), sum(t[1] for t in pairs)
        row.update({tag+"_before_s":rnd(x/1000),tag+"_after_s":rnd(y/1000),
                    tag+"_delta_s":rnd((y-x)/1000),tag+"_delta_pct":pct(y-x,x),
                    tag+"_faster":sum(a>b for a,b in pairs),
                    tag+"_median_delta_ms":med([b-a for a,b in pairs])})
    return row, changes


def bootstrap(info, data, other, disputes=frozenset(), times=10000):
    """Sample whole families with replacement. Weight inputs equally within a draw."""
    groups = defaultdict(list)
    for h in sorted(info):
        if other=="ice-dt" and info[h]["label"] not in SAFE:
            continue
        def hit(m):
            return int(data[h][m]["status"] in DECISIONS and h not in disputes)
        groups[info[h]["group"]].append(hit(MAIN)-hit(other))
    units = [(sum(g),len(g)) for _,g in sorted(groups.items())]
    def delta(values):
        return 100*sum(x for x,_ in values)/sum(n for _,n in values)
    rng = random.Random(145)
    trials = sorted(delta(rng.choices(units,k=len(units))) for _ in range(times))
    def quantile(p):
        position = (times-1)*p
        i = int(position)
        return rnd(trials[i] + (position-i)*(trials[min(times-1,i+1)]-trials[i]))
    return dict(method=other,scope="safe" if other=="ice-dt" else "all",
                n=sum(n for _,n in units),groups=len(units),seed=145,draws=times,
                main_delta_pp=rnd(delta(units)),low_pp=quantile(.025),high_pp=quantile(.975))


def stability(info, rounds, fixed, previous):
    if len(rounds)!=3 or rounds[1].keys()!=rounds[2].keys() or not fixed<=previous<=rounds[1].keys():
        raise ValueError("unaligned stability records")
    keys = set(rounds[1])
    detail, rows = [], []
    by_method = defaultdict(dict)
    for h in sorted(keys):
        for m in INTERNAL:
            sample = [data[h][m] for data in rounds]
            seq = [r["status"] for r in sample]
            success = tuple(int(v in DECISIONS) for v in seq)
            by_method[m][h] = success
            detail.append(dict(sha256=h,input=info[h]["input"],method=m,fixed=int(h in fixed),
                               previous=int(h in previous),hits=sum(success),sequence=" ".join(seq),
                               times_ms=" ".join(str(r["elapsed_ms"]) for r in sample)))
    for name, group in (("fixed",fixed),("previous",previous),("added",keys-previous),("all",keys)):
        for m in INTERNAL:
            count = Counter(sum(by_method[m][h]) for h in group)
            values = [sum(by_method[m][h][i] for h in group) for i in range(3)]
            rows.append(dict(panel=name,method=m,n=len(group),primary=values[0],repeat1=values[1],
                             repeat2=values[2],hits=sum(values),always=count[3],sometimes=count[1]+count[2],
                             never=count[0],stable_loss_to_main=sum(sum(by_method[m][h])==3 and
                                sum(by_method[MAIN][h])==0 for h in group),
                             stable_gain_to_main=sum(sum(by_method[m][h])==0 and
                                sum(by_method[MAIN][h])==3 for h in group)))
    return detail,rows


def trace_depth(row):
    cert = json.loads(row["certificate"])
    depth = cert.get("depth")
    if type(depth) is not int or depth<0 or ("states" in cert and len(cert["states"])!=depth+1):
        raise ValueError("invalid counterexample length")
    return depth


def error_cases(info,data):
    rows = []
    for h in sorted(info):
        if info[h]["label"] not in BUG:
            continue
        case = dict(sha256=h,**info[h])
        for name, m in (("main",MAIN),("bmc",BMC)):
            r = data[h][m]
            case.update({name:r["status"],name+"_ms":r["elapsed_ms"],
                         name+"_phase":r.get("phase","standalone" if m==BMC else ""),
                         name+"_reason":r["reason"],
                         name+"_depth":trace_depth(r) if r["status"]==V else ""})
        rows.append(case)
    return rows
