"""Verify three sealed sources and regenerate the eight-way paper analysis offline."""
import csv
import gzip
import hashlib
import json
import math
import random
import statistics
from collections import Counter, defaultdict
from itertools import pairwise
from pathlib import Path

if __package__:
    from . import external_records
else:
    import external_records

if not __debug__:
    raise RuntimeError("Run without -O so that all archive checks are enabled.")

HERE = Path(__file__).resolve().parent
BASE = HERE.parent / "benchmarks/chc26"
DEV, HOLD = BASE / "formal-dev", BASE / "formal-holdout"
SUP = HERE / "supplement"
MAIN, SPACER, GOLEM, ELD, DT = "context-steady", "spacer", "golem-spacer", "eldarica", "ice-dt"
BMC = "Incremental BMC"
LOAT, PORT, MU = external_records.METHODS
OLD = {MAIN: "LoopInv", SPACER: "Z3 Spacer", GOLEM: "Golem Spacer", ELD: "Eldarica", DT: "ICE-DT"}
NAMES = {MAIN: "LoopInv", SPACER: "Z3 Spacer", GOLEM: "Golem Spacer",
         PORT: "Golem Portfolio", LOAT: "LoAT", MU: "MuCyc", ELD: "Eldarica", DT: "ICE-DT"}
SHORT = {**NAMES, GOLEM: "Golem-S", PORT: "Golem-P"}
VARIANTS = {
    "quadratic-chc": "二次摘要", "sampled-hull": "采样分区摘要", "early-hull": "提前调度摘要",
    "context-flow": "自适应上下文", "context-split": "局部切分", "context-axis": "坐标与阈值精化",
    "context-affine": "稀疏仿射精化", MAIN: "LoopInv",
}
# Policy descriptions follow the frozen profiles, not the outcome of any one run.
# See verify.py, locations.py, context_repair.py and steady.py at m14.5-frozen.
POLICIES = {
    "quadratic-chc": ("从整数状态拟合二次关系", "无采样分区摘要、自适应上下文和冲突精化"),
    "sampled-hull": ("常规搜索后从短路径拟合摘要", "不提前调度，无自适应上下文和冲突精化"),
    "early-hull": ("图压缩后优先试用筛选过的摘要", "无自适应上下文和冲突精化"),
    "context-flow": ("随搜索进展增加上下文与轮数", "不针对冲突切分或补充数值约束"),
    "context-split": ("按控制位或已有差分界切分", "不恢复坐标和阈值，不学习稀疏方向"),
    "context-axis": ("补回遗漏的坐标与阈值", "不从冲突合成稀疏仿射方向"),
    "context-affine": ("从冲突中选择稀疏仿射方向", "未利用更新步长，沿用原精化顺序和预算"),
    MAIN: ("按步长补充方向，可优先切分", "参照配置，按程序结构分配搜索时间"),
}
assert POLICIES.keys() == VARIANTS.keys()
EXTRA = [m for m in VARIANTS if m != MAIN] + [BMC]
ARCHIVED = [*VARIANTS, BMC, SPACER, GOLEM, ELD, DT]
ORDER = [*VARIANTS, BMC, *list(NAMES)[1:]]
tex = []


def digest(blob):
    return hashlib.sha256(blob).hexdigest()


