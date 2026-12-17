(set-logic HORN)
; While the switch is on, at least one counter is nonpositive.
; With the switch off the counters are unconstrained.
(declare-fun R (Bool Int Int Bool) Bool)
(assert (forall ((x Int) (y Int)) (R false x y true)))
(assert (forall ((x Int)) (R true x 0 true)))
(assert (forall ((y Int)) (R true 0 y true)))
(assert (forall ((b Bool) (x Int) (y Int) (ok Bool))
  (=> (R b x y ok)
      (R b (- x 1) (- y 1) (not (and b (> x 0) (> y 0)))))))
(assert (forall ((b Bool) (x Int) (y Int)) (=> (R b x y false) false)))
(check-sat)
