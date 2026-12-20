"""Recompute paired tables from the frozen development journals; never run solvers here."""
import argparse
from collections import Counter, defaultdict
import csv
import io
import json
from pathlib import Path

from . import formal_dev as runner, formal_metrics as stats
from .formal_dev import P, V, MAIN, INTERNAL, METHODS, CPUS, run, frozen
from .formal_metrics import ORDER, DECISIONS, SHAPES, EXTERNAL, med, rnd

REFERENCE = runner.PREVIOUS.parent/"comparison.csv"
REF_DIGEST = "b8c6dc52d80cacdc84f420f8655942e785bfdc2fd781a26b9cae9f9a76a57c39"
FIELDS = ("input","shape","label","group")
CHECKED = {m for m in METHODS if m not in runner.NATIVE}


def reference():
    # Only join reference labels after the complete timed run. No solver imports these rows.
    frozen.digest(REFERENCE, REF_DIGEST)
    with REFERENCE.open() as f:
        rows = list(csv.DictReader(f))
    info = {r["sha256"]:{k:r[k] for k in FIELDS} for r in rows}
    if (len(rows)!=805 or len(info)!=805 or len({r["group"] for r in rows})!=162
            or Counter(r["label"] for r in rows) !=
            dict(sat_validated=483,sat=45,unsat=265,placeholder=9,expected_true=3)):
        raise ValueError("unexpected reference labels or development groups")
    return info


def audited(folder, plan, keys, trial):
    expected = runner.protocol(plan,keys,trial)
    env = plan["environment"]
    expected["host"] = {k:env[k] for k in ("python","platform","cpu")}
    if json.loads((folder/"config.json").read_text())!=expected:
        raise ValueError("unexpected measurement protocol or driver snapshot")
    events = list(map(json.loads,(folder/"events.jsonl").read_text().splitlines()))
    if (events[0]["action"]!="start" or events[-1]["action"]!="end" or
            events[-1]["completed"]!=len(keys)):
        raise ValueError("measurement is not complete")
    data = runner.read(folder,runner.schedule(keys,trial))
    for block in data.values():
        for m,r in block.items():
            if r["status"]=="TIMEOUT" and r["elapsed_ms"]!=10000:
                raise ValueError("timeout must consume the full budget")
            if r["status"] in DECISIONS:
                if m in runner.NATIVE:
                    parsed = runner.parse(m,r["output"].encode(),b"",0,"<path>")
                    if r.get("certificate") or any(r[k]!=parsed[k] for k in ("status","evidence")):
                        raise ValueError("inconsistent native observation")
                elif r["evidence"] not in (("rule-model",) if r["status"]==P else ("trace","segments")):
                    raise ValueError("wrong certificate type")
    return data


def load(folder):
    plan = frozen.read_plan()
    info = reference()
    data = audited(folder,plan,sorted(info),0)
    keys = runner.panel(data)
    repeats = [audited(folder/f"repeat{i}",plan,keys,i) for i in (1,2)]
    return info, [data,*repeats]


def replay_job(h,raw,rows,package):
    from .chc_relation_cert_report import replay_task
    return replay_task((h,raw,rows),package=package)


def replay(rounds):
    """No timing scores are changed by replay. Check each observation, even identical ones."""
    from . import pinned
    decisions = defaultdict(list)
    for data in rounds:
        for h,block in data.items():
            decisions[h].extend(r for m,r in block.items() if m in CHECKED and r["status"] in DECISIONS)
    raw = dict(run.chc26.load_dev())
    if raw.keys()!=rounds[0].keys():
        raise ValueError("replay cohort differs")
    tasks = [(h,raw[h],rows) for h,rows in decisions.items() if rows]
    with pinned.package(commit=run.COMMIT,source_sha256=run.SOURCE) as pkg:
        counts = list(run.blocks(tasks,[[i] for i in CPUS],replay_job,pkg))
    n = sum(c[0] for c in counts)
    if n!=sum(len(rs) for rs in decisions.values()):
        raise ValueError("missing replay")
    print("Frozen E5 replayed",n,"decisions including",sum(c[1] for c in counts),
          "relation certificates",flush=True)


def conflicts(info, rounds):
    disputes = {}
    for h, meta in info.items():
        blocks = [data[h] for data in rounds if h in data]
        issues = stats.verdicts(blocks,stats.reference(meta["label"]))
        if issues:
            disputes[h] = " ".join(issues)
    return disputes