def read(folder, name):
    path = folder / (name + ".csv")
    if folder in (DEV, HOLD, SUP):
        hashes = dict(line.split("  ", 1)[::-1] for line in (folder / "SHA256SUMS").read_text().splitlines())
        if digest(path.read_bytes()) != hashes[path.name]:
            raise ValueError(f"Archive mismatch: {path}")
    with path.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def write(name, rows):
    with (HERE / name).open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def supplemental(ids):
    """Check the sealed files and compare each exported field with the journal."""
    for line in (SUP / "SHA256SUMS").read_text().splitlines():
        expected, name = line.split("  ", 1)
        assert digest((SUP / name).read_bytes()) == expected, name
    review = json.loads((SUP / "review.json").read_text())
    state = json.loads((SUP / "state.json").read_text())
    cfg = json.loads((SUP / "config.json").read_text())
    assert state["phase"] == "SEALED" and state["count"] == review["count"] == len(ids)*len(EXTRA)
    assert cfg["methods"] == review["methods"] == EXTRA and cfg["kind"] == "post-evaluation-ablation"
    assert cfg["addendum_sha256"] == review["script"] == digest((HERE / "run_ablation.py").read_bytes())
    assert cfg["solver"]["commit"] == review["solver"] == plan["release"]["commit"]
    assert cfg["budget"] == plan["budget"] and cfg["base_driver_commit"] == review["base_driver"]
    assert cfg["partition"] == plan["cohort"]["holdout"]
    assert state["journal"] == review["files"]["journal.jsonl"]
    assert state["config"] == review["files"]["config.json"]
    for name in ("state.json", "config.json", "addendum.csv"):
        assert digest((SUP / name).read_bytes()) == review["files"][name]
    rows = read(SUP, "addendum")
    assert len(rows) == state["count"]
    entries = {(r["sha256"], r["method"]): r for r in rows}
    assert entries.keys() == {(h, m) for h in ids for m in EXTRA}
    rank = {h: i for i, h in enumerate(sorted(ids))}
    raw_digest = hashlib.sha256()
    with gzip.open(SUP / "journal.jsonl.gz", "rb") as journal:
        for line in journal:
            raw_digest.update(line)
            event = json.loads(line)
            if event["op"] != "result":
                continue
            r = event["row"]
            h, m = r["sha256"], r["method"]
            exported = entries.pop((h, m))
            assert all(str(r[k]) == v if v else not r.get(k) for k, v in exported.items())
            assert r["cpu"] == rank[h] % 8 and EXTRA[(rank[h]+r["order"]) % 8] == m
            if r["status"] in ("PROVED", "VIOLATED"):
                assert r.get("certificate") and r["exit_code"] == 0
    assert event["op"] == "seal" and not entries and raw_digest.hexdigest() == state["journal"]
    assert review["replayed"] == sum(r["status"] in ("PROVED", "VIOLATED") for r in rows)
    return rows, review


def macro(key, lines):
    tex.append(r"\newcommand{\%s}{%%" % key + "\n" + "\n".join(lines) + "%\n}")


def row(*values):
    return " & ".join(map(str, values)) + r" \\"


def best(value):
    return r"\textbf{%s}" % value


def pct(n, base):
    return f"{100 * n / base:.2f}"


def rate(n, base):
    return f"{n} ({pct(n, base)})"


# Only the first official run counts. Never include pilots or the stability panel.
plan = json.loads((BASE.parents[1] / "docs/chc26-review/freeze.json").read_text())
assert digest((BASE / "manifest.json").read_bytes()) == plan["cohort"]["manifest_sha256"]
assert digest((BASE / "inventory.csv").read_bytes()) == json.loads(
    (BASE / "manifest.json").read_text())["files"]["inventory.csv"]
dev = {r["method"]: r for r in read(DEV, "scores") if r["scope"] == "all"}
hold = {r["method"]: r for r in read(HOLD, "scores")}
wide, long = read(DEV, "comparison"), read(HOLD, "observations")
assert len(wide) == 805 and len(long) == 1730 and set(hold) == set(OLD) and set(dev) == set(ARCHIVED)
assert not any(r["review"] for r in wide) and not any(r["dispute"] for r in long)
assert sum(int(r["replayed"]) for r in long) == 344
inv = read(BASE, "inventory")
assert len(inv) == 1406
meta = {r["sha256"]: r for r in inv if r["split"] in ("dev", "holdout") and not r["duplicate_of"]}
assert len(meta) == 1151 and len({r["normalized"] for r in meta.values()}) == 1151
labels, runs = {}, {m: {} for m in ORDER}


def record(h, m, status, ms):
    assert h not in runs[m] and 0 < float(ms) <= 10000
    assert status in {"PROVED", "VIOLATED", "UNKNOWN", "TIMEOUT", "UNSUPPORTED", "ERROR", "CONFLICT", "UNRATED"}
    assert status != "PROVED" or (labels[h] in {"sat", "sat_validated"} and m != BMC)
    assert status != "VIOLATED" or (labels[h] == "unsat" and m != DT)
    runs[m][h] = (status, float(ms))


for r in wide + long:
    h = r["sha256"]
    assert meta[h]["input"] == r["input"] and labels.setdefault(h, r["label"]) == r["label"]
for r in wide:
    assert meta[r["sha256"]]["split"] == "dev"
    for method in ARCHIVED:
        record(r["sha256"], method, r[method], r[method + "_elapsed_ms"])
for r in long:
    assert meta[r["sha256"]]["split"] == "holdout" and r["method"] in OLD
    record(r["sha256"], r["method"], r["status"], r["elapsed_ms"])
