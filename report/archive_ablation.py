"""Copy a reviewed ablation batch into a self-contained, lossless supplement."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
FILES = ("config.json", "state.json", "journal.jsonl", "addendum.csv", "review.json")


def sha(blob):
    return hashlib.sha256(blob).hexdigest()


def archive(source, target):
    contents = {n:(source/n).read_bytes() for n in FILES}
    review = json.loads(contents["review.json"])
    state = json.loads(contents["state.json"])
    if state["phase"] != "SEALED" or state["count"] != review["count"] or review["count"] != 2768:
        raise ValueError("Not a complete, sealed supplemental batch")
    for name in FILES[:-1]:
        if sha(contents[name]) != review["files"][name]:
            raise ValueError(f"Digest mismatch after review: {name}")
    if sha((HERE/"run_ablation.py").read_bytes()) != review["script"]:
        raise ValueError("Runner drift")
    journal = contents.pop("journal.jsonl")
    contents["journal.jsonl.gz"] = gzip.compress(journal, compresslevel=6, mtime=0)
    target.mkdir(parents=True, exist_ok=False)
    for name, data in contents.items():
        (target/name).write_bytes(data)
    checksums = "".join(f"{sha(data)}  {name}\n" for name, data in sorted(contents.items()))
    (target/"SHA256SUMS").write_text(checksums, encoding="ascii", newline="\n")
    print("Archived", review["count"], "runs and", review["replayed"], "checked decisions.")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path)
    cli.add_argument("--destination", type=Path, default=HERE/"supplement")
    args = cli.parse_args()
    archive(args.source, args.destination)