def comparison(info, data, disputes):
    out = []
    for h in sorted(data):
        block = data[h]
        rec = dict(sha256=h,**info[h],cpu=block[MAIN]["cpu"],review=disputes.get(h,""))
        for m in ORDER:
            r = block[m]
            rec[m] = r["status"]
            for k in ("elapsed_ms","cpu_ms","peak_kib","reason","phase","queries","evidence","order"):
                rec[m+"_"+k] = r.get(k,"")
        out.append(rec)
    return out


def diagnostics(info, rounds, disputes):
    details, certificates, phases = [], [], []
    for i,data in enumerate(rounds):
        for m in ORDER if not i else INTERNAL:
            answers = Counter()
            evidence = Counter()
            phase = defaultdict(list)
            for h in sorted(data):
                r = data[h][m]
                status = r["status"]
                if status in DECISIONS:
                    answers[status] += 1
                    evidence[r["evidence"]] += 1
                if status in ("ERROR","UNSUPPORTED") or h in disputes:
                    details.append(dict(trial=i,sha256=h,**info[h],method=m,status=status,
                                        issue=disputes.get(h,status),reason=r["reason"],
                                        exit_code=r["exit_code"],diagnostic=r.get("diagnostic",""),
                                        output=r.get("output","")))
                if i==0 and m in INTERNAL and status in DECISIONS:
                    phase[status,r["phase"],r["reason"]].append(r)
            certificates.append(dict(trial=i,method=m,proved=answers[P],violated=answers[V],
                replayable=sum(answers.values()) if m in CHECKED else 0,
                evidence=json.dumps(evidence,sort_keys=True)))
            for (v,name,reason),rs in sorted(phase.items()):
                phases.append(dict(method=m,status=v,phase=name,reason=reason,n=len(rs),
                    median_ms=med([r["elapsed_ms"] for r in rs]),
                    median_depth=med([stats.trace_depth(r) for r in rs]) if v==V else ""))
    return details,certificates,phases


def scope_stats(info,data,ids,disputes):
    subsets = [(name,[h for h in ids if info[h]["shape"]==name]) for name in SHAPES]
    scopes = {"all":ids, **dict(subsets)}
    for name, member in (("safe",stats.SAFE),("errors",stats.BUG),("validated",{"sat_validated"})):
        scopes[name] = [h for h in ids if info[h]["label"] in member]
    scopes["joint_support"] = [h for h in ids if not any(
        data[h][m]["status"]=="UNSUPPORTED" for m in frozen.COMPARISON)]
    source = defaultdict(list)
    for h in ids:
        source[info[h]["input"].split("/")[0]].append(h)
    scopes.update({"source:"+k:source[k] for k in sorted(source)})
    return [dict(scope=label,**stats.score(info,data,keys,m,disputes))
            for label,keys in scopes.items() if keys for m in ORDER]


def paired(info,data,ids,disputes):
    diff, changes = [], []
    for before,after in stats.PAIRS:
        for scope in ("all",*SHAPES):
            keys = ids if scope=="all" else [h for h in ids if info[h]["shape"]==scope]
            d, changed = stats.pair(info,data,keys,before,after,disputes)
            diff.append(dict(scope=scope,**d))
            if scope=="all":
                changes.extend(changed)
    return diff,changes


def group_gaps(info,data,ids):
    cases = []
    for h in ids:
        if info[h]["label"] not in stats.SAFE:
            continue
        main = data[h][MAIN]["status"]
        others = [m for m in EXTERNAL if data[h][m]["status"]==P]
        if main!=P or not others:
            label = ("main_only" if main==P else "others_only" if others else "unsolved")
            cases.append(dict(sha256=h,**info[h],kind=label,main=main,others=" ".join(others)))
    return cases