assert sum(map(len, runs.values())) == 12195
additional, review = supplemental({h for h in meta if meta[h]["split"] == "holdout"})
for r in additional:
    record(r["sha256"], r["method"], r["status"], r["elapsed_ms"])
assert sum(map(len, runs.values())) == 14963

extension = external_records.load(HERE / "external")
for r in extension:
    record(r["sha256"], r["method"], r["status"], r["elapsed_ms"])
assert sum(map(len, runs.values())) == 18416
assert Counter(labels.values()) == {"sat_validated": 685, "sat": 58, "unsat": 396,
                                    "placeholder": 9, "expected_true": 3}
proofs, bugs, solved = {}, {}, {}
for m, entries in runs.items():
    assert entries.keys() == meta.keys()
    proofs[m] = {h for h, (s, _) in entries.items() if s == "PROVED"}
    bugs[m] = {h for h, (s, _) in entries.items() if s == "VIOLATED"}
    solved[m] = proofs[m] | bugs[m]
    for split, scores in (("dev", dev), ("holdout", hold)):
        ids = {h for h in entries if meta[h]["split"] == split}
        if m not in scores:
            assert m in external_records.METHODS or (split == "holdout" and m in EXTRA)
            continue
        score = scores[m]
        assert len(ids) == int(score["n"])
        for cases, key in [(proofs[m], "proved"), (bugs[m], "violated"), (solved[m], "solved")]:
            assert len(cases & ids) == int(score[key])
        assert abs(sum(entries[h][1] for h in ids) / 1000 - float(score["wall_s"])) < .01
        assert sum(entries[h][1] <= 1000 for h in solved[m] & ids) == int(score["fast"])


# Verify independent replays for each internal method. Native tools have other evidence.
ledger = {r["method"]: int(r["replayable"]) for r in read(DEV, "evidence") if r["trial"] == "0"}
replayed = sum(ledger.values()) + sum(int(r["replayed"]) for r in long) + review["replayed"]
assert replayed == sum(len(solved[m]) for m in [*VARIANTS, DT, BMC])
assert all(ledger[m] == int(dev[m]["solved"]) for m in [*VARIANTS, DT, BMC])
overall, summary, unique, pair_rows = [], [], [], []
for m, name in NAMES.items():
    a, b, hits = len(proofs[m]), len(bugs[m]), solved[m]
    only = hits - set.union(*(solved[k] for k in NAMES if k != m))
    times = {h: v[1] for h, v in runs[m].items()}
    fast = {h for h in hits if times[h] <= 1000}
    wall = sum(times.values()) / 1000
    med = statistics.median(times.values())
    par = (sum(times[h] for h in hits) / 1000 + (len(meta) - len(hits)) * 20) / len(meta)
    validated = sum(labels[h] == "sat_validated" for h in proofs[m])
    shared = hits & solved[MAIN]
    ratio = sum(runs[MAIN][h][1] for h in shared) / sum(times[h] for h in shared)
    overall.append(dict(id=m, method=name, n=len(meta), proofs=a, proof_pct=pct(a, 743),
                        bugs=b if m != DT else "", bug_pct=pct(b, 396) if m != DT else "",
                        solved=len(hits), solved_pct=pct(len(hits), len(meta)), unsolved=len(meta)-len(hits),
                        unique_proofs=len(only & proofs[m]), unique_bugs=len(only & bugs[m]),
                        unique_total=len(only),
                        unique_validated=sum(labels[h] == 'sat_validated' for h in only),
                        unique_voted=sum(labels[h] == 'sat' for h in only),
                        validated_proofs=validated, vote_proofs=a-validated,
                        fast_proofs=len(fast & proofs[m]), fast_bugs=len(fast & bugs[m]),
                        fast_total=len(fast), late_proofs=sum(times[h] > 5000 for h in proofs[m]),
                        late_bugs=sum(times[h] > 5000 for h in bugs[m]),
                        wall_s=f"{wall:.2f}", median_ms=f"{med:.1f}", par2_s=f"{par:.3f}"))
    unique.append(row(SHORT[m], validated, a-validated, len(only & proofs[m]),
                      len(only & bugs[m]) if m != DT else "---", len(only)))
    if m not in (MAIN, DT):
        pair_rows.append(row(SHORT[m], len(shared), len(solved[MAIN]-hits), len(hits-solved[MAIN]),
                             len(meta)-len(hits | solved[MAIN]), f"{ratio:.2f}"))

