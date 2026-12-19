"""Reproduce the CHC26 E5 development review with Python 3.11+ and no solver.

Pass the official BenchExec HTML as the sole argument. Only task IDs present in
dev.set are joined. No source programs are loaded and no network is used.
"""
import csv
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path
from statistics import mean, median

ROOT = Path(__file__).resolve().parents[2] / "benchmarks/chc26"
HTML_SHA = "32f1743337af11e71221b90b3c8a7ae7cffddef6584bb7359967c1a1af8b9fe2"
E5 = "incremental-queries"


def table(name):
    with (ROOT / name).open(encoding="utf-8", newline="") as f:
        yield from csv.DictReader(f)


def index(rows, key="sha256"):
    result = {}
    for row in rows:
        h = row[key]
        if h in result:
            raise ValueError(f"duplicate key {h}")
        result[h] = row
    return result


def official(path, tasks, bad):
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != HTML_SHA:
        raise ValueError("unexpected competition snapshot")
    data, _ = json.JSONDecoder().raw_decode(raw.decode().split("const data = ", 1)[1])
    rows = {}
    for r in data["rows"]:
        ident = r["id"][0]
        if ident in tasks:
            if ident in rows:
                raise ValueError("duplicate competition task " + ident)
            rows[ident] = r
    if rows.keys() != tasks.keys() or len(rows) != 805:
        raise ValueError("development task ID mismatch")
    print("Official limits", data["head"]["limit"]["content"][0][0])
    for i, tool in enumerate(data["tools"]):
        name = tool["benchmarkname"]
        results = {}
        for task, r in rows.items():
            h = tasks[task]["sha256"]
            expected = "false" if h in bad else "true"
            if r["id"][1] != expected:
                raise ValueError("reference mismatch " + task)
            item = r["results"][i]
            cat = item["category"]
            if cat == "correct" and item["values"][0]["raw"] != expected:
                raise ValueError("verdict mismatch " + task)
            results[h] = cat
        timing = {}
        for task, r in rows.items():
            h = tasks[task]["sha256"]
            if results[h] == "correct":
                titles = [c["title"] for c in tool["columns"]]
                cols = dict(zip(titles, r["results"][i]["values"], strict=True))
                timing[h] = tuple(float(cols[k]["raw"]) for k in ("cputime", "walltime"))
        yield name, set(timing), Counter(results.values()), timing


