"""Hold the restored model fixed and check whether frozen E can export it."""

import csv
import json
import sys
import traceback
from pathlib import Path

from loopinv import relation_model
from loopinv.ice import Budget

from . import chc_relation_cert as run, chc_relation_cert_report as report, pinned


def compare(raw, text, legacy):
    """Decode a complete A model, then give E only the Z3 terms, without a search."""
    program = legacy.chc.parse_chc(raw.decode(), timeout_ms=30000)
    graph = legacy.locations.Graph(program.loop)
    terms = relation_model.decode(text, graph.x, len(program.layout.relations), Budget(30000))
    budget = legacy.ice.Budget(30000)
    try:
        old = graph.certificate(dict(enumerate(terms)), budget, congruences=True)
    except (legacy.ice.SearchStopped, ValueError) as exc:
        if str(exc) not in ("large location formula", "large certificate",
                            "no affine syntax for this SMT term"):
            raise
        frames = (f for f, _ in traceback.walk_tb(exc.__traceback__) if f.f_code.co_name == "_syntax")
        terms = [f.f_locals["expr"] for f in frames]
        return str(exc), str(terms[-1].decl().name()) if terms else "", ""
    program.check_invariant(old, budget)
    return "valid", "", len(old)


def probe():
    folder = run.ARCHIVE
    if report.manifest(folder) != (folder/"SHA256SUMS").read_text():
        raise ValueError("changed primary evidence")
    csv.field_size_limit(4 << 20)
    with (folder/"comparison.csv").open() as f:
        info = {r["sha256"]:r for r in csv.DictReader(f)}
    with (folder/"runs.csv").open() as f:
        models = {r["sha256"]:r["certificate"] for r in csv.DictReader(f)
                  if r["method"] == run.A and r["certificate"].startswith(run.PREFIX)}
    if set(models) != {h for h,r in info.items() if r["relation_model"]=="1"}:
        raise ValueError("model selection mismatch")
    source = {h:b for h,b in run.chc26.load_dev() if h in models}
    with pinned.package("legacy_e", commit=run.COMMIT, source_sha256=run.SOURCE) as package:
        sys.path.insert(0, str(package.parent))
        try:
            import legacy_e.chc, legacy_e.ice, legacy_e.locations
            if Path(legacy_e.locations.__file__).parent != package:
                raise ValueError("wrong frozen exporter")
            for h,text in models.items():
                verdict,operator,length = compare(source[h], text, legacy_e)
                yield (h, info[h]["input"], info[h]["target"], len(json.loads(text[len(run.PREFIX):])),
                       len(text), verdict, operator, length)
        finally:
            sys.path.pop(0)


if __name__ == "__main__":
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(("sha256", "input", "target", "relations", "new_chars", "old_export", "operator", "old_chars"))
    writer.writerows(probe())
