"""Protected five-method CHC driver. Only the explicit final subcommands use reserved inputs."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import subprocess
import tarfile

from . import batch_clock as clock, formal_dev as dev, guarded_journal as journal, guarded_timer, windows_clock
from .formal_dev import frozen, run, ROOT
from . import chc26


TAG = "f2.1-driver-frozen"
PILOT = (*dev.DRY,"01b05eb156","0375f437aa")
FINAL_DIR = ROOT/"build/chc26/official"


def files():
    paths = [ROOT/"requirements.txt", frozen.MANIFEST, chc26.src.ARCHIVE/"manifest.json"]
    for pattern in ("*.py","*.html"):
        paths.extend(Path(__file__).parent.glob(pattern))
    return {p.relative_to(ROOT).as_posix():run.base.sha(p) for p in sorted(paths)}


def fingerprint(entries):
    return hashlib.sha256(json.dumps(entries,sort_keys=True).encode()).hexdigest()


def check_tag():
    ref = f"refs/tags/{TAG}^{{commit}}"
    commit = subprocess.check_output(["git","rev-parse","--verify",ref],cwd=ROOT,text=True).strip()
    paths = ["evaluation","requirements.txt","docs/chc26-review/freeze.json",
             "benchmarks/chc26/manifest.json"]
    blob = subprocess.check_output(["git","archive","--format=tar",commit,*paths],cwd=ROOT)
    expected = {}
    with tarfile.open(fileobj=io.BytesIO(blob)) as archive:
        for member in archive:
            p = Path(member.name)
            if member.isfile() and (member.name in paths or
                    (p.parent==Path("evaluation") and p.suffix in (".py",".html"))):
                expected[member.name] = hashlib.sha256(archive.extractfile(member).read()).hexdigest()
    actual = files()
    if expected!=actual:
        raise ValueError("driver differs from frozen tag")
    print("Verified",TAG,commit,fingerprint(actual))
    return commit


def cohort(plan, *, final):
    # Structural manifest only. Task YAML and reference answers are joined after sealing.
    folder = chc26.src.ARCHIVE
    manifest = json.loads((folder/"manifest.json").read_text())
    frozen.digest(folder/"inventory.csv",manifest["files"]["inventory.csv"])
    rows = chc26.read_rows(folder)
    chc26.validate(rows)
    name = "holdout" if final else "dev"
    spec = plan["cohort"][name]
    if chc26.src.sha(chc26.split_bytes(rows,name))!=spec["sha256"]:
        raise ValueError("wrong partition")
    selected = [r for r in rows if r["split"]==name and not r["duplicate_of"]]
    meta = {r["sha256"]:r for r in selected}
    if (len(meta)!=len(selected) or len(meta)!=spec["size"]
            or len({r["group"] for r in selected})!=spec["groups"]):
        raise ValueError("wrong group or input count")
    if not final:
        meta = {h:r for h,r in meta.items() if h.startswith(PILOT)}
        if len(meta)!=8:
            raise ValueError("unexpected pilot sample")
    return meta


def raw_inputs(meta):
    by_path = {r["input"]:h for h,r in meta.items()}
    raw = {}
    for name,data in chc26.src.read_inputs(chc26.src.CACHE,list(by_path)):
        h = by_path[name]
        if h in raw or chc26.src.sha(data)!=h:
            raise ValueError("unexpected source digest")
        raw[h] = data
    if raw.keys()!=meta.keys():
        raise ValueError("missing input")
    return raw


def protocol(plan, meta, *, final):
    return dict(kind="official" if final else "pilot",methods=list(journal.METHODS),
                solver=plan["release"],driver=fingerprint(files()),tools=plan["tools"],
                environment=plan["environment"],budget=plan["budget"],count=len(meta),
                partition=plan["cohort"]["holdout" if final else "dev"],
                ids=dev.ids_digest(meta),policy=clock.POLICY,
                timer="CLOCK_MONOTONIC_RAW",host_clocks=["GetTickCount64_ms","QueryUnbiasedInterruptTime_ms"],
                clocks=["monotonic_ns","realtime_ns","boottime_ns","raw_ns"],
                slot="sorted sha256 index modulo 8",rotation="index modulo 5",
                cpu_backstop_s=11,upstream=plan["cohort"]["revision"])


def preflight(plan):
    frozen.check_tools(plan)
    host = dev.host()
    if any(plan["environment"][k]!=v for k,v in host.items()):
        raise ValueError("unexpected platform or CPU")
    if (run.COMMIT!=plan["tools"]["ice_dt"]["commit"] or run.SOURCE!=plan["tools"]["ice_dt"]["source_sha256"]
            or (run.base.LIMIT_MS,run.base.LIMIT_AS,run.base.ROUNDS)!=(clock.LIMIT_MS,1<<30,128)):
        raise ValueError("worker configuration drift")
    clock.check(clock.sample(),clock.sample())


def measure(folder, cfg, raw, resume):
    with dev.packages() as pkgs, windows_clock.monitor() as probe, guarded_timer.graceful_stop() as pause:
        clock.warmup(probe)
        with journal.session(folder,cfg,raw,probe,resume) as log:
            guarded_timer.dispatch(log,raw,pkgs,pause)
    print(log.audit.status,log.audit.count,"records",flush=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    commands = p.add_subparsers(dest="action",required=True)
    commands.add_parser("check",help="check release and tools without loading any input")
    for action in ("pilot","review-pilot","final","review-final"):
        c = commands.add_parser(action)
        if "pilot" in action:
            c.add_argument("folder",type=Path)
        if not action.startswith("review"):
            c.add_argument("--resume",action="store_true",help="only from a drained PAUSED checkpoint")
    args = p.parse_args()
    plan = frozen.read_plan()
    if args.action=="check":
        check_tag()
        preflight(plan)
        with dev.packages(), windows_clock.monitor() as probe:
            clock.warmup(probe)
            print("Host and WSL clock probes passed")
            return
    final = args.action in ("final","review-final")
    if final:
        commit = check_tag()
    folder = FINAL_DIR if final else args.folder
    if not final and folder.resolve().is_relative_to(FINAL_DIR.resolve()):
        raise ValueError("reserved destination")
    meta = cohort(plan,final=final)
    cfg = protocol(plan,meta,final=final)
    if final:
        cfg["frozen_driver"] = dict(tag=TAG,commit=commit)
    if args.action.startswith("review"):
        from .guarded_report import review
        review(folder,cfg,meta)
    else:
        if args.resume:
            journal.restore(folder,cfg,meta,"PAUSED")
        elif folder.exists():
            raise FileExistsError("new batch needs a new directory")
        preflight(plan)
        measure(folder,cfg,raw_inputs(meta),args.resume)


if __name__=="__main__":
    main()