def main(html):
    csv.field_size_limit(1 << 24)
    dev = {s.removeprefix("./") for s in (ROOT / "dev.set").read_text().splitlines()}
    tasks = index((r for r in table("inventory.csv") if r["task"] in dev), "task")
    info = index(tasks.values())
    cmp = index(table("queries/comparison.csv"))
    refs = index(table("baseline/references.csv"))
    assert len(dev) == len(info) == 805 and info.keys() == cmp.keys() == refs.keys()
    assert all(r["split"] == "dev" and r["input"] == cmp[h]["input"] for h, r in info.items())
    ids = set(info)
    bad = {h for h in ids if refs[h]["label"] == "unsat"}
    safe = {h for h in ids if refs[h]["label"] in ("sat", "sat_validated")}
    weak = ids - bad - safe
    validated = {h for h in safe if refs[h]["label"] == "sat_validated"}
    assert (len(safe), len(validated), len(bad), len(weak)) == (528, 483, 265, 12)

    labels = {"E5": E5, "E4": "incremental-local", "Spacer": "spacer",
              "Golem": "golem", "ICE-DT": "ice-dt"}
    base = list(table("baseline/results.csv"))
    runs = list(table("queries/runs.csv"))
    solved, ms = {}, {}
    for name, method in labels.items():
        src = runs if name in ("E4", "E5") else base
        rows = index(r for r in src if r["method"] == method)
        assert rows.keys() == ids
        if src is runs:
            assert all(cmp[h][method] == rows[h]["status"] for h in ids)
        proof = {h for h in ids if rows[h]["status"] == "PROVED"}
        bugs = {h for h in ids if rows[h]["status"] == "VIOLATED"}
        assert proof <= safe and bugs <= bad
        done = solved[name] = proof | bugs
        time = ms[name] = {h: float(r["elapsed_ms"]) for h, r in rows.items()}
        families = Counter(cmp[h]["group"] for h in ids)
        family_done = Counter(cmp[h]["group"] for h in done)
        macro = mean(family_done[g]/n for g, n in families.items())
        print(name, "P V solved validated", len(proof), len(bugs), len(done), len(done & validated),
              "within 1/3/5s", [sum(time[h] <= t for h in done) for t in (1000, 3000, 5000)],
              "wall/par2", round(sum(time.values())/1000, 2),
              round(mean(time[h] if h in done else 20000 for h in ids)/1000, 3),
              "macro", len(families), f"{macro:.2%}")

    ours = solved["E5"]
    ext = solved["Spacer"] | solved["Golem"]
    shapes = ("mixed", "multi", "integer")

    def split(items):
        return [sum(cmp[h]["shape"] == s for h in items) for s in shapes]

    def diff(name, other):
        print(name, "P common/other-only/ours-only", len(ours & other & safe),
              len((other-ours) & safe), len((ours-other) & safe),
              "V", len(ours & other & bad), len((other-ours) & bad), len((ours-other) & bad))

    for name in ("Spacer", "Golem", "ICE-DT"):
        diff(name, solved[name])
    diff("S+G", ext)
    common = ours & solved["Spacer"] & solved["Golem"]
    e5 = index(r for r in runs if r["method"] == E5)
    lengths = Counter(len(json.loads(e5[h]["certificate"])["states"])-1 for h in ours & bad)
    print("Bug trace steps", sorted(lengths.items()))
    print("E5 CHC load median ms (common proofs/bugs)",
          [round(median(float(e5[h]["import_ms"]) for h in sub), 2)
           for sub in (common & safe, common & bad)])
    for subset in (common & safe, common & bad, common):
        print("common", len(subset), "cumulative seconds, median ms, <=1s")
        for name in ("E5", "Spacer", "Golem"):
            ts = [ms[name][h] for h in subset]
            print(name, round(sum(ts)/1000, 2), round(median(ts), 2), sum(t <= 1000 for t in ts))

    gap = (ext-ours) & safe
    missing = safe-ours
    print("mixed/multi/integer")
    for label, items in (("safe", safe), ("E5", ours & safe), ("ext-only", gap),
                         ("E5-only", (ours-ext) & safe), ("neither", missing-ext)):
        print(label, len(items), split(items), len({cmp[h]["group"] for h in items}), "groups")
    print("Validated and voted-only, ext-only/E5-only/neither",
          [(len(s & validated), len(s & (safe-validated)))
           for s in (gap, (ours-ext) & safe, missing-ext)])
    print("E5 stages", Counter(cmp[h][E5+"_stage"] for h in sorted(ours)))
    print("Unsolved bugs", [info[h]["input"] for h in sorted(bad-ours)])
    print("Missed proofs by family", Counter(cmp[h]["family"] for h in sorted(missing)).most_common(12))
    hist = index(table("reserve-gap/comparison.csv"))
    print("Overlap with archived M9.7 diagnostics", len(gap & hist.keys()), "of", len(gap))
    for s in shapes:
        hs = {h for h in gap if cmp[h]["shape"] == s}
        print(s, Counter(hist[h]["cause"] if h in hist else "no trace" for h in sorted(hs)),
              "context", Counter(hist[h]["ctx_stop"] for h in sorted(hs) if h in hist))
    unsafe = [hist[h] for h in gap if h in hist and hist[h]["ctx_stop"] == "unsafe abstraction"]
    print("unsafe abstractions", len(unsafe), "bits > 8", sum(int(r["bits"]) > 8 for r in unsafe),
          "ints > 10", sum(int(r["slots"])-int(r["bits"]) > 10 for r in unsafe),
          "bool-only", sum(int(r["slots"]) == int(r["bits"]) for r in unsafe))
    print("Unknown weak references", Counter(refs[h]["label"] for h in sorted(weak)))

    if html is None:
        return
    union = set()
    all_tools = set()
    loat = set()
    print("Official: safe/bad/weak, correct, wrong, missing, safe gains mixed/multi/integer")
    for name, done, cats, timing in official(html, tasks, bad):
        print(name, len(done & safe), len(done & bad), len(done & weak), len(done),
              cats["wrong"], cats["empty"], split(done & missing))
        all_tools |= done
        if name == "loat":
            loat = done
        if name == "golem":
            for h in sorted(bad - ours):
                print(info[h]["input"], "official Golem CPU/wall seconds", timing.get(h))
            print("Golem correct <=10 CPU-s, <=10 wall-s",
                  sum(a <= 10 for a, _ in timing.values()), sum(b <= 10 for _, b in timing.values()))
        if name in ("golem", "spacer", "eldarica", "mucyc", "loat"):
            diff(name, done)
            print("safe validated/voted", len(done & validated), len(done & (safe-validated)))
        if name in ("golem", "spacer", "eldarica", "mucyc"):
            union |= done
    diff("official G+S+E+M", union)
    print("Including LoAT", len(loat & (missing-union)), split(loat & (missing-union)))
    print("Outside all local references and official tools", len(missing-ext-all_tools),
          split(missing-ext-all_tools))
    print("E5 proofs outside all local references and official tools",
          len((ours & safe)-ext-all_tools), split((ours & safe)-ext-all_tools))
    for group, items in (("also covered by local S+G", gap & union),
                         ("additional official", (missing-ext) & union),
                         ("outside four official references", missing-union-ext)):
        print(group, len(items), split(items),
              Counter(cmp[h]["family"] for h in sorted(items)).most_common(6))


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else None)