# Determine extrema from the measured columns. Only measured directions compete.
def show(r, key, field=None):
    if r[key] == "":
        return "---"
    opt = min if key in ("wall_s", "par2_s") else max
    winner = opt(float(q[key]) for q in overall if q[key] != "")
    value = str(r[key]) if field is None else f"{r[key]} ({r[field]})"
    return best(value) if float(r[key]) == winner else value


for r in overall:
    summary.append(row(r["method"], show(r, "proofs", "proof_pct"), show(r, "bugs", "bug_pct"),
                       show(r, "solved", "solved_pct"), show(r, "unique_total"), show(r, "fast_total"),
                       show(r, "wall_s"), show(r, "par2_s")))
assert len(set.union(*(solved[m] for m in OLD))) == 1081
macro("TotalRows", summary)
macro("LabelRows", unique)
macro("PairRows", pair_rows)


def structure(h):
    r = meta[h]
    if int(r["relations"]) != 1:
        return "多关系"
    return "单关系布尔混合" if int(r["bool_state"]) else "单关系纯整数"


strata = {s: {h for h in meta if structure(h) == s} for s in ("单关系纯整数", "单关系布尔混合", "多关系")}
macro("ShapeRows", [row(SHORT[m], *(len(solved[m] & ids) for ids in strata.values())) for m in NAMES])
write("structure.csv", [dict(method=m, shape=s, n=len(ids), proof=len(proofs[m]&ids), bugs=len(bugs[m]&ids),
                            solved=len(solved[m]&ids), safe=sum(labels[h] in ("sat", "sat_validated") for h in ids),
                            unsafe=sum(labels[h]=="unsat" for h in ids))
                        for m in NAMES for s, ids in strata.items()])

# Two panels repeat the identical LoopInv curve for a direct comparison.
def curves(series):
    paths = []
    for m, style in series:
        times = sorted(runs[m][h][1] for h in solved[m])
        assert 1 <= min(times) and max(times) <= 10000
        start = "(0,0)"
        for i, ms in enumerate(times, 1):
            if (i-1) % 100 == 0:
                paths.append(r"\draw[%s] %s" % (style, start))
            start = "(%.4f,%.4f)" % (math.log10(ms)*17.5, i*.042)
            paths.append(" -| " + start)
            if i == len(times):
                paths.append(" -- (70,%.4f);" % (i*.042))
            elif i % 100 == 0:
                paths[-1] += ";"
    return paths


macro("EngineCurves", curves([(GOLEM, "golemline"), (PORT, "eldline"), (SPACER, "spacerline"),
                               (MAIN, "mainline")]))
macro("SolverCurves", curves([(DT, "dtline"), (ELD, "golemline"), (MU, "eldline"),
                               (LOAT, "spacerline"), (MAIN, "mainline")]))

# Paired sensitivity to family composition, on the complete comparison population.
group_ids = defaultdict(set)
for h, r in meta.items():
    group_ids[r["group"]].add(h)
assert len(group_ids) == 231


def group_interval(other):
    units = [(len(solved[MAIN] & ids) - len(solved[other] & ids), len(ids))
             for _, ids in sorted(group_ids.items())]
    rng = random.Random(145)
    draws = []
    for _ in range(10_000):
        numerator, denominator = zip(*rng.choices(units, k=len(units)))
        draws.append(100 * sum(numerator) / sum(denominator))
    bounds = statistics.quantiles(draws, n=40, method="inclusive")
    return dict(method=other, groups=len(units), seed=145, draws=10000,
                win=sum(x > 0 for x, _ in units), tie=sum(x == 0 for x, _ in units),
                loss=sum(x < 0 for x, _ in units),
                diff_pp=round(100 * (len(solved[MAIN]) - len(solved[other])) / len(meta), 5),
                low_pp=round(bounds[0], 5), high_pp=round(bounds[-1], 5))


intervals = [group_interval(m) for m in (SPACER, GOLEM, ELD, PORT, LOAT, MU, DT)]
for label, r in zip(("SpacerCI", "GolemCI", "EldCI", "PortCI", "LoatCI", "MuCI", "DtCI"), intervals):
    macro(label, [f'[{r["low_pp"]:.2f}, {r["high_pp"]:.2f}]'])

