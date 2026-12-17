(set-logic HORN)
; Start anywhere on either axis and move diagonally downwards.
(declare-fun R (Int Int) Bool)
(assert (forall ((x Int)) (R x 0)))
(assert (forall ((y Int)) (R 0 y)))
(assert (forall ((x Int) (y Int)) (=> (R x y) (R (- x 1) (- y 1)))))
(assert (=> (R 1 1) false))
(check-sat)
