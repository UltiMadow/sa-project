; The reachable pairs alternate between (true,0) and (false,1).
(set-logic HORN)
(declare-fun R (Bool Int) Bool)
(assert (R true 0))
(assert (R false 1))
(assert (forall ((b Bool) (x Int)) (=> (R b x) (R (not b) (- 1 x)))))
(assert (=> (R true 1) false))
(check-sat)