def clock_programs():
    """Recompute warning boundaries and identify the inputs in flight."""
    affected, events, active = set(), [], {}
    count = 0
    previous = None
    path = HERE / "external"
    with gzip.open(path/"journal.jsonl.gz", "rb") as stream:
        for event in map(json.loads, stream):
            now, op = event["clock"], event["op"]
            if op not in ("start", "resume"):
                delta = (now[1] - previous[1]) - (now[0] - previous[0])
                if abs(delta) >= 500_000_000:
                    events.append([count, "realtime-step", delta/1e6])
                    affected.update(h for h, _ in active.values())
            if op == "launch":
                active[event["cpu"]] = event["job"][0], now
            if op == "result":
                h, start = active.pop(event["row"]["cpu"])
                delta = (now[0]-start[0]) - (now[3]-start[3])
                if abs(delta) >= 250_000_000:
                    events.append([count, "monotonic-slew", delta/1e6])
                    affected.add(h)
                count += 1
            previous = now
    assert events == json.loads((path/"state.json").read_text())["warnings"]
    return affected


affected = clock_programs()

# Apply the pre-existing clock-audit mask to all 16 configurations, only as a sensitivity check.
excluded = {r["sha256"] for r in read(DEV, "timers")}
ranked = sorted(r["sha256"] for r in wide)
for band in read(DEV, "clock"):
    excluded.update(ranked[int(band["start_rank"])-1:int(band["end_rank"])])
assert len(excluded) == 61 and excluded <= set(ranked)
for r in read(DEV, "sensitivity"):
    if r["scope"] == "omit_window_and_skewed":
        assert len((solved[r["method"]] & set(ranked)) - excluded) == int(r["solved"])


def seconds(m, ids):
    return math.fsum(runs[m][h][1] for h in ids) / 1000


def compare(a, b):
    joint = solved[a] & solved[b]
    inc, dec = (solved[b] - solved[a]), (solved[a] - solved[b])
    assert len(inc) - len(dec) == len(solved[b])-len(solved[a])
    return dict(before=a, after=b, common=len(joint), neither=len(meta)-(len(joint)+len(inc)+len(dec)),
                proof_gain=len(inc & proofs[b]), proof_loss=len(dec & proofs[a]),
                bug_gain=len(inc & bugs[b]), bug_loss=len(dec & bugs[a]),
                solved_delta=len(inc)-len(dec),
                time_before_s=round(seconds(a, joint), 5), time_after_s=round(seconds(b, joint), 5),
                time_delta_s=round(seconds(b, joint) - seconds(a, joint), 5),
                wall_delta_s=round(seconds(b, meta) - seconds(a, meta), 5),
                filtered_delta=len(inc-excluded)-len(dec-excluded),
                gained_groups=len({meta[h]["group"] for h in inc}),
                lost_groups=len({meta[h]["group"] for h in dec}))


links = list(dict.fromkeys([*pairwise(VARIANTS), (GOLEM, PORT), *((m, MAIN) for m in ORDER if m != MAIN)]))
paired = {(a, b):compare(a, b) for a, b in links}
scores = {}
for m in ORDER:
    status = Counter(s for s, _ in runs[m].values())
    hits = solved[m]
    par = (seconds(m, hits) + (len(meta) - len(hits)) * 20) / len(meta)
    group_mean = statistics.mean(len(hits & ids) / len(ids) for ids in group_ids.values())
    scores[m] = dict(method=m, n=len(meta), proved=len(proofs[m]), violated=len(bugs[m]),
                     solved=len(hits), pct=pct(len(hits), len(meta)), group_pct=f"{100 * group_mean:.2f}",
                     unsolved=len(meta) - len(hits), timeout=status["TIMEOUT"], unknown=status["UNKNOWN"],
                     failures=status["ERROR"], unsupported=status["UNSUPPORTED"],
                     conflict=status["CONFLICT"], unrated=status["UNRATED"],
                     fast=sum(runs[m][h][1] <= 1000 for h in hits),
                     wall_s=f"{seconds(m, meta):.2f}", par2_s=f"{par:.3f}",
                     after_mask=len(hits-excluded), masked_n=len(meta)-len(excluded))

steps, changes, variants = [], [], []
for prev, m in links:
    for h in sorted(solved[prev] ^ solved[m]):
        changes.append(dict(before=prev, after=m, sha256=h, input=meta[h]["input"],
                            family=meta[h]["family"], shape=structure(h),
                            old=runs[prev][h][0], new=runs[m][h][0],
                            before_ms=runs[prev][h][1], after_ms=runs[m][h][1],
                            clock_mask=int(h in excluded)))
