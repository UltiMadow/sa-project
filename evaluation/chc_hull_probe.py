"""Direct polynomial stage toggles, in fresh processes, separate from timed runs."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

MODES = dict(global_fit=dict(partition=False),squares=dict(products=False),
             cross=dict(products=True),adaptive={})


def child(package,mode):
    sys.path.insert(0,str(package.parent))
    from loopinv import chc,ice,locations,sample_hull
    p = chc.parse_chc(sys.stdin.buffer.read().decode())
    g = locations.Graph(p.loop)
    g.compress(ice.Budget(3000))
    stats = dict(queries=0)
    result = sample_hull.attempt(g,ice.Budget(3000),stats,**MODES[mode])
    if result:
        p.check_invariant(result[1])
    print(json.dumps(dict(stats=stats,proof=result[1] if result else None)))


def study(folder,run):
    from .chc_next import stage,report,cohort,select
    from .chc_deep_gap_report import write_csv
    from loopinv.chc import parse_chc
    info,*_ = cohort()
    cfg,_ = report.read(folder,info)
    cases = dict(stage.chc26.load_dev())
    ids = [h for h in select(info,"misses") if info[h]["shape"]=="multi" and
           3<=max(parse_chc(cases[h].decode()).loop.relation_arities)<=5]
    path = folder/"features.jsonl"
    if run:
        with stage.layers.snapshot("current") as pkg,path.open("x") as out:
            if stage.pinned.fingerprint(pkg)!=cfg["source"]["sampled-hull"]:
                raise ValueError("wrong source")
            for h in ids:
                for mode in MODES:
                    cmd = [sys.executable,"-I","-B",__file__,"--child",pkg,mode]
                    row = json.loads(subprocess.check_output(cmd,input=cases[h],timeout=15))
                    out.write(json.dumps(dict(sha256=h,mode=mode,**row))+"\n")
    rows = []
    keys = [(h,m) for h in ids for m in MODES]
    for line,(h,m) in zip(path.read_text().splitlines(),keys,strict=True):
        row = json.loads(line)
        if (row["sha256"],row["mode"])!=(h,m):
            raise ValueError("different input or arm")
        stats = row["stats"]
        if bool(row["proof"])!=(stats["sample_stop"]=="proved"):
            raise ValueError("unexpected evidence")
        if row["proof"]:
            parse_chc(cases[h].decode()).check_invariant(row["proof"])
        rows.append(dict(sha256=h,input=info[h]["input"],mode=m,status=stats["sample_stop"],
                         ms=stats["sample_ms"],points=stats.get("sample_points"),
                         repairs=stats.get("sample_repairs"),queries=stats["queries"]))
        print(Path(info[h]["input"]).name[:18],m,stats["sample_stop"],stats["sample_ms"])
    write_csv(folder,"features.csv",rows,run)


if __name__=="__main__":
    if sys.argv[1]=="--child":
        child(Path(sys.argv[2]),sys.argv[3])
    else:
        p = argparse.ArgumentParser(description=__doc__)
        p.add_argument("folder",type=Path)
        p.add_argument("--run",action="store_true")
        a = p.parse_args()
        study(a.folder,a.run)
