"""Recheck only sealed journals. No new searches, result selection or budget changes."""
from collections import Counter
import hashlib
import json
from html import escape

from . import batch_clock as clock
from . import formal_metrics as stats, formal_report as report, guarded_journal as journal
from . import chc_report as refs, formal_dev as dev, pinned


def replay(data, raw):
    tasks = []
    for h,block in data.items():
        rows = [r for m,r in block.items() if m not in dev.NATIVE and r["status"] in stats.DECISIONS]
        if rows:
            tasks.append((h,raw[h],rows))
    expected = sum(len(rs) for _,_,rs in tasks)
    with pinned.package(commit=dev.run.COMMIT,source_sha256=dev.run.SOURCE) as pkg:
        results = list(dev.run.blocks(tasks,[[c] for c in journal.CPU],report.replay_job,pkg))
    if len(results)!=len(tasks) or sum(n for n,_ in results)!=expected:
        raise ValueError("incomplete certificate replay")
    return expected


def clock_rows(folder):
    """Offsets are sampled by segment so a drained break never affects the clocks."""
    with (folder/"journal.jsonl").open() as f:
        for line in f:
            e = json.loads(line)
            now = e["clock"]
            if e["op"] in ("start","resume"):
                start = last = now
                tick,awake = e["host"]
                max_gap = 0
                max_offset = 0
                probes = 0
            max_gap = max(max_gap,(now[clock.TIMER]-last[clock.TIMER])/clock.MS)
            last = now
            raw = (now[clock.TIMER]-start[clock.TIMER])/clock.MS
            if "host" in e:
                host = e["host"][0]-tick
                probes += 1
                max_offset = max(max_offset,abs(host-raw))
            if e["op"] in ("pause","seal"):
                yield dict(end=e["op"],host_samples=probes,host_ms=host,
                           awake_ms=e["host"][1]-awake,raw_ms=round(raw,3),
                           mono_ms=round((now[0]-start[0])/clock.MS,3),
                           real_ms=round((now[1]-start[1])/clock.MS,3),
                           max_host_raw_delta_ms=round(max_offset,3),
                           max_event_gap_ms=round(max_gap,3))


def render(kind, count, disputes, scores, warnings):
    title = "五方法开发样本验收（不计入正式成绩）" if kind=="pilot" else "五方法正式评测"
    notes = [f"独立重放通过 {count} 份证书。争议题 {len(disputes)} 道，保守解决数不计争议题，分母保留。",
             f"共 {len(warnings)} 条时钟告警。分段交叉检查见 clocks.csv，逐条偏差见 warnings.csv。",
             "原生外部回答按各工具验证等级保留。ICE-DT 仅在安全参考上比较。",
             "累计墙钟每次最多计 10 秒。原始计时、验证等级和参考类型见 observations.csv。"]
    rows = [["方法","解决","安全命中","错误命中","超时","累计墙钟 (s)","PAR-2 (s)"]]
    for r in scores:
        rows.append([stats.NAMES[r["method"]],f'{r["solved"]}/{r["n"]}',f'{r["proved"]}/{r["safe"]}',
                     "—" if r["method"]=="ice-dt" else f'{r["violated"]}/{r["errors"]}',
                     str(r["timeouts"]),str(r["wall_s"]),str(r["par2_s"])])
    lines = ["| "+" | ".join(line)+" |" for line in rows]
    lines.insert(1,"| --- |"+" ---: |"*(len(rows[0])-1))
    md = "\n\n".join(["# "+title,"\n".join(lines),*notes])+"\n"
    html = ('<!doctype html><html lang="zh"><meta charset="utf-8"><title>'+title+'</title>'
            '<style>body{font:16px system-ui;margin:5%;color:#14324a}table{border-collapse:collapse}'
            'td,th{padding:.6em;border-bottom:1px solid #becbd3;text-align:right}th{background:#dfefed}'
            'td:first-child{text-align:left}</style><h1>'+title+'</h1><table>')
    for i,line in enumerate(rows):
        tag = "td" if i else "th"
        html += "<tr>"+"".join(f"<{tag}>{escape(v)}</{tag}>" for v in line)+"</tr>"
    html += "</table>"+"".join(f"<p>{n}</p>" for n in notes)+"</html>\n"
    return {"RESULTS.md":md,"comparison.html":html}


def tables(kind, info, data, count, warnings):
    disputes = report.conflicts(info,[data])
    ids = sorted(info)
    safe = [h for h in ids if info[h]["label"] in stats.SAFE]
    scores, pairs, intervals, observations = [],[],[],[]
    for m in journal.METHODS:
        scores.append(stats.score(info,data,ids,m,disputes))
        for h in ids:
            r = data[h][m]
            observations.append(dict(sha256=h,**info[h],method=m,status=r["status"],
                evidence=r.get("evidence",""),dispute=disputes.get(h,""),
                replayed=int(m not in dev.NATIVE and r["status"] in stats.DECISIONS),
                **{k:r[k] for k in ("cpu","order","elapsed_ms","raw_ms","cpu_ms","peak_kib")}))
        keys = safe if m=="ice-dt" else ids
        if m!=dev.MAIN and keys:
            pairs.append(stats.pair(info,data,keys,m,dev.MAIN,disputes)[0])
            intervals.append(stats.bootstrap(info,data,m,disputes))
    out = render(kind,count,disputes,scores,warnings)
    out["warnings.csv"] = refs.csv_text(["completed","warning","delta_ms"],
        [dict(completed=n,warning=w,delta_ms=d) for n,w,d in warnings])
    labels = Counter(i["label"] for i in info.values())
    out["labels.csv"] = refs.csv_text(["label","n"],[dict(label=k,n=labels[k]) for k in refs.LABELS])
    for name,rows in (("scores",scores),("paired",pairs),("intervals",intervals),
                      ("observations",observations)):
        out[name+".csv"] = refs.csv_text(list(rows[0]),rows)
    return out


def publish(root, outputs):
    inputs = ("config.json","state.json","journal.jsonl")
    digests = {name:dev.run.base.sha(root/name) for name in inputs}
    digests.update({name:hashlib.sha256(s.encode()).hexdigest() for name,s in outputs.items()})
    outputs = dict(outputs, SHA256SUMS="".join(f"{v}  {k}\n" for k,v in sorted(digests.items())))
    # A second review is strictly read-only. Never replace changed or incomplete exports.
    if any((root/k).exists() for k in outputs):
        for k,s in outputs.items():
            if (root/k).read_bytes()!=s.encode():
                raise ValueError("archive differs: "+k)
        return
    for k,s in outputs.items():
        with (root/k).open("xb") as f:
            f.write(s.encode())


def review(folder, cfg, meta):
    from .guarded_batch import raw_inputs
    audit = journal.restore(folder,cfg,meta)
    count = replay(audit.data,raw_inputs(meta))
    labels = refs.references(meta)
    info = {h:dict(input=r["input"],group=r["group"],label=labels[h]) for h,r in meta.items()}
    outputs = tables(cfg["kind"],info,audit.data,count,audit.warnings)
    segments = list(clock_rows(folder))
    outputs["clocks.csv"] = refs.csv_text(list(segments[0]),segments)
    publish(folder,outputs)
    print(outputs["RESULTS.md"])
