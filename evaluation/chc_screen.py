"""Test local candidates against actual reachable states before refinement."""

import z3

from .chc_fit import cli, measure
from loopinv import separators
from loopinv.ice import Budget
from loopinv.provenance import History


def screen(program, info, log, check, *, extended=False):
    result = measure(program,info,log,check)
    history = History(program.loop,log)
    link = history.path()[result["depth"]]
    bank = history.bank
    budget = Budget(10_000)
    stats = {}
    points = history.supports(link,at_use=True)
    options = list(separators.pairs(bank,points,link.demand,budget))
    if extended:
        options.extend(separators.additional(program.loop,bank,points,link.demand,budget))
    guard = z3.And(*(program.loop.state[i]==n for i,n in zip(bank.bits,link.version.key,strict=True)))
    found = separators.filter_reachable(program.loop,guard,options,result["depth"],budget,stats)
    return dict(**result, options=len(options), **stats, kind=found.kind if found else "",
                selected=found.text() if found else "")


if __name__ == "__main__":
    cli(screen,"screen")