prev = None
for m, name in VARIANTS.items():
    r = scores[m]
    policy, difference = POLICIES[m]
    final_only, other_only = len(solved[MAIN] - solved[m]), len(solved[m] - solved[MAIN])
    net = final_only - other_only
    variants.append(dict(method=m, name=name, policy=policy, difference=difference,
                         final_only=final_only, variant_only=other_only, net_final=net))
    p = paired[prev, m] if prev else None
    proofs_changed = f'{p["proof_gain"]}/{p["proof_loss"]}' if p else "---"
    errors_changed = f'{p["bug_gain"]}/{p["bug_loss"]}' if p else "---"
    delta = f'$ {p["time_delta_s"]:+.2f} $' if p else "---"
    steps.append(row(best(name) if m == MAIN else name, r["proved"], r["violated"], r["solved"],
                     r["pct"], proofs_changed, errors_changed, delta, r["par2_s"]))
    prev = m
macro("AblationRows", steps)
joint_mask = excluded | affected
macro("GroupRows", [row(SHORT[m], scores[m]["pct"], scores[m]["group_pct"], len(solved[m]-joint_mask),
                         pct(len(solved[m]-joint_mask), len(meta)-len(joint_mask))) for m in NAMES])
write("sensitivity.csv", [
    dict(method=m, scope=scope, n=len(meta)-len(drop), solved=len(solved[m]-drop),
         proofs=len(proofs[m]-drop), bugs=len(bugs[m]-drop),
         pct=pct(len(solved[m]-drop), len(meta)-len(drop)))
    for scope, drop in (("previous", excluded), ("extension", affected), ("both", joint_mask))
    for m in NAMES])

# Show families selected by sample count, independent of any outcome.
families = []
largest = sorted(Counter(r["family"] for r in meta.values()).items(), key=lambda item: (-item[1], item[0]))[:5]
for family, size in largest:
    ids = {h for h, r in meta.items() if r["family"] == family}
    safe = sum(labels[h] in ("sat", "sat_validated") for h in ids)
    errors = sum(labels[h] == "unsat" for h in ids)
    weak = sum(labels[h] in {"placeholder", "expected_true"} for h in ids)
    assert safe + errors + weak == size
    entries = [family.split("/")[-1], f"{safe}/{errors}/{weak}"]
    entries += [f"{len(proofs[m] & ids)}/{len(bugs[m] & ids)}" for m in (MAIN, LOAT, PORT, MU)]
    families.append(row(*entries))
macro("FamilyRows", families)
macro("ArchiveRows", [
    row(SHORT.get(m, m), r["proved"] if m != BMC else "---", r["violated"] if m != DT else "---",
        r["solved"], r["fast"], f'{float(r["wall_s"]):.1f}')
    for m, r in scores.items()
])
macro("ReplayCount", [f"{replayed:,}".replace(",", r"\,")])
macro("BmcCount", [str(len(bugs[BMC]))])
macro("BmcCommon", [str(len(bugs[MAIN] & bugs[BMC]))])
macro("BmcMainOnly", [str(len(bugs[MAIN] - bugs[BMC]))])
macro("BmcOtherOnly", [str(len(bugs[BMC] - bugs[MAIN]))])

# Match independently replayed counterexamples back to the relevant error cases.
# For a case whose outcome changes, expose all eight runs, including the
# unchanged ones. The recorded stage identifies the last successful search
# only. It cannot establish a causal effect of a particular feature.
def ablation_cases():
    adjacent = set(pairwise(VARIANTS))
    ids = {r["sha256"] for r in changes if (r["before"], r["after"]) in adjacent}
    details = {(r["sha256"], m): (r[m+"_phase"], r[m+"_reason"])
               for r in wide if r["sha256"] in ids for m in VARIANTS}
    for r in additional:
        if r["sha256"] in ids and r["method"] in VARIANTS:
            details[r["sha256"], r["method"]] = r["phase"], r["reason"]
    for event in checked_journal():
        if event["op"] != "result":
            continue
        r = event["row"]
        if r["method"] == MAIN and r["sha256"] in ids:
            key = r["sha256"], MAIN
            assert key not in details and runs[MAIN][key[0]][0] == r["status"]
            details[key] = r.get("phase") or "", r.get("reason") or ""
    cases = []
    for h in sorted(ids):
        for m in VARIANTS:
            status, elapsed = runs[m][h]
            phase, reason = details[h, m]
            cases.append(dict(sha256=h, input=meta[h]["input"], method=m, status=status,
                              elapsed_ms=elapsed, phase=phase, reason=reason,
                              clock_mask=int(h in excluded)))
    return cases


