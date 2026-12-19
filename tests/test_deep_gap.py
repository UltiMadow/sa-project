"""Check that diagnostic retries cannot change the frozen development denominator."""
import unittest
from evaluation import chc_deep_gap as study, chc_deep_gap_report as audit


class DeepGapTests(unittest.TestCase):
    def test_frozen_difference(self):
        info,data,missing,lost = study.cohort()
        self.assertEqual(len(info),805)
        self.assertEqual(len(missing),101)
        self.assertTrue(all(data[study.DEEP][h]["status"]=="TIMEOUT" for h in missing))
        self.assertIn("break_safe.c-1",info[lost]["input"])
        self.assertEqual(sum(info[h]["shape"]=="mixed" for h in missing),68)
        self.assertNotIn("placeholder",{info[h]["label"] for h in missing})

    def test_comparison(self):
        info,data,gap,_ = study.cohort()
        table = {r["method"]:r for r in audit.comparison(info,data,gap)}
        for m,r in table.items():
            self.assertEqual(r["common"]+r["only_deep"],427)
            self.assertEqual(r["common"]+r["gap"],r["proved"])
            self.assertEqual(sum(r[k] for k in audit.SHAPES),r["gap"])
        self.assertEqual(table["all-single-union"]["gap"],53)
        self.assertEqual(table["Golem-single-union"]["gap"],38)
        self.assertEqual(table[study.run.PORT]["gap"],37)
        self.assertEqual(table["eldarica"]["unique_single"],9)

    def test_rotated_pairs(self):
        for focus in (True,False):
            modes = study.FOCUS if focus else study.NORMAL
            batches = study.schedule({"a","b","c"},"a",focus)
            self.assertEqual({seq[0] for _,_,seq in batches},set(modes))
            for _,_,seq in batches:
                self.assertCountEqual(seq,modes)

    def test_time_has_priority_over_stale_choice(self):
        self.assertEqual(audit.classify({"stop":"time budget exhausted"},"conflict","EXHAUSTED"),"time")
        self.assertEqual(audit.classify({"stop":"no hypothesis"},"conflict","EXHAUSTED"),"conflict")
        self.assertEqual(audit.classify({"stop":"no hypothesis","refinement_stop":"round cap"},
                                        "selected","EXHAUSTED"),"rounds")
        self.assertEqual(audit.classify({"stop":"proved"},None,"TIMEOUT"),"final-check")
        self.assertEqual(audit.classify({},None,"TIMEOUT"),"interrupted")
        self.assertEqual(audit.classify({"stop":"no hypothesis or round limit","rounds":404,
                                         "contexts":{"rounds":20}},None,"EXHAUSTED"),"rounds")

    def test_manual_witness(self):
        audit.check_break(study.cohort()[-1])
