"""Archive and independently check the three frozen external runs. Standard library only."""
from collections import Counter, deque
import argparse
import csv
import gzip
import hashlib
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
METHODS = ("loat", "golem-portfolio", "mucyc")
FIELDS = ("sha256", "method", "cpu", "order", "raw_status", "status", "elapsed_ms", "raw_ms",
          "cpu_ms", "peak_kib", "oom_kills", "exit_code", "reason", "diagnostic", "evidence", "winner")
FILES = ("config.json", "state.json", "journal.jsonl.gz", "observations.csv")
LOADER = HERE / "extra_baselines.py"


def check(condition, message):
    if not condition:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def scored(status, label):
    if status not in ("PROVED", "VIOLATED"):
        return status
    if label in ("placeholder", "expected_true"):
        return "UNRATED"
    expected = {"sat": "PROVED", "sat_validated": "PROVED", "unsat": "VIOLATED"}[label]
    return status if status == expected else "CONFLICT"


def baseline():
    root = HERE.parent / "benchmarks/chc26"
    labels, slots = {}, {}
    for path in (root / "formal-dev/comparison.csv", root / "formal-holdout/observations.csv"):
        expected = dict(line.split("  ", 1)[::-1] for line in (path.parent/"SHA256SUMS").read_text().splitlines())
        check(digest(path.read_bytes()) == expected[path.name], "old observations changed")
        with path.open(encoding="utf-8", newline="") as f:
            for r in csv.DictReader(f):
                h, slot = r["sha256"], int(r["cpu"])
                check(slot in range(8) and slots.setdefault(h, slot) == slot, "inconsistent original CPU")
                check(labels.setdefault(h, r["label"]) == r["label"], "inconsistent reference")
    check(len(labels) == 1151, "missing programs")
    return slots, labels


def verify_commands(cfg):
    # tools.golem records the original freeze. commands records what we launched.
    check(cfg["tools"]["golem"]["sha256"] ==
          "594b6df14e92a47f342b6aede9d0e38bad2b32de207fb0d520f70195a7665d24",
          "Golem executable changed")
    expected = {
        "golem-portfolio": ["golem", "-l", "QF_LIA", "--engine",
                            "imc,pdkind,spacer,split-tpa", "--validate", "input.smt2"],
        "loat": ["loat.sh", "lia_lin", "input.smt2"],
        "mucyc": ["coar.sh", "-c", "mucyc_chc_comp_returnF_mbp0_indNF.json",
                  "-p", "pcsp", "input.smt2"],
    }
    for m, tail in expected.items():
        args = cfg["commands"][m]
        check(args[:4] == ["prlimit", "--core=0", "--as=1073741824", "--"] and
              [Path(s).name for s in args[4:]] == tail, "unrecognized command for " + m)
    check(cfg["archives"] == {
        "loat-release.zip": "dfa691e615e5c33a95878bc3e395e21ffc351a2c7f28657f5d312b9639d70b24",
        "mucyc.zip": "f222eda1a788a8c4554c50bdd386f29d01fe0522e97c07e5278fed4972483577",
    }, "unrecognized release")


def verify_decision(r):
    if r["status"] not in ("PROVED", "VIOLATED"):
        return
    check(r["exit_code"] == 0 and not r["oom_kills"], "abnormal exit")
    lines = [s.strip() for s in r["output"].splitlines() if s.strip()]
    answer = "sat" if r["status"] == "PROVED" else "unsat"
    if r["method"] == "golem-portfolio":
        check(lines == [answer, "Internal witness validation successful!"] and
              r["evidence"] == "golem-validated", "missing Golem validation")
    elif r["method"] == "mucyc":
        check(lines == [answer] and r["evidence"] == "native-answer", "invalid MuCyc answer")
    else:
        check(len(lines) >= 2 and lines[0] == answer and lines[-1] == "solved by " + r["winner"] and
              r["winner"] in ("adcli", "trlfl", "abmci", "kind", "trli", "trlfr") and
              all(re.match(r"^(LoAT|Yices|build mode|build arch|build date|SwInE):", s)
                  for s in lines[1:-1]) and r["evidence"] == "native-answer", "invalid LoAT answer")


