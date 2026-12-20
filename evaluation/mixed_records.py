"""Read the frozen development probes, including the compressed evidence archive."""
import gzip
import json


def records(folder, name):
    path = folder/(name+".jsonl")
    if path.is_file() and (folder/(name+".jsonl.gz")).exists():
        raise ValueError("duplicate record source")
    with (path.open() if path.is_file() else gzip.open(str(path)+".gz","rt")) as f:
        return list(map(json.loads, f))


def index(rows, keys, key=lambda r:r["sha256"]):
    if sorted(map(key, rows)) != sorted(keys):
        raise ValueError("incomplete, duplicate or unexpected development records")
    return {key(r):r for r in rows}


def cases(folder, info):
    from .mixed_retest import selection
    table = index(records(folder, "domain"), info)
    pending = {h:selection(row["stages"]) for h,row in table.items() if selection(row["stages"])}
    for name in ("longer", "limits"):
        extra = index(records(folder, name), pending)
        for h, r in extra.items():
            if r["mode"] != pending[h]:
                raise ValueError("unexpected follow-up arm")
            table[h]["stages"].append(dict(r, followup=name))
        pending = {h:r["mode"] for h,r in extra.items() if r["stop"] not in ("collision","proved")}
    return table

def extended(folder, info, ext):
    from .mixed_followup import select
    groups = cases(folder, info)
    links = index(records(folder, "bridges"), info)
    tasks = select(folder, info, ext)
    for h, r in index(records(folder, "followup"), tasks).items():
        if r["mode"] != tasks[h]:
            raise ValueError("unexpected extra probe")
        if r["mode"] == "path":
            if r["stop"] == "obstruction" or r.get("through",-1) >= links[h]["full"].get("through",-1):
                links[h]["full"] = r
        else:
            groups[h]["stages"].append(dict(r, followup="extended"))
    return groups, links
