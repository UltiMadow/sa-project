"""Recompute CHC proof gaps and retain differences from the frozen archive."""
import argparse
from collections import Counter
from pathlib import Path

from .chc_deep_gap import cohort,DEEP,report,SOURCE
from .chc_deep_gap_report import comparison,ENGINES,write_csv


def summarize(folder,write):
    info,old,missing,_ = cohort()
    cfg,runs = report.read(folder,info)
    if (cfg["ids"]!="dev" or cfg["limit_ms"]!=10000 or cfg["source"].get(DEEP)!=SOURCE
            or len(runs)!=2):
        raise ValueError("need full paired deep-chc comparison")
    method, = set(runs)-{DEEP}
    rec = runs[method]
    safe = report.solved(old[DEEP],report.P)|missing
    residual = safe-report.solved(rec,report.P)
    rows = list(comparison(info,{DEEP:rec},residual))
    for r in rows:
        r["only_candidate"] = r.pop("only_deep")
    write_csv(folder,"external.csv",rows,write)
    changes = []
    for h in sorted(info):
        archive = old[DEEP][h]["status"]
        matched = runs[DEEP][h]["status"]
        verdict = rec[h]["status"]
        ext = [m for m in ENGINES if info[h][m]=="PROVED"]
        if h not in missing|residual and archive==matched==verdict:
            continue
        changes.append(dict(sha256=h,input=info[h]["input"],shape=info[h]["shape"],
                            archive=archive,matched=matched,candidate=verdict,
                            reason=rec[h]["reason"],residual=int(h in residual),
                            external_proofs=len(ext),external=" ".join(ext)))
    write_csv(folder,"changes.csv",changes,write)
    print(method,len(residual),Counter(info[h]["shape"] for h in residual))
    for m,ref in (("archived",old),("matched",runs)):
        for status in (report.P,report.V):
            before,after = report.solved(ref[DEEP],status),report.solved(rec,status)
            print(m,status,len(after-before),"gained",len(before-after),"lost")
    print(rows[-1])


if __name__=="__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder",type=Path)
    p.add_argument("--write",action="store_true")
    a = p.parse_args()
    summarize(a.folder,a.write)
