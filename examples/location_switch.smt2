(set-logic HORN)
; At A we require x >= 0. At B the same register can be negative.
(declare-fun A (Int) Bool)
(declare-fun B (Int) Bool)
(assert (A 0))
(assert (forall ((x Int)) (=> (A x) (B (- x 5)))))
(assert (forall ((x Int)) (=> (B x) (A (+ x 6)))))
(assert (=> (A (- 1)) false))
(check-sat)
