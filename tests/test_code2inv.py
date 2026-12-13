import unittest
from loopinv.c_loop import UnsupportedLoop
from loopinv.code2inv import SEPARATOR, check_import, choose_shear, classify, import_loop, read_reference
from loopinv.model import parse_loop


C_LOOP = """
int main() {
    int i, total, n;
    i = 0;
    total = 0;
    while (i < n) {
        if (i + 1 < n) {
            i = i + 2;
            total = total + 6;
        } else {
            i++;
            total += 3;
        }
    }
}
"""

VC = f"""
(set-logic LIA)
(declare-const i Int)
(declare-const total Int)
(declare-const n Int)
(declare-const i! Int)
(declare-const total! Int)
(declare-const n! Int)
(declare-const aux Int)
(define-fun inv-f ((i Int) (total Int) (n Int)) Bool
{SEPARATOR}
)
(define-fun pre-f ((i Int) (total Int) (n Int) (aux Int)) Bool
    (and (= aux 0) (= i aux) (= total 0) (>= n 0)))
(define-fun trans-f ((i Int) (total Int) (n Int) (i! Int) (total! Int) (n! Int) (aux Int)) Bool
    (and (= n! n)
      (or (and (= i! i) (= total! total))
          (and (= aux (+ i 1)) (< aux n) (= i! (+ aux 1)) (= total! (+ total 6)))
          (and (= aux (+ i 1)) (>= aux n) (< i n) (= i! aux) (= total! (+ total 3))))))
(define-fun post-f ((i Int) (total Int) (n Int) (aux Int)) Bool
    (not (and (= aux i) (>= aux n) (or (distinct aux n) (distinct total (* 3 n))))))
{SEPARATOR}
(assert (not (=> (pre-f i total n aux) (inv-f i total n))))
{SEPARATOR}
(assert (not (=> (and (inv-f i total n) (trans-f i total n i! total! n! aux)) (inv-f i! total! n!))))
{SEPARATOR}
(assert (not (=> (inv-f i total n) (post-f i total n aux))))
"""


class Code2InvTests(unittest.TestCase):
    def test_import_matches_projected_conditions_modulo_identity_steps(self):
        spec, loop, checks = import_loop(C_LOOP, VC)
        self.assertEqual(loop.deltas, ((2, 6, 0), (1, 3, 0)))
        self.assertEqual(checks, {"entry": "unsat", "nonstuttering_step": "unsat", "bad_exit": "unsat"})
        self.assertEqual(choose_shear(loop, spec), ("i", "total", "shear"))
        self.assertEqual(classify(loop), "valid")

    def test_rejects_changed_update_against_reference(self):
        with self.assertRaisesRegex(UnsupportedLoop, "nonstuttering_step=sat"):
            import_loop(C_LOOP.replace("total += 3", "total += 2"), VC)

    def test_project_bad_preserves_negation_and_hidden_variables(self):
        spec, _, checks = import_loop(C_LOOP, VC, project_bad=True)
        self.assertNotIn("aux", spec["post"])
        self.assertEqual(set(checks.values()), {"unsat"})
        with self.assertRaisesRegex(UnsupportedLoop, "nonstuttering_step=sat"):
            import_loop(C_LOOP.replace("total += 3", "total += 2"), VC, project_bad=True)

    def test_bad_exit_is_compared_and_can_be_classified_unsafe(self):
        spec, _, _ = import_loop(C_LOOP, VC)
        altered = parse_loop(dict(spec, post="total == 0"))
        actual = check_import(read_reference(VC), altered)
        self.assertEqual(actual, {"entry": "unsat", "nonstuttering_step": "unsat", "bad_exit": "sat"})
        self.assertEqual(classify(altered), "invalid")

    def test_rejects_nonlinear_loop(self):
        with self.assertRaisesRegex(UnsupportedLoop, "affine"):
            import_loop(C_LOOP.replace("total += 3", "total = total * i"), VC)


if __name__ == "__main__":
    unittest.main()
