from unittest import TestCase

from evaluation.chc_next import BASE,SOURCE,ROOT,cohort,report,select


class CohortTests(TestCase):
    def test_frozen_groups(self):
        info,*_ = cohort()
        cfg,data = report.read(ROOT/"quadratic",info)
        self.assertEqual(cfg["source"][BASE],SOURCE)
        for group,n in (("dev",805),("stress",12),("filters",53),("multi",201),("misses",97)):
            ids = select(info,group)
            self.assertEqual(len(set(ids)),n)
            self.assertTrue(set(ids)<=set(data[BASE]))
        with self.assertRaises(ValueError):
            select(info,"holdout")