def checked_journal():
    path = HOLD/"journal.jsonl"
    checksum = dict(line.split("  ", 1)[::-1] for line in (HOLD/"SHA256SUMS").read_text().splitlines())
    blob = path.read_bytes()
    assert digest(blob) == checksum[path.name]
    return map(json.loads, blob.splitlines())


def error_comparison():
    fields = {r["sha256"]:r for r in read(DEV, "cases")}
    with gzip.open(SUP/"journal.jsonl.gz", "rb") as stream:
        for events, m, key in ((checked_journal(), MAIN, "main"), (map(json.loads, stream), BMC, "bmc")):
            for event in events:
                if event["op"] != "result":
                    continue
                r = event["row"]
                h = r["sha256"]
                if r["method"] != m or labels[h] != "unsat":
                    continue
                case = fields.setdefault(h, {})
                assert key not in case and r["status"] == runs[m][h][0]
                case[key] = r["status"]
                case[key+"_reason"] = r["reason"]
                case[key+"_phase"] = r.get("phase", "standalone" if m == BMC else "")
                if r["status"] == "VIOLATED":
                    cert = json.loads(r["certificate"])
                    depth = cert["depth"]
                    assert type(depth) is int and depth >= 0
                    assert "states" not in cert or len(cert["states"]) == depth + 1
                    case[key+"_depth"] = depth
    assert set(fields) == {h for h in meta if labels[h] == "unsat"}
    cases = []
    for h, record in sorted(fields.items()):
        case = dict(sha256=h, input=meta[h]["input"], family=meta[h]["family"])
        for m, key in ((MAIN, "main"), (BMC, "bmc")):
            status, elapsed = runs[m][h]
            assert record[key] == status
            case[key] = status
            case[key+"_ms"] = elapsed
            for column in ("_depth", "_phase", "_reason"):
                case[key+column] = record.get(key+column, "")
            assert (str(case[key+"_depth"]) != "") == (status == "VIOLATED")
        cases.append(case)
    return cases



# Only the eight main configurations participate in these unions.
def union(methods):
    return set().union(*(solved[m] for m in methods))


old_union, all_union = union(OLD), union(NAMES)
old_solo = solved[MAIN] - union(set(OLD)-{MAIN})
unrated = {h for h in meta if labels[h] in ("expected_true", "placeholder")}
assert len(old_solo) == 31 and len(old_union) == 1081 and not all_union & unrated
contributions, coverage, costs, cuts, families_long = [], [], [], [], []
for h in sorted(meta):
    winners = [m for m in NAMES if h in solved[m]]
    unique_method = winners[0] if len(winners) == 1 else ""
    case = dict(sha256=h, input=meta[h]["input"], label=labels[h], shape=structure(h),
                family=meta[h]["family"], group=meta[h]["group"], solved_by=len(winners),
                unique=unique_method, loopinv_only_before=int(h in old_solo),
                newly_covered=int(h in all_union-old_union), marked=int(h in excluded), extension_clock=int(h in affected))
    for m in NAMES:
        case[m], case[m+"_ms"] = runs[m][h]
    coverage.append(case)

for m in (*external_records.METHODS, "combined"):
    ids = union(external_records.METHODS) if m == "combined" else solved[m]
    new = ids - old_union
    previous = old_solo & ids
    lost = new if m == "combined" else new - union(set(external_records.METHODS)-{m})
    contributions.append(dict(method=m, old_solo_covered=len(previous),
                              old_solo_proofs=len(previous & proofs[MAIN]),
                              old_solo_bugs=len(previous & bugs[MAIN]), new=len(new),
                              new_proofs=sum(labels[h] != "unsat" for h in new),
                              new_bugs=sum(labels[h] == "unsat" for h in new),
                              exclusive=len(lost)))
assert len(all_union) == 1081 + contributions[-1]["new"]

# Fixed observation cutoffs on unmodified wall times, without re-running a shorter search.
def median_ms(m, ids):
    return f"{statistics.median(runs[m][h][1] for h in ids):.3f}" if ids else ""


def ratio(m, ids):
    return f"{seconds(MAIN, ids)/seconds(m, ids):.4f}" if ids else ""


