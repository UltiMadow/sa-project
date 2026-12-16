"""Load the exact frozen package without checking out or changing the worktree."""

import hashlib
import io
import subprocess
import tarfile
import tempfile
from contextlib import contextmanager
from pathlib import Path

COMMIT = "154acbc1c3f061f353bbf397bea3af8a0bde287b"
SOURCE_SHA256 = "d2be1c5b921d56965a9b1dde58ebe8cea042ca944d2bd8395b521ffc4e9eb750"


def fingerprint(directory: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(directory.glob("*.py")):
        digest.update(path.name.encode() + b"\0" + hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


@contextmanager
def package(name="loopinv", *, commit=COMMIT, source_sha256=SOURCE_SHA256):
    root = Path(__file__).resolve().parents[1]
    archive = subprocess.check_output(["git", "archive", "--format=tar", commit, "loopinv"], cwd=root)
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp) / name
        folder.mkdir()
        with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
            for member in tar:
                path = Path(member.name)
                if member.isfile() and path.parent == Path("loopinv") and path.suffix == ".py":
                    (folder / path.name).write_bytes(tar.extractfile(member).read())
        if fingerprint(folder) != source_sha256:
            raise ValueError("unexpected frozen package digest")
        yield folder
