"""Delete selected directions from actual context certificates and replay the CHCs.

This establishes dependence of a particular printed formula on an atom family.
It cannot rule out other inductive formulas using a smaller vocabulary.
"""
import argparse
import ast
from collections import Counter
from math import gcd
from pathlib import Path

from loopinv.chc import parse_chc
from loopinv.congruence import InvariantParser
from loopinv.ice import Budget

from .context_trials import METHODS, stage, report
from .context_report import validate
from .hull_release import cohort, write_csv


class WithoutDirections(ast.NodeTransformer):
    def __init__(self, loop, remove):
        self.parser = InvariantParser(loop.names)
        self.names = loop.names
        self.remove = remove
        self.directions = Counter()
        self.negative = False

    def visit_UnaryOp(self,node):
        if not isinstance(node.op,ast.Not):
            return self.generic_visit(node)
        self.negative = not self.negative
        self.generic_visit(node)
        self.negative = not self.negative
        return node

    def visit_Compare(self,node):
        if len(node.ops)!=1:
            raise ValueError("expected a single linear comparison")
        lhs,rhs = self.parser.linear(node.left),self.parser.linear(node.comparators[0])
        direction = lhs.add(rhs.scale(-1)).coefficients
        nonzero = [n for n in direction if n]
        if len(nonzero)<2 or (len(nonzero)==2 and sum(nonzero)==0):
            return node
        if self.negative:
            raise ValueError("unexpected negated affine guard")
        sign = 1 if nonzero[0]>0 else -1
        coeff = gcd(*nonzero)*sign
        name = "".join(f"{w//coeff:+d}*{x}" for x,w in zip(self.names,direction) if w).lstrip("+")
        self.directions[name] += 1
        return ast.Constant(True) if self.remove in (name,"*") else node

    def rewrite(self,text):
        return ast.unparse(self.visit(self.parser.parse(text,"invariant")))


def verify(program,text):
    try:
        program.check_invariant(text,Budget(20000))
        return "valid"
    except ValueError as exc:
        if not str(exc).startswith("invariant violates "):
            raise
        return str(exc).removeprefix("invariant violates ")


def analyze(program,text):
    program.check_invariant(text,Budget(20000))
    drop = WithoutDirections(program.loop,"*")
    weakened = drop.rewrite(text)
    result = verify(program,weakened)
    if not drop.directions and result!="valid":
        raise ValueError("roundtrip invalid")
    essential = []
    for direction in sorted(drop.directions):
        altered = WithoutDirections(program.loop,direction).rewrite(text)
        if verify(program,altered)!="valid":
            essential.append(direction)
    return dict(directions=len(drop.directions),occurrences=sum(drop.directions.values()),
                removed_all=result,single_drop_failures=" | ".join(essential),
                tested=" | ".join(sorted(drop.directions)))


def run(folder,write,*,profiles=METHODS[2:],validator=validate):
    info,*_ = cohort()
    cfg, data = report.read(folder,info)
    validator(cfg,sorted(info),0)
    dev = dict(stage.chc26.load_dev())
    results = []
    for profile in profiles:
        for h,r in sorted(data[profile].items()):
            if r["status"]=="PROVED" and r["reason"].startswith(profile+" "):
                program = parse_chc(dev[h].decode())
                outcome = analyze(program,r["certificate"])
                row = dict(sha256=h,input=info[h]["input"],method=profile,**outcome)
                results.append(row)
                print(profile,Path(row["input"]).name,outcome["removed_all"],outcome["single_drop_failures"])
    if results:
        write_csv(folder,"directions.csv",results,write)


if __name__=="__main__":
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("folder",type=Path)
    args.add_argument("--write",action="store_true")
    options = args.parse_args()
    run(options.folder,options.write)