def csv_text(rows):
    stream = io.StringIO()
    w = csv.DictWriter(stream,fieldnames=list(rows[0]),lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    return stream.getvalue()


def emit(path, value, write):
    if write:
        path.write_text(value)
    elif path.read_text()!=value:
        raise ValueError(f"stale artifact: {path.name}")


def checksums(folder, names):
    return "".join(f"{run.base.sha(folder/name)}  {name}\n" for name in sorted(names))


def timing(events,info,data,disputes):
    """Exploratory paired sensitivity, never a replacement score.

    Progress counts are completion counts, not issue IDs. Use a buffer on
    both sides of the gap and independently flag large timer discrepancies.
    """
    ids = sorted(info)
    padding = 20
    gaps, band = [], set()
    for a,b in zip(events,events[1:]):
        if "seconds" not in a or "seconds" not in b:
            continue
        wall, mono = b["time"]-a["time"], b["seconds"]-a["seconds"]
        if abs(wall-mono)>5:
            lo,hi = max(0,a["completed"]-padding),min(len(ids),b["completed"]+padding)
            band.update(ids[lo:hi])
            gaps.append(dict(first_completed=a["completed"],last_completed=b["completed"],
                             start_rank=lo+1,end_rank=hi,wall_s=rnd(wall),monotonic_s=rnd(mono),
                             diff_s=rnd(wall-mono),load_before=a["load"][0],load_after=b["load"][0]))
    flagged, cases, rows = set(), [], []
    for i,h in enumerate(ids,1):
        for m in ORDER:
            r = data[h][m]
            delta = r["cpu_ms"]-r["elapsed_ms"]
            if abs(delta)>1000 or (r["status"] in DECISIONS and r["cpu_ms"]>10000):
                flagged.add(h)
                cases.append(dict(rank=i,sha256=h,input=info[h]["input"],band=int(h in band),
                                  method=m,cpu=r["cpu"],status=r["status"],elapsed_ms=r["elapsed_ms"],
                                  cpu_ms=r["cpu_ms"],delta_ms=rnd(delta)))
    for name,skip in (("omit_skewed",flagged),("omit_window_and_skewed",band|flagged)):
        keys = [h for h in ids if h not in skip]
        if keys:
            rows.extend(dict(scope=name,**stats.score(info,data,keys,m,disputes)) for m in ORDER)
    return gaps,cases,rows


def artifacts(folder, rounds, info, write):
    data = rounds[0]
    ids = sorted(info)
    disputes = conflicts(info,rounds)
    results = scope_stats(info,data,ids,disputes)
    diff, changes = paired(info,data,ids,disputes)
    details, certs, phases = diagnostics(info,rounds,disputes)
    retest, stability = stats.stability(info,rounds,*runner.previous())
    intervals = [stats.bootstrap(info,data,m,disputes) for m in EXTERNAL]
    errors = stats.error_cases(info,data)
    events = list(map(json.loads,(folder/"events.jsonl").read_text().splitlines()))
    gaps,timers,sensitivity = timing(events,info,data,disputes)
    tables = dict(clock=gaps, timers=timers, sensitivity=sensitivity, comparison=comparison(info,data,disputes), scores=results, paired=diff, changes=changes,
                  gap=group_gaps(info,data,ids), cases=errors, phases=phases,
                  intervals=intervals, stability=stability, retest=retest, evidence=certs, exceptions=details)
    for name, rows in tables.items():
        emit(folder/(name+".csv"),csv_text(rows) if rows else "",write)
    from .formal_view import render, summary
    main = results[:len(ORDER)]
    total = sum(r["replayable"] for r in certs)
    text = summary(main,diff,stability,intervals,total,len(disputes),errors)
    if gaps or timers:
        text = text.replace("## 覆盖与资源",
            f"**计时审计**发现 {len(gaps)} 处时钟跳变和 {len(timers)} 条计时偏差记录。"
            "主表保留原始记录。解读耗时前请核对[偏差明细](timers.csv)和"
            "[相同程序子集上的敏感性对照](sensitivity.csv)。\n\n## 覆盖与资源")
    emit(folder/"RESULTS.md",text,write)
    emit(folder/"comparison.html",render(info,rounds,main,disputes),write)
    names = [name+".csv" for name in tables] + ["RESULTS.md","comparison.html"]
    names += [prefix+name for prefix in ("","repeat1/","repeat2/")
              for name in ["config.json","events.jsonl",*(f"cpu{c}.jsonl" for c in CPUS)]]
    emit(folder/"SHA256SUMS",checksums(folder,names),write)
    print("Verified",len(ids),"development inputs,",len(rounds[1]),"repeat inputs,",total,
          "replayable decisions,",len(disputes),"disputed inputs")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder",type=Path)
    p.add_argument("--write",action="store_true")
    p.add_argument("--replay",action="store_true",help="independent eight-slot certificate check")
    args = p.parse_args()
    meta, runs = load(args.folder)
    if args.replay:
        replay(runs)
    artifacts(args.folder,runs,meta,args.write)
