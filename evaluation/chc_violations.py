"""Dev-only paired error detection comparison and independent prefix probes."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import median


def probe(package):
    sys.path.insert(0,str(package.parent))
    import time
    from loopinv import chc,verify,bmc,scheduling
    t=time.monotonic()
    def log(*a):print(round(time.monotonic()-t,3),*a,flush=True)
    p=chc.parse_chc(sys.stdin.read())
    log('loaded',len(p.loop.names),'slots',len(p.rules),'rules',len(p.layout.relations),'rels',len(p.loop.bool_slots),'bool')
    search=bmc.Unrolling.search
    def traced(self,max_depth,*a,**kw):
        log('search',max_depth)
        try:
            return search(self,max_depth,*a,**kw)
        finally: log('last_unsat', self.last_unsat)
    bmc.Unrolling.search=traced
    probe=bmc.Unrolling.probe
    def track(self,*a,**kw):
        v=probe(self,*a,**kw)
        n=len(self.states)-1
        if kw.get('target') is None and (n in (0,1,2,3,4,8,12,14,16,20,24,32,48,64,80,96,100,128,256,512) or v is not None):
            log('probe',n,'sat' if v else 'unsat')
        return v
    bmc.Unrolling.probe=track
    early=scheduling.Interleaver.before_pool
    def check(self,*args,**kw):
        try:return early(self,*args,**kw)
        finally:log('early',self.early_event)
    scheduling.Interleaver.before_pool=check
    orig=verify.accelerated_bmc
    def tail(*args,**kw):
        log('tail')
        return orig(*args,**kw)
    verify.accelerated_bmc=tail
    a=verify.solve(p.loop,'reserved-or',timeout_ms=max(1,int((t+10-time.monotonic())*1000)))
    if a['status']=='VIOLATED':p.check_trace(a['trace'])
    log('verdict',a['status'],a.get("depth"),a.get("last_unsat"))

if __name__=="__main__" and sys.argv[1:2]==["--worker"]:
    probe(Path(sys.argv[2]))
    sys.exit()

from . import chc26, chc_baseline as base, chc_layers as bench, chc_report as old, pinned
from . import chc_reserve_report as ref, chc_reserve_gap as frozen
from .chc_layers_report import line

E = frozen.METHOD
MODES = E,"spacer","golem"
OUT = base.ROOT/"build/chc26/violations-rerun"
ARCHIVE = base.ROOT/"benchmarks/chc26/violations"
FILES = ("raw.jsonl","depth.json","comparison.csv","RESULTS.md","settings.json")


def jobs(ids):
    for i,h in enumerate(sorted(ids)):
        start = i%3
        for m in MODES[start:]+MODES[:start]:
            yield h,m


def primary():
    references = old.read_table(old.ARCHIVE/"references.csv",old.REFERENCES)
    ids = {r["sha256"] for r in references if r["label"]=="unsat"}
    cfg,info,data,*_ = ref.load(ref.run.ARCHIVE)
    _,_,table = old.load(old.ARCHIVE)
    if len(ids)!=265 or not ids<=info.keys() or cfg[E]["solver_sha256"]!=frozen.SOURCE:
        raise ValueError("wrong development slice")
    result = {(h,m):data[E][h] if m==E else table[h][m] for h,m in jobs(ids)}
    return {h:info[h]["input"] for h in ids},result


def settings():
    config = json.loads((old.ARCHIVE/"config.json").read_text())
    return dict(commit=frozen.COMMIT,solver_sha256=frozen.SOURCE,workers=8,
                timeout_ms=base.LIMIT_MS,address_space=base.LIMIT_AS,
                dev_sha256=chc26.PARTITIONS["dev"],z3_sha256=config["z3_sha256"],
                golem_sha256=config["golem_sha256"],order="rotate-by-input",
                source_sha256=base.sha(ref.run.ARCHIVE/"runs.csv"),
                external_sha256=base.sha(old.ARCHIVE/"results.csv"))


def index(ids,records):
    if [(r["sha256"],r["method"]) for r in records] != list(jobs(ids)):
        raise ValueError("missing, duplicated or reordered input")
    for r in records:
        if r["status"] not in ("VIOLATED","TIMEOUT") or not 0<r["elapsed_ms"]<=base.LIMIT_MS:
            raise ValueError("unexpected verdict or timing")
        if r["status"]=="TIMEOUT":
            if r["elapsed_ms"]!=base.LIMIT_MS or r.get("certificate"):
                raise ValueError("invalid timeout")
        elif r["method"]==E:
            if json.loads(r["certificate"])["depth"]<0:
                raise ValueError("invalid depth")
        elif r["evidence"]!=("golem-validated" if r["method"]=="golem" else "native-answer"):
            raise ValueError("missing external evidence")
    return {(r["sha256"],r["method"]):r for r in records}


def selected(names):
    return {h for h,name in names.items() if name.endswith(
        ("/025-horn_000.smt2","/Gas_000.smt2","/FIREFLY_4_e3_3511_e1_2375_000.smt2"))}


def run(folder,names,source):
    from loopinv import golem
    folder.mkdir(exist_ok=True,parents=True)
    inputs = {h:raw for h,raw in chc26.load_dev() if h in names}
    if inputs.keys()!=names.keys():
        raise ValueError("wrong cohort")
    with pinned.package(commit=frozen.COMMIT,source_sha256=frozen.SOURCE) as package:
        if source:
            with (folder/"raw.jsonl").open("xb") as out:
                out.write(source.read_bytes())
        else:
            z3bin = Path(sys.executable).parent/"z3"
            gbin = (base.ROOT/golem.BINARY).resolve()
            cfg = settings()
            if base.sha(z3bin)!=cfg["z3_sha256"] or base.sha(gbin)!=cfg["golem_sha256"]:
                raise ValueError("changed external binary")

            def measure(job):
                h,m = job
                if m==E:
                    return bench.evaluate((h,inputs[h]),method=m,package=package)
                return base.evaluate((h,inputs[h],m),package=package,z3_bin=z3bin,golem_bin=gbin)

            with ThreadPoolExecutor(8) as pool,(folder/"raw.jsonl").open("x") as f:
                for record in pool.map(measure,jobs(names)):
                    print(json.dumps(record),file=f,flush=True)
        probes = {}
        for h in sorted(selected(names)):
            cmd = ["prlimit","--core=0",f"--as={base.LIMIT_AS}","--",sys.executable,
                   "-I","-B",Path(__file__).resolve(),"--worker",package]
            try:
                r = subprocess.run(cmd,input=inputs[h],timeout=10,capture_output=True,check=True)
                probes[h] = r.stdout.decode().splitlines()
            except subprocess.TimeoutExpired as exc:
                probes[h] = (exc.stdout or b"").decode().splitlines()+["TIMEOUT"]
        (folder/"depth.json").write_text(json.dumps(probes,indent=2)+"\n")


def generated(names,original,paired):
    rows = []
    for h in sorted(names,key=names.get):
        row = dict(sha256=h,input=names[h],label="unsat")
        for prefix,data in (("primary",original),("paired",paired)):
            for m in MODES:
                r = data[h,m]
                row[prefix+"_"+m] = r["status"]
                row[prefix+"_"+m+"_ms"] = r["elapsed_ms"]
                if m==E:
                    row[prefix+"_phase"] = r.get("phase","")
                    row[prefix+"_import_ms"] = r.get("import_ms","")
                    row[prefix+"_depth"] = json.loads(r["certificate"])["depth"] if r["status"]=="VIOLATED" else ""
        rows.append(row)
    text = ["# CHC 开发集错误检出对照","",
            "按输入摘要匹配 805 项中的 265 个 unsat 参考标签。正式结果来自原有主测。"
            "独立复测在 8 个槽上轮换提交三版，每项 10 秒、1 GiB。时间包含进程启动和导入。"
            "Golem 启用 Spacer 引擎与内部核验，Spacer 记录原生判定，E 重放具体路径。","",
            "[逐程序对照](comparison.csv) · [复测原始记录](raw.jsonl) · [独立深度探针](depth.json)","",
            line("批次","方法","检出","超时","共同检出","共同累计秒","中位 ms","1 秒内"),
            line("---","---",*(["---:"]*6))]
    for label,data in (("正式",original),("配对复测",paired)):
        common = sorted(h for h in names if all(data[h,m]["status"]=="VIOLATED" for m in MODES))
        for m in MODES:
            n = sum(data[h,m]["status"]=="VIOLATED" for h in names)
            values = [float(data[h,m]["elapsed_ms"]) for h in common]
            text.append(line(label,m,n,len(names)-n,len(common),f"{sum(values)/1000:.3f}",
                             f"{median(values):.2f}",sum(t<=1000 for t in values)))
    text += ["","后三个时间指标只计算该批三者共同检出的输入。正式计时来自不同运行轮次，复测单列。","",
             line("出现超时的程序","正式 E","Spacer","Golem","复测 E","Spacer","Golem"),
             line(*(["---"]*7))]
    for row in rows:
        flags = [row[k+"_"+m] for k in ("primary","paired") for m in MODES]
        if "TIMEOUT" in flags:
            text.append(line("`"+row["input"]+"`",*flags))
    text += ["","深度探针只观察三个开发输入，时间与主测分开。有限前缀均不可达不足以得出安全结论。"
             "配对复测使用已有的 795 条原始记录，深度日志在归档时另行采集。"]
    return {"comparison.csv":old.csv_text(tuple(rows[0]),rows),"RESULTS.md":"\n".join(text)+"\n",
            "settings.json":json.dumps(settings(),indent=2)+"\n"}


def audit(folder,create=False,source=None,replay=False):
    names,original = primary()
    if create:
        if source and (folder/"raw.jsonl").exists() and (folder/"depth.json").exists():
            if base.sha(source)!=base.sha(folder/"raw.jsonl") or (folder/"SHA256SUMS").exists():
                raise ValueError("choose an empty directory")
        else:
            run(folder,names,source)
    data = index(names,list(map(json.loads,(folder/"raw.jsonl").read_text().splitlines())))
    probes = json.loads((folder/"depth.json").read_text())
    if set(probes)!=selected(names) or any(not log for log in probes.values()):
        raise ValueError("missing depth probe")
    if create or replay:
        ref.replay({},[data[h,E] for h in names],8)
    files = generated(names,original,data)
    for name,body in files.items():
        if create:
            (folder/name).write_text(body,encoding="utf-8")
        elif (folder/name).read_text(encoding="utf-8")!=body:
            raise ValueError("report mismatch")
    digest = "".join(f"{base.sha(folder/n)}  {n}\n" for n in FILES)
    if create:
        (folder/"SHA256SUMS").write_text(digest)
    elif (folder/"SHA256SUMS").read_text()!=digest:
        raise ValueError("changed archive")
    print("Verified 265 development inputs x 3 profiles")


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive",type=Path)
    parser.add_argument("--run",action="store_true")
    parser.add_argument("--import-raw",type=Path)
    parser.add_argument("--replay",action="store_true")
    args = parser.parse_args()
    create = args.run or bool(args.import_raw)
    audit(args.archive or (OUT if create else ARCHIVE),create,args.import_raw,args.replay)
