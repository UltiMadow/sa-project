"""Expose completed stage statistics without instrumenting the refinement loop."""

import json
from pathlib import Path
import sys

if __name__ == "__main__":
    sys.path.insert(0,str(Path(__file__).resolve().parent))
    import chc_layers
    _, method, package, path, limit = sys.argv
    extra = ("location_stats","pair_stats")
    chc_layers.FIELDS += extra
    result = chc_layers.worker(method,Path(package),Path(path),int(limit))
    result["details"] = json.dumps({key:result.pop(key) for key in extra if key in result},
                                   separators=(",",":"))
    print(json.dumps(result))
