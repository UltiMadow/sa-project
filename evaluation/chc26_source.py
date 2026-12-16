"""Fetch exactly the solver inputs listed by CHC-COMP 2026, without running them."""

from __future__ import annotations

import argparse
import hashlib
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path, PurePosixPath

REVISION = "b4fa7a708e5863bbcdb5de50d692ead3a67cbedc"
URL = "https://github.com/chc-comp/chc-comp26-benchmarks.git"
LIST = "LIA-Lin.set"
SHA256 = "05e73db61e04b228231264765b91cbc043d27ce28e42088af173277b0045f058"
ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "build/chc26/sparse"
ARCHIVE = ROOT / "benchmarks/chc26"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def tasks(data):
    if sha(data) != SHA256:
        raise ValueError("LIA-Lin.set differs from the pinned revision")
    paths = [line.removeprefix("./") for line in data.decode().splitlines()]
    if len(paths) != 1406 or len(set(paths)) != len(paths):
        raise ValueError("incomplete or duplicate task list")
    return paths


def source(task, metadata):
    # The remaining YAML fields, including votes and expected_verdict, are deliberately ignored.
    names = re.findall(r"(?m)^input_files:[ \t]*(.+?)\s*$", metadata.decode())
    if len(names) != 1:
        raise ValueError(f"expected a single input for {task}")
    name = names[0].strip("'\"")
    if not name.endswith(".smt2") or PurePosixPath(name).name != name or "\\" in name:
        raise ValueError(f"invalid source path: {name}")
    return str(PurePosixPath(task).with_name(name))


def git(cache, *args, data=None):
    return subprocess.run(["git", "-C", str(cache), *args], input=data,
                          stdout=subprocess.PIPE, check=True).stdout


def reader(cache, *, download=False, workers=4):
    """Return a bulk reader for a pinned Git tree. Offline by default."""
    if not (cache / ".git").is_dir():
        if not download:
            raise FileNotFoundError("missing benchmark cache, use make chc26-fetch")
        cache.mkdir(parents=True, exist_ok=True)
        git(cache, "init", "-q")
        git(cache, "remote", "add", "origin", URL)
        git(cache, "config", "remote.origin.promisor", "true")
        git(cache, "config", "remote.origin.partialclonefilter", "blob:none")
    present = git(cache, "cat-file", "--batch-all-objects", "--batch-check=%(objectname)", "--unordered")
    if REVISION.encode() not in present.splitlines() and download:
        git(cache, "fetch", "--no-tags", "--filter=blob:none", "--depth=1", "origin", REVISION)
    elif REVISION.encode() not in present.splitlines():
        raise ValueError("missing pinned tree, use make chc26-fetch")
    # Inspect the pinned commit's tree, never trust the cache's worktree or its branch.
    tree = git(cache, "ls-tree", "-rz", REVISION)
    objects = {}
    for line in tree.split(b"\0"):
        if line:
            meta, path = line.split(b"\t", 1)
            if meta.startswith(b"100"):
                objects[path.decode()] = meta.split()[2].decode()

    def get(paths):
        present = set(git(cache, "cat-file", "--batch-all-objects", "--batch-check=%(objectname)",
                          "--unordered").decode().splitlines())
        missing = list(dict.fromkeys(objects[p] for p in paths if objects[p] not in present))
        if missing and not download:
            raise ValueError(f"missing {len(missing)} pinned objects, use make chc26-fetch")

        def fetch(batch):
            # Ask for the exact promised objects without negotiating from local commits.
            for attempt in range(3):
                try:
                    git(cache, "-c", "fetch.negotiationAlgorithm=noop", "fetch", "origin",
                        "--no-tags", "--no-write-fetch-head", "--recurse-submodules=no",
                        "--filter=blob:none", "--stdin",
                        data="".join(h+"\n" for h in batch).encode())
                    return
                except subprocess.CalledProcessError:
                    if attempt == 2:
                        raise

        if missing:
            with ThreadPoolExecutor(workers) as pool:
                size = 100 if paths[0].endswith(".yml") else 35
                list(pool.map(fetch, [missing[i:i+size] for i in range(0, len(missing), size)]))
        for i in range(0, len(paths), 64):
            batch = paths[i:i+64]
            data = git(cache, "cat-file", "--batch", data="".join(objects[p]+"\n" for p in batch).encode())
            pos = 0
            for p in batch:
                end = data.index(b"\n", pos)
                obj, kind, size = data[pos:end].split()
                blob = data[end+1:end+1+int(size)]
                pos = end+2+int(size)
                if (kind != b"blob" or obj.decode() != objects[p]
                        or hashlib.sha1(b"blob "+size+b"\0"+blob).hexdigest() != objects[p]):
                    raise ValueError(f"corrupt git object: {p}")
                yield blob

    return get


def read_inputs(cache, paths):
    return zip(paths, reader(cache)(paths), strict=True)


def files(cache=CACHE, *, download=False, workers=4):
    """Yield task ID, input path and verified bytes for static inspection."""
    get = reader(cache, download=download, workers=workers)
    manifest = tasks(next(get([LIST])))
    paths = [source(t, data) for t, data in zip(manifest, get(manifest), strict=True)]
    yield from zip(manifest, paths, get(paths), strict=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, default=CACHE)
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    print("Verified LIA-Lin inputs:", sum(1 for _ in files(args.cache, download=True, workers=args.workers)))