idle = {r["sha256"] for r in extension if float(r["raw_ms"])-float(r["cpu_ms"]) >= 1000}
for m in NAMES:
    hits = solved[m]
    common = hits & solved[MAIN]
    for sec in (1, 2, 5, 10):
        timely = {h for h in hits if runs[m][h][1] <= 1000*sec}
        cuts.append(dict(method=m, seconds=sec, solved=len(timely), proof=len(timely & proofs[m]),
                         bug=len(timely & bugs[m])))
    med = median_ms(m, hits)
    costs.append(dict(method=m, median_solved_ms=med, common=len(common),
                      common_median_ms=median_ms(m, common), main_median_ms=median_ms(MAIN, common),
                      main_quicker=sum(runs[MAIN][h][1] < runs[m][h][1] for h in common),
                      ratio_all=ratio(m, common), ratio_proof=ratio(m, common & proofs[m]),
                      ratio_bug=ratio(m, common & bugs[m]), masked=len(hits - (excluded | idle)),
                      masked_n=len(meta) - len(excluded | idle)))
    for f in sorted({r["family"] for r in meta.values()}):
        ids = {h for h, r in meta.items() if r["family"] == f}
        families_long.append(dict(method=m, family=f, n=len(ids), proof=len(proofs[m] & ids),
                                  bugs=len(bugs[m] & ids), solved=len(hits & ids),
                                  unique=len((hits & ids)-union(set(NAMES)-{m}))))
macro("TimingRows", [
    row(SHORT[m], *(r["solved"] for r in cuts if r["method"] == m),
        f"{float(c['median_solved_ms']):.1f}")
    for m, c in zip(NAMES, costs, strict=True)])
macro("CoverageRows", [row(SHORT.get(r["method"], "三者并集"), r["old_solo_covered"], r["new_proofs"],
                          r["new_bugs"], r["new"]) for r in contributions])
health = []
for m in external_records.METHODS:
    rows = [r for r in extension if r["method"] == m]
    failed = [r for r in rows if r["status"] == "ERROR"]
    allocation = sum("Object allocation failed" in r["diagnostic"] for r in failed)
    memory = sum("out of memory" in r["diagnostic"] for r in failed)
    rejected = sum("validation failed" in r["reason"] for r in failed)
    health.append(dict(method=m, n=len(rows), total_wall_s=scores[m]["wall_s"],
                       cpu_s=round(math.fsum(float(r["cpu_ms"]) for r in rows) / 1000, 2),
                       peak_mib=round(max(int(r["peak_kib"]) for r in rows) / 1024, 2),
                       oom_kills=sum(int(r["oom_kills"]) for r in rows),
                       idle_gaps=sum(float(r["raw_ms"])-float(r["cpu_ms"]) >= 1000 for r in rows),
                       raw_overrun_ms=round(max(0, max(float(r["raw_ms"]) for r in rows)-10000), 3),
                       errors=len(failed), allocation=allocation, validation_failed=rejected,
                       out_of_memory=memory, other_errors=len(failed)-allocation-rejected-memory))
slots = []
for cpu in range(8):
    rows = [r for r in extension if int(r["cpu"]) == cpu]
    raw = math.fsum(float(r["raw_ms"]) for r in rows)
    busy = math.fsum(float(r["cpu_ms"]) for r in rows)
    slots.append(dict(cpu=cpu, observations=len(rows), wall_s=round(raw/1000, 3),
                      cpu_s=round(busy/1000, 3), busy_pct=round(100*busy/raw, 2),
                      polling_gaps=sum(float(r["raw_ms"])-float(r["cpu_ms"]) >= 1000 for r in rows)))
write("slots.csv", slots)
write("health.csv", health)
write("coverage.csv", coverage)
write("costs.csv", costs)
write("cutoffs.csv", cuts)
write("contributors.csv", contributions)
write("families.csv", families_long)

write("ablation_cases.csv", ablation_cases())
write("errors.csv", error_comparison())
write("overall.csv", overall)
write("scores.csv", list(scores.values()))
write("variants.csv", variants)
write("pairs.csv", list(paired.values()))
write("changes.csv", changes)
write("intervals.csv", intervals)
(HERE / "data.tex").write_text("% Generated by make_data.py. Do not edit.\n" + "\n".join(tex) + "\n",
                               encoding="utf-8", newline="\n")
print("Checked 1151 programs, 18416 observations, and", replayed, "replayed decisions.")