def extract(config, state, log, slots, labels):
    check(state["phase"] == "SEALED" and state["count"] == len(labels)*3
          and digest(log) == state["journal"] and digest(config) == state["config"], "unsealed or modified run")
    cfg = json.loads(config)
    check(cfg["kind"] == "external-extension" and cfg["methods"] == list(METHODS)
          and cfg["count"] == len(labels) and cfg["extension_sha256"] == digest(LOADER.read_bytes())
          and cfg["solver"]["commit"] == "a3b65f176905661d0b7afd9f1a46827dd77e4e1c"
          and cfg["base_driver_commit"] == "70c3b860fc8c45f1370b5bc7337c686cf754acc7",
          "wrong solver, driver or adapter")
    check(cfg["budget"] == dict(cpus=list(range(8)), cpus_per_run=1, limit_ms=10000,
                                limit_as=1 << 30, par2_ms=20000) and
          cfg["cgroup"] == dict(memory_max=1 << 30, swap_max=0, oom_group=1), "wrong budget")
    check(cfg["ids"] == digest("".join(h+"\n" for h in sorted(labels)).encode()), "wrong task digest")
    verify_commands(cfg)
    check(cfg["report_idle_gap_ms"] == 1000 and cfg["polling_exception"] == ["loat"],
          "unexpected idle policy")
    queues = {i: deque() for i in range(8)}
    for i, h in enumerate(sorted(labels)):
        for k in range(3):
            queues[slots[h]].append((h, METHODS[(i+k) % 3], k))
    active, outcomes, phase = {}, [], "new"
    for line in log.splitlines():
        event = json.loads(line)
        op = event["op"]
        if op in ("start", "resume"):
            check((phase, op) in (("new", "start"), ("pause", "resume")), "unplanned start")
            phase = "running"
            continue
        check(phase == "running", "event outside batch")
        if op == "launch":
            c = event["cpu"]
            check(c not in active and queues[c] and tuple(event["job"]) == queues[c][0], "invalid CPU schedule")
            active[c] = event["clock"][3]
        elif op == "result":
            r = event["row"]
            c, h = r["cpu"], r["sha256"]
            check(c in active and (h, r["method"], r["order"]) == queues[c].popleft(), "unexpected result")
            ms = (event["clock"][3] - active.pop(c)) / 1e6
            check(0 < ms <= 10250 and round(ms, 3) == r["raw_ms"] and
                  round(min(ms, 10000), 3) == r["elapsed_ms"] and
                  (ms >= 10000) == (r["status"] == "TIMEOUT") == (r["exit_code"] is None) and
                  0 <= r["cpu_ms"] <= ms + 250, "invalid elapsed or CPU time")
            check(r["status"] in ("PROVED", "VIOLATED", "TIMEOUT", "UNKNOWN", "ERROR"), "unknown status")
            check(r["method"] == "loat" or r["raw_ms"] - r["cpu_ms"] < 1000,
                  "unexplained process tree idle time")
            verify_decision(r)
            rec = {k:r.get(k, "") for k in FIELDS}
            rec.update(raw_status=r["status"], status=scored(r["status"], labels[h]))
            outcomes.append({k: "" if v is None else str(v) for k, v in rec.items()})
        elif op in ("pause", "seal"):
            check(not active, "active jobs at checkpoint")
            phase = op
        else:
            check(op == "heartbeat", "unexpected clock record")
    check(phase == "seal" and not any(queues.values()) and len(outcomes) == state["count"], "missing results")
    return sorted(outcomes, key=lambda r:(r["sha256"], r["order"]))


def archive(src, dest):
    slots, labels = baseline()
    config, raw, state = ((src / name).read_bytes() for name in ("config.json", "journal.jsonl", "state.json"))
    cases = extract(config, json.loads(state), raw, slots, labels)
    dest.mkdir(exist_ok=False, parents=True)
    for name, data in zip(FILES[:3], (config, state, gzip.compress(raw, compresslevel=6, mtime=0)), strict=True):
        (dest / name).write_bytes(data)
    with (dest / "observations.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(cases)
    (dest / "SHA256SUMS").write_text("".join(digest((dest / f).read_bytes()) + "  " + f + "\n" for f in FILES))


def load(dest):
    hashes = dict(s.split("  ", 1)[::-1] for s in (dest / "SHA256SUMS").read_text().splitlines())
    for f in FILES:
        check(hashes[f] == digest((dest / f).read_bytes()), "changed external archive: " + f)
    config = (dest / "config.json").read_bytes()
    state = json.loads((dest / "state.json").read_text())
    cases = extract(config, state, gzip.decompress((dest / "journal.jsonl.gz").read_bytes()), *baseline())
    with (dest / "observations.csv").open(newline="", encoding="utf-8") as f:
        check(list(csv.DictReader(f)) == cases, "journal and exported observations differ")
    return cases


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--source", type=Path, help="archive a newly sealed run")
    cli.add_argument("--dest", type=Path, default=HERE / "external")
    args = cli.parse_args()
    if args.source:
        archive(args.source, args.dest)
    cases = load(args.dest)
    print(len(cases), Counter((r["method"], r["status"]) for r in cases))