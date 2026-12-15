"""Run the earlier generalization experiment with the original, pinned package."""

import sys
from pathlib import Path

from .pinned import package


if __name__ == "__main__":
    with package() as folder:
        (folder.parent / "benchmarks").symlink_to(Path(__file__).resolve().parents[1] / "benchmarks",
                                                  target_is_directory=True)
        sys.path.insert(0, str(folder.parent))
        from .frozen import main
        main()
